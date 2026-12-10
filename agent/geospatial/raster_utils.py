import math
from pathlib import Path
from typing import Union

import numpy as np
import xarray as xr
import rioxarray  # noqa: F401  (registers the .rio accessor)
from shapely.geometry import Polygon


def get_pixel_area_m2(data: xr.DataArray) -> float:
    """Area of a single pixel of the given raster, in square meters.

    Works with projected rasters (e.g. the UTM rasters returned by
    `get_satellite_data`) and with geographic (lon/lat) rasters.

    Args:
        data: xr.DataArray with `x`/`y` dimensions and a CRS (rioxarray).

    Returns:
        float: pixel area in m2.
    """
    res_x, res_y = data.rio.resolution()
    if data.rio.crs is not None and data.rio.crs.is_geographic:
        mean_lat = float(data.y.mean())
        meters_per_degree = 111_320.0
        return abs(res_x) * meters_per_degree * math.cos(math.radians(mean_lat)) * abs(res_y) * meters_per_degree
    return abs(res_x * res_y)


def clip_to_polygon(data: xr.DataArray, polygon_coordinates: list[list[float]]) -> xr.DataArray:
    """Set to NaN the pixels outside a polygon, keeping the array shape.

    Args:
        data: xr.DataArray with a CRS (rioxarray).
        polygon_coordinates: [[lon, lat], ...] closed ring in EPSG:4326.

    Returns:
        xr.DataArray: same extent as `data`, NaN outside the polygon.
    """
    return data.rio.clip(geometries=[Polygon(polygon_coordinates)], crs="EPSG:4326", drop=False)


def save_cog(
        array: np.ndarray,
        reference: xr.DataArray,
        path: Union[str, Path],
        nodata: float = np.nan,
) -> Union[str, Path]:
    """Save a 2D array as a Cloud Optimized GeoTIFF (COG), georeferenced like `reference`.

    Use it to export results (e.g. a change score or a computed index) so they
    can be opened in GIS software or served by a tile server such as TiTiler.

    Args:
        array: 2D array (y, x) with the same shape as the spatial dims of `reference`.
        reference: xr.DataArray (y, x) or (band, y, x), e.g. the output of `get_satellite_data`.
        path: output .tif path.
        nodata: value to be flagged as nodata (default NaN).

    Returns:
        The output path.
    """
    ref = reference.isel(band=0, drop=True) if 'band' in reference.dims else reference
    array = np.asarray(array)
    if array.shape != (ref.sizes['y'], ref.sizes['x']):
        raise ValueError(f"Array shape {array.shape} does not match the reference raster {(ref.sizes['y'], ref.sizes['x'])}")
    da = xr.DataArray(array.astype(np.float32), dims=('y', 'x'), coords={'y': ref.y.values, 'x': ref.x.values})
    da = da.rio.write_crs(ref.rio.crs).rio.write_nodata(nodata)
    da.rio.to_raster(path, driver="COG")
    return path
