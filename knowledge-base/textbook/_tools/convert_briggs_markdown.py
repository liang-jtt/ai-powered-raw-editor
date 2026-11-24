"""Convert saved HTML to Markdown, requiring identical non-whitespace text.

All body text, including navigation, captions and footers, stays in source order.
No translation, spelling correction, Unicode typography normalization or summary.
Original HTML files are never modified. Scripts/styles/comments are not prose.
"""

from copy import deepcopy
from difflib import SequenceMatcher
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse, urlunparse
import html
import json
import re
import sys

from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from markdown_it import MarkdownIt


ROOT = Path(__file__).resolve().parents[1]
SOURCE_MANIFEST = ROOT / "_sources/the-dimensions-of-colour-manifest.json"
DEST = ROOT / "the-dimensions-of-colour/markdown"
RENDERER = MarkdownIt("commonmark", {"html": True, "typographer": False}).enable("table")
ESCAPES = re.compile(r"([\\`*_{}\[\]<>()#+\-.!|])")


def escape(text):
    return ESCAPES.sub(r"\\\1", text.replace("&", "&amp;"))


def canonical_text(soup):
    copy = deepcopy(soup)
    for node in copy.find_all(["script", "style"]):
        node.decompose()
    return re.sub(r"\s+", "", copy.get_text())


class Converter:
    def __init__(self, url, known_pages, keep_emphasis=True):
        self.url = url
        self.known_pages = known_pages
        self.keep_emphasis = keep_emphasis

    def link(self, original, image=False):
        absolute = urljoin(self.url, original.strip())
        parsed = urlparse(absolute)
        name = Path(parsed.path).name
        if not image and parsed.hostname in {"www.huevaluechroma.com", "huevaluechroma.com"}:
            if name in self.known_pages and not parsed.query:
                local = Path(name).stem + ".md"
                return local + ("#" + quote(parsed.fragment, safe="-_.~:") if parsed.fragment else "")
            if original.startswith("#"):
                return original
        return absolute.replace(" ", "%20").replace("<", "%3C").replace(">", "%3E")

    def children(self, node):
        return "".join(self.convert(child) for child in node.children)

    def emphasis(self, content, marker):
        match = re.fullmatch(r"(\s*)(.*?)(\s*)", content, flags=re.S)
        before, middle, after = match.groups()
        return before + (marker + middle + marker if middle else "") + after

    def convert(self, node):
        if isinstance(node, Comment):
            return ""
        if isinstance(node, NavigableString):
            return escape(re.sub(r"\s+", " ", str(node)))
        if not isinstance(node, Tag) or node.name in {"script", "style", "meta", "link", "param"}:
            return ""

        name = node.name.lower()
        if name == "br":
            return "  \n"
        if name == "hr":
            return "\n\n---\n\n"
        if name == "img":
            if not node.get("src"):
                return ""
            alt = escape(node.get("alt", ""))
            return f"![{alt}](<{self.link(node['src'], image=True)}>)"
        if name in {"iframe", "object", "embed"}:
            # Markdown has no equivalent for embedded legacy media. Preserve the
            # small media element as inline HTML; no page layout/scripts remain.
            media = deepcopy(node)
            for element in [media] + list(media.find_all(True)):
                for attribute in ["src", "data", "codebase", "pluginspage"]:
                    if element.get(attribute):
                        element[attribute] = self.link(element[attribute], image=True)
                if element.name == "param" and element.get("name") == "movie":
                    element["value"] = self.link(element.get("value", ""), image=True)
            return "\n\n" + str(media) + "\n\n"
        if name == "a":
            content = self.children(node)
            anchor = node.get("id") or node.get("name")
            prefix = f'<a id="{html.escape(anchor, quote=True)}"></a>' if anchor else ""
            if not node.get("href"):
                return prefix + content
            before = " " if content[:1].isspace() else ""
            after = " " if content[-1:].isspace() else ""
            label = re.sub(r"\s+", " ", content).strip()
            return prefix + before + f"[{label}](<{self.link(node['href'])}>)" + after
        if name in {"sub", "sup"}:
            return f"<{name}>" + self.children(node) + f"</{name}>"
        if name in {"strong", "b"}:
            content = self.children(node)
            return self.emphasis(content, "**") if self.keep_emphasis else content
        if name in {"em", "i"}:
            content = self.children(node)
            return self.emphasis(content, "*") if self.keep_emphasis else content
        if name == "table":
            rows = []
            for row in node.find_all("tr"):
                cells = []
                for cell in row.find_all(["td", "th"], recursive=False):
                    content = self.children(cell).strip()
                    content = re.sub(r"\s*\n\s*", "<br>", content)
                    cells.append(content)
                rows.append(cells)
            if not rows:
                return ""
            width = max(map(len, rows))
            rows = [row + [""] * (width - len(row)) for row in rows]
            output = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
            output.extend("| " + " | ".join(row) + " |" for row in rows[1:])
            return "\n\n" + "\n".join(output) + "\n\n"
        if name in {"ul", "ol"}:
            return "\n\n" + self.children(node).strip() + "\n\n"
        if name == "li":
            content = self.children(node).strip()
            prefix = "- "
            if node.parent and node.parent.name == "ol":
                siblings = node.parent.find_all("li", recursive=False)
                ordinal = int(node.parent.get("start", 1)) + next(i for i, sibling in enumerate(siblings) if sibling is node)
                prefix = str(ordinal) + ". "
            return "\n" + prefix + content.replace("\n", "\n" + " " * len(prefix)) + "\n"
        if re.fullmatch(r"h[1-6]", name):
            content = re.sub(r"\s+", " ", self.children(node)).strip()
            return "\n\n" + "#" * int(name[1]) + " " + content + "\n\n"
        if name == "blockquote":
            return "\n\n" + "> " + self.children(node).strip().replace("\n", "\n> ") + "\n\n"
        content = self.children(node)
        if name in {"p", "div", "center", "section", "article", "header", "footer", "title"}:
            return "\n\n" + content.strip() + "\n\n" if content.strip() else ""
        return content


def run():
    report = json.loads(SOURCE_MANIFEST.read_text(encoding="utf-8"))
    known_pages = {Path(urlparse(f["source_url"]).path).name for f in report["files"]}
    DEST.mkdir(parents=True, exist_ok=True)
    records, failures = [], []
    for item in report["files"]:
        source = ROOT / item["path"]
        raw = source.read_bytes()
        if sha256(raw).hexdigest() != item["sha256"]:
            raise ValueError(f"HTML source was changed: {source}")
        # Prefer UTF-8 when valid; older pages contain genuine Latin-1 bytes.
        try:
            original = BeautifulSoup(raw.decode("utf-8"), "lxml")
            encoding = "utf-8"
        except UnicodeDecodeError:
            original = BeautifulSoup(raw, "lxml")
            encoding = original.original_encoding
        body = original.body
        expected = canonical_text(body)
        for keep_emphasis in [True, False]:
            converter = Converter(item["source_url"], known_pages, keep_emphasis=keep_emphasis)
            converted = converter.children(body)
            converted = re.sub(r"[ \t]+\n", "\n", converted)
            converted = re.sub(r"\n{3,}", "\n\n", converted).strip() + "\n"
            rendered = BeautifulSoup(RENDERER.render(converted), "lxml")
            actual = canonical_text(rendered)
            if expected == actual:
                break
        target = DEST / (source.stem + ".md")
        target.write_text(converted, encoding="utf-8")
        equal = expected == actual
        if not equal:
            index = next((i for i, (a, b) in enumerate(zip(expected, actual)) if a != b), min(len(expected), len(actual)))
            failures.append({"file": target.name, "index": index,
                             "expected": expected[max(0, index - 65):index + 140],
                             "actual": actual[max(0, index - 65):index + 140]})
        records.append({
            "source_html": source.relative_to(ROOT).as_posix(),
            "source_url": item["source_url"], "retrieval_url": item["response_url"],
            "source_encoding": encoding,
            "markdown_emphasis_retained": keep_emphasis,
            "source_sha256": item["sha256"],
            "markdown": target.relative_to(ROOT).as_posix(),
            "markdown_sha256": sha256(target.read_bytes()).hexdigest(),
            "source_text_characters_without_whitespace": len(expected),
            "rendered_text_characters_without_whitespace": len(actual),
            "source_text_sha256_without_whitespace": sha256(expected.encode("utf-8")).hexdigest(),
            "rendered_text_sha256_without_whitespace": sha256(actual.encode("utf-8")).hexdigest(),
            "wording_check": "PASS" if equal else "FAIL",
        })
    result = {
        "status": "PASS" if not failures else "FAIL", "expected_pages": report["expected_files"],
        "converted_pages": len(records),
        "policy": "Preserve every body text character in source order, including navigation/captions/footer. No translation, paraphrase, correction or summary. Only formatting whitespace ignored in verification.",
        "format_changes": "HTML headings, paragraphs, links, lists, tables and images converted to Markdown. Emphasis kept where lossless; ambiguous emphasis wrappers omitted if Markdown would introduce literal marker characters. Sub/sup and legacy embedded-media elements remain small HTML fragments where Markdown has no equivalent. Links rebased without changing their labels.",
        "source_html_modified": False, "files": records, "failures": failures,
    }
    (ROOT / "_sources/the-dimensions-of-colour-markdown-manifest.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps({k: v for k, v in result.items() if k != "files"}, ensure_ascii=False, indent=2))
    return bool(failures)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(run())
