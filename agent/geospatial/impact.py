"""Rough environmental impact estimates from affected areas."""

# Per-m2 factors. They are coarse rule-of-thumb values for communication purposes only.
IMPACT_FACTORS = {
    # kg CO2 sequestered per m2 per year by vegetation
    "NDVI": {"vegetation_co2_kg_per_m2": 0.0025},
    # kg CO2 released per m2 of burned vegetation
    "NBR": {"burn_co2_kg_per_m2": 0.015},
    # m3 of water per m2 (1 mm depth)
    "NDWI": {"water_m3_per_m2": 0.001},
    # areas flagged as changed are assumed to have lost vegetation
    "CHANGE_DETECTION": {"vegetation_co2_kg_per_m2": 0.0025},
}


def estimate_environmental_impact(affected_area_m2: float, index_type: str) -> dict:
    """Estimate the environmental impact of an affected area.

    Args:
        affected_area_m2: affected area in square meters (e.g. from `ComputedIndex.get_class_areas`).
        index_type: "NDVI" (CO2 sequestration lost, kg/year), "NBR" (CO2 emitted by burning, kg),
            "NDWI" (water volume, m3) or "CHANGE_DETECTION" (vegetation loss in changed areas).

    Returns:
        dict with `index_type`, `affected_area_m2`, `affected_area_km2` and the relevant metrics
        (`vegetation_co2_kg`, `burn_co2_kg` or `water_volume_m3`). The values are rough estimates.
    """
    index_type = index_type.upper()
    if index_type not in IMPACT_FACTORS:
        raise ValueError(f"Invalid index_type: {index_type}. Must be one of {sorted(IMPACT_FACTORS)}")
    if affected_area_m2 <= 0:
        raise ValueError(f"Invalid affected_area_m2: {affected_area_m2}. Must be positive")

    factors = IMPACT_FACTORS[index_type]
    result = {
        "index_type": index_type,
        "affected_area_m2": round(float(affected_area_m2), 2),
        "affected_area_km2": round(float(affected_area_m2) / 1e6, 4),
    }
    if "vegetation_co2_kg_per_m2" in factors:
        result["vegetation_co2_kg"] = round(affected_area_m2 * factors["vegetation_co2_kg_per_m2"], 2)
    if "burn_co2_kg_per_m2" in factors:
        result["burn_co2_kg"] = round(affected_area_m2 * factors["burn_co2_kg_per_m2"], 2)
    if "water_m3_per_m2" in factors:
        result["water_volume_m3"] = round(affected_area_m2 * factors["water_m3_per_m2"], 2)
    return result
