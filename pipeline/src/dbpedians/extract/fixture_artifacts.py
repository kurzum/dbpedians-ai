"""Trusted fixture artifact activation: upload, verify, select, then retire.

An immutable activation record selects an exact verified artifact ID. A staged
upload alone cannot become current. Withdrawal creates a tombstone before
deleting raw artifacts. Only this workflow on trusted main can mutate these
fixture artifacts; raw profile data is never committed to Git.
"""
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zipfile import ZipFile

from .crawler import MAX_BYTES
from .snapshots import META, RETENTION_DAYS

REPOSITORY = "kurzum/dbpedians-ai"
WORKFLOW = ".github/workflows/source-replay.yml"
PREFIX = "dbpedians-fixture-replay-current-"
CANDIDATE = "dbpedians-fixture-replay-candidate-"
ACTIVATION = "dbpedians-fixture-replay-activation-"
SLUGS = ("test-minimal", "test-unicode")
BASE = "https://dbpedians.dbpedia.org/tests/"
SOURCES = {"test-minimal": BASE + "valid/minimal.jsonld", "test-unicode": BASE + "valid/unicode.ttl"}
API = f"/repos/{REPOSITORY}/actions"


def gh(*args):
    completed = subprocess.run(["gh", "api", *args], check=True, capture_output=True)
    return json.loads(completed.stdout) if completed.stdout else None


def download(artifact_id):
    return subprocess.run(["gh", "api", f"{API}/artifacts/{artifact_id}/zip"],
                          check=True, capture_output=True).stdout


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def read_archive(data, names):
    if len(data) > MAX_BYTES + 100_000:
        raise ValueError("Unexpected artifact size")
    with ZipFile(io.BytesIO(data)) as archive:
        files = archive.infolist()
        if {f.filename for f in files} != set(names) or len(files) != len(names):
            raise ValueError("Unexpected artifact members")
        if any(f.file_size > (MAX_BYTES if f.filename == "document" else 32_000) for f in files):
            raise ValueError("Unexpected artifact member size")
        return {f.filename: archive.read(f) for f in files}


def verify_snapshot(slug, files, now=None):
    if set(files) != {"meta.json", "document"}:
        raise ValueError("Unexpected snapshot files")
    meta = json.loads(files["meta.json"])
    now = now or datetime.now(timezone.utc)
    stamp = datetime.fromisoformat(meta["retrieved_at"])
    if (set(meta) != META or meta["schema_version"] != 1
            or meta["slug"] != slug or meta["source"] != SOURCES[slug]
            or meta["final_url"] != SOURCES[slug] or not isinstance(meta["media_type"], str)
            or stamp.tzinfo is None or stamp > now or now - stamp >= timedelta(days=RETENTION_DAYS)
            or len(files["document"]) > MAX_BYTES or meta["sha256"] != digest(files["document"])):
        raise ValueError("Invalid fictional snapshot")
    return {"document_sha256": digest(files["document"]), "metadata_sha256": digest(files["meta.json"])}


class Artifacts:
    def __init__(self, call=gh, get=download):
        self.call, self.get = call, get

    def inventory(self, slug):
        if slug not in SLUGS:
            raise ValueError("Only fictional replay artifacts are supported")
        pages = self.call("--paginate", "--slurp", f"{API}/artifacts?per_page=100")
        rows = []
        for page in pages:
            for a in page["artifacts"]:
                name = a["name"]
                pattern = re.fullmatch(rf"({CANDIDATE}|{ACTIVATION})(\d+)-(\d+)-{slug}", name)
                if name != PREFIX + slug and not pattern:
                    continue
                rid = a["workflow_run"]["id"]
                run = self.call(f"{API}/runs/{rid}")
                if not (run["path"] == WORKFLOW and run["head_branch"] == "main"
                        and run["head_repository"]["full_name"] == REPOSITORY
                        and run["event"] in {"push", "workflow_dispatch"}):
                    continue
                if pattern and (int(pattern[2]) != rid or int(pattern[3]) > run["run_attempt"]):
                    continue
                kind = "legacy" if not pattern else ("marker" if pattern[1] == ACTIVATION else "candidate")
                rows.append({**a, "kind": kind, "run_id": rid,
                             "order": (run["run_number"], int(pattern[3]) if pattern else 1)})
        return rows

    def read_raw(self, slug, item):
        files = read_archive(self.get(item["id"]), ("document", "meta.json"))
        return files, verify_snapshot(slug, files)

    def selection(self, slug):
        """Return (marker, current), never fall back past an activation/tombstone."""
        rows = self.inventory(slug)
        markers = sorted((a for a in rows if a["kind"] == "marker"), key=lambda a: a["order"], reverse=True)
        if markers:
            marker = markers[0]
            if len(markers) > 1 and marker["order"] == markers[1]["order"]:
                raise ValueError("Ambiguous activation record")
            if marker["expired"]:
                return marker, None
            record = json.loads(read_archive(self.get(marker["id"]), ("activation.json",))["activation.json"])
            if record.get("slug") != slug or record.get("schema_version") != 1:
                raise ValueError("Invalid activation record")
            if record.get("withdrawn") is True:
                return marker, None
            current = next((a for a in rows if a["id"] == record.get("artifact_id")
                            and a["kind"] == "candidate" and a["run_id"] == marker["run_id"]
                            and a["order"] == marker["order"]), None)
            if current is None or current["expired"]:
                return marker, None
            _, hashes = self.read_raw(slug, current)
            if any(record.get(k) != v for k, v in hashes.items()):
                raise ValueError("Activation checksum mismatch")
            return marker, current
        # Narrow migration of the originally deployed trusted current artifacts;
        # candidate uploads alone never make a source current.
        prior = [a for a in rows if a["kind"] == "legacy" and not a["expired"]]
        if len(prior) > 1:
            raise ValueError("Ambiguous legacy artifact")
        if prior:
            self.read_raw(slug, prior[0])
        return None, prior[0] if prior else None

    def eligible(self, slugs):
        # Automatic replacement is permitted only for an existing current source.
        # Withdrawal and expiry cannot be mistaken for an implicit new opt-in.
        return [slug for slug in slugs if self.selection(slug)[1] is not None]

    def prepare_activation(self, slug, candidate_name, downloaded):
        candidates = [a for a in self.inventory(slug) if a["kind"] == "candidate"
                      and a["name"] == candidate_name and not a["expired"]]
        if len(candidates) != 1:
            raise ValueError("Expected exactly one staged candidate")
        candidate = candidates[0]
        files, hashes = self.read_raw(slug, candidate)
        if files != {name: (downloaded / name).read_bytes() for name in files}:
            raise ValueError("Candidate bytes do not match verified download")
        return {"schema_version": 1, "slug": slug, "artifact_id": candidate["id"], **hashes}

    def retire(self, slug, run_id, attempt):
        before = {s: self.selection(s)[1] for s in SLUGS}
        marker, current = self.selection(slug)
        if marker is None or marker["run_id"] != run_id or marker["order"][1] != attempt:
            raise ValueError("Expected durable activation from this trusted run")
        if current is None:
            record = json.loads(read_archive(self.get(marker["id"]), ("activation.json",))["activation.json"])
            if record.get("withdrawn") is not True:
                raise ValueError("Selected replacement is unavailable; do not retire predecessor")
        keep = current["id"] if current else None
        retired = []
        for row in self.inventory(slug):
            if row["kind"] in {"legacy", "candidate"} and row["id"] != keep:
                self.call("--method", "DELETE", f"{API}/artifacts/{row['id']}")
                retired.append(row["id"])
        after = {s: self.selection(s)[1] for s in SLUGS}
        if after != before or any(a["kind"] != "marker" and a["id"] != keep for a in self.inventory(slug)):
            raise ValueError("Activation retirement could not be verified")
        return {"slug": slug, "current": keep, "removed": retired}

    def restore(self, slug, root):
        _, current = self.selection(slug)
        if current is None:
            return None
        files, _ = self.read_raw(slug, current)
        path = root / slug
        path.mkdir(parents=True, exist_ok=False)
        for name, payload in files.items():
            (path / name).write_bytes(payload)
        return current["id"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("eligible", "verify", "tombstone", "retire", "restore"))
    parser.add_argument("--slug", nargs="+", required=True, choices=SLUGS)
    parser.add_argument("--root", type=Path)
    parser.add_argument("--downloaded", type=Path)
    args = parser.parse_args()
    if (os.getenv("GITHUB_REPOSITORY") != REPOSITORY
            or os.getenv("GITHUB_REF") != "refs/heads/main"
            or os.getenv("GITHUB_WORKFLOW_REF") != f"{REPOSITORY}/{WORKFLOW}@refs/heads/main"
            or os.getenv("GITHUB_EVENT_NAME") not in {"push", "workflow_dispatch"}):
        parser.error("Artifact operations require the trusted fictional replay workflow on main")
    run_id, attempt = int(os.environ["GITHUB_RUN_ID"]), int(os.environ["GITHUB_RUN_ATTEMPT"])
    api = Artifacts()
    if args.action == "eligible":
        selected = {slug: api.selection(slug)[1] for slug in args.slug}
        print(json.dumps({"previous_current": {slug: item["id"] if item else None for slug, item in selected.items()}}), file=sys.stderr)
        print(" ".join(slug for slug in args.slug if selected[slug] is not None))
    elif args.action == "retire":
        for slug in args.slug:
            print(json.dumps(api.retire(slug, run_id, attempt)))
    elif args.action == "restore":
        if args.root is None:
            parser.error("Use --root")
        for slug in args.slug:
            print(json.dumps({"slug": slug, "restored_artifact": api.restore(slug, args.root)}))
    else:
        if args.root is None:
            parser.error("Use --root")
        for slug in args.slug:
            if args.action == "verify":
                if args.downloaded is None:
                    parser.error("Use --downloaded")
                record = api.prepare_activation(slug, f"{CANDIDATE}{run_id}-{attempt}-{slug}",
                                                args.downloaded / slug)
            else:
                record = {"schema_version": 1, "slug": slug, "withdrawn": True}
            path = args.root / slug
            path.mkdir(parents=True, exist_ok=False)
            (path / "activation.json").write_text(json.dumps(record) + "\n", encoding="utf-8")
            print(json.dumps(record))


if __name__ == "__main__":
    main()
