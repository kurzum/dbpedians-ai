import json

import pytest

from dbpedians import cli
from dbpedians.extract.rdfio import CANONICAL_CONTEXT

SOURCE = "https://example.org/profile.jsonld"
DBPID = "https://dbpedians.dbpedia.org/id/example-user#me"


def profile(dbpid=DBPID, webid=SOURCE + "#me", context=CANONICAL_CONTEXT):
    return json.dumps({
        "@context": context,
        "@graph": [
            {"@id": SOURCE, "@type": "PersonalProfileDocument", "primaryTopic": webid},
            {"@id": webid, "@type": "Person", "name": "Example", "owl:sameAs": dbpid},
        ],
    }).encode()


@pytest.mark.parametrize(("payload", "outcome", "detail"), [
    (profile(), 0, "Keycloak account control still needs private review"),
    (b"{broken", 1, "RDF could not be parsed"),
    (profile(context="https://example.org/unsupported.json"), 1,
     f"Unsupported remote JSON-LD context; use {CANONICAL_CONTEXT} or embed a self-contained inline context"),
    (profile(DBPID.replace("example-user", "another-user")), 1, "Expected one owl:sameAs"),
    (profile(webid="https://elsewhere.example/#me"), 1, "must be anchored"),
    (None, 1, "Fetch failed: Profile download timed out"),
])
def test_preflight(monkeypatch, capsys, payload, outcome, detail):
    def fetch_once(url):
        assert url == SOURCE
        if payload is None:
            raise TimeoutError
        return payload, SOURCE, "application/ld+json"

    monkeypatch.setattr(cli, "fetch", fetch_once)
    assert cli.main(["preflight", "example-user", SOURCE]) == outcome
    captured = capsys.readouterr()
    assert detail in (captured.err if outcome else captured.out)


def test_preflight_rejects_fragment_before_fetch(monkeypatch, capsys):
    monkeypatch.setattr(cli, "fetch", lambda _: pytest.fail("unexpected fetch"))
    assert cli.main(["preflight", "example-user", SOURCE + "#me"]) == 1
    assert "without a fragment" in capsys.readouterr().err


def test_preflight_safe_checks_match_public_crawl(monkeypatch, capsys, tmp_path):
    from pathlib import Path
    from dbpedians.publish.test_profiles import TEST_BASE
    source = TEST_BASE + "consent/links.ttl"
    fixture = Path(__file__).resolve().parents[2] / "test-profiles/consent/links.ttl"
    def retrieve(url):
        assert url == source
        return fixture.read_bytes(), url, "text/turtle"
    monkeypatch.setattr(cli, "fetch", retrieve)
    assert cli.main(["preflight", "test-opt-links", source]) == 0
    observed = capsys.readouterr().out
    preflight = json.loads(next(line.removeprefix("Checks: ") for line in observed.splitlines() if line.startswith("Checks: ")))
    registry = tmp_path/"registry.tsv"
    registry.write_text("slug\tprofile_url\tenabled\tcomment\n"+f"test-opt-links\t{source}\ttrue\tfictional\n")
    out = tmp_path/"out"
    assert cli.main(["crawl", "--registry", str(registry), "--out", str(out), "--public-status"], retrieve=retrieve) == 0
    public = json.loads((out/"crawl-report.json").read_text())["profiles"][0]["checks"]
    assert preflight == public
    assert "PRIVATE-OPTIN-INVALID-LINK" not in json.dumps(public)
