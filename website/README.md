# Website sources

- [Templates](templates/): shared layout, directory, join page and Pages diagnostics.
- [CSS](css/style.css) and [JavaScript](js/): directory styles, search and browser-only profile-template generation.
- [Individual person markup](../linked-data/templates/person.html) lives with the Linked Data representations. The join form’s [profile template generator](js/template.js) is a different tool.

[Python rendering](../pipeline/src/dbpedians/publish/site.py) keeps the existing generated URLs. The [Pages diagnostic builder](../pipeline/src/dbpedians/publish/pages_preview.py) generates the live development dashboard, vocabulary, individual profile representations and the isolated fictional test pages from approved inputs. See the [contribution guide](../CONTRIBUTING.md) to build locally.
