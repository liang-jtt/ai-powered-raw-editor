import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

from cli import run
from estimate import estimate
from regions import query_regions


class HazeTests(unittest.TestCase):
    def test_known_rectangle(self):
        grid = np.arange(12).reshape(3, 4)
        rows = query_regions(grid, [dict(x=1, y=1, width=2, height=2), {}])
        self.assertEqual(rows[0]["transmission"]["p50"], 7.5)
        self.assertFalse(rows[1]["ok"])

    def test_synthetic_known_transmission(self):
        # Neutral airlight and dark objects in every patch satisfy the prior.
        clear = np.indices((100, 200)).sum(axis=0) % 2 * 0.6
        true_t = np.where(np.indices(clear.shape)[1] < 100, 0.3, 0.8)
        observed = clear * true_t + (1 - true_t)
        observed[:12, :12] = 1  # visible airlight reference
        codes = np.rint((1.055 * observed ** (1/2.4) - 0.055) * 255).astype("uint8")
        t, ambient, _ = estimate(np.repeat(codes[:, :, None], 3, axis=2))
        self.assertEqual(ambient, [1.0] * 3)
        for roi in (np.s_[30:80, 20:80], np.s_[30:80, 120:180]):
            self.assertLess(np.abs(t[roi] - true_t[roi]).mean(), 0.05)
        self.assertLess(t[50, 50], t[50, 150])

    def test_queries_are_version_bound_without_reestimation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "frame.png"
            pixels = np.random.default_rng(5).integers(20, 250, (32, 45, 3), dtype="uint8")
            Image.fromarray(pixels).save(path)
            rects = [dict(x=1, y=2, width=5, height=4), dict(x=-1, y=0, width=1, height=1)]
            request = dict(operation="analyze", image_path=str(path), regions=rects, profile_sha256="p0")
            first = run(request)
            self.assertEqual(run(request)["version"], first["version"])
            self.assertNotEqual(run(dict(request, profile_sha256="p1"))["version"], first["version"])
            values = np.load(first["array_path"])
            self.assertEqual(values.shape, (32, 45))
            self.assertEqual(values.dtype, np.float32)
            query = dict(operation="query", store=first["store"], version=first["version"],
                         regions=rects, image_path=str(path), image_sha256=first["image_sha256"])
            with patch("cli.estimate", side_effect=AssertionError("unexpected recompute")):
                self.assertEqual(run(query)["regions"], first["regions"])
                Image.fromarray(pixels[::-1]).save(path)
                self.assertIn("lightness_error", run(query))
            with self.assertRaisesRegex(ValueError, "airlight"):
                estimate(np.zeros((10, 12, 3), dtype="uint8"))
