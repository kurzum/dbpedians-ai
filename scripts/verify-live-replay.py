"""Read-only rehearsal against state that a fresh runner has restored from Git."""
import argparse
import json
from pathlib import Path
from shutil import copyfile
from unittest.mock import patch

from dbpedians import cli, source_state
from dbpedians.publish import dataset_bundle
from dbpedians.publish.release_check import decision


def verify(work, baseline, prior_report):
    committed = json.loads(prior_report.read_bytes())
    prior = {row["slug"]: row for row in committed["profiles"] if row["status"] == "valid"}
    restored = work / "state.json"
    initial = source_state.load(restored, fixtures=False)
    if set(initial) != set(prior) or len(prior) < 2:
        raise ValueError("Expected at least two restored fresh sources")
    outage_state = work / "outage-state.json"
    copyfile(restored, outage_state)
    fresh = work / "fresh"
    status = cli.main(["crawl", "--state", str(restored), "--out", str(fresh)])
    if decision(fresh, status, baseline)["decision"] != "unchanged":
        raise ValueError("Fresh replay did not match the released aggregate")
    new_sources = source_state.load(restored, fixtures=False)
    if set(new_sources) != set(initial) or any(
        item["registry_source"] != initial[slug]["registry_source"]
        or item["rdf_sha256"] != initial[slug]["rdf_sha256"]
        or dataset_bundle.timestamp(item["last_validated_at"]) <= dataset_bundle.timestamp(initial[slug]["last_validated_at"])
        for slug, item in new_sources.items()
    ):
        raise ValueError("Fresh replay changed source attribution or did not refresh timestamps")

    unavailable, *others = sorted(prior)
    url = initial[unavailable]["registry_source"]
    if any(initial[slug]["registry_source"] == url for slug in others):
        raise ValueError("Outage rehearsal requires a distinct registered URL")
    fetch = cli.fetch
    def with_outage(source):
        if source == url:
            raise TimeoutError("simulated source outage")
        return fetch(source)

    outage = work / "outage"
    with patch.object(cli, "fetch", side_effect=with_outage):
        status = cli.main(["crawl", "--state", str(outage_state), "--out", str(outage)])
    report = json.loads((outage / "crawl-report.json").read_bytes())
    rows = {row["slug"]: row for row in report["profiles"]}
    saved = source_state.load(outage_state, fixtures=False)
    if (rows[unavailable]["status"] != "stale" or not rows[unavailable].get("reason")
            or any(rows[slug]["status"] != "valid" for slug in others)
            or saved[unavailable] != initial[unavailable]
            or decision(outage, status, baseline)["decision"] != "unchanged"):
        raise ValueError("Outage replay failed to preserve last-good RDF and record the reason")
    print("Fresh replay refreshed source timestamps; simulated outage kept last-good RDF. Neither warranted a release.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("prior_report", type=Path)
    args = parser.parse_args()
    verify(args.work, args.baseline, args.prior_report)
