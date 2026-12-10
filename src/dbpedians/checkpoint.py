"""Transport a private crawler checkpoint on a dedicated Git ref, never a release."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

from . import source_state

STATE_REF = "refs/heads/dbpedians-source-state"
STATE_FILE = "source-state.json"
UNINITIALIZED = "uninitialized"
SHA = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")


def git(*args: str, data: bytes | None = None, missing_ok: bool = False) -> bytes:
    result = subprocess.run(["git", *args], input=data, capture_output=True, check=False)
    if missing_ok and result.returncode == 2:
        return b""
    if result.returncode:
        # A Git error can include the remote URL. Keep it out of hosted logs.
        raise ValueError(f"Git {args[0]} failed (exit {result.returncode}); checkpoint not advanced")
    return result.stdout


def tip(remote: str) -> str | None:
    raw = git("ls-remote", "--exit-code", "--refs", "--", remote, STATE_REF, missing_ok=True)
    if not raw:
        return None
    parts = raw.decode("ascii").strip().split("\t")
    if len(parts) != 2 or not SHA.fullmatch(parts[0]) or parts[1] != STATE_REF:
        raise ValueError("Unexpected checkpoint ref response")
    return parts[0]


def fetch(remote: str, expected: str) -> None:
    git("fetch", "--no-tags", "--", remote, STATE_REF)
    actual = git("rev-parse", "FETCH_HEAD").decode("ascii").strip()
    if actual != expected:
        raise ValueError("Checkpoint moved while fetching; retry from a fresh restore")


def restore(remote: str, destination: Path, *, initialize: bool = False) -> str:
    if destination.exists() or destination.is_symlink():
        raise ValueError("Restore requires a fresh destination")
    current = tip(remote)
    if initialize:
        if current is not None:
            raise ValueError("Checkpoint already exists; initialization refused")
        return UNINITIALIZED
    if current is None:
        raise ValueError("Expected checkpoint ref is missing; restore it before crawling")
    fetch(remote, current)
    data = git("show", f"{current}:{STATE_FILE}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as file:
        file.write(data)
    return current


def advance(remote: str, path: Path, expected: str, *, fixtures: bool = False) -> str:
    if expected != UNINITIALIZED and not SHA.fullmatch(expected):
        raise ValueError("Expected checkpoint revision is invalid")
    entries = source_state.load(path, fixtures=fixtures)
    for slug, entry in entries.items():
        source_state.restore(slug, entry)
    current = tip(remote)
    if (current or UNINITIALIZED) != expected:
        raise ValueError("Checkpoint moved or disappeared; refusing to overwrite it")
    if current:
        fetch(remote, current)
        if git("show", f"{current}:{STATE_FILE}") == path.read_bytes():
            return current
    blob = git("hash-object", "-w", "--", str(path.resolve())).strip()
    tree = git("mktree", data=b"100644 blob " + blob + b"\t" + STATE_FILE.encode() + b"\n").decode().strip()
    parent = ["-p", current] if current else []
    commit = git("commit-tree", tree, *parent, "-m", "Record validated DBpedians source checkpoint").decode().strip()
    # The candidate is a child of the exact restored revision. The explicit
    # lease also rejects a ref deletion or rewrite between the check and push.
    git("push", f"--force-with-lease={STATE_REF}:{current or ''}", "--", remote, f"{commit}:{STATE_REF}")
    return commit


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--remote", default="origin")
    commands = cli.add_subparsers(dest="action", required=True)
    get = commands.add_parser("restore")
    get.add_argument("path", type=Path)
    get.add_argument("--initialize", action="store_true")
    put = commands.add_parser("advance")
    put.add_argument("path", type=Path)
    put.add_argument("--expect", required=True)
    put.add_argument("--fixtures", action="store_true")
    args = cli.parse_args()
    try:
        if args.action == "restore":
            print(restore(args.remote, args.path, initialize=args.initialize))
        else:
            print(advance(args.remote, args.path, args.expect, fixtures=args.fixtures))
    except (OSError, ValueError) as exc:
        print(f"Error: {exc if isinstance(exc, ValueError) else type(exc).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
