"""Retain original HTML without converting or rewriting its content."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import re
import sys
import threading
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
import requests

from download_sources import ROOT, session


BASE = "http://www.huevaluechroma.com/"
DEST = ROOT / "the-dimensions-of-colour" / "html"
RECEIPTS = ROOT / "_sources" / "briggs-page-receipts"
ARCHIVE_MISSING = "--archive-missing" in sys.argv
ARCHIVE_DATE = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--archive-date=")), "20261021")
NETWORK = threading.local()


def fetch(path, title):
    url = urljoin(BASE, path)
    filename = Path(path).stem + ".html"
    target = DEST / filename
    receipt = RECEIPTS / (filename + ".json")
    if target.exists():
        data = target.read_bytes()
        old = json.loads(receipt.read_text(encoding="utf-8")) if receipt.exists() else {}
        response_url = old.get("response_url", url)
        if old and sha256(data).hexdigest() != old["sha256"]:
            raise ValueError(f"Existing HTML checksum mismatch: {path}")
    else:
        download_url = f"https://web.archive.org/web/{ARCHIVE_DATE}id_/" + url if ARCHIVE_MISSING else url
        if not hasattr(NETWORK, "client"):
            NETWORK.client = session()
        response = NETWORK.client.get(download_url, timeout=(12, 35))
        response.raise_for_status()
        if "text/html" not in response.headers.get("Content-Type", "").lower():
            raise ValueError(f"Not HTML: {url}")
        data, response_url = response.content, response.url
    soup = BeautifulSoup(data, "html.parser")
    # Some genuine chapters use their topic as the title (e.g. "What is
    # colour?"). Validate the shared source navigation instead of the book name.
    navigation = {
        urlparse(urljoin(BASE, a["href"])).path.lstrip("/")
        for a in soup.find_all("a", href=True)
        if urlparse(urljoin(BASE, a["href"])).hostname == "www.huevaluechroma.com"
    }
    expected_navigation = {"011.php", "081.php", "091.php", "121.php", "references.php"}
    known_title = soup.title and "dimensions of colour" in soup.title.get_text().lower()
    if not soup.title or not (known_title or expected_navigation.issubset(navigation)):
        raise ValueError(f"Missing source-site navigation: {url}; title={soup.title.get_text() if soup.title else None!r}")
    target.write_bytes(data)
    record = {
        "title": title,
        "source_url": url,
        "response_url": response_url,
        "retrieval_kind": "wayback_snapshot" if "web.archive.org/web/" in response_url else "live_original",
        "path": target.relative_to(ROOT).as_posix(),
        "bytes": len(data),
        "sha256": sha256(data).hexdigest(),
    }
    RECEIPTS.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return record


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    DEST.mkdir(parents=True, exist_ok=True)
    index = fetch("index.php", "Home and table of contents")
    soup = BeautifulSoup((DEST / "index.html").read_bytes(), "html.parser")
    pages = {}
    for anchor in soup.find_all("a", href=True):
        parsed = urlparse(urljoin(BASE, anchor["href"]))
        path = parsed.path.lstrip("/")
        if parsed.hostname != "www.huevaluechroma.com":
            continue
        if re.fullmatch(r"\d{3,4}\.php", path) or path == "references.php":
            label = anchor.get_text(" ", strip=True)
            # Prefer detailed table-of-contents labels to the short navigation labels.
            if len(label) > len(pages.get(path, "")):
                pages[path] = label
    results, failures = [index], []
    print(f"START Briggs HTML: {len(pages)} chapter/reference pages + home", flush=True)
    with ThreadPoolExecutor(max_workers=1 if "--serial" in sys.argv else 3) as pool:
        tasks = {pool.submit(fetch, p, title): p for p, title in pages.items()}
        for i, future in enumerate(as_completed(tasks), 1):
            try:
                results.append(future.result())
            except Exception as exc:
                failures.append({"path": tasks[future], "error": str(exc)})
                print(f"FAILED {tasks[future]}: {type(exc).__name__}: {str(exc)[:220]}", flush=True)
            if i % 10 == 0 or i == len(tasks):
                print(f"PROGRESS Briggs: {i}/{len(tasks)}, failures={len(failures)}", flush=True)
    report = {
        "title": "The Dimensions of Colour",
        "author": "David J. C. Briggs",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "html_downloaded_unconverted",
        "mode": "Unmodified original HTML bytes, saved with .html extension; no Markdown conversion.",
        "source": BASE,
        "archive_fallback": f"Missing live pages obtained from public Wayback snapshots, latest target date {ARCHIVE_DATE}; actual snapshot URL recorded per page.",
        "license_label_on_homepage": "Creative Commons Attribution-No Derivative Works 2.5 Australia",
        "license_url": "http://creativecommons.org/licenses/by-nd/2.5/au/",
        "limitations": "HTML only. Images, Flash, videos, stylesheets and other assets not downloaded. Original PHP navigation links retained.",
        "expected_files": len(pages) + 1,
        "files": sorted(results, key=lambda r: r["path"]),
        "failures": failures,
    }
    (ROOT / "_sources" / "the-dimensions-of-colour-manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if failures:
        sys.exit("Some HTML downloads failed; see manifest.")
