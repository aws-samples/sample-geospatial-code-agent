"""Pixel-level change detection between two dates of the same area.

Two approaches are provided:
 - `compute_change_composite`: weighted composite of the absolute change of NDVI, NDWI, NBR and BSI.
 - `imad_change_score`: iteratively reweighted multivariate alteration detection (iMAD),
   a statistical method using all bands at once.

Both return a 2D change score in [0, 1] (NaN outside valid data) that can be classified with
`classify_change` and summarized with `compute_change_statistics`.
The two inputs must be (band, y, x) arrays on the same grid, e.g. two `get_satellite_data` calls
for the same polygon (same MGRS cell) on different dates.
"""
import logging
from typing import Sequence

import numpy as np
import xarray as xr
from scipy.linalg import inv, sqrtm
from scipy.stats import chi2 as chi2_dist

from .index_analysis import compute_NDVI, compute_NDWI, compute_NBR, compute_BSI

logger = logging.getLogger(__name__)

# Fixed thresholds on the composite score
CHANGE_THRESHOLDS = {
    "no_change": 0.05,        # below: no meaningful change
    "low_change": 0.15,       # 5-15%: low change
    "moderate_change": 0.30,  # 15-30%: moderate change, above: high change
}

# Class values returned by `classify_change`
CHANGE_CLASSES = {1: "No change", 2: "Low change", 3: "Moderate change", 4: "High change"}
CHANGE_COLORS = {1: "#1a9850", 2: "#d9ef8b", 3: "#fc8d59", 4: "#d73027"}

# Weights of each index in the composite score
INDEX_WEIGHTS = {
    "NDVI": 0.35,  # vegetation loss, strongest signal for deforestation
    "BSI": 0.35,   # bare soil, strongest signal for construction/clearing
    "NDWI": 0.15,  # water changes
    "NBR": 0.15,   # burn / bare soil exposure
}

_INDEX_FUNCTIONS = {
    "NDVI": compute_NDVI, "NDWI": compute_NDWI, "NBR": compute_NBR, "BSI": compute_BSI,
}


def _available_indices(before: xr.DataArray, after: xr.DataArray, indices: Sequence[str] | None) -> list[str]:
    available = set(before.coords["band"].values) & set(after.coords["band"].values)
    from . import index_analysis
    needed = {name: set(getattr(index_analysis, name).bands) for name in _INDEX_FUNCTIONS}
    if indices is None:
        selected = [name for name in _INDEX_FUNCTIONS if needed[name] <= available]
    else:
        selected = [name.upper() for name in indices]
        for name in selected:
            if name not in _INDEX_FUNCTIONS:
                raise ValueError(f"Unknown index {name}. Must be one of {list(_INDEX_FUNCTIONS)}")
            if not needed[name] <= available:
                raise ValueError(f"{name} needs the bands {sorted(needed[name])}, available: {sorted(available)}")
    if not selected:
        raise ValueError(f"No index can be computed from the available bands: {sorted(available)}")
    return selected


def compute_change_composite(
        before: xr.DataArray,
        after: xr.DataArray,
        indices: Sequence[str] | None = None,
) -> np.ndarray:
    """Weighted composite change score between two dates, in [0, 1].

    For each index, the absolute difference between the two dates is computed; the differences are
    averaged with the weights `INDEX_WEIGHTS` (NDVI .35, BSI .35, NDWI .15, NBR .15, renormalized
    over the indices used) and clipped to [0, 1].

    Args:
        before: (band, y, x) array of the earlier date.
        after: (band, y, x) array of the later date, same grid as `before`.
        indices: indices to use among "NDVI", "NDWI", "NBR", "BSI". By default, all the indices
            whose bands (red, green, blue, nir, swir22) are in both arrays.

    Returns:
        np.ndarray (y, x) float32 composite score (NaN where the data is invalid).
    """
    if before.shape[1:] != after.shape[1:]:
        raise ValueError(f"before and after must have the same grid, got {before.shape} and {after.shape}")
    selected = _available_indices(before, after, indices)

    composite = np.zeros(before.shape[1:], dtype=np.float32)
    total_weight = 0.0
    for name in selected:
        fn = _INDEX_FUNCTIONS[name]
        delta = np.abs(fn(after).values - fn(before).values)
        weight = INDEX_WEIGHTS[name]
        composite += weight * delta
        total_weight += weight
    composite /= total_weight
    return np.clip(composite, 0.0, 1.0).astype(np.float32)


def classify_change(composite: np.ndarray, thresholds: dict | None = None) -> np.ndarray:
    """Classify a change score into severity levels.

    Args:
        composite: change score in [0, 1].
        thresholds: dict with `no_change`, `low_change`, `moderate_change`
            (default `CHANGE_THRESHOLDS`, or the output of `compute_adaptive_thresholds`).

    Returns:
        float32 array with the values of `CHANGE_CLASSES` (1 no, 2 low, 3 moderate, 4 high change)
        and NaN where `composite` is NaN.
    """
    t = thresholds or CHANGE_THRESHOLDS
    classified = np.ones(composite.shape, dtype=np.float32)
    classified[composite >= t["no_change"]] = 2
    classified[composite >= t["low_change"]] = 3
    classified[composite >= t["moderate_change"]] = 4
    classified[~np.isfinite(composite)] = np.nan
    return classified


def compute_adaptive_thresholds(composite: np.ndarray) -> dict:
    """Percentile-based thresholds calibrated on the actual change score of the AOI.

    No change below the 75th percentile, low up to the 90th, moderate up to the 97th, high above
    (percentiles of the pixels with a score > 0). Falls back to `CHANGE_THRESHOLDS` when the data
    has too few pixels or is too uniform.
    """
    valid = composite[np.isfinite(composite) & (composite > 0)]
    if len(valid) < 100:
        return dict(CHANGE_THRESHOLDS)
    p75, p90, p97 = (float(np.percentile(valid, p)) for p in (75, 90, 97))
    if p90 - p75 < 0.01:
        return dict(CHANGE_THRESHOLDS)
    if p97 - p90 < 0.01:
        p97 = p90 + 0.01
    return {"no_change": p75, "low_change": p90, "moderate_change": p97}


def compute_change_statistics(composite: np.ndarray, pixel_area_m2: float, adaptive: bool = False) -> dict:
    """Pixel counts, percentages and areas per change class.

    Args:
        composite: change score in [0, 1].
        pixel_area_m2: area of a pixel, see `get_pixel_area_m2`.
        adaptive: use percentile-based thresholds instead of the fixed ones.

    Returns:
        dict with `total_pixels`, `mean_change_score`, `max_change_score`, `thresholds` and, for each class
        of `CHANGE_CLASSES`, an entry `{label: {"pixels", "pct", "area_m2"}}` under `classes`.
    """
    valid = composite[np.isfinite(composite)]
    total = len(valid)
    thresholds = compute_adaptive_thresholds(composite) if adaptive else dict(CHANGE_THRESHOLDS)
    classes = {}
    classified = classify_change(valid, thresholds)
    for value, label in CHANGE_CLASSES.items():
        count = int(np.sum(classified == value))
        classes[label] = {
            "pixels": count,
            "pct": round(count / total * 100, 1) if total else 0.0,
            "area_m2": round(count * pixel_area_m2, 2),
        }
    return {
        "total_pixels": total,
        "mean_change_score": round(float(valid.mean()), 4) if total else 0.0,
        "max_change_score": round(float(valid.max()), 4) if total else 0.0,
        "thresholds": thresholds,
        "classes": classes,
    }


def imad(image1: np.ndarray, image2: np.ndarray, max_iter: int = 30, tol: float = 1e-3) -> tuple[np.ndarray, np.ndarray]:
    """Iteratively reweighted MAD (iMAD) on two co-registered multi-band images.

    Canonical correlation analysis finds the linear combinations of bands that are the most
    correlated between the two dates; the pixels far from this no-change background are the changes.
    Pixel weights are updated at each iteration until the correlations converge.

    Reference: Nielsen, A.A. (2007), IEEE Transactions on Image Processing 16(2), 463-478.

    Args:
        image1: (bands, H, W) array, date 1. Pixels with NaN or all zeros are ignored.
        image2: (bands, H, W) array, date 2.
        max_iter: maximum number of iterations.
        tol: convergence tolerance on the canonical correlations.

    Returns:
        (chi2_map, p_nochange): per-pixel chi-squared statistic and no-change probability, both (H, W).
        Ignored pixels have chi2 0 and p_nochange 1.
    """
    bands, h, w = image1.shape
    x = np.nan_to_num(image1.reshape(bands, -1).astype(np.float64))
    y = np.nan_to_num(image2.reshape(bands, -1).astype(np.float64))
    n_pixels = x.shape[1]

    valid = (np.abs(x).sum(axis=0) > 0) & (np.abs(y).sum(axis=0) > 0)
    chi2_pixels = np.zeros(n_pixels)
    p_nc = np.ones(n_pixels)
    if valid.sum() < bands * 2:
        logger.warning("iMAD: too few valid pixels (%d) for %d bands", valid.sum(), bands)
        return chi2_pixels.reshape(h, w), p_nc.reshape(h, w)

    weights = valid.astype(np.float64)
    rho_old = np.zeros(bands)
    for iteration in range(max_iter):
        w_sum = weights.sum()
        if w_sum == 0:
            break
        xc = x - (x * weights).sum(axis=1, keepdims=True) / w_sum
        yc = y - (y * weights).sum(axis=1, keepdims=True) / w_sum
        sw = np.sqrt(weights)
        xw, yw = xc * sw, yc * sw

        reg = 1e-6 * np.eye(bands)
        sigma_xx = (xw @ xw.T) / w_sum + reg
        sigma_yy = (yw @ yw.T) / w_sum + reg
        sigma_xy = (xw @ yw.T) / w_sum

        try:
            sxx_inv_sqrt = np.real(inv(sqrtm(sigma_xx)))
            syy_inv_sqrt = np.real(inv(sqrtm(sigma_yy)))
        except np.linalg.LinAlgError:
            logger.warning("iMAD: singular matrix at iteration %d", iteration)
            break

        U, rho, Vt = np.linalg.svd(sxx_inv_sqrt @ sigma_xy @ syy_inv_sqrt)
        a = sxx_inv_sqrt @ U
        b = syy_inv_sqrt @ Vt.T

        mad = a.T @ xc - b.T @ yc
        var_mad = np.maximum(2.0 * (1.0 - rho), 1e-10)
        chi2_pixels = np.sum(mad ** 2 / var_mad[:, None], axis=0)
        p_nc = 1.0 - chi2_dist.cdf(chi2_pixels, df=bands)
        weights = np.where(valid, p_nc, 0.0)

        delta = np.max(np.abs(rho - rho_old))
        rho_old = rho
        if delta < tol:
            break

    chi2_pixels = np.where(valid, chi2_pixels, 0.0)
    p_nc = np.where(valid, p_nc, 1.0)
    return chi2_pixels.reshape(h, w), p_nc.reshape(h, w)


def imad_change_score(
        before: xr.DataArray,
        after: xr.DataArray,
        bands: Sequence[str] | None = None,
        max_iter: int = 30,
        tol: float = 1e-3,
) -> np.ndarray:
    """Change score in [0, 1] from iMAD.

    The chi-squared statistic is divided by its 95th percentile and clipped to [0, 1], so only the
    most extreme changes reach 1. Pixels without valid data are NaN.

    Args:
        before: (band, y, x) array of the earlier date.
        after: (band, y, x) array of the later date, same grid as `before`.
        bands: bands to use (default: the bands common to both arrays).

    Returns:
        np.ndarray (y, x) float32 change score.
    """
    if before.shape[1:] != after.shape[1:]:
        raise ValueError(f"before and after must have the same grid, got {before.shape} and {after.shape}")
    if bands is None:
        common = set(before.coords["band"].values) & set(after.coords["band"].values)
        bands = [b for b in before.coords["band"].values if b in common]
    if len(bands) < 2:
        raise ValueError("iMAD needs at least 2 bands")
    img1 = before.sel(band=list(bands)).values.astype(np.float64)
    img2 = after.sel(band=list(bands)).values.astype(np.float64)
    nodata = ~np.isfinite(img1).all(axis=0) | ~np.isfinite(img2).all(axis=0)

    chi2_map, _ = imad(img1, img2, max_iter=max_iter, tol=tol)
    positive = chi2_map[chi2_map > 0]
    if len(positive) == 0:
        score = np.zeros(chi2_map.shape, dtype=np.float32)
    else:
        upper = np.percentile(positive, 95) or 1.0
        score = np.clip(chi2_map / upper, 0.0, 1.0).astype(np.float32)
    score[nodata] = np.nan
    return score
