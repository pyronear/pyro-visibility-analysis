"""One self-contained HTML page to explore the smoke height each site needs.

Writes `data/<region>/output/viewer_height.html` from the min-height rasters
of `compute_viewsheds.py --min-height`: for each cell, the height a smoke must
reach above the surface to be seen from a site. The page keeps, over the
ticked sites, the smallest of those heights (one camera sees it) and the
second smallest (two do), and a slider thresholds them: coverage and
triangulation at any target height, with no recomputation.

Same look and same construction as viewer.py: one shared Web Mercator grid
(`--res`, 50 m by default, ~35 m on the ground in France), each site kept on
the window around it, here as a grayscale PNG whose pixel value is the height
in metres. Figures are therefore approximate, and they are shares of the area
within range of the ticked sites, not of a zone of interest.

Usage:
    make viewer-height REGION=<region>
    uv run python viewer_height.py --region <region> [--res 30]
"""

import argparse
import base64
import glob
import json
import os

from proj_env import use_bundled_proj

use_bundled_proj()  # must precede pyproj/geopandas/rasterio imports

import rasterio  # noqa: E402
from rasterio.enums import Resampling  # noqa: E402
from rasterio.transform import from_origin  # noqa: E402
from rasterio.vrt import WarpedVRT  # noqa: E402
from rasterio.warp import transform_bounds  # noqa: E402
from rasterio.windows import Window  # noqa: E402

from config import REGION  # noqa: E402
from analysis_shape.gdal_viewshed import OUT_OF_RANGE  # noqa: E402
from analysis_shape.names import site_name  # noqa: E402
from summary import detection_radius  # noqa: E402
from viewer import (  # noqa: E402
    LOGO, WEB, png_b64, read_sites, shared_grid, site_window,
)

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(HERE, "viewer_height_template.html")
PREFIX = "minheight_"


def read_heights(path, window, grid, res):
    """The min-height raster resampled onto the shared grid, inside `window`."""
    left, top, width, height = grid
    col, row, w, h = window
    with rasterio.open(path) as src:
        # Nearest: a height is a measure, and averaging it with the
        # out-of-range value next to it would invent one.
        with WarpedVRT(src, crs=WEB, transform=from_origin(left, top, res, res),
                       width=width, height=height, src_nodata=OUT_OF_RANGE,
                       nodata=OUT_OF_RANGE, resampling=Resampling.nearest) as vrt:
            return vrt.read(1, window=Window(col, row, w, h))


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--region", default=REGION)
    parser.add_argument("--res", type=float, default=50,
                        help="grid cell in Web Mercator metres (default: 50)")
    args = parser.parse_args()

    heights_dir = os.path.join("data", args.region, "output", "min_height")
    # site_name(): macOS hands file names back in NFD, sites.csv is NFC.
    paths = {site_name(os.path.splitext(os.path.basename(path))[0][len(PREFIX):]): path
             for path in sorted(glob.glob(os.path.join(heights_dir, f"{PREFIX}*.tif")))}
    if not paths:
        raise SystemExit(f"❌ no min-height raster in {heights_dir}/ — run "
                         f"compute_viewsheds.py --min-height first")
    radius = detection_radius(heights_dir)[0]
    # The page says what the rasters were computed with, not what config.py
    # holds today.
    with open(os.path.join(heights_dir, "run.json"), encoding="utf-8") as handle:
        earth_curvature = json.load(handle)["earth_curvature"]
    sites = read_sites([args.region])

    grid = shared_grid(paths.values(), args.res)
    left, top, width, height = grid
    print(f"▶ {len(paths)} min-height rasters on a {width} × {height} grid "
          f"at {args.res:g} m")

    shown = []
    for name, path in paths.items():
        site = sites.get(name)
        if site is None:
            print(f"   ⚠️  « {name} » has a raster but is not in sites.csv: skipped")
            continue
        window = site_window(site, radius, grid, args.res)
        site["window"] = list(window)
        site["png"] = png_b64(read_heights(path, window, grid, args.res))
        shown.append(site)

    west, south, east, north = transform_bounds(
        WEB, "EPSG:4326", left, top - height * args.res,
        left + width * args.res, top)
    data = {
        "region": args.region,
        "radius_m": radius,
        "earth_curvature": earth_curvature,
        "grid": {"left": left, "top": top, "res": args.res,
                 "width": width, "height": height,
                 "bounds": [[south, west], [north, east]]},
        "sites": shown,
    }

    with open(TEMPLATE, encoding="utf-8") as handle:
        page = handle.read()
    # « </ » would close the <script> block early if a name carried one.
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = page.replace("__DATA__", payload)
    with open(LOGO, "rb") as handle:
        logo = base64.b64encode(handle.read()).decode("ascii")
    page = page.replace("__LOGO__", f"data:image/png;base64,{logo}")
    out = os.path.join("data", args.region, "output", "viewer_height.html")
    with open(out, "w", encoding="utf-8") as handle:
        handle.write(page)
    print(f"✅ {out} ({os.path.getsize(out) / 1e6:.1f} MB) — open it in a browser")


if __name__ == "__main__":
    main()
