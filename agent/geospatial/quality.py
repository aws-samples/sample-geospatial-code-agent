from typing import Any

import numpy as np
import xarray as xr
import geopandas as gpd
from rasterio.features import geometry_mask
from shapely.geometry import Polygon

from .satellite_data import fetch_scene_bands

# Sentinel-2 Scene Classification Layer (SCL) values considered unusable:
# 0 no data, 1 saturated/defective, 3 cloud shadows, 8-9 cloud medium/high probability,
# 10 thin cirrus, 11 snow/ice.
SCL_BAD_VALUES = (0, 1, 3, 8, 9, 10, 11)


def scl_bad_pixel_pct(scl: xr.DataArray, polygon_coordinates: list[list[float]]) -> float:
    """Percentage of unusable pixels inside the polygon, from a Sentinel-2 SCL raster.

    Pixels without data (NaN or SCL 0), clouds, shadows, cirrus, snow and saturated pixels count as bad.

    Args:
        scl: (y, x) or (band, y, x) xr.DataArray of the 'scl' band with CRS (rioxarray).
        polygon_coordinates: AOI as [[lon, lat], ...].

    Returns:
        float: bad pixels as a percentage (0-100) of the pixels inside the polygon.
    """
    if 'band' in scl.dims:
        scl = scl.isel(band=0, drop=True)
    polygon = gpd.GeoDataFrame(geometry=[Polygon(polygon_coordinates)], crs="EPSG:4326").to_crs(scl.rio.crs)
    inside = geometry_mask(polygon.geometry, out_shape=scl.shape, transform=scl.rio.transform(), invert=True)
    if not inside.any():
        return 100.0
    values = scl.values
    bad = ~np.isfinite(values) | np.isin(values, SCL_BAD_VALUES)
    return float(bad[inside].sum() / inside.sum() * 100)


def assess_scene_quality(
        scene_dict: dict[str, Any],
        polygon_coordinates: list[list[float]],
        max_bad_pct: float = 30.0,
) -> dict[str, Any]:
    """Check how much of the AOI is usable in a Sentinel-2 scene (clouds, shadows, no data...).

    The scene-level `eo:cloud_cover` of `get_satellite_data` refers to the whole tile, which can be
    much cloudier or clearer than the AOI. This function loads the SCL band for the AOI only.

    Args:
        scene_dict: STAC item dictionary, e.g. `get_satellite_data(...)['scene']`.
        polygon_coordinates: AOI as [[lon, lat], ...].
        max_bad_pct: maximum acceptable percentage of bad pixels in the AOI.

    Returns:
        dict with `bad_pct`, `good_pct` and `is_valid` (bad_pct <= max_bad_pct).
    """
    scl = fetch_scene_bands('sentinel', scene_dict, polygon_coordinates, ['scl'])
    bad_pct = scl_bad_pixel_pct(scl, polygon_coordinates)
    return {"bad_pct": bad_pct, "good_pct": 100 - bad_pct, "is_valid": bad_pct <= max_bad_pct}
