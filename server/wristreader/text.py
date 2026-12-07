"""Book files to plain text the watch can show, plus chapter starts.

Watch fonts carry ASCII only, so text is folded: curly quotes become straight ones, accents
are dropped, dashes become commas or hyphens. EPUB needs nothing beyond Python itself; PDF
needs `pypdfium2`, MOBI/AZW3 need `mobi` (both optional: pip install "wristreader[all]").
"""
from __future__ import annotations

import html
import json
import posixpath
import re
import shutil
import unicodedata
import zipfile
from html.parser import HTMLParser
from pathlib import Path

CHUNK = 700                      # characters per /read reply: a few watch screens
FORMATS = ("EPUB", "AZW3", "MOBI", "AZW", "PDF")       # in order of preference


def ascii_fold(text: str) -> str:
    """One line of plain ASCII."""
    text = re.sub(r"\s*[—―]\s*", ", ", text)
    for a, b in (("–", "-"), ("‘", "'"), ("’", "'"), ("“", '"'),
                 ("”", '"'), ("…", "..."), ("°", " deg")):
        text = text.replace(a, b)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", text).strip()


def fold(text: str) -> str:
    """ASCII, keeping paragraph breaks as single newlines."""
    return "\n".join(p for p in (ascii_fold(x) for x in text.split("\n")) if p)


def find_phrase(text: str, phrase: str) -> int:
    """Where phrase starts in text, ignoring punctuation, case and spacing; -1 if absent.
    Highlights made in other apps rarely match the book's quotes and dashes exactly."""
    words = re.findall(r"[a-z0-9]+", fold(phrase).lower())[:8]
    if not words:
        return -1
    want = " ".join(words)
    chars, where, space = [], [], True
    for i, c in enumerate(text.lower()):
        if c.isalnum():
            chars.append(c)
            where.append(i)
            space = False
        elif not space:
            chars.append(" ")
            where.append(i)
            space = True
    at = "".join(chars).find(want)
    return where[at] if at >= 0 else -1


class _TextOnly(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "tr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.heading = ""
        self._in_h = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.skip += 1
        if tag in self.BLOCK:
            self.parts.append("\n")
        if tag in ("h1", "h2") and not self.heading:
            self._in_h = True

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self.skip = max(0, self.skip - 1)
        if tag in ("h1", "h2"):
            self._in_h = False

    def handle_data(self, data):
        if self.skip:
            return
        self.parts.append(data)
        if self._in_h:
            self.heading += data

    def text(self) -> str:
        t = re.sub(r"[ \t\r\f\v]+", " ", "".join(self.parts))
        return re.sub(r"\n\s*\n+", "\n\n", t).strip()


def _opf(z: zipfile.ZipFile) -> tuple[str, str]:
    container = z.read("META-INF/container.xml").decode("utf-8", "replace")
    opf_path = re.search(r'full-path="([^"]+)"', container).group(1)
    return opf_path, z.read(opf_path).decode("utf-8", "replace")


def epub_meta(path: Path) -> dict:
    """Title, author and series from an EPUB's package file (cheap: no chapters read)."""
    try:
        with zipfile.ZipFile(path) as z:
            _, opf = _opf(z)
    except Exception:
        return {}

    def tag(name):
        m = re.search(rf"<dc:{name}[^>]*>(.*?)</dc:{name}>", opf, re.S)
        return html.unescape(m.group(1).strip()) if m else ""
    m = re.search(r'name="calibre:series"\s+content="([^"]*)"', opf) or \
        re.search(r'content="([^"]*)"\s+name="calibre:series"', opf)
    return {"title": tag("title"), "author": tag("creator"),
            "series": html.unescape(m.group(1)) if m else ""}


def epub_chapters(path: Path) -> list[tuple[str, str]]:
    out = []
    with zipfile.ZipFile(path) as z:
        opf_path, opf = _opf(z)
        base = posixpath.dirname(opf_path)
        items = {m.group("id"): m.group("href") for m in re.finditer(
            r'<item\b(?=[^>]*\bid="(?P<id>[^"]+)")(?=[^>]*\bhref="(?P<href>[^"]+)")[^>]*>', opf)}
        for n, idref in enumerate(re.findall(r'<itemref\b[^>]*\bidref="([^"]+)"', opf), start=1):
            href = items.get(idref)
            if not href:
                continue
            try:
                raw = z.read(posixpath.normpath(posixpath.join(base, href))).decode("utf-8", "replace")
            except KeyError:
                continue
            p = _TextOnly()
            p.feed(raw)
            text = p.text()
            if len(text) < 40:                        # covers, blank separators
                continue
            out.append((" ".join(p.heading.split()) or f"Section {n}", text))
    return out


class BookText:
    def __init__(self, title: str, text: str, chapters: list[list]):
        self.title, self.text, self.chapters = title, text, chapters   # chapters: [[title, start]]

    # ------------------------------------------------------------ building
    @classmethod
    def from_file(cls, path: Path, title: str) -> "BookText":
        fmt = path.suffix.lstrip(".").upper()
        if fmt == "EPUB":
            return cls.from_epub(path, title)
        if fmt in ("AZW3", "AZW", "MOBI"):
            return cls.from_mobi(path, title)
        if fmt == "PDF":
            return cls.from_pdf(path, title)
        raise ValueError(f"can't read {fmt} files")

    @classmethod
    def from_epub(cls, path: Path, title: str) -> "BookText":
        parts, chapters, pos = [], [], 0
        for ch_title, body in epub_chapters(path):
            body = fold(body)
            if not body:
                continue
            chapters.append([fold(ch_title)[:40] or f"Part {len(chapters) + 1}", pos])
            parts.append(body)
            pos += len(body) + 1
        return cls(title, "\n".join(parts), chapters)

    @classmethod
    def from_mobi(cls, path: Path, title: str) -> "BookText":
        try:
            import mobi
        except ImportError:
            raise RuntimeError('MOBI/AZW3 needs the "mobi" package: pip install "wristreader[all]"')
        tmp, out = mobi.extract(str(path))
        try:
            out = Path(out)
            if out.suffix == ".epub":
                return cls.from_epub(out, title)
            if out.suffix == ".pdf":
                return cls.from_pdf(out, title)
            p = _TextOnly()
            p.feed(out.read_text(errors="ignore"))
            return cls(title, fold(p.text()), [["Text", 0]])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @classmethod
    def from_pdf(cls, path: Path, title: str) -> "BookText":
        try:
            import pypdfium2 as pdfium
        except ImportError:
            raise RuntimeError('PDF needs the "pypdfium2" package: pip install "wristreader[all]"')
        pdf = pdfium.PdfDocument(str(path))
        pages = []
        for i in range(len(pdf)):
            try:
                raw = pdf[i].get_textpage().get_text_range()
            except Exception:
                raw = ""
            pages.append(fold(re.sub(r"[ \t]+", " ", raw.replace("\r\n", "\n").replace("\r", "\n"))))
        starts, pos = [], 0
        for t in pages:
            starts.append(pos)
            pos += len(t) + 1
        chapters = []
        try:
            for item in pdf.get_toc(max_depth=2):
                name = item.get_title() if hasattr(item, "get_title") else getattr(item, "title", "")
                dest = item.get_dest() if hasattr(item, "get_dest") else None
                idx = dest.get_index() if dest is not None else getattr(item, "page_index", None)
                if name and idx is not None and 0 <= int(idx) < len(starts):
                    chapters.append([fold(name)[:40], starts[int(idx)]])
        except Exception:
            pass
        chapters.sort(key=lambda c: c[1])
        return cls(title, "\n".join(pages), chapters or [["Text", 0]])

    def to_json(self, **extra) -> str:
        return json.dumps({"title": self.title, "text": self.text, "chapters": self.chapters, **extra})

    @classmethod
    def from_json(cls, s: str) -> "BookText":
        d = json.loads(s)
        return cls(d["title"], d["text"], d["chapters"])

    # ------------------------------------------------------------ reading
    def chapter_at(self, pos: int) -> tuple[str, int]:
        """(chapter title, where the next chapter starts) for a position."""
        title, nxt = "", len(self.text)
        for i, (t, start) in enumerate(self.chapters):
            if start <= pos:
                title = t
                nxt = self.chapters[i + 1][1] if i + 1 < len(self.chapters) else len(self.text)
        return title, nxt

    def chunk(self, pos: int, back: bool = False, n: int = CHUNK) -> dict:
        L = len(self.text)
        pos = max(0, min(pos, L))
        if back:
            end, start = pos, max(0, pos - n)
            if start > 0:                              # begin on a word
                sp = self.text.find(" ", start, end)
                start = sp + 1 if sp != -1 else start
        else:
            start, end = pos, min(L, pos + n)
            if end < L:                                # end on a word
                sp = max(self.text.rfind(" ", start, end), self.text.rfind("\n", start, end))
                end = sp + 1 if sp > start else end
        ch, ch_end = self.chapter_at(start)
        return {"text": self.text[start:end], "pos": start, "next": end, "len": L,
                "pct": round(100 * start / L) if L else 0, "ch": ch, "chEnd": ch_end}

    def word_start(self, at: int) -> int:
        """Back to the paragraph start if it is near, else to the start of the word."""
        at = max(0, min(at, len(self.text) - 1))
        nl = self.text.rfind("\n", 0, at)
        if nl >= 0 and at - nl < 400:
            return nl + 1
        sp = self.text.rfind(" ", 0, at)
        return sp + 1 if sp >= 0 else at

    def phrase_at(self, pos: int, words: int = 7) -> str:
        return " ".join(self.text[pos:pos + 120].split()[:words])
