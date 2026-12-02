"""Statistics on decoded 8-bit sRGB previews."""

import numpy as np


# Used for the reported area fraction only, never to threshold vector weights.
REPORT_CHROMA_8BIT = 8
CANCELLATION_EPS = 1e-12


def weighted_hue(rgb, hue_turns):
    channel_range = np.ptp(rgb, axis=2)
    ratio = float(np.mean(channel_range >= REPORT_CHROMA_8BIT))
    weights = channel_range.astype(np.float64) / 255
    total = weights.sum()
    angle = concentration = None
    if total > 0:
        radians = hue_turns * (2 * np.pi)
        x = np.sum(weights * np.cos(radians))
        y = np.sum(weights * np.sin(radians))
        concentration = min(1.0, float(np.hypot(x, y) / total))
        if concentration > CANCELLATION_EPS:
            angle = float(np.degrees(np.arctan2(y, x)) % 360)
            if angle == 360:  # Rounding a tiny negative angle after wrapping.
                angle = 0.0
    return dict(hsv_circular_mean_deg=angle, concentration=concentration, valid_pixel_ratio=ratio)


def lightness_stats(lab):
    low, middle, high = np.percentile(lab[:, :, 0], [5, 50, 95]).tolist()
    return dict(p05=low, p50=middle, p95=high, span=high-low)
