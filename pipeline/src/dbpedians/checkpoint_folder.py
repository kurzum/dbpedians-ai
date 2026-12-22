"""Readable state tree; the crawler's JSON file is only a local interchange."""
import json
from pathlib import Path, PurePosixPath

from . import source_state
from .extract.registry import canonical


def json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def pack(path: Path, report: Path, *, fixtures: bool) -> dict[str, bytes]:
    entries = source_state.load(path, fixtures=fixtures)
    diagnostics = json.loads(report.read_bytes())
    rows = diagnostics["profiles"]
    saved = {row["slug"]: row for row in rows if row["status"] in {"valid", "stale"}}
    if not diagnostics["stateful"] or diagnostics["accepted"] != len(entries) or set(saved) != set(entries):
        raise ValueError("Crawl report does not match the saved profiles")
    files = {"checkpoint.json": json_bytes({"version": source_state.STATE_VERSION,
                                           "fixtures": fixtures, "profiles": sorted(entries)}),
             "crawl-report.json": json_bytes(diagnostics)}
    for slug, entry in entries.items():
        canonical(slug)
        source_state.restore(slug, entry)
        for key in ("rdf_sha256", "last_validated_at"):
            if saved[slug].get(key) != entry[key]:
                raise ValueError(f"Crawl report does not match saved data for {slug}")
        directory = f"sources/{slug}"
        files[f"{directory}/last-good.nt"] = entry["rdf_nt"].encode()
        files[f"{directory}/meta.json"] = json_bytes({k: v for k, v in entry.items() if k != "rdf_nt"})
    return files


def unpack(files: dict[str, bytes], *, fixture_ref: bool) -> tuple[dict, bool]:
    manifest = json.loads(files["checkpoint.json"])
    fixtures = manifest["fixtures"]
    if (manifest["version"] != source_state.STATE_VERSION or type(fixtures) is not bool
            or fixture_ref and not fixtures or not isinstance(manifest["profiles"], list)):
        raise ValueError("Incompatible checkpoint folder")
    entries = {}
    paths = {"checkpoint.json", "crawl-report.json"}
    for slug in manifest["profiles"]:
        canonical(slug)
        if slug in entries:
            raise ValueError("Duplicate stored profile")
        rdf, meta = (f"sources/{slug}/{name}" for name in ("last-good.nt", "meta.json"))
        paths.update((rdf, meta))
        item = json.loads(files[meta])
        item["rdf_nt"] = files[rdf].decode()
        source_state.restore(slug, item)
        entries[slug] = item
    if paths != set(files):
        raise ValueError("Unexpected checkpoint tree files")
    report = json.loads(files["crawl-report.json"])
    saved = {row["slug"]: row for row in report["profiles"] if row["status"] in {"valid", "stale"}}
    if not report["stateful"] or report["accepted"] != len(entries) or set(saved) != set(entries) or any(
        saved[slug].get(key) != entry[key] for slug, entry in entries.items()
        for key in ("rdf_sha256", "last_validated_at")
    ):
        raise ValueError("Committed crawl report does not match saved profiles")
    return entries, fixtures


def make_tree(files: dict[str, bytes], git) -> str:
    children = {}
    for key, data in files.items():
        node = children
        parts = PurePosixPath(key).parts
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = data

    def write(node):
        rows = []
        for name, value in sorted(node.items()):
            if isinstance(value, dict):
                mode, sha = b"040000 tree ", write(value)
            else:
                mode, sha = b"100644 blob ", git("hash-object", "-w", "--stdin", data=value).strip()
            rows.append(mode + sha + b"\t" + name.encode("ascii") + b"\n")
        return git("mktree", data=b"".join(rows)).strip()

    return write(children).decode("ascii")


def read_tree(revision: str, git) -> dict[str, bytes]:
    files = {}
    for entry in git("ls-tree", "-r", "-z", revision).split(b"\0"):
        if not entry:
            continue
        header, name = entry.split(b"\t")
        if not header.startswith(b"100644 blob "):
            raise ValueError("Unexpected checkpoint tree entry")
        path = name.decode("ascii")
        files[path] = git("show", f"{revision}:{path}")
    return files
