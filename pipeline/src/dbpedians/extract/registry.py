"""Reviewed profile registrations and canonical identity."""
import csv
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

ID_BASE = "https://dbpedians.dbpedia.org/id/"
SLUG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", re.ASCII)


def canonical(slug: str) -> str:
    if not SLUG.fullmatch(slug):
        raise ValueError(f"Unsupported username: {slug!r}")
    return f"{ID_BASE}{slug}#me"


def canonical_turtle(slug: str) -> str:
    canonical(slug)
    return f"{ID_BASE}{slug}.ttl"


def web_url(value: str) -> bool:
    if not value or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value) or chr(92) in value:
        return False
    try:
        u = urlsplit(value)
        return bool(u.scheme in {"http", "https"} and u.hostname and not u.username
                    and u.password is None and u.port in {None, 80, 443})
    except ValueError:
        return False


@dataclass(frozen=True)
class Entry:
    slug: str
    url: str
    enabled: bool


def read_registry(path: Path, *, local: bool = False) -> list[Entry]:
    entries = []
    seen = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if reader.fieldnames != ["slug", "profile_url", "enabled", "comment"]:
            raise ValueError("Expected TSV columns: slug, profile_url, enabled, comment")
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError(f"Incorrect number of fields at TSV line {reader.line_num}")
            slug = row["slug"].strip()
            canonical(slug)
            if slug.lower() in seen:
                raise ValueError(f"Duplicate registry slug: {slug}")
            seen.add(slug.lower())
            flag = row["enabled"].strip().lower()
            if flag not in {"true", "false"}:
                raise ValueError(f"Invalid enabled flag for {slug}")
            url = row["profile_url"].strip()
            if not (web_url(url) or local and url.startswith("./") and "?" not in url and "#" not in url):
                raise ValueError(f"Invalid source URL for {slug}")
            entries.append(Entry(slug, url, flag == "true"))
    return entries
