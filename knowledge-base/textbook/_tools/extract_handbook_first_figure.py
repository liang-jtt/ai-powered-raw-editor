"""Extract the first numbered figure from the supplied scanned PDF.

Crop the original embedded scan with PyMuPDF, without resampling, enhancement,
redrawing or OCR. Store both figure-only and figure-plus-caption versions.
"""

from hashlib import sha256
from pathlib import Path
import json
import math

import fitz


ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(r"C:\Users\29435\Downloads\调色师手册 -电影和视频调色专业技法 by alex van hurkman (z-lib.org).pdf")
PAGE_NUMBER = 37
PRINTED_PAGE = 15
FIGURE = "2.1"
BOXES = {
    "figure-2-1.png": (236, 1762, 1320, 2080),
    "figure-2-1-with-caption.png": (236, 1762, 1320, 2135),
}


with fitz.open(SOURCE) as document:
    page = document[PAGE_NUMBER - 1]
    images = page.get_images(full=True)
    if len(images) != 1:
        raise ValueError("Expected one full-page scan")
    scan = fitz.Pixmap(document, images[0][0])
    placement = page.get_image_rects(images[0][0])
    if len(placement) != 1:
        raise ValueError("Ambiguous image placement")
    placement = placement[0]
    folder = ROOT / "color-correction-handbook/figures"
    folder.mkdir(parents=True, exist_ok=True)
    records = []
    for filename, points in BOXES.items():
        left = math.floor((points[0] - placement.x0) * scan.width / placement.width)
        top = math.floor((points[1] - placement.y0) * scan.height / placement.height)
        right = math.ceil((points[2] - placement.x0) * scan.width / placement.width)
        bottom = math.ceil((points[3] - placement.y0) * scan.height / placement.height)
        region = fitz.IRect(left, top, right, bottom)
        cropped = fitz.Pixmap(scan.colorspace, region, scan.alpha)
        cropped.copy(scan, region)
        target = folder / filename
        cropped.save(target)
        reopened = fitz.Pixmap(target)
        # Compare decoded pixels against the corresponding original scan rows.
        expected = b"".join(
            scan.samples[y * scan.stride + left * scan.n:y * scan.stride + right * scan.n]
            for y in range(top, bottom)
        )
        if reopened.samples != expected:
            raise ValueError(f"Crop pixel mismatch: {filename}")
        records.append({
            "file": target.relative_to(ROOT).as_posix(),
            "pdf_rectangle_points": list(points),
            "source_pixel_rectangle": [left, top, right, bottom],
            "width": reopened.width, "height": reopened.height,
            "sha256": sha256(target.read_bytes()).hexdigest(),
            "decoded_pixels_identical_to_source_rectangle": True,
        })
    report = {
        "source_pdf": str(SOURCE), "source_pdf_sha256": sha256(SOURCE.read_bytes()).hexdigest(),
        "pdf_page": PAGE_NUMBER, "printed_page": PRINTED_PAGE, "figure": FIGURE,
        "source_scan_pixels": [scan.width, scan.height],
        "method": "Crop original embedded full-page scan; no resampling, enhancement, redrawing or OCR.",
        "files": records,
    }
    (ROOT / "_sources/handbook-first-figure.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=True, indent=2))

sample = """# 图 2.1：图片存储样本

**来源：** 用户提供的《调色师手册》中文版第 2 版，PDF 第 37 页，书内第 15 页。

**含原图注的裁切：**

![图 2.1（含原图注）](figures/figure-2-1-with-caption.png)

**仅图形的裁切：**

![图 2.1](figures/figure-2-1.png)

**处理说明：** 从原始扫描像素直接裁切；没有重绘、增强、缩放或改动图中文字。此文档仅演示图片引用方式，尚未执行全书 OCR。

**定位记录：** [页码、坐标和像素一致性校验](../_sources/handbook-first-figure.json)。
"""
(ROOT / "color-correction-handbook/figure-sample.md").write_text(sample, encoding="utf-8")
