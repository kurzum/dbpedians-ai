"""Decide whether a crawl would warrant a dataset release. Never writes to GitHub."""
import argparse
import hashlib
import json
import re
from pathlib import Path

HASH = re.compile(r"[a-f0-9]{64}")


def decision(build: Path, crawl_exit: int, baseline: Path | None = None) -> dict:
    if crawl_exit != 0:
        return {"decision": "failed-crawl", "reason": "Crawler failed; keep the last good release."}
    report = json.loads((build / "crawl-report.json").read_text(encoding="utf-8"))
    rows = report["profiles"]
    usable = {"valid", "stale"} if report.get("stateful") is True else {"valid"}
    allowed = usable | ({"missing", "disabled"} if report.get("stateful") is True else {"disabled"})
    if report["invalid"] or any(row["status"] not in allowed for row in rows) or (
            any(row["status"] in {"stale", "missing"} for row in rows)
            and not any(row["status"] == "valid" for row in rows)):
        return {"decision": "failed-crawl", "reason": "Crawl was not complete."}
    if not isinstance(report["accepted"], int) or report["accepted"] != sum(r["status"] in usable for r in rows):
        raise ValueError("Invalid accepted count in the crawl report")
    with (build / "profiles.nt").open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    previous = None
    if baseline is not None:
        manifest = json.loads(baseline.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
            raise ValueError("Unsupported dataset manifest schema")
        previous = manifest.get("dataset_sha256")
        if not isinstance(previous, str) or not HASH.fullmatch(previous):
            raise ValueError("Dataset manifest lacks a valid SHA-256 digest")
    state = "first-snapshot" if previous is None else "unchanged" if previous == digest else "changed"
    return {"decision": state, "dataset_sha256": digest, "previous_sha256": previous,
            "profile_count": report["accepted"],
            "stale_count": sum(r["status"] == "stale" for r in rows),
            "missing_count": sum(r["status"] == "missing" for r in rows)}


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--build", type=Path, default=Path("build"))
    cli.add_argument("--crawl-exit", type=int, required=True)
    cli.add_argument("--baseline", type=Path)
    args = cli.parse_args()
    try:
        result = decision(args.build, args.crawl_exit, args.baseline)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(json.dumps({"decision": "blocked", "reason": type(exc).__name__}))
        return 2
    print(json.dumps(result, indent=2))
    return int(result["decision"] == "failed-crawl")


if __name__ == "__main__":
    raise SystemExit(main())
