"""Cross-run deletion for the *fictional* artifact workflow on trusted main.

Repository-wide artifact names are not unique. Check the owning run and exact
name before deleting by ID; upload-artifact's overwrite is only run-local.
"""
import argparse
import json
import os
import subprocess

REPOSITORY = "kurzum/dbpedians-ai"
WORKFLOW = ".github/workflows/source-replay.yml"
PREFIX = "dbpedians-fixture-replay-current-"
SLUGS = ("test-minimal", "test-unicode")


def gh(*args):
    completed = subprocess.run(["gh", "api", *args], check=True, capture_output=True)
    return json.loads(completed.stdout) if completed.stdout else None


def current_artifacts(slug, call=gh):
    if slug not in SLUGS:
        raise ValueError("Only fictional replay artifacts are supported")
    name = PREFIX + slug
    pages = call("--paginate", "--slurp", f"/repos/{REPOSITORY}/actions/artifacts?name={name}&per_page=100")
    matches = {}
    for page in pages:
        for artifact in page["artifacts"]:
            if artifact["name"] != name:
                continue
            run_id = artifact["workflow_run"]["id"]
            run = call(f"/repos/{REPOSITORY}/actions/runs/{run_id}")
            if (run["path"] == WORKFLOW and run["head_branch"] == "main"
                    and run["head_repository"]["full_name"] == REPOSITORY
                    and run["event"] in {"push", "workflow_dispatch"}):
                matches[artifact["id"]] = {"run_id": run_id, "expired": artifact.get("expired", False)}
    return matches


def current_ids(slug, call=gh):
    return set(current_artifacts(slug, call))


def current_runs(call=gh):
    runs = {}
    for slug in SLUGS:
        matches = current_artifacts(slug, call)
        if len(matches) > 1:
            raise ValueError("Multiple current fictional artifacts; replace or delete before replay")
        runs[slug] = next((str(meta["run_id"]) for meta in matches.values() if not meta["expired"]), "")
    return runs


def delete_targets(slugs, call=gh):
    slugs = set(slugs)
    if not slugs or not slugs <= set(SLUGS):
        raise ValueError("Only fictional replay artifacts are supported")
    before = {slug: current_ids(slug, call) for slug in SLUGS}
    for slug in slugs:
        for artifact_id in sorted(before[slug]):
            call("--method", "DELETE", f"/repos/{REPOSITORY}/actions/artifacts/{artifact_id}")
    after = {slug: current_ids(slug, call) for slug in SLUGS}
    for slug in SLUGS:
        if after[slug] != (set() if slug in slugs else before[slug]):
            raise ValueError("Fixture artifact deletion could not be verified")
    return {slug: len(before[slug]) - len(after[slug]) for slug in SLUGS}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("slug", nargs="*", choices=SLUGS)
    parser.add_argument("--list-current", action="store_true")
    args = parser.parse_args()
    if (os.getenv("GITHUB_REPOSITORY") != REPOSITORY
            or os.getenv("GITHUB_REF") != "refs/heads/main"
            or os.getenv("GITHUB_WORKFLOW_REF") != f"{REPOSITORY}/{WORKFLOW}@refs/heads/main"
            or os.getenv("GITHUB_EVENT_NAME") not in {"push", "workflow_dispatch"}):
        parser.error("Artifact operations require the trusted fictional replay workflow on main")
    print(json.dumps(current_runs() if args.list_current else delete_targets(args.slug), sort_keys=True))


if __name__ == "__main__":
    main()
