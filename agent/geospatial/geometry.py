"""Helpers to build the area of interest (AOI) polygon used by the satellite data functions.

All polygons are closed rings of [longitude, latitude] pairs in EPSG:4326.
"""
import json
import math
from typing import Any

import geopandas as gpd
from shapely.geometry import Polygon, MultiPolygon, shape

EARTH_RADIUS_M = 6378137.0


def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers between two points given in decimal degrees."""
    lat1, lon1, lat2, lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


def polygon_area_km2(polygon_coordinates: list[list[float]]) -> float:
    """Area in km2 of a [lon, lat] polygon (computed in the local UTM projection)."""
    gdf = gpd.GeoDataFrame(geometry=[Polygon(polygon_coordinates)], crs="EPSG:4326")
    return float(gdf.to_crs(gdf.estimate_utm_crs()).area.iloc[0] / 1e6)


def bbox_around_point(lon: float, lat: float, distance_m: float = 2000) -> list[list[float]]:
    """Square AOI centered on a point, extending `distance_m` meters in each direction.

    Returns:
        Closed ring [[lon, lat], ...] ready to be used as `polygon_coordinates`.
    """
    lat_offset = math.degrees(distance_m / EARTH_RADIUS_M)
    lon_offset = math.degrees(distance_m / (EARTH_RADIUS_M * math.cos(math.radians(lat))))
    west, east = lon - lon_offset, lon + lon_offset
    south, north = lat - lat_offset, lat + lat_offset
    return [[west, south], [west, north], [east, north], [east, south], [west, south]]


def geojson_to_bbox_coordinates(geojson: str | dict[str, Any]) -> list[list[float]]:
    """Bounding-box AOI of any GeoJSON (geometry, Feature or FeatureCollection, dict or string).

    Returns:
        Closed ring [[lon, lat], ...] ready to be used as `polygon_coordinates`.
    """
    if isinstance(geojson, str):
        geojson = json.loads(geojson)
    geo_type = geojson.get("type")
    if geo_type == "FeatureCollection":
        gdf = gpd.GeoDataFrame.from_features(geojson["features"], crs="EPSG:4326")
        west, south, east, north = gdf.total_bounds
    elif geo_type == "Feature":
        west, south, east, north = shape(geojson["geometry"]).bounds
    else:
        west, south, east, north = shape(geojson).bounds
    return [[west, south], [west, north], [east, north], [east, south], [west, south]]


def get_place_boundary(location_name: str, simplify_tolerance: float = 1e-4) -> list[list[float]] | None:
    """Administrative boundary of a named place from OpenStreetMap (via OSMnx).

    Use it for places with a real extent (parks, neighborhoods, cities, lakes), where a
    point from `geocode` is not enough. Needs internet access to the OSM Nominatim service.

    Args:
        location_name: place name, as specific as possible (e.g. "Hyde Park, London").
        simplify_tolerance: tolerance in degrees to simplify the boundary (0 disables it).

    Returns:
        Exterior ring [[lon, lat], ...] of the boundary (the largest polygon for multi-part places),
        or None if OSM only has a point for the place or it was not found.
    """
    import osmnx as ox

    try:
        gdf = ox.geocode_to_gdf(location_name)
    except Exception:
        return None
    if gdf is None or gdf.empty:
        return None

    geom = gdf.geometry.iloc[0]
    if isinstance(geom, MultiPolygon):
        geom = max(geom.geoms, key=lambda g: g.area)
    if not isinstance(geom, Polygon):
        return None
    if simplify_tolerance:
        geom = geom.simplify(simplify_tolerance, preserve_topology=True)
    return [[float(x), float(y)] for x, y in geom.exterior.coords]


def get_aoi_polygon(
        location_name: str,
        max_area_km2: float = 100,
        fallback_distance_m: float = 2000,
        reference_point: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """Build the AOI polygon for a named place.

    Uses the OSM boundary when available and not larger than `max_area_km2`; otherwise
    falls back to a square around the place point (`geocode`, or `reference_point`).

    Args:
        location_name: place name.
        max_area_km2: boundaries bigger than this are replaced by the fallback square,
            to keep downloads and processing small.
        fallback_distance_m: half-side of the fallback square.
        reference_point: optional (lat, lon) to use instead of geocoding the name.

    Returns:
        dict with `coordinates` (closed [lon, lat] ring), `source` ("osm_boundary" or "point_bbox"),
        `area_km2` and `center` (lat, lon) for the fallback.

    Raises:
        ValueError: if the place can't be located.
    """
    boundary = get_place_boundary(location_name)
    if boundary is not None:
        area = polygon_area_km2(boundary)
        if area <= max_area_km2:
            return {"coordinates": boundary, "source": "osm_boundary", "area_km2": area, "center": None}

    point = reference_point
    if point is None:
        from .satellite_data import geocode
        point = geocode(location_name)
    if point is None:
        raise ValueError(f"Could not locate '{location_name}'.")
    lat, lon = point
    coordinates = bbox_around_point(lon, lat, fallback_distance_m)
    return {"coordinates": coordinates, "source": "point_bbox",
            "area_km2": polygon_area_km2(coordinates), "center": (lat, lon)}
