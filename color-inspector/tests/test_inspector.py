import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageCms

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class InspectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT)
        self.directory = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def save(self, name, pixels, **kwargs):
        path = self.directory / name
        Image.fromarray(np.array(pixels, dtype=np.uint8)).save(path, **kwargs)
        return str(path)

    def api(self):
        from color_inspector import analyze_image, compare_images
        return analyze_image, compare_images

    def test_histogram_for_whole_preview_and_crop(self):
        path = self.save('bands.png', [[[v, v, v] for v in (0, 51, 102, 153, 204)] + [[255, 0, 0]]])
        analyze, _ = self.api()
        whole = analyze(path)['histogram_summary']
        self.assertEqual(list(whole['gray_band_counts'].values()), [1, 2, 1, 1, 1])
        crop = analyze(path, dict(x=5, y=0, width=1, height=1))['histogram_summary']
        self.assertEqual((crop['p0_5'], crop['p99_5']), (54, 54))
        self.assertEqual(crop['channel_endpoint_counts']['red'], {'at_0': 0, 'at_255': 1})
        self.assertEqual(crop['channel_endpoint_counts']['green'], {'at_0': 1, 'at_255': 0})

    def invoke(self, request):
        return subprocess.run(
            [sys.executable, str(ROOT / 'cli.py')], input=json.dumps(request),
            text=True, encoding='utf-8', capture_output=True, cwd=self.directory,
        )

    def test_neutral_gray_is_achromatic_and_finite(self):
        analyze, _ = self.api()
        path = self.save('gray.png', [[[128, 128, 128]] * 2] * 2)
        report = analyze(path)
        self.assertEqual(report['pixel_count'], 4)
        self.assertAlmostEqual(report['lab_mean'][0], 53.585, places=2)
        self.assertAlmostEqual(report['lab_mean'][1], 0, places=2)
        self.assertAlmostEqual(report['lab_mean'][2], 0, places=2)
        self.assertEqual(report['hsv_saturation_mean'], 0)
        self.assertIsNone(report['weighted_hue']['hsv_circular_mean_deg'])
        self.assertIsNone(report['mean_rgb_hsv']['hue_deg'])
        self.assertEqual(report['mean_rgb_hsv']['saturation'], 0)
        self.assertEqual(report['color_management']['source'], 'assumed_srgb')
        json.dumps(report, allow_nan=False)

    def test_global_hues_measure_different_properties(self):
        from color_inspector.analysis import query_regions
        analyze, _ = self.api()
        path = self.save('mixed.png', [[[255, 0, 0], [0, 255, 191]]])
        report = analyze(path)
        rect = dict(x=0, y=0, width=2, height=1, select=['hue'])
        queried = query_regions(path, report['image_sha256'], report['image_size'], [rect])
        self.assertEqual(report['weighted_hue'], queried['regions'][0]['hue'])
        self.assertAlmostEqual(report['weighted_hue']['hsv_circular_mean_deg'], 82.47, places=2)
        self.assertAlmostEqual(report['mean_rgb_hsv']['hue_deg'], 60)
        self.assertAlmostEqual(report['mean_rgb_hsv']['saturation'], 64/255)
        self.assertAlmostEqual(report['hsv_saturation_mean'], 1)

    def test_selective_queries_bind_to_global_pixels_and_isolate_rectangles(self):
        analyze, _ = self.api()
        path = self.save('彩色.png', [[[255, 0, 0], [128, 128, 128]]])
        global_report = analyze(path)
        bounds = dict(x=0, y=0, width=1, height=1)
        request = dict(operation='query_regions', image_path=path,
                       image_sha256=global_report['image_sha256'], image_size=global_report['image_size'],
                       regions=[dict(bounds, select=['lab', 'saturation']),
                                dict(bounds, x=2, select=['lab']),
                                dict(bounds, name='红', select=['gray_histogram', 'channel_endpoints'])])
        reply = json.loads(self.invoke(request).stdout)
        self.assertTrue(reply['ok'])
        color, invalid, histogram = reply['data']['regions']
        expected = analyze(path, bounds)
        self.assertEqual(color['lab']['lab_mean'], expected['lab_mean'])
        self.assertEqual(color['saturation']['hsv_saturation_mean'], 1)
        self.assertNotIn('gray_histogram', color)
        self.assertFalse(invalid['ok'])
        self.assertNotIn('lab', histogram)
        self.assertEqual(histogram['gray_histogram']['gray_band_ratios']['51–101'], 1)
        self.assertEqual(histogram['channel_endpoints']['ratios']['red']['at_255'], 1)
        self.save('彩色.png', [[[0, 255, 0], [128, 128, 128]]])
        self.assertFalse(json.loads(self.invoke(request).stdout)['ok'])

    def test_chroma_weighted_hue_and_lightness(self):
        from color_inspector.analysis import query_regions
        from unittest.mock import patch
        analyze, _ = self.api()
        for pixels, angle, concentration, ratio in [
            ([(255, 0, 0)], 0, 1, 1), ([(0, 255, 0)], 120, 1, 1),
            ([(0, 0, 255)], 240, 1, 1), ([(120, 120, 120)], None, None, 0),
            ([(200, 200, 199)], 60, 1, 0), ([(7, 0, 0), (8, 0, 0)], 0, 1, .5),
            ([(255, 0, 4), (255, 4, 0)], 0, 1, 1),
            ([(255, 0, 0), (0, 255, 255)], None, 0, 1),
            ([(0, 255, 0), (0, 0, 255)], 180, .5, 1),
            ([(100, 110, 100), (0, 0, 100)], 234.7913, .867, 1),
            ([(100, 100, 100)] * 24 + [(0, 0, 255)], 240, 1, .04),
        ]:
            with self.subTest(pixels=pixels):
                path = self.save('hue.png', [pixels])
                report = analyze(path)
                rect = dict(x=0, y=0, width=len(pixels), height=1)
                args = (path, report['image_sha256'], report['image_size'])
                with patch('color_inspector.polar_stats.REPORT_CHROMA_8BIT', 8):
                    row = query_regions(*args, [dict(rect, select=['hue','lightness'])])['regions'][0]
                hue = row['hue']
                if angle is None:
                    self.assertIsNone(hue['hsv_circular_mean_deg'])
                else:
                    actual = hue['hsv_circular_mean_deg']
                    self.assertTrue(0 <= actual < 360)
                    self.assertAlmostEqual((actual-angle+180) % 360-180, 0, delta=.001)
                if concentration is None:
                    self.assertIsNone(hue['concentration'])
                else:
                    self.assertAlmostEqual(hue['concentration'], concentration, delta=.001)
                self.assertAlmostEqual(hue['valid_pixel_ratio'], ratio)
                self.assertAlmostEqual(row['lightness']['span'], row['lightness']['p95']-row['lightness']['p05'])
                with patch('color_inspector.polar_stats.REPORT_CHROMA_8BIT', 12):
                    other = query_regions(*args, [dict(rect, select=['hue'])])['regions'][0]
                self.assertNotIn('lightness', other)
                for key in ('hsv_circular_mean_deg', 'concentration'):
                    self.assertEqual(hue[key], other['hue'][key])

    def test_identical_images_have_zero_delta(self):
        _, compare = self.api()
        path = self.save('same.png', [[[120, 100, 80], [20, 50, 80]]])
        result = compare(path, path)
        self.assertEqual(result['delta_e_ciede2000']['mean'], 0)
        self.assertEqual(result['lab_mean_change'], [0, 0, 0])

    def test_warmer_image_increases_b_and_delta_e(self):
        _, compare = self.api()
        before = self.save('before.png', [[[128, 128, 128]]])
        after = self.save('after.png', [[[160, 135, 90]]])
        result = compare(before, after)
        self.assertGreater(result['lab_mean_change'][2], 10)
        self.assertGreater(result['delta_e_ciede2000']['mean'], 10)

    def test_region_and_channel_endpoints(self):
        analyze, _ = self.api()
        path = self.save('regions.png', [[[255, 0, 128], [128, 128, 128]]])
        result = analyze(path, {'x': 0, 'y': 0, 'width': 1, 'height': 1})
        self.assertEqual(result['pixel_count'], 1)
        self.assertEqual(result['channel_endpoints']['any_channel_at_max_ratio'], 1)
        self.assertEqual(result['channel_endpoints']['any_channel_at_min_ratio'], 1)
        self.assertEqual(result['channel_endpoints']['all_channels_at_min_ratio'], 0)

    def test_rejects_invalid_regions(self):
        analyze, _ = self.api()
        path = self.save('gray.png', [[[128, 128, 128]]])
        for region in [
            {'x': -1, 'y': 0, 'width': 1, 'height': 1},
            {'x': 0, 'y': 0, 'width': 2, 'height': 1},
            {'x': 0, 'y': 0, 'width': 0, 'height': 1},
            {'x': False, 'y': 0, 'width': 1, 'height': 1},
            {'x': 0.5, 'y': 0, 'width': 1, 'height': 1},
            {},
        ]:
            with self.subTest(region=region), self.assertRaises(ValueError):
                analyze(path, region)

    def test_compare_rejects_size_mismatch(self):
        _, compare = self.api()
        first = self.save('one.png', [[[128, 128, 128]]])
        second = self.save('two.png', [[[128, 128, 128]] * 2])
        with self.assertRaises(ValueError):
            compare(first, second)

    def test_embedded_srgb_profile_and_jpeg(self):
        analyze, _ = self.api()
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes()
        path = self.save('tagged.jpg', [[[128, 128, 128]]], icc_profile=profile)
        self.assertEqual(analyze(path)['color_management']['source'], 'embedded_icc')

    def test_exif_orientation_is_applied_before_region_selection(self):
        analyze, _ = self.api()
        exif = Image.Exif()
        exif[274] = 6
        path = self.save('rotated.jpg', [[[128, 128, 128]] * 2], exif=exif)
        report = analyze(path, {'x': 0, 'y': 1, 'width': 1, 'height': 1})
        self.assertEqual(report['image_size'], {'width': 1, 'height': 2})
        self.assertEqual(report['pixel_count'], 1)

    def test_rejects_bad_icc_transparency_and_16bit(self):
        analyze, _ = self.api()
        invalid = self.save('badicc.png', [[[128, 128, 128]]], icc_profile=b'bad')
        alpha = self.save('alpha.png', [[[128, 128, 128, 100]]])
        high = self.directory / '16bit.png'
        Image.fromarray(np.array([[32000]], dtype=np.uint16)).save(high)
        for path in [invalid, alpha, high]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                analyze(str(path))

    def test_cli_success_from_unrelated_working_directory(self):
        path = self.save('gray.png', [[[128, 128, 128]]])
        result = self.invoke({'operation': 'analyze', 'image_path': path})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)['ok'])
        self.assertEqual(result.stderr, '')

    def test_cli_compare(self):
        path = self.save('gray.png', [[[128, 128, 128]]])
        result = self.invoke({'operation': 'compare', 'before_path': path, 'after_path': path})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['data']['delta_e_ciede2000']['max'], 0)

    def test_cli_errors_are_json_and_nonzero(self):
        for request in [[], {}, {'operation': 'delete'},
                        {'operation': 'analyze', 'image_path': 'missing.png'}]:
            with self.subTest(request=request):
                result = self.invoke(request)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(json.loads(result.stdout)['ok'])
                self.assertNotIn('Traceback', result.stderr)

    def test_cli_malformed_json(self):
        result = subprocess.run([sys.executable, str(ROOT / 'cli.py')],
                                input='{broken', text=True, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)['error']['code'], 'JSONDecodeError')

    def test_node_adapter_calls_python_without_touching_aipp3(self):
        path = self.save('gray.png', [[[128, 128, 128]]])
        adapter = (ROOT / 'examples' / 'node-client.mjs').as_uri()
        script = (
            f'import {{ inspectColor }} from {json.dumps(adapter)};'
            'import { readFileSync } from "node:fs";'
            'const args = JSON.parse(readFileSync(0, "utf8"));'
            'console.log(JSON.stringify(await inspectColor(args.request, {python: args.python})));'
        )
        result = subprocess.run(
            ['node', '--input-type=module', '-e', script], text=True, encoding='utf-8',
            input=json.dumps({'python': sys.executable,
                              'request': {'operation': 'analyze', 'image_path': path}}),
            capture_output=True, cwd=self.directory,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['pixel_count'], 1)


if __name__ == '__main__':
    unittest.main()
