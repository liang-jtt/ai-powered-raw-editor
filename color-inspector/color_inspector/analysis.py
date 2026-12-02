"""Color measurements. Ratios describe rendered pixels, not RAW sensor data."""


import hashlib

import numpy as np
from skimage.color import deltaE_ciede2000, rgb2hsv, rgb2lab

from .histogram import endpoint_counts, gray_histogram, summarize_histogram
from .preview import read_preview as _read
from .polar_stats import lightness_stats, weighted_hue


def _crop(pixels, region):
    height, width = pixels.shape[:2]
    if region is None:
        region = {'x': 0, 'y': 0, 'width': width, 'height': height}
    if not isinstance(region, dict) or set(region) != {'x', 'y', 'width', 'height'}:
        raise ValueError('region must contain exactly x, y, width, height')
    if any(type(value) is not int for value in region.values()):
        raise ValueError('region coordinates must be integers')
    x, y, w, h = (region[key] for key in ('x', 'y', 'width', 'height'))
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > width or y + h > height:
        raise ValueError('region must be non-empty and within the oriented image bounds')
    return pixels[y:y + h, x:x + w], dict(region)


def _lab_stats(lab):
    return {'lab_mean': lab.mean(axis=(0, 1)).tolist(), 'lab_std': lab.std(axis=(0, 1)).tolist()}


def _saturation(hsv):
    saturation = hsv[:, :, 1]
    return {'hsv_saturation_mean': float(saturation.mean()),
            'hsv_saturation_p95': float(np.percentile(saturation, 95))}


def _endpoint_ratios(rgb):
    low, high = rgb == 0, rgb == 255
    return {
        'any_channel_at_min_ratio': float(np.any(low, axis=2).mean()),
        'any_channel_at_max_ratio': float(np.any(high, axis=2).mean()),
        'all_channels_at_min_ratio': float(np.all(low, axis=2).mean()),
        'all_channels_at_max_ratio': float(np.all(high, axis=2).mean()),
    }


def _summarize(pixels, metadata, region):
    selected, bounds = _crop(pixels, region)
    histogram = summarize_histogram(selected)
    endpoints = _endpoint_ratios(selected)
    lab = rgb2lab(selected)
    hsv = rgb2hsv(selected)
    report = {
        'schema_version': '1.0',
        **metadata,
        'image_size': {'width': pixels.shape[1], 'height': pixels.shape[0]},
        'region': bounds,
        'histogram_summary': histogram,
        'pixel_count': int(selected.shape[0] * selected.shape[1]),
        **_lab_stats(lab),
        'lightness_percentiles': dict(zip(
            ['p05', 'p50', 'p95'], np.percentile(lab[:, :, 0], [5, 50, 95]).tolist(),
        )),
        **_saturation(hsv),
        'channel_endpoints': endpoints,
        'limitations': [
            'Measurements only: no aesthetic score or automatic pass/fail.',
            'A region is not automatically identified as skin or a neutral surface.',
            'Output channel endpoints do not establish RAW clipping or incorrect exposure.',
            'Untagged images are assumed sRGB; other encodings must be converted first.',
        ],
    }
    if region is None:
        report['weighted_hue'] = weighted_hue(selected, hsv[:, :, 0])
        # Average encoded sRGB channels before conversion; keep fractional means.
        mean_rgb = selected.mean(axis=(0, 1)) / 255
        h, s, v = rgb2hsv(mean_rgb)
        report['mean_rgb_hsv'] = dict(hue_deg=float(h * 360) % 360 if s > 0 else None,
                                      saturation=float(s), value=float(v))
    return report, lab


def analyze_image(image_path, region=None):
    """Analyze a rendered preview, optionally within a pixel rectangle."""
    pixels, metadata = _read(image_path)
    report, _ = _summarize(pixels, metadata, region)
    if region is None:
        report['image_sha256'] = hashlib.sha256(pixels.tobytes()).hexdigest()
    return report


def query_regions(image_path, image_sha256, image_size, regions):
    pixels, _ = _read(image_path)
    height, width = pixels.shape[:2]
    if image_size != {'width': width, 'height': height} or hashlib.sha256(pixels.tobytes()).hexdigest() != image_sha256:
        raise ValueError('preview differs from the global color measurement')
    if not isinstance(regions, list) or not regions:
        raise ValueError('expected one or more rectangles')
    rows = []
    for region in regions:
        try:
            if not isinstance(region, dict):
                raise ValueError('expected a rectangle')
            crop, bounds = _crop(pixels, {k: region.get(k) for k in ('x', 'y', 'width', 'height')})
            select = region.get('select')
            if not isinstance(select, list) or not select or not all(
                k in ('lab', 'hue', 'lightness', 'saturation', 'gray_histogram', 'channel_endpoints') for k in select
            ):
                raise ValueError('select one or more supported color measurements')
            row = dict(ok=True, region=bounds, pixel_count=crop.shape[0] * crop.shape[1])
            if 'name' in region:
                row['name'] = region['name']
            if 'lab' in select or 'lightness' in select:
                lab = rgb2lab(crop)
                if 'lab' in select:
                    row['lab'] = _lab_stats(lab)
                if 'lightness' in select:
                    row['lightness'] = lightness_stats(lab)
            if 'saturation' in select or 'hue' in select:
                hsv = rgb2hsv(crop)
                if 'saturation' in select:
                    row['saturation'] = _saturation(hsv)
                if 'hue' in select:
                    row['hue'] = weighted_hue(crop, hsv[:, :, 0])
            if 'gray_histogram' in select:
                histogram = gray_histogram(crop)
                histogram['gray_band_ratios'] = {band: count / row['pixel_count']
                                                  for band, count in histogram['gray_band_counts'].items()}
                row['gray_histogram'] = histogram
            if 'channel_endpoints' in select:
                counts = endpoint_counts(crop)
                ratios = {channel: {edge: count / row['pixel_count'] for edge, count in ends.items()}
                          for channel, ends in counts.items()}
                row['channel_endpoints'] = {'counts': counts, 'ratios': ratios, **_endpoint_ratios(crop)}
            rows.append(row)
        except ValueError as error:
            rows.append(dict(ok=False, region=region, error=str(error)))
    return dict(image_sha256=image_sha256, regions=rows)


def compare_images(before_path, after_path, region=None):
    """Compare aligned renders of one photo, after color management/orientation."""
    before_pixels, before_metadata = _read(before_path)
    after_pixels, after_metadata = _read(after_path)
    if before_pixels.shape != after_pixels.shape:
        raise ValueError('comparison requires matching oriented image dimensions; no automatic resizing')
    before, before_lab = _summarize(before_pixels, before_metadata, region)
    after, after_lab = _summarize(after_pixels, after_metadata, region)
    delta = deltaE_ciede2000(before_lab, after_lab)
    return {
        'schema_version': '1.0',
        'before': before,
        'after': after,
        'lab_mean_change': (np.array(after['lab_mean']) - before['lab_mean']).tolist(),
        'hsv_saturation_mean_change': after['hsv_saturation_mean'] - before['hsv_saturation_mean'],
        'channel_endpoint_ratio_changes': {
            key: after['channel_endpoints'][key] - value
            for key, value in before['channel_endpoints'].items()
        },
        'delta_e_ciede2000': {
            'mean': float(delta.mean()),
            'p95': float(np.percentile(delta, 95)),
            'max': float(delta.max()),
        },
        'limitations': [
            'Caller must provide geometrically aligned versions of the same photo.',
            'Delta E measures change, not whether a color is correct or attractive.',
            'A positive b* change indicates movement toward yellow, not proof of a bad white balance.',
        ],
    }
