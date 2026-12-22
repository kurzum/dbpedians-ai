import json

import pytest

from dbpedians import cli

SOURCE = "https://example.org/profile.jsonld"
DBPID = "https://dbpedians.dbpedia.org/id/example-user#me"


def profile(dbpid=DBPID, webid=SOURCE + "#me"):
    return json.dumps({
        "@context": "https://kurzum.github.io/dbpedians/context.json",
        "@graph": [
            {"@id": SOURCE, "@type": "PersonalProfileDocument", "primaryTopic": webid},
            {"@id": webid, "@type": "Person", "name": "Example", "owl:sameAs": dbpid},
        ],
    }).encode()


@pytest.mark.parametrize(("payload", "outcome", "detail"), [
    (profile(), 0, "Keycloak account control still needs private review"),
    (b"{broken", 1, "RDF could not be parsed"),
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
