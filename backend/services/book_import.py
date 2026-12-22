"""Reads whole books (.epub, .txt) into a list of chapters."""
from __future__ import annotations

import io
import posixpath
import re
import urllib.parse
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree

MAX_UNPACKED_BYTES = 80 * 1024 * 1024
MIN_CHAPTER_CHARS = 200
CHUNK_CHARS = 20_000

_BLOCKS = frozenset("p div h1 h2 h3 h4 h5 h6 li blockquote section article tr dd dt pre figure hr".split())
_HEADING_RE = re.compile(
    r"^\s*((?:chapter|prologue|epilogue|interlude|part|volume|book|arc|الفصل|فصل|الباب|第.{1,8}[章話回]|제.{1,6}[장화])"
    r"(?!\w)[^\n]{0,90})\s*$",
    re.IGNORECASE | re.MULTILINE,
)


class _Page(HTMLParser):
    """Pulls readable paragraphs and the first heading out of a book page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.paragraphs: list[str] = []
        self.heading = ""
        self._buffer: list[str] = []
        self._skip = 0
        self._in_heading = False

    def _flush(self) -> None:
        text = re.sub(r"\s+", " ", "".join(self._buffer)).strip()
        self._buffer = []
        if not text:
            return
        if self._in_heading and not self.heading:
            self.heading = text
        else:
            self.paragraphs.append(text)

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head", "nav", "rt", "rp"):
            self._skip += 1
        elif tag in _BLOCKS:
            self._flush()
            self._in_heading = tag in ("h1", "h2", "h3")
            if tag == "hr":
                self.paragraphs.append("***")
        elif tag == "br":
            self._buffer.append(" ")

    def handle_startendtag(self, tag, attrs):
        # <script/> and friends never get an end tag
        if tag in _BLOCKS or tag == "br":
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head", "nav", "rt", "rp"):
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCKS:
            self._flush()
            self._in_heading = False

    def handle_data(self, data):
        if not self._skip:
            self._buffer.append(data)

    def close(self):
        super().close()
        self._flush()


def _tag(element: ElementTree.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _read_epub(data: bytes) -> tuple[str, list[dict[str, str]]]:
    try:
        book = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ValueError("This EPUB file is damaged or is not a real EPUB.") from exc
    with book:
        names = set(book.namelist())
        budget = MAX_UNPACKED_BYTES

        def read(name: str) -> bytes:
            nonlocal budget
            with book.open(name) as f:
                content = f.read(budget + 1)
            budget -= len(content)
            if budget < 0:
                raise ValueError("This book is too large to import.")
            return content

        if "META-INF/encryption.xml" in names and b"xmlenc" in read("META-INF/encryption.xml"):
            if "META-INF/rights.xml" in names or "META-INF/license.lcpl" in names:
                raise ValueError("This book is copy-protected (DRM), so its text cannot be read.")
        try:
            container = ElementTree.fromstring(read("META-INF/container.xml"))
            opf_path = next(e.attrib["full-path"] for e in container.iter() if _tag(e) == "rootfile")
            opf = ElementTree.fromstring(read(opf_path))
        except (KeyError, StopIteration, ElementTree.ParseError) as exc:
            raise ValueError("This EPUB is missing its table of contents.") from exc

        base = posixpath.dirname(opf_path)
        title = next((e.text.strip() for e in opf.iter() if _tag(e) == "title" and e.text), "")
        items = {e.attrib.get("id"): e.attrib for e in opf.iter() if _tag(e) == "item"}
        spine = [e.attrib.get("idref") for e in opf.iter() if _tag(e) == "itemref"]

        def full(href: str, folder: str = base) -> str:
            return posixpath.normpath(posixpath.join(folder, urllib.parse.unquote(href.split("#")[0])))

        # Chapter names from the EPUB 2 table of contents, when there is one
        toc: dict[str, str] = {}
        for attrs in items.values():
            path = full(attrs.get("href", ""))
            if attrs.get("media-type") == "application/x-dtbncx+xml" and path in names:
                try:
                    ncx = ElementTree.fromstring(read(path))
                except ElementTree.ParseError:
                    continue
                for point in (e for e in ncx.iter() if _tag(e) == "navPoint"):
                    label = next((e.text for e in point.iter() if _tag(e) == "text" and e.text), "")
                    src = next((e.attrib.get("src", "") for e in point.iter() if _tag(e) == "content"), "")
                    if label and src:
                        toc.setdefault(full(src, posixpath.dirname(path)), label.strip())

        chapters: list[dict[str, str]] = []
        for ref in spine:
            attrs = items.get(ref) or {}
            path = full(attrs.get("href", ""))
            if path not in names or "nav" in attrs.get("properties", "").split():
                continue
            page = _Page()
            page.feed(read(path).decode("utf-8", errors="replace"))
            page.close()
            text = "\n\n".join(page.paragraphs).strip()
            name = toc.get(path) or page.heading
            if not text:
                continue
            if not name and chapters:
                # A page without its own heading carries on the chapter before it
                chapters[-1]["text"] += f"\n\n{text}"
            elif len(text) >= MIN_CHAPTER_CHARS:
                chapters.append({"title": name, "text": text})
    return title, chapters


def _split_plain_text(text: str) -> list[dict[str, str]]:
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    heads = list(_HEADING_RE.finditer(text))
    if len(heads) >= 2:
        chapters = []
        intro = text[: heads[0].start()].strip()
        if len(intro) >= MIN_CHAPTER_CHARS:
            chapters.append({"title": "Opening", "text": intro})
        for i, head in enumerate(heads):
            end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
            body = text[head.end() : end].strip()
            if body:  # skips tables of contents, where headings follow each other
                chapters.append({"title": head.group(1).strip(), "text": body})
        return chapters
    if len(text) <= CHUNK_CHARS * 1.5:
        return [{"title": heads[0].group(1).strip() if heads else "", "text": text}] if text else []
    # No headings at all: cut at paragraph gaps into comfortable parts
    parts, size = [[]], 0
    for para in re.split(r"\n\s*\n", text):
        if size > CHUNK_CHARS:
            parts.append([])
            size = 0
        parts[-1].append(para)
        size += len(para)
    return [{"title": f"Part {i}", "text": "\n\n".join(p)} for i, p in enumerate(parts, 1)]


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "cp1256", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def read_book(filename: str, data: bytes) -> tuple[str, list[dict[str, str]]]:
    """Return (book title, [{title, text}])."""
    lower = filename.lower()
    fallback_title = re.sub(r"\.[^.]+$", "", filename)
    if lower.endswith(".epub"):
        title, chapters = _read_epub(data)
    elif lower.endswith((".txt", ".md")):
        text = _decode(data)
        # Files that use one line per paragraph have no blank lines to pause on
        if text.count("\n\n") < text.count("\n") / 20:
            text = re.sub(r"\n+", "\n\n", text)
        title, chapters = "", _split_plain_text(text)
    else:
        raise ValueError("Choose an .epub or .txt file.")
    if not chapters:
        raise ValueError("No readable chapters were found in this file.")
    return title or fallback_title, chapters
