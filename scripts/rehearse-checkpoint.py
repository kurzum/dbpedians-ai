"""Offline cross-run rehearsal using only the two documented example profiles."""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

from dbpedians import source_state
from dbpedians.publish.release_check import decision

mode, root_arg = sys.argv[1:]
root = Path(root_arg)
state = root / "state.json"
source = root / "fixtures"
source.mkdir(parents=True)
for filename in ("ada.jsonld", "lin.ttl"):
    shutil.copyfile(Path("examples/profiles") / filename, source / filename)
registry = source / "profiles.tsv"
registry.write_text("\n".join(Path("examples/profiles/profiles.tsv").read_text().splitlines()[:3]) + "\n")


def crawl(build, *flags):
    return subprocess.run([sys.executable, "-m", "dbpedians", "crawl", "--fixtures",
                           "--registry", str(registry), "--state", str(state),
                           "--out", str(build), *flags], check=False).returncode


if mode == "seed":
    assert crawl(root / "seed", "--initialize-state") == 0
    assert decision(root / "seed", 0)["decision"] == "first-snapshot"
else:
    assert mode == "replay"
    initial = source_state.load(state, fixtures=True)
    assert set(initial) == {"ada-demo", "lin-demo"}
    nt = "\n".join(sorted({line for item in initial.values() for line in item["rdf_nt"].splitlines()})) + "\n"
    manifest = root / "baseline.json"
    manifest.write_text(json.dumps({"schema_version": 1, "dataset_sha256": hashlib.sha256(nt.encode()).hexdigest()}))
    unchanged = root / "unchanged"
    assert crawl(unchanged) == 0
    assert decision(unchanged, 0, manifest)["decision"] == "unchanged"
    refreshed = source_state.load(state, fixtures=True)
    assert refreshed["ada-demo"]["last_validated_at"] > initial["ada-demo"]["last_validated_at"]

    ada, lin = source / "ada.jsonld", source / "lin.ttl"
    original_lin = lin.read_bytes()
    lin.unlink()
    ada.write_text(ada.read_text().replace("Builds developer tools", "Builds open developer tools"))
    changed = root / "outage"
    assert crawl(changed) == 0
    report = json.loads((changed / "crawl-report.json").read_bytes())
    rows = {r["slug"]: r for r in report["profiles"]}
    assert rows["ada-demo"]["status"] == "valid"
    assert rows["lin-demo"]["status"] == "stale" and rows["lin-demo"]["reason"]
    after = source_state.load(state, fixtures=True)
    assert after["lin-demo"] == refreshed["lin-demo"]
    assert after["ada-demo"]["rdf_sha256"] != initial["ada-demo"]["rdf_sha256"]
    assert "Lin Demo" in (changed / "profiles.nt").read_text()
    assert "Builds open developer tools" in (changed / "profiles.nt").read_text()
    result = decision(changed, 0, manifest)
    assert result["decision"] == "changed"
    manifest.write_text(json.dumps({"schema_version": 1, "dataset_sha256": result["dataset_sha256"]}))
    lin.write_bytes(original_lin)
    recovered = root / "recovered"
    assert crawl(recovered) == 0
    assert decision(recovered, 0, manifest)["decision"] == "unchanged"

    ada.unlink()
    lin.unlink()
    failed = root / "all-failed"
    prior = state.read_bytes()
    status = crawl(failed)
    assert status != 0 and state.read_bytes() == prior
    assert decision(failed, status, manifest)["decision"] == "failed-crawl"
    assert not (failed / "profiles.nt").exists()
    state.unlink()
    missing = root / "missing-checkpoint"
    assert crawl(missing) != 0 and not state.exists() and not missing.exists()
    print("Verified unchanged replay, changed A plus stale B, unchanged recovery, all failures and lost state.")
