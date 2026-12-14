# AGENTS.md — M@TE website

## Branch & CI

- Default branch: `main`. CI runs on push there, nightly, and on request.
- CI: `.github/workflows/publish.yml` — `prefix-dev/setup-pixi` → `build_site.py --preview` → deploy `_site/` to GitHub Pages.
- Pages must have its source set to "GitHub Actions" in the repository settings. No secrets are needed.

## Commands (pixi — never use pip/npm directly)

| Command | What it does |
|---------|-------------|
| `pixi run build` | Fetch model metadata from GitHub and write the site into `_site/` (use this in CI) |
| `pixi run rebuild` | Write the site again from the records saved in `_build/`, without the network |
| `pixi run serve` | Serve `_site/` at http://localhost:8000 |
| `pixi run heymate` | build → serve (full local dev) |
| `pixi run clean` | Wipe all generated files (`_site/`, `_build/`, `models/`) |

## Key source files

| File | Role |
|------|------|
| `scripts/build_site.py` | The build: calls the ingest, makes card thumbnails, renders the templates, writes the sitemap, checks the result |
| `scripts/ingest_models.py` | Reads `_registry.yml`, fetches each RO-Crate, converts PDF graphics, returns one normalised record per model. Writes no pages |
| `templates/` | Jinja2 page layouts. `base.html` holds the header and footer; `model.html` is the model page; `_card.html` is a model card; `_viewer.html` is the viewer block |
| `static/site.css`, `static/site.js` | Site styles and behaviour (home page carousel, models page search, tabs, copy citation) |
| `static/viewer/`, `static/viewer.css`, `static/volumes/` | The model viewer and its data |
| `_registry.yml` | Model registry — the only file to edit when adding a model |
| `_thumbs.json` | Optional per-model crop box for card thumbnails; see "Card pictures" |
| `tools/` | Scripts that make viewing copies for the viewer; not part of the site build |
| `deploy/` | Runs the site on a server: builder image, Compose file, Caddy config, `publish.py` (build and put on show), `update.sh` and its systemd timer. Documented in `deploy/README.md` |

## How pages are made

- There is no site generator beyond `build_site.py`: templates in, HTML out. No Quarto, no `.qmd`.
- To change a page's layout edit its template. To change what a model record holds edit `normalise_ro_crate()` in `ingest_models.py`, then use the new field in `templates/model.html`.
- Templates escape HTML. Text from a crate is shown as text; it is never inserted as markup.
- Pages link to each other and to `static/` by relative paths (`root` in the templates), so the site works from any folder.
- Each model page carries a schema.org `Dataset` block (`dataset_jsonld()`), its own title, description and canonical address. Keep these when changing `base.html` or `model.html`.
- Model page addresses are `models/{slug}.html`, as on the previous site. `models/index.html` is the models page (cards and search); the home page `index.html` is a carousel of the same models. `contact.html` is a redirect stub for old links.

## Checks

`build_site.py` checks the written site and exits non-zero on failure; its module docstring
states the criterion. It covers model count, every local link and file address, structured
data, the sitemap, viewer data files, and that every class used in a page has a style rule.
Appearance is not checked: look at the pages after changing templates or styles.

## Adding a model

1. Add entry to `_registry.yml`:
   ```yaml
   models:
     - repo: ModelAtlasofTheEarth/my-model
   ```
2. Run `pixi run build` (or push to `main` — CI handles it).
3. Never commit generated files — they are gitignored.

## Model viewer files

A model gets the viewer if its repository holds `.website_material/viewer/scene.json`. That file
is the model's scene (fields, colour ranges, saved views) and names the other files in the same
folder: the volume (`.vti`, or `.json` + `.u16` pairs), and optionally the site list and the fit
file. The build saves them in `_build/viewer/{slug}/`, copies them to
`_site/static/volumes/{slug}/`, and writes one `scenes.json` for the viewer. File names in
`scene.json` are plain names, with no folder.

- A scene that names a missing file is reported as a warning and the model is shown without the viewer.
- Models whose viewer files are kept in this repository (Sunda, Detachment) have an entry under
  their slug in `static/volumes/scenes.json`. The model's own repository wins if both exist.
- `python scripts/build_site.py --viewer <folder>` uses local copies instead:
  `<folder>/{slug}/.website_material/viewer/`. Use it to try files before uploading them.
- The files are made with the scripts in `tools/` from the model's published data.

## Card pictures

A model's card picture is the first of these it has:

1. `.website_material/graphics/thumbnail.png` (or `.jpg`) in its repository. Use 16:10, at least
   800 x 500 pixels; another shape is trimmed about its centre.
2. The crop of its landing image given by its box in `_thumbs.json`: left, top, right and bottom
   as fractions of the image.
3. Its whole landing image, on white.

The build writes `thumbs/{slug}.jpg` (800 x 500) for the card and `thumbs/{slug}_share.jpg`
(1200 x 630, the same picture on white) for link cards when the model's page is shared. Pages
without a picture of their own share `static/share.png`.

## Generated files (all gitignored, never commit)

- `_site/`
- `_build/` (saved model records, thumbnails, and `page_dates.json`: the day each page's content last changed, for the sitemap)
- `models/_graphics/` (PNGs converted from PDF graphics)

## Data source

- Model metadata fetched from `raw.githubusercontent.com/{repo}/{branch}/ro-crate-metadata.json`.
- No GitHub token needed — all source repos **must be public**.
- Graphics discovered from RO-Crate `@graph` entries (primary, June 2026+). Only the landing image is required by the submission form, so any role the crate lacks is filled from legacy `.website_material/index.{md,json}` (per-role fallback). Legacy models are never migrated, so that fallback stays.
- A missing image or animation is omitted from the model page. A card with no thumbnail shows a plain "No preview image" panel.
- Model input notes come from the crate: `model_code_inputs.description` (empty when the submitter gave none). Only legacy crates, where that description is still the template placeholder "Code and inputs for computational model", fall back to `.metadata_trail/issue_dict.json` (`model_code_inputs.notes`) via `_legacy_input_notes()`. New models must not rely on `.metadata_trail`.
- Model links are the extra `model_code_inputs.url` entries (new crates) plus, for legacy crates, the non-M@TE-DOI `identifier` on that node (GitHub repo or Zenodo DOI), merged into one `model_links` list at ingest.
- Software frameworks are every `#datasetCreation` instrument that is not a `Service`/`Organization` (DOI-resolved software is typed `SoftwareSourceCode`, older entries `SoftwareApplication`).
- PDF graphics auto-converted to PNG via `pdftoppm` (poppler dependency in pixi) during the build.
- A DOI that does not resolve is shown as "Not verified".

### RO-Crate root `@id` gotcha

The RO-Crate 1.1 spec requires the root Data Entity to be addressed as `./`, and
all legacy M@TE model crates comply. The **Lu-2026 generator** instead prefixes
every `@id` (and reference) with `http://example.org/base/`. `normalise_ro_crate()`
strips that prefix first (`_strip_example_base()`), so the root becomes `./` and
ids like `#datasetCreation` resolve. Ids with a trailing slash
(`model_code_inputs/`) are also indexed without it (`_index_graph()`).

The root is then resolved via `ROOT_ID_CANDIDATES` + a heuristic fallback
(`_find_root_node()`), because every root-level field (title, abstract,
description, creators, DOI, publication, … ) is read from that single node — a
wrong root means a model page renders with all of those blank even though
graphics still appear.

**Future work:** if a new model crate comes back with empty root-level fields,
its root `@id` has changed again. Add the new value to `ROOT_ID_CANDIDATES`
(or extend `_strip_example_base()` if it is another generator prefix) in
`scripts/ingest_models.py` — never hard-code the root lookup elsewhere.

## Design tokens

AuScope styling, defined once as CSS variables at the top of `static/site.css`
(`--accent`, `--heading`, `--bg`, `--surface`, `--text`, `--muted`, `--line`). Use the
variables; do not write colour values into templates.
