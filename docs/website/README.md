# Browser assets

- [style.css](style.css): directory, join and individual profile styles.
- [directory.js](directory.js): local search and filters for the rendered directory.
- [template.js](template.js): browser-only JSON-LD profile template generation.

The [HTML renderer](../../src/dbpedians/site.py) copies the CSS and JavaScript into the generated site's root. Source paths and generated URLs are intentionally separate. The crawl command still accepts custom `--assets` directories with the older flat layout.
