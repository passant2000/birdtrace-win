# BirdTrace for Windows

[![CI](https://github.com/passant2000/birdtrace-win/actions/workflows/ci.yml/badge.svg)](https://github.com/passant2000/birdtrace-win/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/passant2000/birdtrace-win?include_prereleases)](https://github.com/passant2000/birdtrace-win/releases)
[![License: AGPL-3.0](https://img.shields.io/badge/License-AGPL--3.0-blue.svg)](LICENSE)

[简体中文](README.md) | English

**A local-first workbench for bird photographers — accurate on-device ID,
reference-in-place import by default, data that travels with your photos,
one-click polished output.**

- **Accurate ID**: core recognition runs on your machine without an online
  recognition service — detect → crop → classify → region-by-month
  re-ranking; an 11,171-species field guide with Chinese names;
  low-confidence hits land in the **review queue**, where you confirm or
  correct them from the Top-5 candidates. Online features such as map
  tiles, migration data, cloud sync and update checks access the network
  when used (see below).
- **Reference-in-place by default**: the default import mode is "reference
  in place" and does not move originals during import; Copy keeps source
  files, while Move changes the original's location. Photo files are
  modified only when you explicitly turn on the two **off-by-default**
  write-back switches in Settings (star-rating write-back, XMP species
  write-back; both ask for confirmation the first time); rename, move,
  quarantine and similar operations run only when you explicitly start
  them in the chosen mode.
- **Data travels with your photos**: confirmed species, no-bird marks,
  star ratings and locations (name + coordinates) live in a hidden
  `.birdtrace.json` next to your photo folders (the SQLite library
  database is the working data source; this file is a mirror/sync and
  recovery mechanism carried with the folder) — copy the folder and the
  annotation copy comes along (portfolios are curated inside the library
  and don't travel with this file).
- **One-click output**: single/batch share cards, a "today's haul" card,
  an A4 yearbook PDF, a bilingual static showcase site (local output, or
  publish it to the cloud with your own Cloudflare credentials), photo
  export and eBird-compatible CSV — all one click away in the UI.

BirdTrace for Windows is a local-first Windows desktop app for bird
photographers: on-device AI bird species identification, culling with star
ratings and keep/pending/reject marks, a life list with a year in review,
share cards, a personal static showcase site and a printable yearbook PDF.
Core recognition runs on your machine without an online recognition service;
online features such as map tiles, migration data, cloud sync and update
checks access the network when used. Photos are not uploaded automatically;
cloud sync or other user-initiated actions such as manual sharing send the
relevant content, as described in [docs/PRIVACY.md](docs/PRIVACY.md). Chinese
documentation: [README.md](README.md).

---

## What it is · Who it's for

BirdTrace is a Windows desktop app for bird photographers. Drop in a batch
of bird photos, let the app identify them in the background with **on-device
AI**, pick your keepers with star ratings and **keep / pending / reject**
marks, and build up your **birding life list** (first sightings, a year in
review, a printed yearbook) — then turn it all into **share cards, a
personal showcase website and a printable yearbook** with one click.

- Photos and annotations are stored locally by default; core recognition
  does not depend on an online service, and core features need no account.
  Online features access the network when used — see
  [docs/PRIVACY.md](docs/PRIVACY.md);
- Chinese-first UI (English available); the 11,171-species field guide
  supports search by Chinese name, pinyin, scientific name and English name;
- Portable — unzip and run; default reference import leaves originals in
  place, while copy/move modes and write-back, rename and quarantine
  operations follow explicit user actions.

**Product principles**: simplicity first, restraint in adding features. Get the existing core workflows right first; new features need a real user need and are weighed against user value, understanding cost, operating cost and long-term maintenance cost; common features should be easy to find, low-frequency advanced features tucked away; feature count is not a goal. See [project governance](docs/PROJECT_GOVERNANCE.md) and [CONTRIBUTING.md](CONTRIBUTING.md) for the full principles, architecture red lines and contribution rules (Chinese documents).

## Core features

- **On-device identification**: detect → crop → classify → region-by-month
  prior re-ranking (503 optional regions); multiple birds in one photo
  become multiple records; low-confidence hits land in the **review
  queue**, where you confirm or correct them from the Top-5 candidates;
  AI aesthetic scoring and automatic burst grouping are built in; photos
  outside the library go through the **Quick ID** page — identified,
  never imported, with “Box & recognize” to drag a box around one bird
  when several share a frame or the detector misses one.
- **Culling**: step through photos one at a time with star ratings (1–5)
  and keep/pending/reject marks; batch marking and review-queue shortcuts;
  after recognition a batch gets 1–3★ **suggested stars** in the background
  (never overwriting manual ratings; the viewer, culling window and import
  summary offer “Adopt”); star ratings can be **written back to the photo
  files** (XMP/EXIF), or read in from them. The culling window also offers
  “Auto preselect”: it shares the grouping and suggestions of Dedup & cull
  — identical files keep the earliest import, similar photos get one
  suggested keep — with a preview before anything is applied (one Ctrl+Z
  undoes the whole batch).
- **Dedup & cull**: similar-looking photos side by side, group by group —
  click to select, Space to mark Drop, Enter keeps the rest and moves on;
  a pairwise compare works from two photos; decided groups stay out of
  the way and can be revisited.
- **Life list**: browse your timeline by year and month (first-sighting
  badges), a field guide of 11,171 species (search by Chinese name /
  pinyin / scientific / English name), charts, a **year in review**
  (monthly bars / new species this year / top-18 gallery / footprint map),
  and a location map.
- **Sharing**: single & batch share cards ("my Nth species", signature,
  light/dark themes — copy or save as PNG); eBird-compatible bird-record
  CSV export; video playback and frame grabbing.
- **Share video**: timeline multi-select → “Share cards…” → “Generate share
  video” produces a 9:16 portrait (1080×1920, 30 fps) slideshow video with
  intro, photo pages (species · date · spot captions), transitions and a
  credit end card; pre-export preview shows platform overlay and safe-zone
  guides.
- **Static site**: generate a bilingual showcase site in one click (local
  output, or publish it via "sync to cloud" with your own Cloudflare
  credentials).
- **Yearbook**: A4 PDF export (light/dark themes, two cover styles), with
  a cancellable progress dialog.

> **About IUCN conservation status**: the package includes IUCN Red List
> **category codes** per species (IUCN Red List **Version 2026-2**,
> category codes only, obtained via the official API, non-commercial
> use). Species are linked to assessments via the **AviList v2026**
> crosswalk (eBird codes joined straight to IUCN assessment IDs, 97.8%
> of the catalog; 9 more via a GBIF-verified name crosswalk in
> `tools/iucn_name_aliases.json`; the rest — mostly recent eBird splits —
> show no category). AviList is CC BY 4.0; attribution and terms are in
> the About page and [NOTICE.md](NOTICE.md). When building from source,
> generate the file with `tools/build_iucn_status.py` and your own free
> IUCN account API token (`IUCN_API_TOKEN`).

## Screenshots

**Home**: recent imports, quick actions and library stats.

![Home: recent imports, quick actions and library stats](docs/images/08-home.webp)

**Timeline**: photos grouped by month; captions, star ratings and lifer
badges come from AI recognition.

![Timeline: photos grouped by month, with star ratings and lifer badges](docs/images/01-timeline.webp)

**Viewer**: the side panel shows the AI ID with confidence, star ratings
and pick marks next to the photo.

![Viewer: AI ID with confidence, star ratings and pick marks](docs/images/02-viewer.webp)

**Culling mode**: rate and flag keep/pending/reject in one pass.

![Culling mode: rate and flag keep/pending/reject in one pass](docs/images/05-cull.webp)

**Share card**: species name, date and shooting parameters in one click.

![Share card: species name, date and shooting parameters in one click](docs/images/03-share-card.webp)

**Day's haul card**: one day's sightings laid out as a single card.

![Day's haul card: one day's sightings laid out as a single card](docs/images/04-day-card.webp)

**Static showcase site**: a deployable bilingual gallery site built in one
click.

![Static showcase site: a deployable bilingual gallery site](docs/images/06-site-desktop.webp)

> All screenshots use the author's own photos, for demonstration with this
> software only (copyright reserved, do not redistribute separately — see
> [NOTICE.md](NOTICE.md)). The demo photos carry no EXIF capture date, so
> dates on the cards are the import date.

## Download & quick start

1. The recommended build is the stable release
   **[BirdTrace 1.0.0](https://github.com/passant2000/birdtrace-win/releases/tag/v1.0.0)**
   (asset `BirdTrace-1.0.0-portable-win64.zip`). Back up your photo
   library and database before use (see the
   [1.0.0 release notes](packaging/发布说明-1.0.0-公开版.md)). Historical RC
   and test builds (such as RC1, test12 and test13) are for traceability
   only and are not the first choice for new users. See
   [Releases](https://github.com/passant2000/birdtrace-win/releases) for
   all versions; download the portable zip and unzip — no installer, no
   registry entries.
2. Requirements: **Windows 10 / 11, x64**.
3. Unzip into any **writable** folder (for example `D:\BirdTrace`) — not
   Program Files or any other admin-protected location — and double-click
   `鸟迹BirdTrace.exe` (the executable name is the app's Chinese name).
4. On first launch, Windows Defender / SmartScreen scans the new exe from
   scratch, so the **first start can take tens of seconds** — that's
   normal; after that it opens instantly. The app also catches up on
   thumbnails and AI aesthetic scores in the background; this doesn't get
   in your way.
5. Your photo library lives at `Documents\BirdTraceWin` by default
   (database + thumbnail cache + automatic backups). Pass
   `--library <folder>` at startup to use a different location. Import
   with "reference in place" and the import does not move your originals;
   star/XMP write-back modifies files only after you explicitly enable it.
6. The default map uses AMap raster tiles **without a key**. You only need
   your own AMap key (entered in Settings) if you switch to the AMap JS
   map engine or use place-name search — neither the source code nor
   public builds embed any keys. Publishing your site via "sync to cloud"
   needs your own Cloudflare credentials. The migration maps need no
   credentials at all: the data comes from
   `migration.birdtrace.org` (that server is not part of this repository),
   downloaded per species when you open a migration map (no account, no
   authentication); if the service is unavailable, only the migration
   layer is affected. None of the above is required for identification and
   other local features.

## Checking for updates

- **The app itself never auto-updates**: when a new version is out,
  download the new portable zip from
  [Releases](https://github.com/passant2000/birdtrace-win/releases).
  Your library and annotations are unaffected.
- **Data-pack "check for updates"**: Settings → Data & updates has a
  manual "Check for updates" button, plus an optional "automatic check"
  (off by default; when enabled it checks once in the background after
  startup). The built-in update address points to this repository's
  dedicated `data-latest` GitHub Release tag
  (`https://github.com/passant2000/birdtrace-win/releases/download/data-latest/`),
  kept separate from app releases so app updates never break data-pack
  checks; before the first data pack is published, checking reports that
  no data pack update exists yet (HTTP 404) — that is expected. A custom
  update URL can be set in Settings.

## Building from source

```bash
git clone https://github.com/passant2000/birdtrace-win.git
cd birdtrace-win
python -m venv .venv
.venv/Scripts/python.exe -X utf8 -m pip install -r requirements.txt
.venv/Scripts/python.exe -X utf8 -m app.main        # run (optional --library folder / --no-gpu)
```

- Requires **Python 3.14**.
- **Generate the conservation-status data yourself**: when building from
  source, run `tools/build_iucn_status.py` with your own free IUCN
  account API token (environment variable `IUCN_API_TOKEN`) to produce
  `assets/data/iucn_status.json` and `iucn_meta.json` (see the `--api`
  mode, or `--input` for an offline JSON). The species-to-assessment
  mapping uses the in-repo AviList v2026 crosswalk
  `tools/avilist_iucn_crosswalk.json` (CC BY 4.0; see that file's header
  and `tools/build_avilist_crosswalk.py` for how to regenerate it), with
  a few GBIF-verified name aliases from `tools/iucn_name_aliases.json`.
- **Models and most data files are not in the repository**:
  `assets/models/**` and most of `assets/data/**` are gitignored.
  `python tools/extract_assets.py <path to birdtrace.apk>` extracts only
  what the **BirdTrace Android apk** contains: the recognition model
  `BirdTraceRecognitionModel.onnx`, the FP32 detector
  `BirdTraceBirdDetector_FP32.onnx`, and labels/catalog/geo-prior data
  (it verifies hashes and applies the DML-compatible `allowzero` fix to
  the recognition model; requires `pip install onnx`). The apk does **not**
  contain the other packaged models; export them as described in
  [docs/MODEL_ASSETS.md](docs/MODEL_ASSETS.md) with
  `tools/export_yolo_models.py` (`BirdTraceBirdDetector_YOLO11lSeg.onnx`),
  `tools/export_aesthetic_onnx.py` (`AestheticTOPIQ_fp16.onnx`), and
  `tools/export_keypoint_onnx.py` (`cub200_keypoint.onnx` + `.data`).
  Sources, conversion dependencies and SHA-256 hashes are listed in
  [docs/MODEL_ASSETS.md](docs/MODEL_ASSETS.md); run
  `tools/verify_model_assets.py` afterwards to check integrity and runtime
  loading. The regional species lists (`assets/data/sp_regions.json`) and
  the static-site templates are in the repository, as are
  `assets/data/help_guide*.txt` (the built-in manual) and
  `assets/data/data_manifest.json` (the built-in data-pack manifest).
  Release packages already contain all models — you only need to prepare
  them when building from source. Without models, the UI and most
  features still run; identification does not.
- Build a portable package for **personal use** (your own build machine
  only): `.venv/Scripts/python.exe -X utf8 packaging/make_release.py` —
  this embeds the build machine's local credentials module (see below),
  so it must never be distributed. Output goes to
  `packaging/dist/birdtrace/` (PyInstaller onedir, model assets
  externalized in a sibling `assets/` folder).
- Build a **public package** (for release):
  `.venv/Scripts/python.exe -X utf8 packaging/make_release.py --public`
  (excludes the local credentials module; the package contains no keys at
  all), then verify it with
  `.venv/Scripts/python.exe -X utf8 tools/assert_pkg_100.py --public`.
  The public build output goes to `packaging/dist-public/birdtrace/`
  (build directory `packaging/build-public/`), separate from the personal
  build's `packaging/dist/birdtrace/` (build directory `packaging/build/`),
  so you do not need to delete the personal build output first.
- **Public builds must never embed credentials**: personal credentials
  live only in the build machine's local `app/core/credentials_local.py`
  (gitignored, never committed). A fresh clone doesn't have the file —
  the defaults are empty and the build still succeeds.
- Before changing code, read [CONTRIBUTING.md](CONTRIBUTING.md): the
  verify-script conventions, bilingual rules, static checks and the
  recognition-pipeline freeze are all documented there.

## Privacy & data

Identification and aesthetic scoring run locally on your machine; photos
are not uploaded automatically, and core features need no account. Which
features reach out to which services and when, where your annotations
(including location coordinates) are stored, and what gets bundled when
you share a zipped photo folder — all explained in one page:
[docs/PRIVACY.md](docs/PRIVACY.md).

## Contributing

Issues and PRs are welcome — the workflow, environment, verify-script
conventions and commit guidelines are in [CONTRIBUTING.md](CONTRIBUTING.md).

## License & credits

- BirdTrace for Windows is released under the **AGPL-3.0** (the
  recognition pipeline is ported from SuperPicky, which is also
  AGPL-3.0); see [LICENSE](LICENSE). Release packages carry the same text
  as `LICENSE.txt`.
- The recognition / detection models and reference data come from
  BirdTrace for Android and are redistributed with the kind permission of
  its author.
- Third-party components and data sources (SuperPicky, the BirdTrace
  models, the eBird taxonomy and eBird Status and Trends, Chinese names
  from the China Bird Report, IUCN, AviList, AMap, MapLibre, PySide6/Qt,
  onnxruntime, …) are listed one by one, with their license and
  attribution requirements, in [NOTICE.md](NOTICE.md); release packages
  carry the same file as `NOTICE.md`.

## Feedback

- Questions and suggestions:
  [GitHub Issues](https://github.com/passant2000/birdtrace-win/issues) —
  templates are available.
- **Before posting feedback: do not paste any API keys, tokens or other
  credentials, and do not paste your real photo paths**; redact logs
  first.
- Security vulnerabilities: please report them privately following
  [SECURITY.md](SECURITY.md), not as public issues.
