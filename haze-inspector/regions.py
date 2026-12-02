"""Rectangle queries in oriented preview pixel coordinates."""

import numpy as np


def percentiles(values):
    return dict(zip(("p10", "p50", "p90"), np.percentile(values, (10, 50, 90)).tolist()))


def query_regions(transmission, rectangles):
    if not isinstance(rectangles, list):
        raise ValueError("regions must be a list")
    height, width = transmission.shape
    results = []
    for region in rectangles:
        try:
            if not isinstance(region, dict):
                raise ValueError("expected a rectangle")
            x, y, w, h = (region.get(k) for k in ("x", "y", "width", "height"))
            if any(type(v) is not int for v in (x, y, w, h)):
                raise ValueError("rectangle coordinates must be integers")
            if min(x, y) < 0 or min(w, h) <= 0 or x+w > width or y+h > height:
                raise ValueError("rectangle outside analysis image")
            values = transmission[y:y+h, x:x+w]
            results.append(dict(region=region, ok=True, pixel_count=values.size,
                                transmission=percentiles(values)))
        except ValueError as error:
            results.append(dict(region=region, ok=False, error=str(error)))
    return results
