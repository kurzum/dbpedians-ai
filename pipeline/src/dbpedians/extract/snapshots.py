"""One removable, bounded raw document per source; never put this store in Git."""
import hashlib
import json
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .crawler import MAX_BYTES
from .registry import canonical, web_url

RETENTION_DAYS = 30
MARKER = ".dbpedians-raw-store"
MARKER_VALUE = "dbpedians raw snapshot staging v1\n"
META = {"slug", "source", "final_url", "retrieved_at", "media_type", "sha256", "schema_version"}


class SnapshotError(ValueError):
    """The message is a safe fixed reason code."""


@dataclass(frozen=True)
class Snapshot:
    payload: bytes
    source: str
    final_url: str
    retrieved_at: datetime
    media_type: str


class SnapshotStore:
    """A local staging/download directory, with one artifact directory per slug."""
    def __init__(self, root: Path, *, downloaded=False):
        self.root = root
        self.downloaded = downloaded

    def prepare(self):
        """Refuse an unrelated directory; explicitly adopt fixture artifact downloads."""
        if self.root.is_symlink() or self.root.exists() and not self.root.is_dir():
            raise SnapshotError("snapshot.store-unrecognized")
        marker = self.root / MARKER
        if marker.is_file() and not marker.is_symlink() and marker.read_text() == MARKER_VALUE:
            for child in self.root.iterdir():
                if child.name != MARKER:
                    canonical(child.name)
                    if child.is_symlink() or not child.is_dir():
                        raise SnapshotError("snapshot.store-unrecognized")
            return
        if self.root.exists() and any(self.root.iterdir()):
            if not self.downloaded or any(
                child.name not in {"test-minimal", "test-unicode", "test-opt-true-jsonld"} or not child.is_dir()
                or child.is_symlink() or {p.name for p in child.iterdir()} != {"document", "meta.json"}
                or any(p.is_symlink() or not p.is_file() for p in child.iterdir())
                for child in self.root.iterdir()
            ):
                raise SnapshotError("snapshot.store-unrecognized")
        self.root.mkdir(parents=True, exist_ok=True)
        marker.write_text(MARKER_VALUE, encoding="utf-8")

    def path(self, slug):
        canonical(slug)
        return self.root / slug

    def remove(self, slug):
        if not self.root.exists():
            return
        self.prepare()
        path = self.path(slug)
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.exists():
            shutil.rmtree(path)

    def retain(self, slugs):
        self.prepare()
        if self.root.exists():
            for child in self.root.iterdir():
                if child.name != MARKER and child.name not in slugs:
                    self.remove(child.name)

    def save(self, entry, snapshot, *, allowed=False):
        if not allowed or not entry.enabled:
            self.remove(entry.slug)
            raise SnapshotError("storage.denied")
        if (snapshot.source != entry.url or not web_url(snapshot.source)
                or not web_url(snapshot.final_url) or len(snapshot.payload) > MAX_BYTES
                or snapshot.retrieved_at.utcoffset() is None):
            raise SnapshotError("snapshot.invalid")
        self.prepare()
        with tempfile.TemporaryDirectory(dir=self.root.parent) as tmp:
            pending = Path(tmp) / entry.slug
            pending.mkdir()
            (pending / "document").write_bytes(snapshot.payload)
            (pending / "meta.json").write_text(json.dumps({
                "schema_version": 1, "slug": entry.slug, "source": snapshot.source,
                "final_url": snapshot.final_url, "retrieved_at": snapshot.retrieved_at.isoformat(),
                "media_type": snapshot.media_type,
                "sha256": hashlib.sha256(snapshot.payload).hexdigest(),
            }, indent=2) + "\n", encoding="utf-8")
            # Verify staged bytes before switching; an interrupted rename must
            # never retire the previous eligible directory.
            meta = json.loads((pending / "meta.json").read_bytes())
            if (meta["sha256"] != hashlib.sha256((pending / "document").read_bytes()).hexdigest()
                    or meta["slug"] != entry.slug or meta["source"] != entry.url):
                raise SnapshotError("snapshot.invalid")
            current = self.path(entry.slug)
            backup = Path(tmp) / "previous"
            if current.exists():
                current.replace(backup)
            try:
                pending.replace(current)
            except Exception:
                if backup.exists():
                    backup.replace(current)
                raise

    def load(self, entry, *, allowed=False, now=None):
        if not allowed or not entry.enabled:
            self.remove(entry.slug)
            raise SnapshotError("storage.denied")
        now = now or datetime.now(timezone.utc)
        self.prepare()
        path = self.path(entry.slug)
        if not path.exists():
            raise SnapshotError("snapshot.missing")
        try:
            if path.is_symlink() or {p.name for p in path.iterdir()} != {"meta.json", "document"}:
                raise ValueError()
            if any(p.is_symlink() or not p.is_file() for p in path.iterdir()):
                raise ValueError()
            if (path / "meta.json").stat().st_size > 32_000:
                raise ValueError()
            meta = json.loads((path / "meta.json").read_bytes())
            if (set(meta) != META or meta["schema_version"] != 1
                    or meta["slug"] != entry.slug or meta["source"] != entry.url
                    or not web_url(meta["final_url"]) or not isinstance(meta["media_type"], str)):
                raise ValueError()
            stamp = datetime.fromisoformat(meta["retrieved_at"])
            if stamp.utcoffset() is None or stamp > now:
                raise ValueError()
            if now - stamp >= timedelta(days=RETENTION_DAYS):
                self.remove(entry.slug)
                raise SnapshotError("snapshot.expired")
            with (path / "document").open("rb") as file:
                payload = file.read(MAX_BYTES + 1)
            if len(payload) > MAX_BYTES or hashlib.sha256(payload).hexdigest() != meta["sha256"]:
                raise ValueError()
        except SnapshotError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.remove(entry.slug)
            raise SnapshotError("snapshot.invalid") from None
        return Snapshot(payload, entry.url, meta["final_url"], stamp, meta["media_type"])
