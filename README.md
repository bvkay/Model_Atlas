# M@TE website (test copy)

A redesign of the website of [M@TE (Model Atlas of the Earth)](https://mate.science/), kept
here for testing. It is not the M@TE website. The preview is at
<https://bvkay.github.io/Model_Atlas/>; every page says it is a preview and asks search engines
not to index it.

It is based on the M@TE website's source,
<https://github.com/ModelAtlasofTheEarth/mate-website>, and keeps that project's code for
reading model records (`scripts/ingest_models.py`).

Every model page is written from the `ro-crate-metadata.json` in that model's repository, so
the site shows what the repositories record.

## Run it locally

```bash
git clone https://github.com/bvkay/Model_Atlas.git
cd Model_Atlas
pixi run heymate
```

This installs the dependencies, reads the model repositories, writes the site into `_site/` and
serves it at <http://localhost:8000>. It needs [pixi](https://pixi.sh).

| Command | What it does |
|---------|--------------|
| `pixi run build` | Read the model repositories and write the site into `_site/` |
| `pixi run rebuild` | Write the site again from the last build's saved records, without the network |
| `pixi run serve` | Serve `_site/` at <http://localhost:8000> |
| `pixi run heymate` | `build`, then `serve` |
| `pixi run clean` | Remove everything a build makes |

## Add a model

Add its repository to `_registry.yml`:

```yaml
models:
  - repo: ModelAtlasofTheEarth/my-new-model
```

Push to `main`. Nothing else is edited by hand: title, authors, text, figures, DOI and links all
come from the model's RO-Crate. A later change to that RO-Crate appears on the site after the
next nightly build.

## How it is built

`scripts/build_site.py` does the whole build:

1. `scripts/ingest_models.py` fetches each registry model's RO-Crate and tidies it into one
   record per model.
2. The record fills `templates/model.html`. The home page (a carousel of the models, in
   random order), the models page (every model as a card, with a search), News, About and Team
   come from the
   other templates in `templates/`.
3. `static/` (styles, scripts, logos, viewer) and `images/` are copied in, and `sitemap.xml` and
   `robots.txt` are written.
4. The build checks what it wrote and fails if anything is wrong. The header of
   `build_site.py` lists what is checked.

| Path | What it holds |
|------|---------------|
| `_registry.yml` | The models on the site |
| `_thumbs.json` | Optional crop of a model's landing image for its card |
| `templates/` | Page layouts |
| `static/` | Stylesheets, scripts, logos, the model viewer and its data |
| `images/` | Pictures used by About and Team |
| `tools/` | Scripts that make a model's viewing copy for the viewer |
| `scripts/` | The build |
| `deploy/` | Running the site on a server with Docker; see `deploy/README.md` |

Wording on News, About and Team is edited in their templates.

### Model viewer

A model gets an interactive viewer on its page if its repository holds
`.website_material/viewer/scene.json`. That file sets the colours and saved views and names the
files beside it: a reduced copy of the model for viewing and, for inversions, the site list and
the fit file. The build copies them into the site. The scripts in `tools/` make these files; each
script's header says how to run it.

Two older models (Sunda, Detachment) keep their viewer files in this repository, in
`static/volumes/`, listed in `static/volumes/scenes.json`.

To try viewer files before uploading them, put them in
`<folder>/<model name>/.website_material/viewer/` and run
`python scripts/build_site.py --viewer <folder>`.

## Deployment

`.github/workflows/publish.yml` builds the site as a preview copy and GitHub Pages serves it at
<https://bvkay.github.io/Model_Atlas/>. It runs on every push to `main`, every night, and on
request from the Actions tab.

It needs one setting, made once: repository Settings > Pages > Source set to "GitHub Actions".
No secrets are needed.

### On a server

`deploy/` runs the site on one Linux server: it builds the site there, serves it with HTTPS, and
rebuilds it every hour if this repository or a model repository has changed. `deploy/README.md`
has the set-up steps and everyday commands.

## Looking after the site

The site needs no routine work. This section is for whoever picks it up later.

**What runs it.** Nothing runs on a server. GitHub Actions rebuilds the pages and GitHub Pages
serves the files. A failed build leaves the last good site in place.

**If the site stops updating.** Open the Actions tab and look at "Publish M@TE website preview".

| What you see | What to do |
|--------------|------------|
| No runs for days, or "This workflow was disabled" | Press "Enable workflow". GitHub switches off nightly runs after 60 days without a commit; a step in the workflow normally prevents this |
| "Could not fetch ro-crate-metadata.json" | A model repository was renamed, deleted, made private, or its RO-Crate is broken. Fix the repository or take its line out of `_registry.yml` |
| Lines starting `FAIL` at the end of the build | The build's own check found a broken link or missing file; each line names the page |
| The pixi step fails | Run `pixi install` on a computer with pixi and commit the new `pixi.lock` |
| The deploy job fails | Check that Settings > Pages > Source is "GitHub Actions" |

Warnings do not stop the build. "DOI does not resolve" shows that model as "Not verified", and
"no viewer for ..." shows that model without its viewer.

**What depends on others.**

| Dependency | Used for | If it goes away |
|------------|----------|-----------------|
| `raw.githubusercontent.com` | Reading model repositories at build time | The build fails; the site stays as it was |
| vtk.js from `unpkg.com`, version fixed in `templates/model.html` | Drawing the model viewer | Viewers stop drawing; copy the file into `static/` and change the address |
| Libre Franklin font from Google Fonts (first line of `static/site.css`) | Text | The browser's own font is used |
| `doi.org` | Checking DOIs at build time | DOIs show as "Not verified" |

**Changing things.** The front end is plain HTML, CSS and JavaScript with no build tools: edit
the files in `templates/` and `static/` and rebuild. `AGENTS.md` has more detail on how records
are read from the RO-Crates.
