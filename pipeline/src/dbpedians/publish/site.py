"""Build a static, accessible directory without client-side rendering."""
import json
from html import escape
from pathlib import Path
from urllib.parse import quote

from ..assets import modern_assets, template

FILTERS = ("expertise", "organization", "country", "chapter")
PLURALS = {"organization": "Affiliations", "project": "Projects", "contribution": "Contributions",
           "role": "Roles", "chapter": "Chapters", "expertise": "Expertise", "country": "Countries"}


def esc(value):
    return escape(str(value), quote=True)


def path_slug(slug):
    return quote(slug, safe="")


def layout(title, main, root="", description="An open directory of the people who build DBpedia."):
    return template("website/templates/layout.html",
        title=esc(title),
        description=esc(description),
        root=root,
        body=main,
    )


def person_page(person):
    linklist = "".join(f'<li><a href="{esc(r["url"])}">{esc(r["url"])}</a>'
                       f' <small>{esc(", ".join(r["labels"]))}</small></li>' for r in person["links"])
    fields = "".join(f'<section><h2>{PLURALS[key]}</h2><ul>' +
                     "".join(f'<li>{esc(v)}</li>' for v in person[key]) + '</ul></section>'
                     for key in PLURALS if person[key])
    avatar = ('<img class="avatar" alt="" referrerpolicy="no-referrer" src="' + esc(person["image"]) + '">') if person["image"] else ""
    lead = " ".join(person["summary"])
    main = template("linked-data/templates/person.html",
        avatar=avatar,
        name=esc(person['name']),
        lead=esc(lead),
        identifier=esc(person['id']),
        fields=fields,
        links=f'<section><h2>External links</h2><ul>{linklist}</ul></section>' if linklist else '',
        source=esc(person['source']),
    )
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
    index = template("website/templates/directory.html",
        demo_notice=demo_notice,
        selects=selects,
        people_count=len(people),
        cards=''.join(cards),
        empty_hidden=' hidden' if people else '',
    )
    (out / "index.html").write_text(layout("People directory", index), encoding="utf-8")
    (out / "join.html").write_text(layout("Join DBpedians", template("website/templates/join.html")), encoding="utf-8")
    for filename in ("style.css", "directory.js", "template.js"):
        if modern_assets(assets):
            folder = "css" if filename.endswith(".css") else "js"
            source = assets / "website" / folder / filename
        else:
            # Accept both pre-restructure custom asset layouts.
            browser_assets = assets / "website"
            source = (browser_assets if browser_assets.is_dir() else assets) / filename
        (out / filename).write_bytes(source.read_bytes())
