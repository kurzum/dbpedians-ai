"""Bundle resources from their authoritative checkout paths when building a wheel."""

from pathlib import Path
from shutil import copyfile

from setuptools import setup
from setuptools.command.build_py import build_py


class BuildWithResources(build_py):
    def run(self):
        super().run()
        checkout = Path(__file__).resolve().parents[1]
        destination = Path(self.build_lib) / "dbpedians" / "resources"
        for pattern in (
            "vocabulary/*.ttl", "vocabulary/context.json", "website/css/*.css", "website/js/*.js",
            "website/templates/*.html", "website/templates/vocabulary/*.html", "linked-data/templates/*.html", "refinement/rules/*.json",
            "examples/profiles/*.jsonld", "examples/profiles/*.ttl", "examples/profiles/profiles.tsv",
            "examples/sparql/*.rq", "test-profiles/manifest.tsv", "test-profiles/consent.tsv",
            "test-profiles/*/*.ttl", "test-profiles/*/*.jsonld",
        ):
            matches = sorted(checkout.glob(pattern))
            if not matches:
                raise RuntimeError(f"No checkout resources matched {pattern}; build from the full repository")
            for source in matches:
                output = destination / source.relative_to(checkout)
                output.parent.mkdir(parents=True, exist_ok=True)
                copyfile(source, output)


setup(cmdclass={"build_py": BuildWithResources})
