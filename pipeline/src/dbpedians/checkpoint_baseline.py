"""Require a fresh crawl to match the verified release before initializing live Git state."""
import argparse
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .publish import dataset_bundle
from .extract.registry import canonical


def signature(manifest):
    rows = {}
    for entry in manifest["sources"]:
        slug = entry["slug"]
        canonical(slug)
        if slug in rows or entry["status"] != "fresh" or not re.fullmatch(r"[a-f0-9]{64}", entry["rdf_sha256"]):
            raise ValueError(f"Invalid fresh-source signature for {slug}")
        rows[slug] = (entry["source_url"], entry["rdf_sha256"])
    if not rows or len(rows) != manifest["profile_count"]:
        raise ValueError("Invalid source count in checkpoint baseline")
    return rows


def compare(candidate, baseline):
    problems = []
    actual, expected = signature(candidate), signature(baseline)
    if candidate["dataset_sha256"] != baseline["dataset_sha256"]:
        problems.append("aggregate RDF differs")
    if actual.keys() != expected.keys():
        problems.append(f"source coverage differs (missing: {', '.join(sorted(expected.keys() - actual.keys())) or 'none'};"
                        f" added: {', '.join(sorted(actual.keys() - expected.keys())) or 'none'})")
    for slug in sorted(actual.keys() & expected.keys()):
        if actual[slug][0] != expected[slug][0]:
            problems.append(f"{slug}: registered URL differs")
        if actual[slug][1] != expected[slug][1]:
            problems.append(f"{slug}: normalized RDF differs")
    if problems:
        raise ValueError("Release baseline mismatch: " + "; ".join(problems))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--release-commit", required=True)
    parser.add_argument("--commit", required=True)
    args = parser.parse_args()
    baseline = json.loads(args.baseline.read_bytes())
    dataset_bundle.validate_version(args.version, args.release_commit)
    if (baseline["schema_version"], baseline["dataset"], baseline["data_version"],
            baseline["tag"], baseline["software_commit"]) != (
            1, dataset_bundle.DATASET, args.version, dataset_bundle.TAG_PREFIX + args.version, args.release_commit):
        raise ValueError("Baseline is not the pinned verified release")
    with TemporaryDirectory() as work:
        candidate = dataset_bundle.make_bundle(args.build, args.state, Path(work) / "bundle", args.commit)
        compare(candidate, baseline)
    print(f"Verified the aggregate and every registered source ({candidate['profile_count']} fresh).")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f"Checkpoint refused: {exc}") from exc
