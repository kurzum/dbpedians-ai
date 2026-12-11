"""Transport a private crawler checkpoint on a dedicated Git ref, never a release."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

from . import checkpoint_folder, source_state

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


def state_ref(run: str | None) -> str:
    if run is None:
        return STATE_REF
    if not re.fullmatch(r"[1-9][0-9]{0,23}", run):
        raise ValueError("Invalid fixture run ID")
    return f"refs/heads/dbpedians-fixture-state/{run}"


def tip(remote: str, ref: str = STATE_REF) -> str | None:
    raw = git("ls-remote", "--exit-code", "--refs", "--", remote, ref, missing_ok=True)
    if not raw:
        return None
    parts = raw.decode("ascii").strip().split("\t")
    if len(parts) != 2 or not SHA.fullmatch(parts[0]) or parts[1] != ref:
        raise ValueError("Unexpected checkpoint ref response")
    return parts[0]


def fetch(remote: str, expected: str, ref: str = STATE_REF) -> None:
    git("fetch", "--no-tags", "--", remote, ref)
    actual = git("rev-parse", "FETCH_HEAD").decode("ascii").strip()
    if actual != expected:
        raise ValueError("Checkpoint moved while fetching; retry from a fresh restore")


def restore(remote: str, destination: Path, *, initialize: bool = False,
            fixture_run: str | None = None) -> str:
    ref = state_ref(fixture_run)
    if destination.exists() or destination.is_symlink():
        raise ValueError("Restore requires a fresh destination")
    current = tip(remote, ref)
    if initialize:
        if current is not None:
            raise ValueError("Checkpoint already exists; initialization refused")
        return UNINITIALIZED
    if current is None:
        raise ValueError("Expected checkpoint ref is missing; restore it before crawling")
    fetch(remote, current, ref)
    files = checkpoint_folder.read_tree(current, git)
    if fixture_run is None and set(files) == {STATE_FILE}:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as file:
            file.write(files[STATE_FILE])
    else:
        entries, fixtures = checkpoint_folder.unpack(files, fixture_ref=fixture_run is not None)
        source_state.save(destination, entries, fixtures=fixtures)
    return current


def advance(remote: str, path: Path, expected: str, *, report: Path,
            fixtures: bool = False, fixture_run: str | None = None) -> str:
    ref = state_ref(fixture_run)
    if fixture_run is not None and not fixtures:
        raise ValueError("Fixture refs accept fixture data only")
    if expected != UNINITIALIZED and not SHA.fullmatch(expected):
        raise ValueError("Expected checkpoint revision is invalid")
    files = checkpoint_folder.pack(path, report, fixtures=fixtures)
    current = tip(remote, ref)
    if (current or UNINITIALIZED) != expected:
        raise ValueError("Checkpoint moved or disappeared; refusing to overwrite it")
    tree = checkpoint_folder.make_tree(files, git)
    if current:
        fetch(remote, current, ref)
        if git("rev-parse", f"{current}^{{tree}}").decode().strip() == tree:
            return current
    parent = ["-p", current] if current else []
    commit = git("commit-tree", tree, *parent, "-m", "Record validated DBpedians source checkpoint").decode().strip()
    # The candidate is a child of the exact restored revision. The explicit
    # lease also rejects a ref deletion or rewrite between the check and push.
    git("push", f"--force-with-lease={ref}:{current or ''}", "--", remote, f"{commit}:{ref}")
    return commit


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--remote", default="origin")
    cli.add_argument("--fixture-run", help="use only the isolated ref for this numeric fixture run")
    commands = cli.add_subparsers(dest="action", required=True)
    get = commands.add_parser("restore")
    get.add_argument("path", type=Path)
    get.add_argument("--initialize", action="store_true")
    put = commands.add_parser("advance")
    put.add_argument("path", type=Path)
    put.add_argument("--expect", required=True)
    put.add_argument("--report", type=Path, required=True)
    put.add_argument("--fixtures", action="store_true")
    args = cli.parse_args()
    try:
        if args.action == "restore":
            print(restore(args.remote, args.path, initialize=args.initialize, fixture_run=args.fixture_run))
        else:
            print(advance(args.remote, args.path, args.expect, report=args.report, fixtures=args.fixtures, fixture_run=args.fixture_run))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"Error: {exc if isinstance(exc, ValueError) else type(exc).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
