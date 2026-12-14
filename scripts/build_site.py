"""Builds the M@TE website as plain HTML from the models' RO-Crates.

Usage (needs requests, PyYAML, Jinja2 and Pillow):
    python scripts/build_site.py [--offline] [--preview] [--local-media] [--extra records.json]
                                 [--viewer folder] [--out _site]

Each model in _registry.yml is read from its repository's ro-crate-metadata.json by the functions
in ingest_models.py, then written as a page from the templates in templates/. The home page, the
models page, News, About, Team, a sitemap and robots.txt are written beside them, and static/ and
images/ are copied in.

A model gets the model viewer if its repository holds .website_material/viewer/scene.json. That
file is the model's scene (fields, saved views, sites, fit) and names the other files in the same
folder: the volumes, the site list and the fit file. The build copies them into
static/volumes/{slug}/ of the site. A model whose viewer files are kept in this repository
instead has an entry under its slug in static/volumes/scenes.json; the model's own repository
wins if both exist.

--viewer names a folder of local copies of model repositories, one sub-folder per slug holding
.website_material/viewer/. A model found there uses those files and not its repository's. It is
for trying viewer files before they are uploaded.

--offline reuses the model records, thumbnails and viewer files saved by the last run in _build/,
so pages can be rebuilt without the network.

--local-media copies each model's figures and animation into the site, so pages load them from
the site itself and not from the model's repository. A file that cannot be fetched keeps its
address in the repository.

--preview marks every page as a copy for discussion: a notice at the top says it is not the
M@TE website, and search engines are asked not to index it. Use it for any copy published
somewhere other than the site's own address.

--extra adds model records from a JSON file to those read from the registry. It is for showing
a model before its repository exists, in a preview copy; the published site takes its models
from the registry only. Each record has the fields that fetch_models() returns.

Checks, from the files written to the output folder:
    This test fails if the models page does not hold exactly one card, or the home page carousel
    exactly one slide, per registry model (plus one per --extra record), if any link, image,
    script or stylesheet address inside the site points at a file that is not there, if a model
    page's structured data does not parse or names a different title or DOI than the page shows,
    if a page in the sitemap does not name exactly one sharing picture or names one on this site
    that has no file, if a sitemap address has no file or no valid date of last change, if a
    viewer page names a scene, or a volume, site or fit file, that is missing, if a class used
    in a page has no rule in the stylesheets (other than those in UNSTYLED_CLASSES), or if a
    stylesheet's braces do not pair up. A wrong relative
    path, a model dropped on the way, a broken template, or a style rule lost from or broken in
    the stylesheet fails it.
"""
import argparse
import datetime
import hashlib
import html.parser
import io
import json
import os
import re
import shutil
import sys
from typing import Optional
import xml.etree.ElementTree as ElementTree

import jinja2
from PIL import Image
import requests

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from scripts import ingest_models  # noqa: E402  (needs REPO_ROOT on the path)

SITE_URL = "https://mate.science"
SITE_NAME = "M@TE"
SITE_TAGLINE = "Model Atlas of the Earth"
SITE_DESCRIPTION = ("Open, citable computational models of Earth processes. Each model is published "
                    "with its inputs, outputs and a DOI.")
ANALYTICS_ID = "G-SW2X6STFYY"
"""Google Analytics measurement id, as on the previous site. Empty for no analytics."""
SUBMIT_URL = "https://github.com/ModelAtlasofTheEarth/model-submission/issues/new?template=model_submission.yml"

BUILD_DIR = os.path.join(REPO_ROOT, "_build")
MODELS_CACHE = os.path.join(BUILD_DIR, "models.json")
THUMBS_DIR = os.path.join(BUILD_DIR, "thumbs")
PAGE_DATES = os.path.join(BUILD_DIR, "page_dates.json")
THUMB_BOXES = os.path.join(REPO_ROOT, "_thumbs.json")
TEMPLATES_DIR = os.path.join(REPO_ROOT, "templates")
STATIC_DIR = os.path.join(REPO_ROOT, "static")
IMAGES_DIR = os.path.join(REPO_ROOT, "images")
SCENES_PATH = os.path.join(STATIC_DIR, "volumes", "scenes.json")
VIEWER_FOLDER = ".website_material/viewer"
"""Where a model repository keeps its viewer files."""
SCENE_FILE = "scene.json"
VIEWER_CACHE = os.path.join(BUILD_DIR, "viewer")
VIEWER_FILE_NAME = re.compile(r"[A-Za-z0-9][\w.-]*")
"""What a file named by a scene may be called: a plain name, in no folder."""
VIEWER_TIMEOUT = 120
MEDIA_ROLES = {"landing_image_url": "landing", "model_setup_image_url": "setup",
               "graphic_abstract_url": "abstract", "animation_url": "animation"}
"""Record fields that hold a figure or animation address, and the name each is saved under."""
MEDIA_ENDINGS = {"image/png": ".png", "image/jpeg": ".jpg", "image/gif": ".gif", "image/webp": ".webp",
                 "image/svg+xml": ".svg", "video/mp4": ".mp4", "video/webm": ".webm",
                 "video/quicktime": ".mov"}
"""File ending by content type, for an address that carries none."""
MEDIA_TIMEOUT = 120

THUMB_SIZE = (800, 500)
THUMB_QUALITY = 84
THUMB_FILES = (".website_material/graphics/thumbnail.png", ".website_material/graphics/thumbnail.jpg")
"""Where a model repository may keep its own card picture; the first one found is used."""
SHARE_SIZE = (1200, 630)
"""The shape link cards use when a page is shared."""
WHOLE_IMAGE = [0.0, 0.0, 1.0, 1.0]
SUMMARY_CHARS = 300
CARD_TAGS = 3
CAROUSEL_SHOWN = 3
"""Cards in view at once in the home page carousel on a wide screen; fewer show on a narrow one."""
LATEST_ON_NEWS = 3
ORCID_PATTERN = re.compile(r"orcid\.org/(\d{4}-\d{4}-\d{4}-\d{3}[\dX])")
YEAR_PATTERN = re.compile(r"(?:19|20)\d{2}")
IMAGE_ENDINGS = (".png", ".jpg", ".jpeg", ".gif", ".webp")
STYLESHEETS = ("site.css", "viewer.css")
UNSTYLED_CLASSES = {"fzone", "page"}
"""Classes the pages carry that need no rule of their own."""

Image.MAX_IMAGE_PIXELS = None       # some landing images are larger than Pillow's default limit


def _year_of(*values: str) -> Optional[int]:
    """Finds the first four-digit year in the given texts.

    Args:
        *values: Texts to search, in order of preference.

    Returns:
        The year, or None if no text holds one.
    """
    for value in values:
        match = YEAR_PATTERN.search(value or "")
        if match:
            return int(match.group(0))
    return None


def _crate_extras(crate: dict) -> dict:
    """Reads the fields the pages use that ingest_models.normalise_ro_crate does not keep.

    Args:
        crate: The parsed RO-Crate.

    Returns:
        "date_published" (text, may be empty) and "orcids" (creator name to ORCID iD).
    """
    crate = ingest_models._strip_example_base(crate)
    index = ingest_models._index_graph(ingest_models.always_list(crate.get("@graph")))
    root = ingest_models._find_root_node(index)
    orcids = {}
    for reference in ingest_models.always_list(root.get("creator")):
        node = ingest_models.resolve(index, reference) or (reference if isinstance(reference, dict) else {})
        match = ORCID_PATTERN.search(str(node.get("@id", "")))
        name = ingest_models.get_name(node)
        if match and name:
            orcids[name] = match.group(1)
    return {"date_published": ingest_models._clean(root.get("datePublished")), "orcids": orcids}


def fetch_models() -> list[dict]:
    """Reads every registry model from its repository.

    Returns:
        One record per model, as made by ingest_models.normalise_ro_crate, with the fields from
        _crate_extras added. A DOI that does not resolve is blanked, as on the previous site.

    Raises:
        RuntimeError: If a model's RO-Crate cannot be fetched or parsed.
    """
    models = []
    for entry in ingest_models.parse_registry(ingest_models.REGISTRY_PATH):
        print(f"reading {entry['repo']} ({entry['branch']})")
        crate = ingest_models.fetch_ro_crate(entry["repo"], entry["branch"])
        model = ingest_models.normalise_ro_crate(crate, entry["slug"], entry["repo"], entry["branch"])
        if not ingest_models.validate_doi(model["doi"]):
            print(f"  warning: DOI {model['doi'] or '(none)'} does not resolve; shown as unverified", file=sys.stderr)
            model["doi"] = ""
        for role in ("landing", "setup", "abstract"):
            key = {"landing": "landing_image_url", "setup": "model_setup_image_url",
                   "abstract": "graphic_abstract_url"}[role]
            model[key] = ingest_models._process_graphic(model[key], model["slug"], role)
        model.update(_crate_extras(crate))
        models.append(model)
    return models


def scene_files(scene: dict) -> list[str]:
    """Lists the files a scene needs beside it.

    Args:
        scene: One model's scene.

    Returns:
        The file names: each field's volume at each time step (one .vti, or a .json and .u16
        pair), then the site list and the fit file if the scene has them.
    """
    names = []
    for field in scene["fields"]:
        for time in scene.get("times", [{"id": ""}]):
            name = field["volume"].replace("{t}", time["id"])
            names += [name] if name.endswith(".vti") else [f"{name}.json", f"{name}.u16"]
    return names + [scene[key] for key in ("sites", "fit") if scene.get(key)]


def in_folder(scene: dict, folder: str) -> dict:
    """Returns a copy of a scene with its file names placed in a folder.

    Args:
        scene: One model's scene.
        folder: Folder name to put before each file name.

    Returns:
        The scene, with "fields[].volume", "sites" and "fit" prefixed.
    """
    moved = dict(scene)
    moved["fields"] = [{**field, "volume": f"{folder}/{field['volume']}"} for field in scene["fields"]]
    for key in ("sites", "fit"):
        if scene.get(key):
            moved[key] = f"{folder}/{scene[key]}"
    return moved


def read_scene(folder: str) -> dict:
    """Reads the scene in a viewer folder and checks the files it names are there.

    Args:
        folder: A copy of a repository's .website_material/viewer folder.

    Returns:
        The scene.

    Raises:
        ValueError: If the scene does not parse, has no fields, names a file in another folder
            or names a file that is missing.
    """
    try:
        with open(os.path.join(folder, SCENE_FILE), encoding="utf-8") as handle:
            scene = json.load(handle)
        names = scene_files(scene)
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"{SCENE_FILE} cannot be read ({error!r})") from error
    if not scene["fields"]:
        raise ValueError(f"{SCENE_FILE} has no fields")
    for name in names:
        if not isinstance(name, str) or not VIEWER_FILE_NAME.fullmatch(name):
            raise ValueError(f"{SCENE_FILE} names {name!r}, which is not a plain file name")
        if not os.path.isfile(os.path.join(folder, name)):
            raise ValueError(f"{name} is missing")
    return scene


def localise_media(model: dict) -> int:
    """Copies a model's figures and animation beside the model pages and points the record at them.

    Each file is saved as models/_graphics/{slug}_{role}{ending}, with the address and ETag it
    came from in a ".from" file beside it, so a later run fetches it again only if it has
    changed. A file that cannot be fetched is reported and keeps its address in the repository.

    Args:
        model: The model record; its media fields are changed in place.

    Returns:
        How many of the model's files are now local.
    """
    folder = os.path.join(ingest_models.MODELS_DIR, "_graphics")
    os.makedirs(folder, exist_ok=True)
    done = 0
    for key, role in MEDIA_ROLES.items():
        url = model.get(key) or ""
        if not url.startswith("http"):
            continue
        stem = f"{model['slug']}_{role}"
        stamp_path = os.path.join(folder, f"{stem}.from")
        stamp = {}
        if os.path.isfile(stamp_path):
            with open(stamp_path, encoding="utf-8") as handle:
                stamp = json.load(handle)
        have = stamp.get("url") == url and os.path.isfile(os.path.join(folder, stamp.get("name", "")))
        headers = {"If-None-Match": stamp["etag"]} if have and stamp.get("etag") else {}
        try:
            response = requests.get(url, headers=headers, timeout=MEDIA_TIMEOUT)
            if response.status_code == 304:
                name = stamp["name"]
            else:
                response.raise_for_status()
                ending = os.path.splitext(url.split("?")[0])[1].lower()
                if not re.fullmatch(r"\.[a-z0-9]{2,5}", ending):
                    ending = MEDIA_ENDINGS.get(response.headers.get("Content-Type", "").split(";")[0].strip())
                if not ending:
                    raise ValueError(f"unknown file type {response.headers.get('Content-Type')!r}")
                if ending == ".pdf":
                    raise ValueError("a PDF cannot be shown as a picture")
                name = stem + ending
                with open(os.path.join(folder, name), "wb") as handle:
                    handle.write(response.content)
                with open(stamp_path, "w", encoding="utf-8") as handle:
                    json.dump({"url": url, "etag": response.headers.get("ETag", ""), "name": name}, handle)
        except (requests.RequestException, ValueError, OSError) as error:
            print(f"  warning: {model['slug']} {role} stays at its repository address: {error}", file=sys.stderr)
            continue
        model[key] = f"_graphics/{name}"
        done += 1
    return done


def fetch_viewer(entry: dict) -> bool:
    """Saves a model's viewer files from its repository into _build/viewer/{slug}/.

    Any copy saved by an earlier run is replaced. A repository with no scene file is passed
    over quietly; one whose scene cannot be used is reported and the model is left without the
    viewer.

    Args:
        entry: The model's registry entry, with "repo", "branch" and "slug".

    Returns:
        True if the model's viewer files were saved.
    """
    folder = os.path.join(VIEWER_CACHE, entry["slug"])
    if os.path.isdir(folder):
        shutil.rmtree(folder)
    base = f"https://raw.githubusercontent.com/{entry['repo']}/{entry['branch']}/{VIEWER_FOLDER}"
    data = ingest_models.fetch_raw(f"{base}/{SCENE_FILE}", log_failures=False, as_bytes=True)
    if not data:
        return False
    os.makedirs(folder)
    try:
        with open(os.path.join(folder, SCENE_FILE), "wb") as handle:
            handle.write(data)
        with open(os.path.join(folder, SCENE_FILE), encoding="utf-8") as handle:
            names = scene_files(json.load(handle))
        for name in names:
            if not isinstance(name, str) or not VIEWER_FILE_NAME.fullmatch(name):
                raise ValueError(f"{SCENE_FILE} names {name!r}, which is not a plain file name")
            data = ingest_models.fetch_raw(f"{base}/{name}", timeout=VIEWER_TIMEOUT, as_bytes=True)
            if not data:
                raise ValueError(f"{name} could not be fetched")
            with open(os.path.join(folder, name), "wb") as handle:
                handle.write(data)
        read_scene(folder)
    except (ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError) as error:
        print(f"  warning: no viewer for {entry['slug']}: {error}", file=sys.stderr)
        shutil.rmtree(folder)
        return False
    print(f"  viewer files: {len(names)} from {entry['repo']}")
    return True


def viewer_folders(slugs: list[str], local_dir: Optional[str]) -> dict[str, str]:
    """Finds the folder of viewer files for each model that has one.

    Args:
        slugs: The models' slugs.
        local_dir: Folder of local repository copies (--viewer), or None.

    Returns:
        Slug to folder: the local copy if there is one, otherwise the copy saved from the
        model's repository.
    """
    folders = {}
    for slug in slugs:
        candidates = [os.path.join(VIEWER_CACHE, slug)]
        if local_dir:
            candidates.insert(0, os.path.join(local_dir, slug, *VIEWER_FOLDER.split("/")))
        for folder in candidates:
            if os.path.isfile(os.path.join(folder, SCENE_FILE)):
                folders[slug] = folder
                break
    return folders


def card_box(size: tuple[int, int], box: list[float]) -> tuple[int, int, int, int]:
    """Converts a fractional crop box to pixels, trimmed about its centre to the card shape.

    Args:
        size: Width and height of the source image in pixels.
        box: Left, top, right and bottom as fractions of the image.

    Returns:
        Left, top, right and bottom in pixels.

    Raises:
        ValueError: If the box is empty or falls outside the image.
    """
    left, top, right, bottom = box
    if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
        raise ValueError("box outside the image")
    x0, y0, x1, y1 = left * size[0], top * size[1], right * size[0], bottom * size[1]
    width, height = x1 - x0, y1 - y0
    shape = THUMB_SIZE[0] / THUMB_SIZE[1]
    if width / height > shape:                  # too wide: trim the sides
        centre = (x0 + x1) / 2
        width = height * shape
        x0, x1 = centre - width / 2, centre + width / 2
    else:                                       # too tall: trim top and bottom
        centre = (y0 + y1) / 2
        height = width / shape
        y0, y1 = centre - height / 2, centre + height / 2
    return round(x0), round(y0), round(x1), round(y1)


def _open_on_white(data: bytes) -> Image.Image:
    """Opens an image, with any see-through parts shown as white."""
    image = Image.open(io.BytesIO(data)).convert("RGBA")
    page = Image.new("RGB", image.size, "white")
    page.paste(image, mask=image.getchannel("A"))
    return page


def fit_whole(image: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Scales an image to fit inside a white panel of the given size, with nothing cut off."""
    scale = min(size[0] / image.width, size[1] / image.height)
    fitted = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.LANCZOS)
    panel = Image.new("RGB", size, "white")
    panel.paste(fitted, ((size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2))
    return panel


def _landing_bytes(model: dict) -> tuple[Optional[bytes], str]:
    """Reads a model's landing image.

    Returns:
        The image bytes, or None if there is no landing image that can be read, and a text
        that identifies them: a digest for a local copy, the address for a remote one.
    """
    source = model["landing_image_url"]
    if source.startswith("_graphics/"):
        with open(os.path.join(ingest_models.MODELS_DIR, source), "rb") as handle:
            data = handle.read()
        return data, hashlib.sha256(data).hexdigest()
    if source.lower().split("?")[0].endswith(IMAGE_ENDINGS):
        return ingest_models.fetch_raw(source, timeout=60, as_bytes=True), source
    return None, source


def make_thumbnail(model: dict, boxes: dict, branch: str = "main") -> bool:
    """Makes a model's card thumbnail and the picture shown when its page is shared.

    The picture is the first of these the model has:
        1. its own card picture, one of THUMB_FILES in its repository, trimmed about its centre
           to the card shape;
        2. the crop of its landing image given by its box in _thumbs.json, trimmed likewise;
        3. its whole landing image, on white.

    The sharing picture is the same picture on white, at SHARE_SIZE. Both are kept if they were
    made from the same picture by the same step.

    Args:
        model: The model record.
        boxes: Crop boxes by slug, from _thumbs.json.
        branch: The branch of the model's repository that the site reads.

    Returns:
        True if the thumbnail exists after the call.
    """
    out_path = os.path.join(THUMBS_DIR, f"{model['slug']}.jpg")
    share_path = os.path.join(THUMBS_DIR, f"{model['slug']}_share.jpg")
    stamp_path = out_path + ".from"
    try:
        data = None
        for name in THUMB_FILES if model.get("source_repo") else ():
            address = f"https://raw.githubusercontent.com/{model['source_repo']}/{branch}/{name}"
            data = ingest_models.fetch_raw(address, timeout=60, log_failures=False, as_bytes=True)
            if data:
                break
        if data:
            step, identity, box = "own", hashlib.sha256(data).hexdigest(), WHOLE_IMAGE
        else:
            data, identity = _landing_bytes(model)
            box = boxes.get(model["slug"])
            step = "box" if box else "whole"
        if not data:
            raise ValueError("no card picture or landing image that can be read")
        stamp = json.dumps([step, identity, box, THUMB_SIZE, SHARE_SIZE])
        if os.path.exists(out_path) and os.path.exists(share_path) and os.path.exists(stamp_path) \
                and open(stamp_path, encoding="utf-8").read() == stamp:
            return True
        image = _open_on_white(data)
        if step == "whole":
            picture = image
            thumb = fit_whole(picture, THUMB_SIZE)
        else:
            picture = image.crop(card_box(image.size, box))
            thumb = picture.resize(THUMB_SIZE, Image.LANCZOS)
        thumb.save(out_path, quality=THUMB_QUALITY, optimize=True)
        fit_whole(picture, SHARE_SIZE).save(share_path, quality=THUMB_QUALITY, optimize=True)
        with open(stamp_path, "w", encoding="utf-8") as handle:
            handle.write(stamp)
        return True
    except (OSError, ValueError) as error:
        print(f"  warning: no thumbnail for {model['slug']}: {error}", file=sys.stderr)
        return False


def summarise(text: str) -> str:
    """Shortens text to a search-result description, cut at a word.

    Args:
        text: Any text.

    Returns:
        The text on one line, at most SUMMARY_CHARS long.
    """
    line = " ".join(text.split())
    if len(line) <= SUMMARY_CHARS:
        return line
    return line[:SUMMARY_CHARS].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def doi_url(doi: str) -> str:
    """Returns the resolver address of a DOI, or an empty string for no DOI."""
    return f"https://doi.org/{doi}" if doi else ""


def dataset_jsonld(model: dict) -> dict:
    """Describes a model as a schema.org Dataset, for search engines and dataset catalogues.

    Args:
        model: The model record, after prepare().

    Returns:
        The description, ready to write as JSON-LD.
    """
    page_url = f"{SITE_URL}/{model['page']}"
    data = {
        "@context": "https://schema.org",
        "@type": "Dataset",
        "name": model["title"],
        "description": model["abstract"] or model["description"] or model["title"],
        "url": page_url,
        "creator": [
            {"@type": "Person", "name": name,
             **({"@id": f"https://orcid.org/{model['orcids'][name]}"} if name in model["orcids"] else {})}
            for name in model["names"]
        ],
        "keywords": model["tags"],
        "includedInDataCatalog": {"@type": "DataCatalog", "name": f"{SITE_NAME} — {SITE_TAGLINE}", "url": SITE_URL},
    }
    if model["doi"]:
        data["identifier"] = doi_url(model["doi"])
        data["sameAs"] = doi_url(model["doi"])
    if model["licence_url"]:
        data["license"] = model["licence_url"]
    if model["date_published"]:
        data["datePublished"] = model["date_published"]
    if model["publication"]["title"]:
        data["citation"] = {"@type": "ScholarlyArticle", "name": model["publication"]["title"],
                            **({"identifier": doi_url(model["publication"]["doi"])} if model["publication"]["doi"] else {})}
    if model["dataset_nci_url"]:
        data["distribution"] = [{"@type": "DataDownload", "contentUrl": model["dataset_nci_url"]}]
    if model["funders"]:
        data["funder"] = [{"@type": "Organization", "name": funder["name"]} for funder in model["funders"]]
    if model["image_url"]:
        data["image"] = model["image_url"]
    return data


def prepare(models: list[dict], scenes: dict, thumbs: set[str]) -> list[dict]:
    """Adds what the templates need to each model record and puts the newest first.

    Args:
        models: Records from fetch_models().
        scenes: Viewer scenes by model slug.
        thumbs: Slugs that have a thumbnail.

    Returns:
        The records, newest first by publication year and then by the date added to M@TE.
    """
    for model in models:
        names = [creator["full_name"] for creator in model["creators"] if creator["full_name"]]
        software = model["software"] if isinstance(model["software"], list) else [model["software"]]
        model["names"] = names
        model["who"] = f"{names[0]} et al." if len(names) > 2 else " & ".join(names)
        model["year"] = _year_of(model["publication"]["date"], model["slug"], model["date_published"])
        model["page"] = f"models/{model['slug']}.html"
        model["thumb"] = f"thumbs/{model['slug']}.jpg" if model["slug"] in thumbs else ""
        shared = os.path.isfile(os.path.join(THUMBS_DIR, f"{model['slug']}_share.jpg"))
        model["share_url"] = f"{SITE_URL}/thumbs/{model['slug']}_share.jpg" if model["thumb"] and shared else ""
        model["topics"] = sorted({tag.lower() for tag in model["tags"]})
        model["search_text"] = " ".join([model["title"], *names, *model["tags"]]).lower()
        model["software"] = [record for record in software if record.get("name")]
        model["has_viewer"] = model["slug"] in scenes
        model["summary"] = summarise(model["description"] or model["abstract"])
        landing = model["landing_image_url"]
        model["image_url"] = f"{SITE_URL}/models/{landing}" if landing.startswith("_graphics/") else landing
        model["repo_url"] = f"https://github.com/{model['source_repo']}" if model["source_repo"] else ""
        model["jsonld"] = json.dumps(dataset_jsonld(model), ensure_ascii=False, indent=1).replace("</", "<\\/")
    return sorted(models, key=lambda m: (m["year"] or 0, m["date_published"]), reverse=True)


def assets_version() -> str:
    """Makes a short stamp of the site's stylesheets and scripts.

    Pages add it to the address of each of those files, so a browser that kept an older copy
    fetches the file again once it has changed, and not before.

    Returns:
        Eight hexadecimal digits that change whenever a .css or .js file under static/ changes,
        other than those in static/vendor/, whose addresses carry no stamp.
    """
    digest = hashlib.sha256()
    for folder, folders, names in os.walk(STATIC_DIR):
        folders[:] = sorted(name for name in folders if name not in ("vendor", "volumes"))
        for name in sorted(names):
            if name.endswith((".css", ".js")):
                with open(os.path.join(folder, name), "rb") as handle:
                    digest.update(handle.read())
    return digest.hexdigest()[:8]


def make_environment() -> jinja2.Environment:
    """Builds the template environment, with HTML escaping on."""
    environment = jinja2.Environment(
        loader=jinja2.FileSystemLoader(TEMPLATES_DIR),
        autoescape=True, trim_blocks=True, lstrip_blocks=True,
        undefined=jinja2.StrictUndefined,
    )
    environment.filters["doi_url"] = doi_url
    return environment


def write_page(environment: jinja2.Environment, out_dir: str, path: str, template: str, **context) -> None:
    """Renders one page.

    Args:
        environment: The template environment.
        out_dir: The site's output folder.
        path: The page's path inside the site, with forward slashes.
        template: Template file name.
        **context: Values for the template.
    """
    depth = path.count("/")
    target = os.path.join(out_dir, *path.split("/"))
    os.makedirs(os.path.dirname(target), exist_ok=True)
    text = environment.get_template(template).render(
        root="../" * depth, path=path,
        canonical=f"{SITE_URL}/{'' if path == 'index.html' else path.removesuffix('index.html')}",
        **context)
    with open(target, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _fingerprint(content) -> str:
    """Returns a digest of JSON-serialisable content that changes when the content does."""
    text = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def page_dates(fingerprints: dict[str, str]) -> dict[str, str]:
    """Finds the day each page's content last changed.

    The fingerprints of the previous build are kept in PAGE_DATES. A page keeps its date while
    its fingerprint stays the same. A page that is new, or whose fingerprint differs, takes
    today's date; so does every page when PAGE_DATES is missing.

    Args:
        fingerprints: Page path to a digest of the content the page shows.

    Returns:
        Page path to an ISO date.
    """
    saved = {}
    if os.path.isfile(PAGE_DATES):
        with open(PAGE_DATES, encoding="utf-8") as handle:
            saved = json.load(handle)
    today = datetime.date.today().isoformat()
    kept = {}
    for path, fingerprint in fingerprints.items():
        entry = saved.get(path, {})
        changed = entry.get("changed", today) if entry.get("fingerprint") == fingerprint else today
        kept[path] = {"fingerprint": fingerprint, "changed": changed}
    os.makedirs(BUILD_DIR, exist_ok=True)
    with open(PAGE_DATES, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(kept, handle, indent=1)
    return {path: entry["changed"] for path, entry in kept.items()}


def write_sitemap(out_dir: str, dates: dict[str, str]) -> None:
    """Writes sitemap.xml and robots.txt.

    Args:
        out_dir: The site's output folder.
        dates: Page path inside the site to the ISO date its content last changed.
    """
    urlset = ElementTree.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    for path, changed in dates.items():
        address = f"{SITE_URL}/{'' if path == 'index.html' else path.removesuffix('index.html')}"
        url = ElementTree.SubElement(urlset, "url")
        ElementTree.SubElement(url, "loc").text = address
        ElementTree.SubElement(url, "lastmod").text = changed
    ElementTree.indent(urlset)
    ElementTree.ElementTree(urlset).write(os.path.join(out_dir, "sitemap.xml"), encoding="utf-8", xml_declaration=True)
    with open(os.path.join(out_dir, "robots.txt"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(f"User-agent: *\nAllow: /\n\nSitemap: {SITE_URL}/sitemap.xml\n")


def build(models: list[dict], scenes: dict, folders: dict[str, str], out_dir: str,
          preview: bool = False) -> list[str]:
    """Writes the whole site.

    Args:
        models: Records from prepare(), newest first.
        scenes: Viewer scenes by model slug, with file names as the site serves them.
        folders: Viewer folder by slug, for the models whose files come from their repository.
        out_dir: The output folder; emptied first.
        preview: Mark the pages as a copy for discussion, not to be indexed.

    Returns:
        The paths of the pages listed in the sitemap.
    """
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    os.makedirs(out_dir)
    shutil.copytree(STATIC_DIR, os.path.join(out_dir, "static"))
    # Some crawlers ask for /favicon.ico without reading the page that names the icon.
    shutil.move(os.path.join(out_dir, "static", "favicon.ico"), os.path.join(out_dir, "favicon.ico"))
    volumes = os.path.join(out_dir, "static", "volumes")
    for slug, folder in folders.items():
        os.makedirs(os.path.join(volumes, slug))
        for name in scene_files(read_scene(folder)):
            shutil.copyfile(os.path.join(folder, name), os.path.join(volumes, slug, name))
    with open(os.path.join(volumes, "scenes.json"), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(scenes, handle, ensure_ascii=False, indent=1)
    shutil.copytree(IMAGES_DIR, os.path.join(out_dir, "images"))
    if os.path.isdir(THUMBS_DIR):
        shutil.copytree(THUMBS_DIR, os.path.join(out_dir, "thumbs"), ignore=shutil.ignore_patterns("*.from"))
    graphics = os.path.join(ingest_models.MODELS_DIR, "_graphics")
    if os.path.isdir(graphics):
        shutil.copytree(graphics, os.path.join(out_dir, "models", "_graphics"),
                        ignore=shutil.ignore_patterns("*.from"))

    topics: dict[str, int] = {}
    for model in models:
        for topic in model["topics"]:
            topics[topic] = topics.get(topic, 0) + 1
    years = [model["year"] for model in models if model["year"]]
    site = {
        "url": SITE_URL, "host": SITE_URL.split("//")[1], "name": SITE_NAME, "tagline": SITE_TAGLINE, "description": SITE_DESCRIPTION,
        "submit_url": SUBMIT_URL, "analytics_id": ANALYTICS_ID, "preview": preview, "assets": assets_version(), "n_models": len(models),
        "n_people": len({name for model in models for name in model["names"]}),
        "n_topics": len(topics),
        "years": f"{min(years)}–{max(years)}" if years else "",
        "built": datetime.date.today().isoformat(),
    }
    environment = make_environment()
    environment.globals.update(site=site, card_tags=CARD_TAGS, carousel_shown=CAROUSEL_SHOWN)

    write_page(environment, out_dir, "index.html", "home.html", here="home", models=models)
    write_page(environment, out_dir, "models/index.html", "models.html", here="models", models=models)
    for model in models:
        write_page(environment, out_dir, model["page"], "model.html", here="models", m=model)
    write_page(environment, out_dir, "news/index.html", "news.html", here="news", latest=models[:LATEST_ON_NEWS])
    write_page(environment, out_dir, "about.html", "about.html", here="about")
    write_page(environment, out_dir, "team.html", "team.html", here="team")
    # An address the previous site used, kept so old links and bookmarks still arrive.
    write_page(environment, out_dir, "contact.html", "redirect.html", here="", target="team.html")

    def layout(name: str) -> str:
        return environment.loader.get_source(environment, name)[0]

    def cards(shown: list[dict]) -> list:
        return [[model["slug"], model["title"], model["names"], model["doi"]] for model in shown]

    # A page's fingerprint covers what it tells a reader: a model page its record, a page of
    # cards the cards and its own text, and any other page its own text.
    fingerprints = {
        "index.html": _fingerprint([layout("home.html"), cards(models)]),
        "models/index.html": _fingerprint([layout("models.html"), cards(models)]),
        **{model["page"]: _fingerprint(model) for model in models},
        "news/index.html": _fingerprint([layout("news.html"), cards(models[:LATEST_ON_NEWS])]),
        "about.html": _fingerprint(layout("about.html")),
        "team.html": _fingerprint(layout("team.html")),
    }
    write_sitemap(out_dir, page_dates(fingerprints))
    return list(fingerprints)


class _PageReader(html.parser.HTMLParser):
    """Collects what the checks need from one written page."""

    def __init__(self) -> None:
        super().__init__()
        self.addresses: list[str] = []
        self.classes: set[str] = set()
        self.cards = 0
        self.slides = 0
        self.title = ""
        self.heading = ""
        self.jsonld = ""
        self.scene = ""
        self.share_images: list[str] = []
        self._inside = ""

    def handle_starttag(self, tag: str, attrs: list) -> None:
        values = dict(attrs)
        for key in ("href", "src", "poster"):
            if values.get(key):
                self.addresses.append(values[key])
        self.classes.update((values.get("class") or "").split())
        if tag == "article" and "card" in (values.get("class") or "").split():
            self.cards += 1
        if "data-slide" in values:
            self.slides += 1
        if values.get("data-scene"):
            self.scene = values["data-scene"]
        if tag == "meta" and values.get("property") == "og:image":
            self.share_images.append(values.get("content") or "")
        if tag in ("title", "h1"):
            self._inside = tag
        elif tag == "script" and values.get("type") == "application/ld+json":
            self._inside = "jsonld"

    def handle_endtag(self, tag: str) -> None:
        self._inside = ""

    def handle_data(self, data: str) -> None:
        if self._inside == "title":
            self.title += data
        elif self._inside == "h1":
            self.heading += data
        elif self._inside == "jsonld":
            self.jsonld += data


def read_page(out_dir: str, path: str) -> _PageReader:
    """Parses one written page.

    Args:
        out_dir: The site's output folder.
        path: The page's path inside the site.

    Returns:
        The reader, filled in.
    """
    reader = _PageReader()
    with open(os.path.join(out_dir, *path.split("/")), encoding="utf-8") as handle:
        reader.feed(handle.read())
    return reader


def check(out_dir: str, models: list[dict], scenes: dict, pages: list[str], n_extra: int = 0) -> bool:
    """Checks the written site against the criterion in the module docstring.

    Args:
        out_dir: The site's output folder.
        models: The model records.
        scenes: Viewer scenes by model slug.
        pages: The paths listed in the sitemap.
        n_extra: How many of the models came from --extra and not from the registry.

    Returns:
        True if every check passes.
    """
    problems = []
    registry = ingest_models.parse_registry(ingest_models.REGISTRY_PATH)

    expected = len(registry) + n_extra
    listing = read_page(out_dir, "models/index.html")
    home = read_page(out_dir, "index.html")
    for found, what in ((listing.cards, "models page has {} cards"), (home.slides, "home page has {} slides")):
        if found != expected:
            problems.append(f"{what.format(found)} for {len(registry)} registry models "
                            f"and {n_extra} extra records")

    written = [os.path.relpath(os.path.join(folder, name), out_dir).replace(os.sep, "/")
               for folder, _, names in os.walk(out_dir) for name in names if name.endswith(".html")]
    styles = ""
    for name in STYLESHEETS:
        with open(os.path.join(out_dir, "static", name), encoding="utf-8") as handle:
            sheet = re.sub(r"/\*.*?\*/", "", handle.read(), flags=re.S)
        # A brace too many closes nothing and makes the browser drop the rule that follows it.
        depth = 0
        for number, line in enumerate(sheet.split("\n"), 1):
            depth += line.count("{") - line.count("}")
            if depth < 0:
                problems.append(f"static/{name}: closing brace with nothing to close, near line {number}")
                depth = 0
        if depth:
            problems.append(f"static/{name}: {depth} opening brace(s) never closed")
        styles += re.sub(r"url\([^)]*\)", "", sheet)
    styled = set(re.findall(r"\.([A-Za-z_][\w-]*)", styles)) | UNSTYLED_CLASSES
    unstyled: dict[str, str] = {}
    n_addresses = 0
    for path in written:
        page = read_page(out_dir, path)
        for name in page.classes - styled:
            unstyled.setdefault(name, path)
        for address in page.addresses:
            if re.match(r"[a-z][a-z0-9+.-]*:|//|#", address):
                continue
            n_addresses += 1
            local = address.split("#")[0].split("?")[0]
            target = os.path.normpath(os.path.join(out_dir, os.path.dirname(path), local))
            if local.endswith("/") or os.path.isdir(target):
                target = os.path.join(target, "index.html")
            if not os.path.isfile(target):
                problems.append(f"{path}: {address} points at nothing")
        if path in pages and len(page.share_images) != 1:
            problems.append(f"{path}: {len(page.share_images)} sharing pictures, expected 1")
        for address in page.share_images:
            if address.startswith(SITE_URL + "/") and \
                    not os.path.isfile(os.path.join(out_dir, *address[len(SITE_URL) + 1:].split("/"))):
                problems.append(f"{path}: sharing picture {address} has no file")

    for name, path in sorted(unstyled.items()):
        problems.append(f"{path}: class \"{name}\" has no rule in the stylesheets")

    for model in models:
        page = read_page(out_dir, model["page"])
        try:
            data = json.loads(page.jsonld)
        except json.JSONDecodeError as error:
            problems.append(f"{model['page']}: structured data does not parse ({error})")
            continue
        if data.get("name", "").split() != page.heading.split():
            problems.append(f"{model['page']}: structured data name differs from the page heading")
        if model["doi"] and model["doi"] not in data.get("identifier", ""):
            problems.append(f"{model['page']}: structured data has no DOI {model['doi']}")
        if page.scene:
            scene = scenes.get(page.scene)
            if not scene:
                problems.append(f"{model['page']}: no scene {page.scene}")
                continue
            for file_name in scene_files(scene):
                if not os.path.isfile(os.path.join(out_dir, "static", "volumes", *file_name.split("/"))):
                    problems.append(f"{model['page']}: viewer file {file_name} is missing")

    locations = [node.text for node in ElementTree.parse(os.path.join(out_dir, "sitemap.xml")).iter()
                 if node.tag.endswith("loc")]
    for address in locations:
        path = address[len(SITE_URL) + 1:]
        if not os.path.isfile(os.path.join(out_dir, *(path or "index.html").split("/"))) and \
                not os.path.isfile(os.path.join(out_dir, *path.split("/"), "index.html")):
            problems.append(f"sitemap: {address} has no file")
    if len(locations) != len(pages):
        problems.append(f"sitemap lists {len(locations)} pages, expected {len(pages)}")
    changed = [node.text for node in ElementTree.parse(os.path.join(out_dir, "sitemap.xml")).iter()
               if node.tag.endswith("lastmod")]
    if len(changed) != len(locations):
        problems.append(f"sitemap has {len(changed)} dates for {len(locations)} pages")
    for text in changed:
        try:
            if datetime.date.fromisoformat(text) > datetime.date.today():
                problems.append(f"sitemap: date {text} is in the future")
        except ValueError:
            problems.append(f"sitemap: {text} is not a date")

    print(f"check: {listing.cards} cards, {home.slides} slides, {len(written)} pages, {n_addresses} local addresses, "
          f"{len(locations)} sitemap entries, {sum(1 for m in models if m['has_viewer'])} viewer pages")
    for problem in problems:
        print(f"  FAIL {problem}")
    return not problems


def main() -> int:
    """Runs the build.

    Returns:
        0 if the site was written and passes its checks, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--offline", action="store_true", help="reuse the records saved by the last run")
    parser.add_argument("--preview", action="store_true", help="mark the pages as a copy for discussion")
    parser.add_argument("--local-media", action="store_true", help="copy figures and animations into the site")
    parser.add_argument("--extra", help="JSON file of further model records, for a preview copy")
    parser.add_argument("--viewer", help="folder of local model repository copies holding viewer files")
    parser.add_argument("--out", default=os.path.join(REPO_ROOT, "_site"), help="output folder")
    args = parser.parse_args()

    os.makedirs(THUMBS_DIR, exist_ok=True)
    if args.offline:
        with open(MODELS_CACHE, encoding="utf-8") as handle:
            models = json.load(handle)
    else:
        models = fetch_models()
        if args.local_media:
            copied = sum(localise_media(model) for model in models)
            print(f"local media: {copied} figures and animations")
        with open(MODELS_CACHE, "w", encoding="utf-8") as handle:
            json.dump(models, handle, ensure_ascii=False, indent=1)

    extra = []
    if args.extra:
        with open(args.extra, encoding="utf-8") as handle:
            extra = json.load(handle)
        for record in extra:
            missing = sorted(set(models[0]) - set(record))
            if missing:
                raise SystemExit(f"--extra record {record.get('slug', '?')} lacks: {', '.join(missing)}")
        models = models + extra

    with open(THUMB_BOXES, encoding="utf-8") as handle:
        boxes = json.load(handle)
    with open(SCENES_PATH, encoding="utf-8") as handle:
        scenes = json.load(handle)
    if not args.offline:
        for entry in ingest_models.parse_registry(ingest_models.REGISTRY_PATH):
            fetch_viewer(entry)
    folders = viewer_folders([model["slug"] for model in models], args.viewer)
    for slug, folder in folders.items():
        scenes[slug] = in_folder(read_scene(folder), slug)
    if args.offline:
        thumbs = {model["slug"] for model in models
                  if os.path.isfile(os.path.join(THUMBS_DIR, f"{model['slug']}.jpg"))}
    else:
        branches = {entry["repo"]: entry.get("branch", "main")
                    for entry in ingest_models.parse_registry(ingest_models.REGISTRY_PATH)}
        thumbs = {model["slug"] for model in models
                  if make_thumbnail(model, boxes, branches.get(model["source_repo"], "main"))}

    models = prepare(models, scenes, thumbs)
    for slug in sorted(set(scenes) - {model["slug"] for model in models}):
        print(f"note: viewing data for {slug} is not shown, as the registry has no such model")
    pages = build(models, scenes, folders, args.out, args.preview)
    passed = check(args.out, models, scenes, pages, len(extra))
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
