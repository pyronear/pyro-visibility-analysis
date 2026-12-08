# Reference

Every script of the chain, what it is for, when to use it, its useful options
and what it produces — then every output file, and the pitfalls worth knowing.
The step-by-step path is the [Quick start](../README.md#-quick-start-produce-an-analysis)
in the README.

Every terminal script accepts `--region <region>` to override `config.py`, and
`--help` for the full list of options. The main steps also have a `make`
target (`make help`), which prints the command it runs.

## Scripts

### `resolve_points_hauts.py` — clean a partner's list

**When:** a fire service, a water syndicate or a département shares a list of
high points that needs cleaning before it can be used — communes or addresses,
no coordinates, no reliable heights. The script rebuilds both by
cross-checking BAN geocoding, BD TOPO structures, the ANFR register and the
Lidar HD height model.

**Input:** the first sheet of an `.xlsx`. The header row is found by its
labels (within the first 30 rows), so title rows above it do not matter.

| column label | meaning | |
|---|---|---|
| `où` | commune | required |
| `quoi` | kind of structure (château d'eau, pylône, mât…) | recommended |
| `adresse` | street address | improves matching |
| `gestionnaire` | who manages it → `Owner` | optional |
| `n°` | site number, prefixed to the name | optional |
| `zones géographiques`, `avancement`, `coût` | carried into `resolution.csv` | optional |

Rows can be colour-coded with a highlight: green = in service, orange =
temporary, yellow = agreement to sign. Only those go into `sites.csv` by
default (`--etapes`); uncoloured rows are resolved but left out.

```bash
uv run python resolve_points_hauts.py --region <region> \
    --xlsx data/<region>/<list>.xlsx
```

**Produces:** `data/<region>/sites.csv`, and `data/<region>/resolution.csv`
with every decision (matched structure, distance to the geocoded point, the
three candidate heights and the one kept). **Read it before going on:**

- column `statut` — anything other than `ok…` was not resolved;
- column `alertes` — structure far from the geocoded point, a second candidate
  just as close, no address, a ground-level reservoir instead of a tower,
  heights that disagree, height not confirmed by the lidar.

The height kept is the **structure's**; lower it in `sites.csv` if the camera
sits below the top.

**Useful options and files:**

- `data/<region>/commune_alias.json` — `{"OLD NAME": "MERGED NAME"}` for
  communes the geo API does not recognise (merged communes, short forms): add
  one per « commune not found » and rerun.
- `data/<region>/sites_installes.json` — cameras already installed, a list of
  `{"name", "lat", "lon"}` (optionally `"hauteur_sol_m"`). Their position
  wins and they are marked `EN PLACE`.
- `--hauteur ouvrage|anfr|lidar` — preferred height source. The default,
  `ouvrage`, takes BD TOPO, then lidar, then ANFR — ANFR heights include
  antenna masts and overstate water towers.
- `--anfr` — path to `SUP_SUPPORT.geojson` (optional, used to cross-check).

### `find_candidates.py` — find new high points

**When:** a first analysis exists and you want structures that could cover
what is still blind. Needs existing viewsheds for the region.

Two sources, merged into one list of structures (`--sources`, both by
default):

- `anfr` — the ANFR register: height, kind and owner, but only supports that
  carry an antenna;
- `chateaux-eau` — BD TOPO water towers (`BDTOPO_V3:reservoir`, nature
  « Château d'eau »), which the register misses when they carry no radio
  equipment. BD TOPO gives no owner: they are listed as `PUBLIC château d'eau
  (BD TOPO)` — a commune or a water syndicate, most of the time. Correct the
  `Owner` by hand when a survey says otherwise.

A water tower with antennas is in both. An ANFR support registered as a water
tower within `--doublon` (default 50 m) of a BD TOPO tower is that tower — of
the nearest one when two stand side by side: one entry is kept, with the
BD TOPO position and height (the structure, without the antenna mast) and the
ANFR identifier and owner. A support of another kind that close, such as a
pylon at the foot of the tower, stays a separate entry. On a test département the tower-to-support
distances fall below 50 m or above 100 m, nothing in between.

Then the same passes for every source: usable kind (water towers, pylons,
masts…), at least `--hauteur-min` m tall (default 30), away from a site
already in `sites.csv`, ranked by the uncovered zone area within detection
range. The score ignores terrain: it sorts, real viewsheds decide.

```bash
make candidates REGION=<region>                                      # defaults
uv run python find_candidates.py --region <region> --top 25 --max-operateurs 10
uv run python find_candidates.py --region <region> --sources anfr   # ANFR only
```

**Produces:** `data/<region>/candidats.csv`, in the `sites.csv` format; names
start with `ANFR <id>` (also for a merged tower) or `BDTOPO <id>`.
Append its rows to `sites.csv` — or, to compare « the partner's list » with
« the list plus ANFR », put them in their own region folder and name it in a
scenario's `regions_candidats`. Then audit them and rerun
`compute_viewsheds.py`: only the new viewsheds are computed — unless a new
site's detection disc leaves the DEM, which was framed on the sites known when
it was downloaded. `compute_viewsheds.py` then warns and computes it clipped;
for a full disc, regenerate the DEM (`generate_dem_fr.py`) and delete
`output/`, since every viewshed must share the new grid.

**Owners.** The ANFR owner type (`TPO_ID`) sorts each support into `PUBLIC`
(communes, water syndicates, départements, régions, SDIS, State services),
`RESEAU` (SNCF, RTE, EDF/Enedis, motorways, RATP, La Poste) or `PRIVE` (tower
companies — TDF, Totem, Hivory, Cellnex, ATC… —, telecom operators,
broadcasters, any private owner), written at the head of `Owner`. It is only
as current as the export: `make anfr` fetches the latest into
`data/anfr/<date>/`, read by default, and the script warns when it is more
than six months old. An export two years old had no pylon at all under
Hivory or Totem, and some of theirs passed for public.

**Useful options:** `--sources`, `--doublon`, `--anfr`, `--refs` (ANFR
files; default the newest `data/anfr/` export, and for `--refs` the folder of
`--anfr`, so both come from the same export), `--top`, `--ecart`
(minimum spacing between candidates, m), `--max-operateurs` (cap on `PRIVE`
supports), `--publics-seulement` (`PUBLIC` and `RESEAU` only).

#### Around one zone: `--around-zone`

**When:** the question is one small zone — a forest, a massif — rather than a
département: « can the existing high points see it? ». The zone comes from
`data/<region>/zones/<zone>.gpkg` ([`fetch_zone.py`](#fetch_zonepy--a-zone-of-interest-from-the-ign-wfs)).

Every usable support — ANFR or BD TOPO water tower — within `--radius`
(default `VIEWSHED_RADIUS_M`) of the zone **outline** is kept, whatever its
département: a zone near a border is
watched from both sides. There is no blind-spot score — on a zone a few km
wide every support in range would score the whole zone — and no shortlist:
viewsheds cost about a second each, so they are all computed and the greedy
decides. Supports are listed nearest first; `--top`, `--ecart`,
`--max-operateurs`, `--publics-seulement` and `--hauteur-min` still apply.
Needs neither a département nor an earlier viewshed: it is the **first** step
of such a region.

```bash
make candidates REGION=<region> AROUND=<zone>
# or: uv run python find_candidates.py --region <region> --around-zone <zone>
cp data/<region>/candidats.csv data/<region>/sites.csv   # empty region
```

The DEM is then framed on `sites.csv` + radius, as usual. ⚠️ `SUP_NM_HAUT`
is the support height **including** its antenna mast: the camera would sit
lower (a merged water tower takes the BD TOPO height, without the mast). And `--hauteur-min 30` (the default) leaves out short masts on a
summit, which may see the zone better than a tall pylon in the plain — try
`--hauteur-min 10` too.

### `fetch_zone.py` — a zone of interest from the IGN WFS

**When:** the zone of interest is not the département: one forest, every
state forest of the département, the OLD.

Writes `data/<region>/zones/<name>.gpkg` (Lambert-93, layer `zone`, source
attributes kept) from a named source of the IGN WFS:

| `--source` | layer | kept |
|---|---|---|
| `forets-publiques` (default) | `BDTOPO_V3:foret_publique` | every ONF-managed forest — domaniale, communale, départementale — with its toponym and ONF identifier; private forests are not in it |
| `forets-domaniales` | `BDTOPO_V3:foret_publique` | `nature = Forêt domaniale` only |
| `old` | `DEBROUSSAILLEMENT:debroussaillement` | brush-clearing obligation zones |

```bash
uv run python fetch_zone.py --region <region> --name <zone> --point <lat>,<lon>
uv run python fetch_zone.py --region <region> --name <zone> --onf F12345X
uv run python fetch_zone.py --region <region> --name forets-domaniales \
    --source forets-domaniales --dept
uv run python fetch_zone.py --region <region> --name old --source old --dept
```

`--point` takes the polygon(s) containing the point; `--onf` the forest with
that ONF identifier (`identifiants_sources`), stable across BD TOPO editions;
`--dept` every polygon of the source in the département (`--dept <NN>`, or
alone for `"dept"` in `scenarios.json`), **clipped to its outline**: a forest
across the border counts for its part in the département, as in the `dept`
zone. The script lists each forest with its area and ONF identifier, and the
total — check them before going further. A zone named `old` replaces the
former `data/<region>/old_debroussaillement.gpkg`, which is still read in a
region that has no `zones/old.gpkg`.

**Finding the ONF identifier.** Run `--point` first, with a coordinate read
on any map: the script prints each polygon's toponym, area and `--onf`
identifier. Check, in this order: the **name** (a point just across the edge
lands in the neighbouring forest, and the name says so); the **area**, against
what is known of the forest (BD TOPO holds public forests only, so a forest
partly in private hands comes out smaller); then the **outline** on a map —
open the `.gpkg` over OpenStreetMap, or look at the magenta « Zone d'enjeu »
layer of the QGIS project. A wrong pick is fixed by running the script again,
which replaces the file. Then keep the `--onf` form for a command that will
not move. To read it by hand, in QGIS: *Layer → Add Layer →
Add WFS Layer*, new connection `https://data.geopf.fr/wfs/ows`, add
`BDTOPO_V3:foret_publique` (zoom on the area first), then click the forest
with *Identify Features*: `toponyme` and `identifiants_sources`
(`ONF:F12345X`). The « Forêts publiques » layer of cartes.gouv.fr shows the
forests, but its information panel may not give the identifier.

With `--layer`, `--point` and `--dept` work on any polygon layer of the same
WFS. Several polygons make a zone that is their union. Then set
`"zone": "<zone>"` and `"zone_libelle"` in `scenarios.json`, and pass
`--zones <zone>` (`ZONES=<zone>` with make) to `summary.py` and
`prioritise_sites.py`. Also `make zone REGION=<region> NAME=<zone>` with
`POINT=<lat>,<lon>`, `ONF=<id>`, or neither for the département (`DEPT=<NN>`
to override `scenarios.json`), and `SOURCE=<source>`.

### `audit_sites.py` — check the heights

Compares each declared height with the Lidar HD MNT and MNS around the point.

- `SUSPECT — close to the ground altitude` — an NGF altitude typed as a height.
- `IMPLAUSIBLE` / `MISSING HEIGHT` — fix the row.
- `ok — structure not captured by the lidar` — expected for lattice pylons.
- `OUTSIDE LIDAR COVERAGE` — the audit could not conclude. Cross-check with
  BD TOPO (`BDTOPO_V3:construction_ponctuelle`, `pylone`, `reservoir`) and the
  correlation MNS.

### `experiments/generate_dem_fr.py` — elevation model

Downloads the IGN surface model (MNS) over WMS at 5 m, already in Lambert-93,
around the sites. Writes `data/<region>/dem_l93.tif`.

- `--buffer-km` — margin around the sites; defaults to `VIEWSHED_RADIUS_M` +
  1 km. Wider lets you try a longer radius later without downloading again.
- `--product MNS_CORREL` — where Lidar HD does not exist yet (whole regions):
  the national photogrammetric surface model, which carries the canopy and
  matches the lidar to +0.4 m median.
- Chunks are fetched 4 at a time. A chunk that fails is retried at the end of
  the run, up to 3 more passes; if one still fails, the partial file is
  deleted and the previous `dem_l93.tif` is kept. `fill_dem_gaps.py` works
  the same way and reports the chunks it could not fill.
- The download **does not resume**: unwritten blocks read back as 0 m, not
  nodata. If you stop it, delete the partial file.

Why a surface model: it carries the canopy, the main obstacle in flat wooded
terrain, which SRTM largely misses.

### `experiments/fill_dem_gaps.py` — fill Lidar HD holes

**Only if** `generate_dem_fr.py` reports nodata on land. A hole reads as a
pit, so every viewshed crossing one is wrong.

```bash
uv run python experiments/fill_dem_gaps.py --region <region>
uv run python experiments/fill_dem_gaps.py --region <region> --layer ELEVATION.ELEVATIONGRIDCOVERAGE
```

The first pass fills from the correlation MNS, the second from RGE ALTI
(masked sensitive sites, last pixels). Edits the DEM in place and writes
`dem_l93_source.tif` (1 = lidar, 2 = correlation, 3 = RGE ALTI, 0 = missing).
Nodata over the sea is expected and harmless.

### `experiments/downsample_dem.py` — aggregate to 10 m

**Only if** the viewsheds are too slow at 5 m (a large pool, a long radius).
10 m is enough to rank sites (±3 % per site against 5 m) and about four times
faster. Use `max`, never ask the WMS
for 10 m directly: it averages server-side and shaves the canopy.

```bash
uv run python experiments/downsample_dem.py --region <region> --factor 2 --method max
mv data/<region>/dem_l93.tif     data/<region>/dem_l93_5m.tif
mv data/<region>/dem_l93_10m.tif data/<region>/dem_l93.tif
```

`compute_viewsheds.py` reads `dem_l93.tif`; run it only once the `mv` commands
have run.

### `experiments/flatten_mast.py` — remove the mast from the relief

**Only if** a camera sits on a structure the surface model captures (a pylon
or mast next to the observer). That structure is part of the relief, so it can
blank out a whole sector of the camera's own horizon. `terrain.py` already
corrects the observer *height*; this removes the spike from the *relief*.

```bash
uv run python experiments/flatten_mast.py --region <region> --dry-run
uv run python experiments/flatten_mast.py --region <region>
```

Within `--radius` m of each site (default 20), cells more than `--seuil` m
(default 5) above the surrounding surface are brought down to it. Edits the
DEM in place: delete existing viewsheds afterwards.

### `generate_dem.py` — SRTM, outside France (legacy)

**When:** the region has no IGN coverage. It takes no option: it reads
`config.REGION` and `data/<region>/sites.csv`.

```bash
uv run python generate_dem.py
```

Downloads SRTM tiles (about 30 m) with a fixed 30 km margin around the sites,
using `eio` and the GDAL command-line tools (`brew install gdal`,
`apt-get install gdal-bin`, or OSGeo4W on Windows), then reprojects them to
EPSG:2154 as `data/<region>/dem_l93.tif`. SRTM is a 2000-era radar model: it
misses most of the canopy, so coverage comes out higher than reality. The
whole chain works in Lambert-93 (EPSG:2154), which suits France and the areas
just across its borders.

### `compute_viewsheds.py` — viewsheds

```bash
make viewsheds REGION=<region>
uv run python compute_viewsheds.py --region <region> [--workers N]
```

For each site of `sites.csv`, not yet on disk:

1. the observer height, corrected for the surface model
   (`OBS_HEIGHT = (ground + mast) − surface`, ground from the Lidar HD MNT,
   cached per site in `ground_elevation.json`);
2. `gdal_viewshed` within `VIEWSHED_RADIUS_M`, target `TARGET_HEIGHT_M`
   above the surface, Earth curvature with refraction 0.13 unless
   `EARTH_CURVATURE = False` — several sites in parallel (`--workers`,
   default all cores);
3. a 0/1 mask on the full DEM grid, uint8 DEFLATE, in
   `output/viewsheds_geotiff/`.

Then `output/output.csv` (area per site, share of the union) and the union,
`output/fusion/fusion_or_all_sites.tif`.

Before anything runs it names the sites whose detection disc leaves the DEM
(computed anyway, clipped), and refuses a site standing on a nodata cell and
two rows with the same name.

It records radius, target height, curvature and engine in `output/run.json`
and **refuses to start** if they differ from `config.py` while viewsheds are on
disk — including folders computed with the former QGIS plugin, which records
no engine: delete their `output/` and recompute. To compare settings, use one
folder per variant: `data/<region>-<variant>/`, same `sites.csv`, a link to
the DEM.

**GDAL ≥ 3.13 is required.** By default it runs from the official image
`ghcr.io/osgeo/gdal:ubuntu-small-3.13.3`, in one container kept for the whole
batch; the repository is mounted at the same path inside it, so the DEM and
`data/` must sit inside the repository (a symlink from one region folder to
another is fine). Docker on macOS costs about 20 % against a native binary.

#### Native GDAL, without Docker

Point `GDAL_VIEWSHED` at a native `gdal_viewshed` ≥ 3.13; `make gdal-check`
confirms which one runs and refuses an older version (before 3.13, the
observer's own cell could block the view — 50 to 80 % lost on sites whose
camera sits just below the top of its structure in the surface model).

| system | install | then |
|---|---|---|
| macOS | `brew install gdal` | `export GDAL_VIEWSHED=$(brew --prefix)/bin/gdal_viewshed` |
| any, with conda | `conda create -n gdal -c conda-forge "gdal>=3.13"` | `export GDAL_VIEWSHED=<env>/bin/gdal_viewshed` |
| Ubuntu | `apt` ships an older GDAL (3.8 on 24.04): use conda, or Docker | |
| Windows | OSGeo4W or conda | `set GDAL_VIEWSHED=…\gdal_viewshed.exe` |

Keep a conda GDAL out of the `uv` environment: conda exports `PROJ_DATA`,
which the standalone scripts deliberately drop (see `proj_env.py`); only the
`gdal_viewshed` binary is used.

### `summary.py` — areas and share per zone

```bash
uv run python summary.py --region <region> --zones dept
```

`--zones`: `dept` (département outline; the code is read from `"dept"` in
`scenarios.json`, or `--dept`), `old` (brush-clearing obligation zones, from
`fetch_zone.py --source old`), or any `data/<region>/zones/<name>.gpkg`;
several with commas. Writes `summary.csv` and `sites_with_coverage.gpkg` (sites as points,
to label with `area_km2` in QGIS).

### `prioritise_sites.py` — marginal contribution

```bash
uv run python prioritise_sites.py --region <region> --zones dept --picks <n>
```

Sites with `Status = EN PLACE` are the baseline. At each step the greedy
selection takes the site adding the most new zone; it runs for all sites and
for public sites only, to show what operator sites buy. Use `--picks` = number
of sites to see the whole curve and its plateau. `--zones` defaults to `old`;
pass `--zones dept` where there is no OLD layer. Writes
`output/priorisation.csv`.

**The département, in every script**, comes from `"dept"` in
`data/<region>/scenarios.json`; `--dept` overrides it. It is only needed for
the `dept` zone and the candidate scripts (not `find_candidates.py
--around-zone`) — outside France, or with a zone of your own
(`data/<region>/zones/<name>.gpkg`), leave it out.

### `scenario_layers.py` and `scenarios.json` — scenarios

`data/<region>/scenarios.json` names the regions whose viewsheds are read
(`regions`), the zone of interest (`zone`, `dept`), the owner categories
(`gestionnaires`) and the scenarios. `public` and `reseau` are free in a
capped scenario: `max_operateurs` counts every other category. Each scenario
is a list or a rule:

| key | meaning |
|---|---|
| `"sites": ["A", "B"]` | explicit list (name fragments); wins over any rule |
| `"tous": true` | every site |
| `"en_place": true` | the `EN PLACE` sites, as a baseline |
| `"meilleurs": 6` | the 6 best by marginal contribution |
| `"cible_pct": 90` | as many sites as needed to reach 90 % of the zone |
| `"critere": "triangulation"` | optimise triangulation instead of coverage |
| `"max_operateurs": 2` | at most 2 paid sites (not `public` nor `reseau`), the rest free |
| `"regions_candidats": [...]` | pick candidates from these regions only; they need not be in `regions` |

```bash
uv run python scenario_layers.py --region <region> --list         # what is available
uv run python scenario_layers.py --region <region> --scenario 00-tous
uv run python scenario_layers.py --region <region> --all
uv run python scenario_layers.py --region <region> --figer        # freeze rules into lists
```

Writes `output/scenario_<name>/`: camera-count rasters (0 / 1 / 2 / 3+) on the
zone and overall, `bilan.csv`, `meta.json`. `--figer` writes each resolved list
next to its rule, so a delivered scenario stops changing when the data does.
After editing `scenarios.json` by hand, check it with
`python -m json.tool data/<region>/scenarios.json > /dev/null`.

### `make_scenarios_md.py` — scenario notes

```bash
uv run python make_scenarios_md.py --region <region>
```

Writes `docs/scenarios-<region>.md`: the sites of each scenario, with their
status, height and owner.

### `build_qgis_project.py` — QGIS project (QGIS Python console)

Assembles the project from `scenarios.json` and the `output/scenario_*`
folders. Rerun it after any `scenario_layers.py` run. To build another region
without editing `config.py`, define `PYRO_REGION = '<region>'` in the console
before the `exec`; `PYRO_SCENARIOS = ['00', '01']` keeps only the scenarios
whose name starts with those prefixes.

Each scenario is a subgroup of the scenario groups, named with its metrics:
its sites, as stars with a drop shadow, coloured by access cost, over its coverage raster.
Ticking the subgroup shows both, and the group is mutually exclusive, so
ticking a scenario unticks the previous one. The sites come from
`output/scenario_<name>/sites.gpkg`, which scenario folders built before it
existed lack — rerun `scenario_layers.py` to get them.

### `package_project.py` — deliverable zip

```bash
uv run python package_project.py <project>.qgz --light-dem 50
```

Copies exactly the files the project references, with relative paths.
`--light-dem M` ships the DEM coarsened to M metres (it only serves as a
hillshade); `--skip-viewsheds` leaves the individual viewsheds out.

### `compute_viewsheds.py --min-height` — every target height in one run

```bash
make min-height REGION=<region>
uv run python compute_viewsheds.py --region <region> --min-height [--workers N]
```

Instead of « seen or not at `TARGET_HEIGHT_M` », `gdal_viewshed -om GROUND`
gives, for each cell, the height a target must reach above the surface to be
seen from the site. Thresholding that raster at T *is* the viewshed at target
height T (checked on four sites at 25 m: 99.98 % of cells or more), so one run
replaces one folder per target height. Same observer height, radius and
curvature as the masks; about a third slower than one mask.

One file per site in `output/min_height/`, `minheight_<Name>.tif`: whole
metres rounded up (uint8, DEFLATE), on the window around the site rather than
the full DEM grid. 255 is its nodata and means « beyond the radius »; 254
reads « 254 m or more ». ~20 MB per site at 5 m and 20 km. The folder has its
own `run.json` (no target height) and the same refusal to mix settings; the
masks, `output.csv` and the union are not touched. `summary.py`,
`prioritise_sites.py` and the scenarios still read the masks.

### `viewer_height.py` — coverage at any target height, one HTML page

```bash
make viewer-height REGION=<region>               # HEIGHT_RES=50 by default
uv run python viewer_height.py --region <region> [--res 30]
```

Writes `output/viewer_height.html` from the rasters above, in the same look
as `viewer.html`. A slider sets the smoke height: the map shows what one
camera sees, what two or more see, and what is in range but hidden at that
height; ticking sites recombines them in the browser. Two other displays give
the height needed for one camera and for two, and the panel reads the height
each site needs under the cursor.

Its percentages are shares of the area within range of the ticked sites, not
of a zone of interest, and are approximate (`--res` is in Web Mercator metres:
50 is ~35 m on the ground in France). ~1 MB per site at 50 m.

### `viewer.py` — one HTML page, no QGIS

```bash
make viewer REGION=<region>                      # RES=100 by default
uv run python viewer.py --region <region> [--res 50]
```

Writes `output/viewer.html`, self-contained: Leaflet and the basemaps (IGN
Plan by default, IGN aerial photo, OpenStreetMap) come from the internet,
everything else is inside the file. Reads `scenarios.json` (`regions`, the
`regions_candidats` of every scenario, `zone`, `dept`, `gestionnaires`), each
region's `sites.csv`, `viewsheds_geotiff/` and `run.json`, and the
`scenario_*/meta.json` of the region.

The page shows what was computed, not the candidate pool: only the sites of
the region's scenarios, minus `tous` ones (even frozen, they list the whole
pool). Before any scenario exists, every site is shown. The département
outline comes from `"dept"`, like the `dept` zone; without one, there is none.
The zone outline is drawn with gaps under 100 m closed, since a forest arrives
cut into parcels by its roads; the mask and the areas keep the real polygons.
« Couverture dans la zone d'enjeu seulement » clips the coverage to the zone.

Each viewshed is resampled (majority) onto one shared Web Mercator grid of
`--res` metres, and only the window within the radius of its site is kept, as a
1-bit PNG. The page sums the ticked sites into a camera-count grid and reports
coverage and triangulation against the zone's **polygon** area, with each
cell's ground area corrected for latitude. On a 418-site region at 10 m, every
scenario came within 0.3 point of `scenario_layers.py`, at 50 m as at 100 m;
the page was 7 MB at 100 m, 16 MB at 50 m. The exact figures of a scenario
are shown when it is selected.

A site with a viewshed but no row in any `sites.csv` is skipped with a
warning; a site with no viewshed is listed but cannot be ticked.

### `export.py` — the viewsheds as polygons

```bash
uv run python export.py           # GeoPackage of the viewsheds (--kmz: also Google Earth)
```

`export.py` writes `kmz_output_<region>/viewsheds_<region>.gpkg`, one polygon
per site with `area_km2` counted on the raster (`--min-polygon-area`,
`--simplify` only clean the outlines).

---

## 📤 Outputs

Under `data/<region>/`:

| file | written by | content |
|---|---|---|
| `resolution.csv` | `resolve_points_hauts.py` | every resolution decision, to review |
| `candidats.csv` | `find_candidates.py` | shortlist (ANFR + BD TOPO water towers), `sites.csv` format |
| `dem_l93.tif` | `generate_dem_fr.py` | the DEM `compute_viewsheds.py` reads |
| `dem_l93_source.tif` | `fill_dem_gaps.py` | origin of each pixel |
| `ground_elevation.json` | `compute_viewsheds.py` | ground elevation cache per site (`{ground, x, y}`) |
| `output/run.json` | `compute_viewsheds.py` | radius, target height, curvature, engine and GDAL version used |
| `output/viewsheds_geotiff/` | `compute_viewsheds.py` | one 0/1 mask per site on the DEM grid (uint8, DEFLATE) |
| `output/fusion/` | `compute_viewsheds.py` | the union of the viewsheds |
| `output/output.csv` | `compute_viewsheds.py` | `Site`, `Surface` (m²), `% du total` (share of the union) |
| `output/summary.csv`, `output/sites_with_coverage.gpkg` | `summary.py` | km² per site and per zone |
| `output/priorisation.csv` | `prioritise_sites.py` | total and marginal area per site and zone |
| `zones/<name>.gpkg` | `fetch_zone.py`, or by hand | a zone of interest (one forest, the state forests, the OLD…), layer `zone` |
| `output/scenario_<name>/` | `scenario_layers.py` | count rasters, `bilan.csv`, `meta.json`, `sites.gpkg` (the scenario's sites as points) |
| `output/viewer.html` | `viewer.py` | the self-contained page: sites, zone, viewsheds, scenarios |
| `output/min_height/` | `compute_viewsheds.py --min-height` | per site, the target height needed to be seen (uint8 metres, 255 = out of range) and its own `run.json` |
| `output/viewer_height.html` | `viewer_height.py` | the self-contained page: coverage and triangulation at any target height |

---

## 💡 Tips & pitfalls

**Spotting a broken run.** Two sites with exactly the same visible area, or a
viewshed equal to a full disc (π × radius²), mean the DEM was read as empty —
usually because the viewsheds were computed while it was still downloading.
Delete `data/<region>/output/` and rerun once the download is over.

**Changed the DEM or a height?** `compute_viewsheds.py` skips viewsheds
already on disk and cannot see such a change: delete the affected viewsheds
(or `output/`) first.
A site moved by more than 5 m has its ground elevation measured again.

**« the DEM covers only X % of dept »** — part of the zone lies outside the
DEM. Fine if it is beyond every site's radius; otherwise regenerate the DEM
with a larger `--buffer-km`.

**Report two numbers, not one.** Coverage (≥ 1 camera) and triangulation
(≥ 2, needed to locate a fire) do not grow at the same rate, and the greedy
picks different sites for each.

**One site, several hypotheses.** When the lidar or BD TOPO disagree with the
announced height, or show a second structure nearby, put each hypothesis on
its own row of `sites.csv` and compare: when they differ by a factor of two,
the useful answer is « settle which structure you mean ».

More pitfalls and the reasoning behind the method: [`CLAUDE.md`](../CLAUDE.md), sections
« Pitfalls » and « Method decisions ».
