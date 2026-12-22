"""Locate canonical source assets, or the same resources bundled in a wheel."""

from pathlib import Path
from string import Template

_PACKAGE = Path(__file__).resolve().parent
_CHECKOUT = _PACKAGE.parents[2]


def default_assets() -> Path:
    if (_CHECKOUT / "pipeline" / "src" / "dbpedians").resolve() == _PACKAGE:
        return _CHECKOUT
    return _PACKAGE / "resources"


def resolve_assets(assets: Path | None) -> Path:
    if assets is None:
        return default_assets()
    assets = assets.resolve()
    # Existing invocations may still pass the old checkout path explicitly.
    if (
        assets.name == "docs"
        and (assets.parent / "pipeline" / "pyproject.toml").is_file()
        and modern_assets(assets.parent)
        and not (assets / "context.json").is_file()
    ):
        return assets.parent
    return assets


def modern_assets(assets: Path) -> bool:
    return (assets / "vocabulary" / "context.json").is_file()


def input_roots(assets: Path) -> tuple[Path, ...]:
    if not modern_assets(assets):
        return (assets,)
    areas = ("vocabulary", "website", "linked-data", "refinement", "examples",
             "docs", "pipeline", "scripts", "input", ".github", "test-profiles")
    return tuple(assets / area for area in areas)


def template(path: str, **values) -> str:
    text = (default_assets() / path).read_text(encoding="utf-8").removesuffix("\n")
    return Template(text).substitute(values)
