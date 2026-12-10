"""Private crawl artifacts and a shareable static directory use separate paths."""
import json
from pathlib import Path


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_report(path: Path, results: list[dict], accepted: int, invalid: int, *, stateful: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    counts = {name: sum(row["status"] == name for row in results)
              for name in ("valid", "stale", "missing")}
    write_json(path, {"profiles": results, "accepted": accepted, "invalid": invalid,
                      "stateful": stateful, "counts": counts})
    status_lines = []
    for row in results:
        line = f"- `{row['slug']}`: {row['status']}"
        if "reason" in row:
            line += f" — {' '.join(row['reason'].split())}"
        if row["status"] == "stale":
            line += f" (last validated: {row['last_validated_at']})"
        status_lines.append(line)
    status = "\n".join(status_lines)
    (path.parent / "summary.md").write_text(
        f"# DBpedians crawl\n\nAccepted: {accepted}; invalid: {invalid}.\n\n{status}\n",
        encoding="utf-8",
    )
