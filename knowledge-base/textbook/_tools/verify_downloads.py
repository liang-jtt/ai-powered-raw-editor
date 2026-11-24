"""Verify downloaded source integrity and locally authored navigation links."""

from hashlib import sha1, sha256
from pathlib import Path
import json
import re
import sys
from urllib.parse import unquote, urlparse

ROOT = Path(__file__).resolve().parents[1]
errors = []
checks = []
coverage_gaps = []


def require(condition, message):
    if not condition:
        errors.append(message)


for name in ["rawpedia", "darktable", "the-dimensions-of-colour", "color-correction-handbook"]:
    path = ROOT / "_sources" / (name + "-manifest.json")
    require(path.exists(), f"Missing manifest: {name}")
    if not path.exists():
        continue
    report = json.loads(path.read_text(encoding="utf-8"))
    if report.get("failures"):
        coverage_gaps.append({"source": name, "missing_files": len(report["failures"]), "paths": [f["path"] for f in report["failures"]]})
    records = report.get("files", [report])
    for record in records:
        target = ROOT / record["path"]
        require(target.is_file(), f"Missing file: {record['path']}")
        if not target.is_file():
            continue
        data = target.read_bytes()
        require(len(data) == record["bytes"], f"Size mismatch: {target}")
        require(sha256(data).hexdigest() == record["sha256"], f"SHA-256 mismatch: {target}")
        if "git_blob_sha1" in record:
            blob = b"blob " + str(len(data)).encode("ascii") + b"\0" + data
            require(sha1(blob).hexdigest() == record["git_blob_sha1"], f"Git blob mismatch: {target}")
        if target.suffix == ".md":
            require(bool(data.decode("utf-8").strip()), f"Empty Markdown: {target}")
        if target.suffix == ".html":
            require(b"<html" in data.lower(), f"Invalid HTML: {target}")
        if target.suffix == ".pdf":
            require(data.startswith(b"%PDF-"), f"Invalid PDF: {target}")
    if "content_files" in report:
        actual = len(list((ROOT / name / "content").rglob("*.md")))
        require(actual == report["content_files"], f"Content count mismatch: {name}")
    if "expected_files" in report:
        require(len(records) + len(report.get("failures", [])) == report["expected_files"], f"Unaccounted HTML pages: {name}")
    checks.append({"source": name, "verified_files": len(records)})

required = [
    "rawpedia/content/Exposure/index.md",
    "rawpedia/content/Lab_Adjustments/index.md",
    "rawpedia/content/Color_Management/index.md",
    "rawpedia/content/Editor/index.md",
    "rawpedia/content/Toolchain_Pipeline/index.md",
    "darktable/content/special-topics/color-pipeline.md",
    "darktable/content/special-topics/color-management/color-dimensions.md",
    "darktable/content/special-topics/color-management/color-artifacts.md",
    "the-dimensions-of-colour/html/013.html",
    "the-dimensions-of-colour/html/015.html",
    "the-dimensions-of-colour/html/081.html",
    "the-dimensions-of-colour/html/082.html",
    "the-dimensions-of-colour/html/091.html",
]
for path in required:
    require((ROOT / path).is_file(), f"Missing priority chapter: {path}")

authored = ["README.md", "PENDING.md", "rawpedia/INDEX.md", "darktable/INDEX.md",
            "the-dimensions-of-colour/README.md", "color-correction-handbook/README.md",
            "color-correction-handbook/FREE_ACCESS.md"]
link_count = 0
for path in authored:
    target = ROOT / path
    require(target.is_file(), f"Missing authored index: {path}")
    if not target.is_file():
        continue
    for link in re.findall(r"\]\(([^)]+)\)", target.read_text(encoding="utf-8")):
        parsed = urlparse(link)
        if parsed.scheme or not parsed.path:
            continue
        linked = target.parent / unquote(parsed.path)
        require(linked.exists(), f"Broken authored link: {path} -> {link}")
        link_count += 1

markdown_manifest = ROOT / "_sources/the-dimensions-of-colour-markdown-manifest.json"
markdown_wording_checks = 0
image_alt_checks = 0
if markdown_manifest.exists():
    from bs4 import BeautifulSoup
    from markdown_it import MarkdownIt
    from urllib.parse import urljoin

    converted = json.loads(markdown_manifest.read_text(encoding="utf-8"))
    renderer = MarkdownIt("commonmark", {"html": True, "typographer": False}).enable("table")
    require(converted["status"] == "PASS", "Markdown conversion manifest reports failed wording checks")
    require(len(converted["files"]) == converted["expected_pages"], "Markdown conversion coverage is incomplete")
    for record in converted["files"]:
        source_path = ROOT / record["source_html"]
        target_path = ROOT / record["markdown"]
        original_bytes = source_path.read_bytes()
        require(sha256(original_bytes).hexdigest() == record["source_sha256"], f"HTML changed after conversion: {source_path}")
        require(target_path.is_file(), f"Missing converted Markdown: {target_path}")
        if not target_path.is_file():
            continue
        md_bytes = target_path.read_bytes()
        require(sha256(md_bytes).hexdigest() == record["markdown_sha256"], f"Markdown checksum mismatch: {target_path}")
        original = BeautifulSoup(original_bytes.decode(record["source_encoding"]), "lxml").body
        rendered = BeautifulSoup(renderer.render(md_bytes.decode("utf-8")), "lxml")
        original_alts = [image.get("alt", "") for image in original.find_all("img") if image.get("src")]
        rendered_alts = [image.get("alt", "") for image in rendered.find_all("img") if image.get("src")]
        require(original_alts == rendered_alts, f"Image count/alt wording differs: {target_path.name}")
        image_alt_checks += len(original_alts)
        for page in [original, rendered]:
            for element in page.find_all(["script", "style"]):
                element.decompose()
        source_text = re.sub(r"\s+", "", original.get_text())
        rendered_text = re.sub(r"\s+", "", rendered.get_text())
        require(source_text == rendered_text, f"Original wording differs after Markdown rendering: {target_path.name}")
        markdown_wording_checks += 1
        for anchor in rendered.find_all("a", href=True):
            parsed = urlparse(anchor["href"])
            if not parsed.scheme and parsed.path:
                require((target_path.parent / unquote(parsed.path)).exists(), f"Broken converted local link: {target_path.name} -> {anchor['href']}")
                link_count += 1
    checks.append({"source": "the-dimensions-of-colour-markdown", "verified_files": markdown_wording_checks})

require(not (ROOT / "color-appearance-models").exists(), "Excluded book unexpectedly present")
result = {"integrity_status": "PASS" if not errors else "FAIL", "html_coverage_status": "PARTIAL" if coverage_gaps else "COMPLETE", "source_checks": checks,
          "priority_paths_checked": len(required), "authored_local_links_checked": link_count,
          "markdown_wording_pages_checked": markdown_wording_checks, "image_alt_wording_checked": image_alt_checks,
          "errors": errors, "coverage_gaps": coverage_gaps,
          "book_text_status": "Color Correction Handbook full text not extracted; publisher sample PDF retained only. Color Appearance Models excluded."}
(ROOT / "_sources" / "verification.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
)
sys.stdout.reconfigure(encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
sys.exit(1 if errors else 0)
