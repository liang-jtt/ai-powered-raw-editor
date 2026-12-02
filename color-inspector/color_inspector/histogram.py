"""Histogram of rounded, weighted 8-bit sRGB codes in a measured rectangle."""

import numpy as np


def gray_histogram(rgb):
    channels = rgb.transpose(2, 0, 1)
    red, green, blue = channels
    gray = np.rint(0.2126 * red + 0.7152 * green + 0.0722 * blue).astype(np.uint8)
    bins = np.bincount(gray.ravel(), minlength=256)
    edges = (0, 51, 102, 153, 204, 256)
    dark, bright = np.percentile(gray, [0.5, 99.5])
    return {
        'gray_band_counts': {
            f'{lo}–{hi - 1}': int(bins[lo:hi].sum())
            for lo, hi in zip(edges, edges[1:])
        },
        'p0_5': float(dark),
        'p99_5': float(bright),
    }


def endpoint_counts(rgb):
    return {
        name: {'at_0': int(np.count_nonzero(channel == 0)),
               'at_255': int(np.count_nonzero(channel == 255))}
        for name, channel in zip(('red', 'green', 'blue'), rgb.transpose(2, 0, 1))
    }


def summarize_histogram(rgb):
    return {**gray_histogram(rgb), 'channel_endpoint_counts': endpoint_counts(rgb)}
