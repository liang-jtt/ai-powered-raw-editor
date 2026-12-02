"""Dark-channel transmission estimate in linearized preview RGB."""

import math

import numpy as np
from scipy.ndimage import minimum_filter, uniform_filter


ALGORITHM = "dcp-guided-v1"


def estimate(pixels):
    height, width = pixels.shape[:2]
    scale = max(width, height) / 1600
    patch = 2 * max(1, round(7 * scale)) + 1
    radius = max(1, round(24 * scale))
    config = dict(patch_size=patch, guide_radius=radius, guide_epsilon=0.001,
                  airlight_candidate_fraction=0.001, strength=0.95)
    codes = np.arange(256, dtype=np.float32) / 255
    linear = np.where(codes <= 0.04045, codes / 12.92, ((codes + 0.055) / 1.055)**2.4)
    rgb = linear[pixels]
    dark = minimum_filter(rgb.min(axis=2), size=patch, mode="nearest")
    count = max(1, math.ceil(dark.size * config["airlight_candidate_fraction"]))
    cutoff = np.partition(dark.ravel(), dark.size - count)[dark.size - count]
    # Include ties at the cutoff, then choose the brightest candidate deterministically.
    brightness = rgb.sum(axis=2)
    brightness[dark < cutoff] = -1
    ambient = rgb.reshape(-1, 3)[brightness.argmax()]
    if ambient.min() <= 1e-6:
        raise ValueError("airlight estimate has a near-zero channel")
    normalized = (rgb / ambient).min(axis=2)
    coarse = 1 - config["strength"] * minimum_filter(normalized, size=patch, mode="nearest")
    guide = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)

    def mean(channel):
        return uniform_filter(channel, size=2 * radius + 1, mode="nearest")

    mean_i, mean_t = mean(guide), mean(coarse)
    variance = np.maximum(mean(guide * guide) - mean_i * mean_i, 0)
    slope = (mean(guide * coarse) - mean_i * mean_t) / (variance + config["guide_epsilon"])
    transmission = np.clip(mean(slope) * guide + mean(mean_t - slope * mean_i), 0, 1)
    if not np.isfinite(transmission).all():
        raise ValueError("non-finite transmission estimate")
    return transmission, ambient.tolist(), config
