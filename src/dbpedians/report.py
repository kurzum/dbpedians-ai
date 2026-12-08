"""Private crawl artifacts and a shareable static directory use separate paths."""
import json
from pathlib import Path


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_report(path: Path, results: list[dict], accepted: int, invalid: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {"profiles": results, "accepted": accepted, "invalid": invalid})
    status = "\n".join(f"- `{row['slug']}`: {row['status']}" for row in results)
    (path.parent / "summary.md").write_text(
        f"# DBpedians crawl\n\nAccepted: {accepted}; invalid: {invalid}.\n\n{status}\n",
        encoding="utf-8",
    )
