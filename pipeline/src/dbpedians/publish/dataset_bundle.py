"""Pack or verify the two public-facing assets of a private dataset release."""
import argparse
import gzip
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

from rdflib import Graph, URIRef
from rdflib.exceptions import ParserError
from rdflib.namespace import FOAF, RDF

from .. import source_state
from ..extract.registry import canonical, web_url

AGGREGATE = "profiles.nt.gz"
SOURCES = "profiles-by-source.zip"
MANIFEST = "dataset-manifest.json"
DATASET = "dbpedians-kg"
TAG_PREFIX = DATASET + "-"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(data):
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def validate_version(version, commit):
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{6}Z", version), "Invalid dataset version")
    datetime.strptime(version, "%Y-%m-%dT%H%M%SZ")
    require(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit), "Expected a full software commit hash")


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    require(parsed.utcoffset() is not None, "Timestamp requires a timezone")
    return parsed


def make_bundle(build, state, out, commit, *, fixtures=False, daily=False):
    report = json.loads((build / "crawl-report.json").read_bytes())
    profiles = source_state.load(state, fixtures=fixtures)
    rows = [r for r in report["profiles"] if r["status"] != "disabled"]
    allowed = {"valid", "stale", "missing"} if daily else {"valid"}
    require(report.get("stateful") and not report["invalid"] and all(r["status"] in allowed for r in rows)
            and any(r["status"] == "valid" for r in rows),
            "Daily dataset requires a valid fresh source and no invalid rows" if daily else
            "First dataset release requires all enabled sources to validate")
    included = [r for r in rows if r["status"] != "missing"]
    require(len(rows) == len({r["slug"] for r in rows})
            and len(included) == report["accepted"] == len(profiles)
            and {r["slug"] for r in included} == profiles.keys(), "Profile count does not match last-good state")

    latest_good = max(timestamp(r["last_validated_at"]) for r in included).astimezone(UTC)
    crawl_time = max(timestamp(r["checked_at"]) for r in rows).astimezone(UTC) if daily else latest_good
    version = crawl_time.strftime("%Y-%m-%dT%H%M%SZ")
    validate_version(version, commit)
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
            status = "fresh" if row["status"] == "valid" else row["status"]
            item = {"slug": slug, "status": status, "source_url": row["source"],
                    "retrieved_at": None, "rdf_sha256": None}
            if status != "missing":
                saved = profiles[slug]
                source_state.restore(slug, saved)
                require(saved["last_validated_at"] == row["last_validated_at"]
                        and saved["rdf_sha256"] == row["rdf_sha256"]
                        and saved["registry_source"] == row["source"], f"Report and snapshot disagree for {slug}")
                if status == "fresh":
                    require(timestamp(row["retrieved_at"]) == timestamp(saved["last_validated_at"]),
                            f"Fresh retrieval timestamp differs for {slug}")
                payload = saved["rdf_nt"].encode()
                item.update(retrieved_at=saved["last_validated_at"], rdf_sha256=digest(payload))
                add(f"{slug}/profile.nt", payload)
            coverage.append(item)
        add("coverage.json", json_bytes({"profiles": coverage}))
    manifest = {
        "schema_version": 1, "dataset": DATASET, "data_version": version, "software_commit": commit,
        "tag": TAG_PREFIX + version, "retrieved_at": latest_good.isoformat(), "sources": coverage,
        "profile_count": len(included), "dataset_sha256": digest(aggregate),
        "coverage": {status: sum(r["status"] == status for r in coverage) for status in ("fresh", "stale", "missing")},
        "assets": {name: {"sha256": digest((out / name).read_bytes()), "bytes": (out / name).stat().st_size}
                   for name in (AGGREGATE, SOURCES)},
    }
    if daily:
        manifest["crawled_at"] = crawl_time.isoformat()
    (out / MANIFEST).write_bytes(json_bytes(manifest))
    return verify_bundle(out, version, commit, fixtures=fixtures)

def parse_line_rdf(data, label):
    """Check that the exact exported bytes are equivalent in both RDF syntaxes."""
    try:
        text = data.decode("utf-8")
        nt = Graph().parse(data=text, format="nt")
        turtle = Graph().parse(data=text, format="turtle")
    except (ValueError, SyntaxError, ParserError) as exc:
        raise ValueError(f"{label}: not valid UTF-8 N-Triples and Turtle") from exc
    require(set(nt) == set(turtle), f"{label}: N-Triples and Turtle parsers disagree")
    return nt


def verify_bundle(directory, version, commit, *, fixtures=False):
    validate_version(version, commit)
    manifest = json.loads((directory / MANIFEST).read_bytes())
    require(manifest["schema_version"] == 1 and manifest["dataset"] == DATASET
            and manifest["data_version"] == version
            and manifest["software_commit"] == commit and manifest["tag"] == TAG_PREFIX + version,
            "Manifest does not identify this dataset version and exact software revision")
    retrieved = timestamp(manifest["retrieved_at"]).astimezone(UTC)
    daily = "crawled_at" in manifest
    crawl_time = timestamp(manifest["crawled_at"]).astimezone(UTC) if daily else retrieved
    require(retrieved <= crawl_time and crawl_time.strftime("%Y-%m-%dT%H%M%SZ") == version,
            "Version does not match the crawl timestamp")
    require(set(manifest["assets"]) == {AGGREGATE, SOURCES}, "Unexpected asset set")
    for name in (AGGREGATE, SOURCES):
        payload = (directory / name).read_bytes()
        require(manifest["assets"][name] == {"sha256": digest(payload), "bytes": len(payload)},
                f"Asset integrity mismatch: {name}")
    aggregate = gzip.decompress((directory / AGGREGATE).read_bytes())
    require(digest(aggregate) == manifest["dataset_sha256"], "Normalized dataset digest mismatch")
    graph = parse_line_rdf(aggregate, AGGREGATE)
    require(bool(graph) and source_state.normalized_nt(graph).encode() == aggregate,
            "Aggregate is not nonempty canonical N-Triples")
    reassembled = Graph()
    with ZipFile(directory / SOURCES) as archive:
        coverage = json.loads(archive.read("coverage.json"))["profiles"]
        require(manifest["sources"] == coverage, "Manifest source list does not match ZIP coverage")
        expected_names = {"coverage.json"}
        slugs = set()
        counts = dict.fromkeys(("fresh", "stale", "missing"), 0)
        allowed = set(counts) if daily else {"fresh"}
        retrieval_times = []
        for row in coverage:
            slug = row["slug"]
            identity = URIRef(canonical(slug))
            status = row["status"]
            require(set(row) == {"slug", "status", "source_url", "retrieved_at", "rdf_sha256"}
                    and status in allowed and slug not in slugs
                    and (bool(row["source_url"]) if fixtures else web_url(row["source_url"])),
                    "Unexpected, duplicate or incomplete source coverage")
            slugs.add(slug)
            counts[status] += 1
            if status == "missing":
                require(row["rdf_sha256"] is None and row["retrieved_at"] is None,
                        f"Missing source claims RDF or a successful retrieval: {slug}")
                continue
            retrieval_times.append(timestamp(row["retrieved_at"]))
            name = f"{slug}/profile.nt"
            expected_names.add(name)
            data = archive.read(name)
            require(digest(data) == row["rdf_sha256"], "Per-source RDF digest mismatch")
            source = parse_line_rdf(data, name)
            require((identity, RDF.type, FOAF.Person) in source and source_state.normalized_nt(source).encode() == data,
                    "Per-source RDF is invalid or does not identify the expected profile")
            reassembled += source
        require(set(archive.namelist()) == expected_names and len(archive.namelist()) == len(expected_names),
                "Unexpected or duplicated ZIP members")
    require(retrieval_times and max(retrieval_times) == retrieved,
            "Source retrieval times do not match the manifest")
    require(counts["fresh"] > 0 and manifest["profile_count"] == counts["fresh"] + counts["stale"]
            and manifest["coverage"] == counts, "Profile coverage does not match manifest")
    require(source_state.normalized_nt(reassembled).encode() == aggregate,
            "Per-source ZIP and aggregate are not the same snapshot")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="Expected version when verifying downloads")
    parser.add_argument("--commit", required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--build", type=Path)
    parser.add_argument("--state", type=Path)
    parser.add_argument("--daily-baseline", type=Path, help="Build a changed daily candidate against a verified release manifest")
    args = parser.parse_args()
    if args.build:
        if not args.state or args.version:
            parser.error("--build requires --state and derives the version from the crawl")
        if args.daily_baseline:
            from .release_check import decision
            outcome = decision(args.build, 0, args.daily_baseline)
            require(outcome["decision"] == "changed", f"No daily candidate: {outcome['decision']}")
        manifest = make_bundle(args.build, args.state, args.bundle, args.commit, daily=bool(args.daily_baseline))
    else:
        if not args.version or args.daily_baseline:
            parser.error("--version is required to verify downloads")
        manifest = verify_bundle(args.bundle, args.version, args.commit)
    print(json.dumps(manifest, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, BadZipFile) as exc:
        raise SystemExit(f"Dataset bundle refused: {exc}") from exc
