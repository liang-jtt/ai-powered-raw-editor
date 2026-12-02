"""Local viewer backend. Read one JSON request from stdin."""

import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

import numpy as np
from PIL import Image

from estimate import ALGORITHM, estimate
from regions import percentiles, query_regions

# Share the viewer's orientation, alpha, bit-depth and ICC handling.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "color-inspector"))
from color_inspector.preview import read_preview
from color_inspector.polar_stats import lightness_stats
from skimage.color import rgb2lab


def add_lightness(results, pixels):
    for result in results:
        if result["ok"]:
            rect = result["region"]
            x, y = rect["x"], rect["y"]
            crop = pixels[y:y+rect["height"], x:x+rect["width"]]
            result["lightness"] = lightness_stats(rgb2lab(crop))


def run(request):
    rectangles = request.get("regions", [])
    if request["operation"] == "query":
        version = request["version"]
        if not re.fullmatch(r"[0-9a-f]{64}", version):
            raise ValueError("invalid version")
        path = Path(request["store"]) / (version + ".npy")
        values = np.load(path, mmap_mode="r", allow_pickle=False)
        results = query_regions(values, rectangles)
        if request.get("image_path"):
            try:
                pixels, _ = read_preview(request["image_path"])
                if pixels.shape[:2] != values.shape or hashlib.sha256(pixels.tobytes()).hexdigest() != request["image_sha256"]:
                    raise ValueError("preview has changed")
                add_lightness(results, pixels)
            except (OSError, ValueError) as exc:
                return dict(version=version, regions=results, lightness_error=str(exc))
        return dict(version=version, regions=results)
    if request["operation"] != "analyze":
        raise ValueError("unsupported operation")
    image = Path(request["image_path"]).resolve()
    pixels, _ = read_preview(image)
    image_hash = hashlib.sha256(pixels.tobytes()).hexdigest()
    profile = request.get("profile_sha256")
    identity = [ALGORITHM, pixels.shape, image_hash, profile]
    version = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    transmission, ambient, config = estimate(pixels)
    regions = query_regions(transmission, rectangles)
    add_lightness(regions, pixels)
    store = Path(request.get("store", image.parent / ".haze-maps")).resolve()
    store.mkdir(parents=True, exist_ok=True)
    path = store / (version + ".npy")
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=store, delete=False) as temp:
            temp_path = Path(temp.name)
        try:
            with temp_path.open("wb") as stream:
                np.save(stream, transmission, allow_pickle=False)
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)
    if request.get("diagnostic"):
        Image.fromarray(np.rint((1-transmission)*255).astype("uint8")).save(store / (version + ".png"))
    return dict(version=version, image_sha256=image_hash, profile_sha256=profile,
                algorithm=ALGORITHM, config=config, width=pixels.shape[1], height=pixels.shape[0],
                airlight_rgb_linear=ambient, transmission=percentiles(transmission),
                regions=regions, store=str(store), array_path=str(path))


if __name__ == "__main__":
    try:
        request = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        print(json.dumps(dict(ok=True, data=run(request)), allow_nan=False))
    except Exception as exc:
        print(json.dumps(dict(ok=False, error=dict(message=str(exc)))))
        sys.exit(1)
