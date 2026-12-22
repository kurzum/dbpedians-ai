"""Build a static, accessible directory without client-side rendering."""
import json
from html import escape
from pathlib import Path
from urllib.parse import quote

FILTERS = ("expertise", "organization", "country", "chapter")
PLURALS = {"organization": "Affiliations", "project": "Projects", "contribution": "Contributions",
           "role": "Roles", "chapter": "Chapters", "expertise": "Expertise", "country": "Countries"}


def esc(value):
    return escape(str(value), quote=True)


def path_slug(slug):
    return quote(slug, safe="")


def layout(title, main, root="", description="An open directory of the people who build DBpedia."):
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} · DBpedians</title><meta name="description" content="{esc(description)}">
<meta property="og:title" content="{esc(title)} · DBpedians">
<meta property="og:description" content="{esc(description)}">
<link rel="stylesheet" href="{root}style.css"></head><body>
<a class="skip" href="#content">Skip to content</a>
<header><nav class="wrap"><a class="wordmark" href="{root}index.html"><span>◆</span> DBpedians</a>
<div><a href="{root}join.html">Join</a><a href="{root}data/profiles.ttl">RDF download</a></div></nav></header>
<main id="content" class="wrap">{main}</main>
<footer class="wrap">A directory built from community-maintained Linked Data profiles.</footer>
</body></html>"""


def person_page(person):
    linklist = "".join(f'<li><a href="{esc(r["url"])}">{esc(r["url"])}</a>'
                       f' <small>{esc(", ".join(r["labels"]))}</small></li>' for r in person["links"])
    fields = "".join(f'<section><h2>{PLURALS[key]}</h2><ul>' +
                     "".join(f'<li>{esc(v)}</li>' for v in person[key]) + '</ul></section>'
                     for key in PLURALS if person[key])
    avatar = ('<img class="avatar" alt="" referrerpolicy="no-referrer" src="' + esc(person["image"]) + '">') if person["image"] else ""
    lead = " ".join(person["summary"])
    main = f"""<article id="me"><a href="../../index.html">← People directory</a>
<p class="eyebrow">COMMUNITY PROFILE</p>{avatar}<h1>{esc(person["name"])}</h1>
<p class="lede">{esc(lead)}</p>
<p><strong>DBpID</strong><br><code>{esc(person["id"])}</code></p>
<div class="details">{fields}</div>
{f'<section><h2>External links</h2><ul>{linklist}</ul></section>' if linklist else ''}
<p class="resources"><a href="{esc(person["source"])}">Original profile</a> ·
<a href="profile.ttl">Turtle</a> · <a href="profile.jsonld">JSON-LD</a></p></article>"""
    return layout(person["name"], main, "../../", lead[:160] or "DBpedia community profile.")


def write_site(out: Path, people: list[dict], demo: bool, assets: Path):
    people.sort(key=lambda p: (p["name"].casefold(), p["slug"]))
    cards = []
    for p in people:
        name = esc(p["name"])
        href = f'id/{path_slug(p["slug"])}/#me'
        search = " ".join([p["name"], p["slug"], *p["summary"],
                           *(v for key in PLURALS for v in p[key])])
        facets = "".join(f' data-{key}="{esc(json.dumps(p[key], ensure_ascii=False))}"' for key in FILTERS)
        picture = f'<img class="avatar" src="{esc(p["image"])}" alt="" loading="lazy" referrerpolicy="no-referrer">' if p["image"] else f'<span aria-hidden="true" class="avatar initials">{esc(p["name"][0].upper()) if p["name"][0].isalnum() else "◆"}</span>'
        expertise = "".join(f'<span class="tag">{esc(v)}</span>' for v in p["expertise"][:5])
        cards.append(f"""<article class="card" data-search="{esc(search.lower())}"{facets}>
{picture}<h2><a href="{href}">{name}</a></h2>
<p class="affiliation">{esc(" · ".join(p["organization"][:3]))}</p>
<p>{esc(next(iter(p["summary"]), ""))}</p><div class="tags">{expertise}</div></article>""")
        (out / href.split("/#")[0] / "index.html").write_text(person_page(p), encoding="utf-8")
    selects = "".join(f'<label>{PLURALS[key]}<select data-facet="{key}"><option value="">All</option>' +
                      "".join(f'<option>{esc(v)}</option>' for v in sorted({v for p in people for v in p[key]}, key=str.casefold)) +
                      '</select></label>' for key in FILTERS)
    demo_notice = '<p class="demo">Demo data · These example profiles are fictional.</p>' if demo else ''
    index = f"""{demo_notice}<section class="hero"><p class="eyebrow">THE DBPEDIA COMMUNITY</p>
<h1>Meet the people<br>behind the graph.</h1><p class="lede">Find contributors, their work, and the organizations they connect.</p></section>
<div class="controls"><label>Search people<input type="search" id="search" placeholder="Name, project, or topic"></label>{selects}</div>
<p id="count" aria-live="polite">{len(people)} profiles</p>
<div class="grid">{"".join(cards)}</div><p id="empty"{' hidden' if people else ''}>No matching profiles. <a href="join.html">Learn how to join</a>.</p>
<script defer src="directory.js"></script>"""
    (out / "index.html").write_text(layout("People directory", index), encoding="utf-8")
    (out / "join.html").write_text(layout("Join DBpedians", """<article><p class="eyebrow">GET INVOLVED</p><h1>Bring your own profile.</h1>
<p class="lede">You host your FOAF profile. The directory links back to it.</p><ol>
<li>Start from the <a href="examples/ada.jsonld">JSON-LD</a> or <a href="examples/lin.ttl">Turtle</a> example. Replace the name, WebID and DBpID with your own.</li>
<li>Use your DBpedia Keycloak username in <code>https://dbpedians.dbpedia.org/id/{username}#me</code>. Link to it once with <code>owl:sameAs</code>.</li>
<li>Publish your profile at a public URL and open a pull request adding it to <code>profiles.tsv</code> in
<a href="https://github.com/kurzum/dbpedians-ai">the experimental repository</a>. Only add profiles you control or have permission to submit.</li>
</ol><p>Your approved public profile fields and original link appear in the directory. Email addresses are not exported.</p>
<h2>Generate a JSON-LD template</h2><p>The form runs in your browser and does not submit your information.</p>
<form id="profile-template" class="controls">
<label>Name <input required name="name" maxlength="160" autocomplete="name"></label>
<label>Keycloak username <input required name="slug" pattern="[A-Za-z0-9_][A-Za-z0-9_.\\-]{0,127}"></label>
<label>Profile URL <input required name="url" type="url" placeholder="https://example.org/profile.jsonld"></label>
<button type="submit">Download JSON-LD</button></form>
<label class="template-output">Generated profile<textarea id="profile-json" rows="9" readonly></textarea></label>
<script defer src="template.js"></script></article>"""), encoding="utf-8")
    # Keep the older flat asset layout working for custom --assets directories.
    browser_assets = assets / "website"
    if not browser_assets.is_dir():
        browser_assets = assets
    for filename in ("style.css", "directory.js", "template.js"):
        (out / filename).write_bytes((browser_assets / filename).read_bytes())
