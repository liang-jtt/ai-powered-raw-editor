"""Download pinned official Markdown and unconverted source documents.

Run from the workspace root. Existing verified files are reused. No remote code
is executed; HTML and PDF are retained as source files without conversion.
"""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from hashlib import sha1, sha256
from pathlib import Path, PurePosixPath
import json
import re
import sys
import time
from urllib.parse import quote

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


ROOT = Path(__file__).resolve().parents[1]
NOW = datetime.now(timezone.utc).isoformat()
TRANSLATED = re.compile(r"\.[a-z]{2}(?:[-_][A-Za-z]{2,4})?\.md$")
EXCLUDE_RAW = {
    "content/Bordi_e_Microcrontasto.md",
    "content/Creare_profili_di_elaborazione_per_uso_generale.md",
    "content/Nitidezza.md",
    "content/Profili_di_elaborazione_dinamici.md",
    "content/Riduzione_Rumore_Puntuale.md",
    "content/Sidecar_Files_-_Profili_di_sviluppo.md",
    "content/Queue/.#index.md",
}


def session():
    s = requests.Session()
    retry = Retry(total=3, backoff_factor=0.8, status_forcelist=[429, 500, 502, 503, 504])
    s.mount("https://", HTTPAdapter(max_retries=retry))
    s.headers["User-Agent"] = "TextbookKnowledgeArchive/1.0 (source documentation download)"
    return s


def git_blob(data):
    return sha1(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def download_one(repo, revision, item, folder):
    path = item["path"]
    # Only validated repository-relative paths may be materialized locally.
    parts = PurePosixPath(path).parts
    if path.startswith("/") or ".." in parts:
        raise ValueError(f"Unsafe repository path: {path}")
    target = ROOT / folder / path
    url = f"https://raw.githubusercontent.com/{repo}/{revision}/{quote(path, safe='/')}"
    if target.exists() and git_blob(target.read_bytes()) == item["sha"]:
        data = target.read_bytes()
    else:
        response = session().get(url, timeout=(15, 45))
        response.raise_for_status()
        data = response.content
        if git_blob(data) != item["sha"]:
            raise ValueError(f"Git blob checksum mismatch: {path}")
        data.decode("utf-8")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return {
        "path": target.relative_to(ROOT).as_posix(),
        "source_path": path,
        "url": url,
        "bytes": len(data),
        "git_blob_sha1": item["sha"],
        "sha256": sha256(data).hexdigest(),
    }


def download_manual(repo, tree_file, folder, branch):
    tree = json.loads((ROOT / "_sources" / tree_file).read_text(encoding="utf-8"))
    if tree.get("truncated"):
        raise ValueError(f"Truncated repository tree: {repo}")
    candidates = [x for x in tree["tree"] if x["type"] == "blob"]
    selected = []
    for item in candidates:
        p = item["path"]
        is_content = p.startswith("content/") and p.endswith(".md") and not TRANSLATED.search(p)
        if repo.endswith("RawPedia") and p in EXCLUDE_RAW:
            is_content = False
        if is_content or p in {"README.md", "LICENSE", "COPYING", "COPYRIGHT", "CONTRIBUTING.md"}:
            selected.append(item)
    # Windows cannot materialize two files whose paths differ only by case.
    # Collapse only byte-identical upstream aliases; never drop different text.
    unique, aliases = {}, []
    for item in selected:
        key = item["path"].casefold()
        if key in unique:
            original = unique[key]
            if item["sha"] != original["sha"]:
                raise ValueError(f"Case collision with different contents: {item['path']}")
            aliases.append({"source_path": item["path"], "local_path": folder + "/" + original["path"], "git_blob_sha1": item["sha"]})
        else:
            unique[key] = item
    selected = list(unique.values())
    print(f"START {repo}: {len(selected)} files @ {tree['sha']}", flush=True)
    records, failures = [], []
    with ThreadPoolExecutor(max_workers=8) as pool:
        tasks = {pool.submit(download_one, repo, tree["sha"], x, folder): x for x in selected}
        for i, future in enumerate(as_completed(tasks), 1):
            try:
                records.append(future.result())
            except Exception as exc:
                failures.append({"path": tasks[future]["path"], "error": str(exc)})
            if i % 40 == 0 or i == len(tasks):
                print(f"PROGRESS {folder}: {i}/{len(tasks)}, failures={len(failures)}", flush=True)
    result = {
        "repository": repo,
        "branch": branch,
        "revision": tree["sha"],
        "retrieved_at_utc": NOW,
        "language": "en (upstream unsuffixed Markdown)",
        "mode": "byte-for-byte source Markdown; no translation or summarization",
        "selected_files": len(selected),
        "identical_case_aliases": aliases,
        "content_files": sum(r["source_path"].startswith("content/") for r in records),
        "files": sorted(records, key=lambda r: r["path"]),
        "failures": failures,
    }
    (ROOT / "_sources" / f"{folder}-manifest.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def download_pdf():
    url = "https://ptgmedia.pearsoncmg.com/images/9780321929662/samplepages/0321929667.pdf"
    target = ROOT / "color-correction-handbook" / "originals" / "Color-Correction-Handbook-2e-official-sample.pdf"
    response = session().get(url, timeout=(15, 90))
    response.raise_for_status()
    if not response.content.startswith(b"%PDF-"):
        raise ValueError("Publisher sample download was not a PDF")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(response.content)
    record = {
        "title": "Color Correction Handbook, Second Edition",
        "status": "official_sample_pdf_downloaded_unconverted",
        "scope": "Publisher sample only; not the full book. No full-text Markdown extraction.",
        "retrieved_at_utc": NOW,
        "url": url,
        "path": target.relative_to(ROOT).as_posix(),
        "bytes": len(response.content),
        "sha256": sha256(response.content).hexdigest(),
    }
    (ROOT / "_sources" / "color-correction-handbook-manifest.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"PDF publisher sample: {len(response.content)} bytes", flush=True)
    return record


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    (ROOT / "_sources").mkdir(exist_ok=True)
    reports = [
        download_manual("RawTherapee/RawPedia", "RawPedia-tree.json", "rawpedia", "master"),
        download_manual("darktable-org/dtdocs", "dtdocs-stable-tree.json", "darktable", "release-5.6"),
    ]
    download_pdf()
    if any(r["failures"] for r in reports):
        sys.exit("Some source downloads failed; see manifests.")
