"""Pack or verify the two public-facing assets of a private dataset release."""
import argparse
import gzip
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

from rdflib import Graph, URIRef
from rdflib.namespace import FOAF, RDF

from . import source_state
from .registry import canonical

AGGREGATE = "profiles.nt.gz"
SOURCES = "profiles-by-source.zip"
MANIFEST = "dataset-manifest.json"
TAG_PREFIX = "dbpedians-data-"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(data):
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def validate_version(version, commit):
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:\.[1-9][0-9]*)?", version), "Invalid dataset version")
    require(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit), "Expected a full software commit hash")


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    require(parsed.utcoffset() is not None, "Timestamp requires a timezone")
    return parsed


def make_bundle(build, state, out, version, commit, *, fixtures=False):
    validate_version(version, commit)
    report = json.loads((build / "crawl-report.json").read_bytes())
    profiles = source_state.load(state, fixtures=fixtures)
    # The first snapshot has no fallback. Do not initialize a published
    # baseline at partial coverage, including when a source is unreachable.
    rows = [r for r in report["profiles"] if r["status"] != "disabled"]
    require(report.get("stateful") and not report["invalid"] and all(r["status"] == "valid" for r in rows),
            "First dataset release requires all enabled sources to validate")
    require(bool(rows) and len(rows) == report["accepted"] == len(profiles)
            and {r["slug"] for r in rows} == profiles.keys(), "Profile count does not match last-good state")

    aggregate = (build / "profiles.nt").read_bytes()
    out.mkdir(parents=True, exist_ok=False)
    (out / AGGREGATE).write_bytes(gzip.compress(aggregate, mtime=0))
    coverage = []
    with ZipFile(out / SOURCES, "x") as archive:
        def add(name, data):
            info = ZipInfo(name)
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info, data)

        for row in sorted(rows, key=lambda value: value["slug"]):
            slug = row["slug"]
            canonical(slug)
            saved = profiles[slug]
            source_state.restore(slug, saved)
            require(saved["last_validated_at"] == row["retrieved_at"]
                    and saved["rdf_sha256"] == row["rdf_sha256"], "Report and snapshot disagree")
            payload = saved["rdf_nt"].encode()
            coverage.append({"slug": slug, "status": "fresh", "rdf_sha256": digest(payload)})
            add(f"{slug}/profile.nt", payload)
        add("coverage.json", json_bytes({"profiles": coverage}))
    manifest = {
        "schema_version": 1, "data_version": version, "software_commit": commit,
        "tag": TAG_PREFIX + version, "retrieved_at": max(
            (timestamp(r["retrieved_at"]) for r in rows)).isoformat(),
        "profile_count": len(rows), "dataset_sha256": digest(aggregate),
        "coverage": {"fresh": len(rows), "stale": 0, "missing": 0},
        "assets": {name: {"sha256": digest((out / name).read_bytes()), "bytes": (out / name).stat().st_size}
                   for name in (AGGREGATE, SOURCES)},
    }
    (out / MANIFEST).write_bytes(json_bytes(manifest))
    verify_bundle(out, version, commit)


def verify_bundle(directory, version, commit):
    validate_version(version, commit)
    manifest = json.loads((directory / MANIFEST).read_bytes())
    require(manifest["schema_version"] == 1 and manifest["data_version"] == version
            and manifest["software_commit"] == commit and manifest["tag"] == TAG_PREFIX + version,
            "Manifest does not identify this dataset version and exact software revision")
    timestamp(manifest["retrieved_at"])
    require(set(manifest["assets"]) == {AGGREGATE, SOURCES}, "Unexpected asset set")
    for name in (AGGREGATE, SOURCES):
        payload = (directory / name).read_bytes()
        require(manifest["assets"][name] == {"sha256": digest(payload), "bytes": len(payload)},
                f"Asset integrity mismatch: {name}")
    aggregate = gzip.decompress((directory / AGGREGATE).read_bytes())
    require(digest(aggregate) == manifest["dataset_sha256"], "Normalized dataset digest mismatch")
    graph = Graph().parse(data=aggregate.decode(), format="nt")
    require(bool(graph) and source_state.normalized_nt(graph).encode() == aggregate,
            "Aggregate is not nonempty canonical N-Triples")
    reassembled = Graph()
    with ZipFile(directory / SOURCES) as archive:
        coverage = json.loads(archive.read("coverage.json"))["profiles"]
        expected_names = {"coverage.json"}
        slugs = set()
        for row in coverage:
            slug = row["slug"]
            identity = URIRef(canonical(slug))
            require(set(row) == {"slug", "status", "rdf_sha256"} and row["status"] == "fresh" and slug not in slugs,
                    "Unexpected, duplicate or incomplete coverage in first snapshot")
            slugs.add(slug)
            name = f"{slug}/profile.nt"
            expected_names.add(name)
            data = archive.read(name)
            require(digest(data) == row["rdf_sha256"], "Per-source RDF digest mismatch")
            source = Graph().parse(data=data.decode(), format="nt")
            require((identity, RDF.type, FOAF.Person) in source and source_state.normalized_nt(source).encode() == data,
                    "Per-source RDF is invalid or does not identify the expected profile")
            reassembled += source
        require(set(archive.namelist()) == expected_names and len(archive.namelist()) == len(expected_names),
                "Unexpected or duplicated ZIP members")
    count = len(slugs)
    require(manifest["profile_count"] == count and manifest["coverage"] == {"fresh": count, "stale": 0, "missing": 0},
            "Profile coverage does not match manifest")
    require(bool(count) and source_state.normalized_nt(reassembled).encode() == aggregate,
            "Per-source ZIP and aggregate are not the same snapshot")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--build", type=Path)
    parser.add_argument("--state", type=Path)
    args = parser.parse_args()
    if args.build:
        if not args.state:
            parser.error("--build requires --state")
        make_bundle(args.build, args.state, args.bundle, args.version, args.commit)
    else:
        print(json.dumps(verify_bundle(args.bundle, args.version, args.commit), sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, BadZipFile) as exc:
        raise SystemExit(f"Dataset bundle refused: {exc}") from exc
