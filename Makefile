# One entry point for the terminal steps of the chain. Each target runs the
# script of the same step with `uv run python`; only the viewsheds need GDAL
# ≥ 3.13, which compute_viewsheds.py runs in Docker unless GDAL_VIEWSHED points
# at a native binary.
#
#   make viewsheds REGION=<region>
#   make analyse   REGION=<region> PICKS=20
#
# REGION defaults to config.py's. The two QGIS steps (build_qgis_project.py)
# are run from the QGIS Python console, not from here. Without QGIS,
# `make viewer` writes one HTML page that shows the same layers.

PY      := uv run python
REGION  ?=
ZONES   ?= dept
PICKS   ?= 10
FREEZE  ?=
PROJECT ?=
LIGHT_DEM ?= 50
NAME    ?=
RES     ?= 100
HEIGHT_RES ?= 50
POINT   ?=
ONF     ?=
SOURCE  ?=
DEPT    ?=
AROUND  ?=

R := $(if $(REGION),--region $(REGION))

.DEFAULT_GOAL := help
.PHONY: help gdal-check anfr zone candidates audit dem viewsheds summary prioritise scenarios \
        scenarios-md viewer min-height viewer-height package analyse

help: ## List the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*## "} {printf "  make %-13s %s\n", $$1, $$2}'
	@echo "  Variables: REGION=<region> ZONES=$(ZONES) PICKS=$(PICKS) FREEZE=1 PROJECT=<x>.qgz RES=$(RES)"
	@echo "             NAME=<zone> POINT=<lat>,<lon> | ONF=<id> | DEPT=<NN> SOURCE=<source> (make zone)"
	@echo "             AROUND=<zone> (make candidates)"

gdal-check: ## Check gdal_viewshed (pulls the Docker image the first time)
	@$(PY) -m analysis_shape.gdal_viewshed

anfr: ## Download the latest ANFR register into data/anfr/<date>/
	$(PY) fetch_anfr.py

# Without POINT or ONF, the whole département: DEPT, else scenarios.json's.
zone: ## Fetch a zone of interest (NAME=<zone>; POINT, ONF or the département; SOURCE)
	@test -n "$(NAME)" || { echo "❌ NAME=<zone> is required"; exit 1; }
	$(PY) fetch_zone.py $(R) --name $(NAME) $(if $(SOURCE),--source $(SOURCE)) \
	  $(if $(POINT),--point $(POINT),$(if $(ONF),--onf $(ONF),--dept $(DEPT)))

# Without AROUND, the gaps of the département; with it, every support in
# range of that zone. Any other option: run find_candidates.py directly.
candidates: ## New high points → candidats.csv (AROUND=<zone> for one small zone)
	$(PY) find_candidates.py $(R) $(if $(AROUND),--around-zone $(AROUND))

audit: ## Check declared site heights against Lidar HD
	$(PY) audit_sites.py $(R)

dem: ## Download the Lidar HD surface model (buffer = radius + 1 km)
	$(PY) experiments/generate_dem_fr.py $(R)

viewsheds: ## Compute the viewsheds, output.csv and the union
	$(PY) compute_viewsheds.py $(R)

summary: ## Areas, ranking, share per zone (ZONES)
	$(PY) summary.py $(R) --zones $(ZONES)

prioritise: ## Marginal gain and greedy ranking (ZONES, PICKS)
	$(PY) prioritise_sites.py $(R) --zones $(ZONES) --picks $(PICKS)

scenarios: ## Per-scenario camera-count rasters (FREEZE=1 before delivery)
	$(PY) scenario_layers.py $(R) --all $(if $(FREEZE),--figer)

scenarios-md: ## docs/scenarios-<region>.md
	$(PY) make_scenarios_md.py $(R)

viewer: ## Self-contained HTML page: sites, zone, viewsheds, scenarios (RES metres)
	$(PY) viewer.py $(R) --res $(RES)

min-height: ## Height a target must reach to be seen, per site (every target height in one run)
	$(PY) compute_viewsheds.py $(R) --min-height

viewer-height: ## Self-contained HTML page: coverage at any target height (HEIGHT_RES metres)
	$(PY) viewer_height.py $(R) --res $(HEIGHT_RES)

package: ## Deliverable zip of PROJECT, with a light DEM (LIGHT_DEM metres)
	@test -n "$(PROJECT)" || { echo "❌ PROJECT=<project>.qgz is required"; exit 1; }
	$(PY) package_project.py $(PROJECT) --light-dem $(LIGHT_DEM)

analyse: ## viewsheds → summary → prioritise → scenarios
	$(MAKE) viewsheds && $(MAKE) summary && $(MAKE) prioritise && $(MAKE) scenarios
