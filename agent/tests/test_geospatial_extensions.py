"""Offline tests of the geospatial library extensions: BSI, change detection, geometry helpers,
raster utilities, scene quality and environmental impact."""
import sys
import types

import numpy as np
import pytest
import rasterio
import xarray as xr
import rioxarray  # noqa: F401
from shapely.geometry import Polygon, MultiPolygon

from geospatial import (
    CHANGE_CLASSES, assess_scene_quality, bbox_around_point, classify_change, clip_to_polygon,
    compute_adaptive_thresholds, compute_BSI, compute_change_composite, compute_change_statistics,
    compute_NDVI, estimate_environmental_impact, geojson_to_bbox_coordinates, get_aoi_polygon,
    get_pixel_area_m2, get_place_boundary, haversine_distance, imad_change_score, polygon_area_km2,
    save_cog,
)
from geospatial import geometry, quality
from geospatial.change_detection import imad
from geospatial.quality import scl_bad_pixel_pct


def raster(size=20, **bands):
    """Georeferenced (band, y, x) array in UTM 30N, 10 m pixels."""
    names = list(bands)
    values = np.stack([np.broadcast_to(np.asarray(bands[n], dtype=float), (size, size)) for n in names])
    x = 500000 + 10 * np.arange(size)
    y = 5700000 - 10 * np.arange(size)
    da = xr.DataArray(values, dims=("band", "y", "x"), coords={"band": names, "y": y, "x": x})
    return da.rio.write_crs("EPSG:32630")


ALL = dict(blue=0.05, green=0.08, red=0.06, nir=0.4, swir22=0.15)


def test_bsi_and_class_areas():
    data = raster(**{**ALL, "red": 0.3, "swir22": 0.4, "nir": 0.2, "blue": 0.05})
    bsi = compute_BSI(data)
    assert bsi.values[0, 0] == pytest.approx((0.7 - 0.25) / (0.7 + 0.25))
    areas = bsi.get_class_areas(get_pixel_area_m2(data))
    assert areas == {"Bare Soil/Built-up": 400 * 100}
    ndvi = compute_NDVI(raster(**ALL))
    assert sum(ndvi.get_class_areas(100.0).values()) == 400 * 100


def test_change_composite_detects_cleared_patch():
    before = raster(**ALL)
    after = raster(**ALL).copy(deep=True)
    # a 5x5 patch is cleared: vegetation lost, bare soil
    after.loc[dict(band="nir", y=after.y[:5], x=after.x[:5])] = 0.15
    after.loc[dict(band="red", y=after.y[:5], x=after.x[:5])] = 0.25
    after.loc[dict(band="swir22", y=after.y[:5], x=after.x[:5])] = 0.35

    composite = compute_change_composite(before, after)
    assert composite.shape == (20, 20)
    assert composite[:5, :5].min() > 0.3
    assert composite[10:, 10:].max() == pytest.approx(0.0)

    classes = classify_change(composite)
    assert set(np.unique(classes)) == {1.0, 4.0}
    stats = compute_change_statistics(composite, get_pixel_area_m2(before))
    assert stats["classes"][CHANGE_CLASSES[4]]["pixels"] == 25
    assert stats["classes"][CHANGE_CLASSES[4]]["area_m2"] == 2500
    assert stats["classes"][CHANGE_CLASSES[1]]["pct"] == pytest.approx(93.8, abs=0.1)
    assert sum(c["pixels"] for c in stats["classes"].values()) == stats["total_pixels"] == 400


def test_change_composite_index_selection_and_errors():
    before, after = raster(red=0.1, nir=0.5), raster(red=0.3, nir=0.3)
    assert compute_change_composite(before, after).max() > 0  # only NDVI available
    with pytest.raises(ValueError, match="needs the bands"):
        compute_change_composite(before, after, indices=["NBR"])
    with pytest.raises(ValueError, match="Unknown index"):
        compute_change_composite(before, after, indices=["FOO"])
    with pytest.raises(ValueError, match="No index"):
        compute_change_composite(raster(green=1.0), raster(green=1.0))


def test_adaptive_thresholds_fallback_and_nan_handling():
    assert compute_adaptive_thresholds(np.zeros((5, 5))) == {"no_change": 0.05, "low_change": 0.15, "moderate_change": 0.30}
    rng = np.random.default_rng(0)
    t = compute_adaptive_thresholds(rng.random((100, 100)).astype(np.float32))
    assert t["no_change"] < t["low_change"] < t["moderate_change"]
    c = np.array([[0.0, np.nan, 0.5]])
    assert np.isnan(classify_change(c)[0, 1])


def test_imad_flags_changed_pixels():
    rng = np.random.default_rng(1)
    base = rng.random((4, 60, 60)) + 0.5
    img1 = base
    img2 = base * 1.1 + rng.normal(0, 0.01, base.shape)
    img2[:, :6, :6] += 3.0  # changed block
    chi2_map, p_nc = imad(img1, img2)
    assert chi2_map[:6, :6].mean() > 5 * chi2_map[10:, 10:].mean()
    assert p_nc[:6, :6].mean() < 0.01

    names = ["blue", "green", "red", "nir"]
    before = raster(size=60, **{n: img1[i] for i, n in enumerate(names)})
    after = raster(size=60, **{n: img2[i] for i, n in enumerate(names)})
    after.values[0, 0, 0] = np.nan
    score = imad_change_score(before, after)
    assert np.isnan(score[0, 0])
    assert np.nanmin(score) >= 0 and np.nanmax(score) <= 1
    assert np.nanmean(score[:6, 1:6]) > 0.9
    with pytest.raises(ValueError, match="at least 2"):
        imad_change_score(before, after, bands=["red"])


def test_pixel_area_clip_and_save_cog(tmp_path):
    data = raster(**ALL)
    assert get_pixel_area_m2(data) == 100
    geographic = xr.DataArray(np.zeros((2, 2)), dims=("y", "x"), coords={"y": [60.0, 59.99], "x": [10.0, 10.01]}).rio.write_crs("EPSG:4326")
    assert get_pixel_area_m2(geographic) == pytest.approx(0.01 * 0.01 * 111320 ** 2 * np.cos(np.radians(59.995)), rel=1e-3)

    lon, lat = 0.0, 0.0
    ring = bbox_around_point(lon, lat, 1000)
    assert polygon_area_km2(ring) == pytest.approx(4.0, rel=0.01)

    out = save_cog(np.arange(400, dtype=np.float32).reshape(20, 20), data, tmp_path / "out.tif")
    with rasterio.open(out) as src:
        assert src.crs.to_epsg() == 32630
        assert src.transform.a == 10 and src.shape == (20, 20)
        assert src.read(1)[1, 1] == 21
        assert src.profile["driver"] == "GTiff" and src.tags(ns="IMAGE_STRUCTURE").get("LAYOUT") == "COG"
    with pytest.raises(ValueError, match="shape"):
        save_cog(np.zeros((3, 3)), data, tmp_path / "bad.tif")


def test_clip_to_polygon_masks_outside():
    import pyproj
    to_ll = pyproj.Transformer.from_crs(32630, 4326, always_xy=True)
    data = raster(**ALL)
    x0, y0 = float(data.x[2]), float(data.y[2])
    x1, y1 = float(data.x[10]), float(data.y[10])
    ring = [list(to_ll.transform(*p)) for p in [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]]
    clipped = clip_to_polygon(data, ring)
    assert clipped.shape == data.shape
    assert np.isnan(clipped.values[0, 0, 0]) and np.isfinite(clipped.values[0, 5, 5])


def test_geometry_helpers():
    assert haversine_distance(0, 0, 0, 1) == pytest.approx(111.19, rel=1e-3)
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [1, 2]}},
        {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": [3, 5]}},
    ]}
    assert geojson_to_bbox_coordinates(fc)[0] == [1, 2] and geojson_to_bbox_coordinates(fc)[2] == [3, 5]
    poly = {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 1], [0, 0]]]}
    assert geojson_to_bbox_coordinates(poly)[2] == [2, 1]
    assert geojson_to_bbox_coordinates('{"type": "Feature", "geometry": ' + __import__("json").dumps(poly) + '}')[0] == [0, 0]


def fake_osmnx(monkeypatch, geom):
    import geopandas as gpd

    def geocode_to_gdf(name):
        if geom is None:
            raise ValueError("not found")
        return gpd.GeoDataFrame(geometry=[geom], crs="EPSG:4326")
    monkeypatch.setitem(sys.modules, "osmnx", types.SimpleNamespace(geocode_to_gdf=geocode_to_gdf))


def square(lon, lat, half):
    return Polygon([(lon - half, lat - half), (lon + half, lat - half), (lon + half, lat + half), (lon - half, lat + half)])


def test_place_boundary_and_aoi_polygon(monkeypatch):
    small = square(10, 50, 0.01)
    fake_osmnx(monkeypatch, MultiPolygon([small, square(11, 50, 0.001)]))
    ring = get_place_boundary("park")
    assert ring[0] == ring[-1] and Polygon(ring).area == pytest.approx(small.area)
    aoi = get_aoi_polygon("park")
    assert aoi["source"] == "osm_boundary" and 3 < aoi["area_km2"] < 6

    # too big -> square around the reference point
    fake_osmnx(monkeypatch, square(10, 50, 1.0))
    aoi = get_aoi_polygon("country", max_area_km2=100, reference_point=(50.0, 10.0), fallback_distance_m=1000)
    assert aoi["source"] == "point_bbox" and aoi["area_km2"] == pytest.approx(4.0, rel=0.01)

    # only a point in OSM / not found -> geocode
    fake_osmnx(monkeypatch, None)
    assert get_place_boundary("nowhere") is None
    monkeypatch.setattr("geospatial.satellite_data.geocode", lambda name: None)
    with pytest.raises(ValueError, match="Could not locate"):
        get_aoi_polygon("nowhere")
    monkeypatch.setattr("geospatial.satellite_data.geocode", lambda name: (45.0, 9.0))
    assert get_aoi_polygon("somewhere")["center"] == (45.0, 9.0)


def test_scl_quality(monkeypatch):
    import pyproj
    scl = raster(size=10, scl=4.0)
    scl.values[0, :5, :] = 9  # upper half cloudy
    to_ll = pyproj.Transformer.from_crs(32630, 4326, always_xy=True)
    x0, x1, y0, y1 = float(scl.x[0]), float(scl.x[-1]), float(scl.y[-1]), float(scl.y[0])
    ring = [list(to_ll.transform(*p)) for p in [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]]
    assert scl_bad_pixel_pct(scl, ring) == pytest.approx(50, abs=15)  # edge pixels are approximate
    scl.values[0] = 4.0
    assert scl_bad_pixel_pct(scl, ring) == 0

    monkeypatch.setattr(quality, "fetch_scene_bands", lambda *a, **k: scl)
    result = assess_scene_quality({}, ring, max_bad_pct=10)
    assert result == {"bad_pct": 0.0, "good_pct": 100.0, "is_valid": True}


def test_environmental_impact():
    assert estimate_environmental_impact(1_000_000, "nbr")["burn_co2_kg"] == 15000
    assert estimate_environmental_impact(1e6, "NDVI")["vegetation_co2_kg"] == 2500
    assert estimate_environmental_impact(1e6, "NDWI")["water_volume_m3"] == 1000
    assert "vegetation_co2_kg" in estimate_environmental_impact(1e6, "CHANGE_DETECTION")
    with pytest.raises(ValueError):
        estimate_environmental_impact(1e6, "XYZ")
    with pytest.raises(ValueError):
        estimate_environmental_impact(0, "NDVI")


# --- Multi-period retrieval, sandbox-friendliness ----------------------------

def test_month_periods_and_series(monkeypatch):
    from datetime import date
    from geospatial import get_satellite_data_series, month_periods, satellite_data
    periods = month_periods(2, [2023, 2024])
    assert periods == [(date(2023, 2, 1), date(2023, 2, 28)), (date(2024, 2, 1), date(2024, 2, 29))]

    def fake(satellite_name, bands, polygon_coordinates, start_date, end_date, max_cloud):
        if start_date.year == 2024:
            raise ValueError("No scenes found matching these criteria.")
        return {"date": "2023-02-10", "data": None}
    monkeypatch.setattr(satellite_data, "get_satellite_data", fake)
    series = get_satellite_data_series("sentinel", ["red", "nir"], [], periods)
    assert series[0]["period"] == periods[0] and series[0]["date"] == "2023-02-10"
    assert series[1] == {"period": periods[1], "error": "No scenes found matching these criteria."}


def test_get_satellite_data_has_date_and_no_time_dimension(stac_searches):
    from datetime import date
    from offline_env import AOI_COORDINATES
    from geospatial import get_satellite_data
    result = get_satellite_data("sentinel", ["red", "nir"], AOI_COORDINATES, start_date=date(2024, 6, 1), end_date=date(2024, 6, 30))
    assert "time" not in result["data"].dims
    assert result["date"].startswith("2024-06")
    assert compute_NDVI(result["data"]).get_statistics()["count"] > 0


def test_get_bands_accepts_single_time_step():
    from geospatial.data_manipulation import get_bands
    data = raster(red=0.1, nir=0.4).expand_dims(time=[np.datetime64("2024-06-01")])
    assert get_bands(data, ["red"])["red"].shape == (20, 20)
    two = xr.concat([data, data.assign_coords(time=[np.datetime64("2024-07-01")])], dim="time")
    with pytest.raises(ValueError, match="single date"):
        get_bands(two, ["red"])


def test_summary_and_empty_statistics():
    ndvi = compute_NDVI(raster(red=0.1, nir=0.5))
    summary = ndvi.summary(pixel_area_m2=100)
    assert summary["mean"] == pytest.approx(2 / 3, abs=1e-3)
    assert {"percentile_5", "percentile_95", "class_percentages", "class_areas_m2"} <= summary.keys()
    empty = compute_NDVI(raster(red=np.nan, nir=np.nan)).get_statistics()
    assert "percentile_95" in empty


def test_documented_workflow_runs_in_the_sandbox():
    """The code pattern suggested to the agent (series + summary + dict.update) runs in the restricted interpreter."""
    from smolagents.local_python_executor import LocalPythonExecutor
    from geospatial import get_satellite_data_series

    def fake_series(*args, **kwargs):
        return [{"period": 1, "date": "2023-08-21", "data": raster(red=0.1, nir=0.5)}, {"period": 2, "error": "No scenes"}]

    executor = LocalPythonExecutor(additional_authorized_imports=["numpy"])
    executor.send_tools({})
    executor.send_variables({})
    executor.static_tools.update({"get_satellite_data_series": fake_series, "compute_NDVI": compute_NDVI})
    code = """
rows = []
for item in get_satellite_data_series("sentinel", ["red", "nir"], [], []):
    row = {"date": item.get("date")}
    if "error" in item:
        row["error"] = item["error"]
    else:
        row.update(compute_NDVI(item["data"]).summary())
    rows.append(row)
result = [r["date"] for r in rows], rows[0]["mean"], rows[1]["error"]
result
"""
    output = executor(code).output
    assert output[2] == "No scenes" and round(output[1], 3) == 0.667
