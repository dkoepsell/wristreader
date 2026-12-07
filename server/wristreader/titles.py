"""Deciding whether two titles name the same book.

Needed only to connect BookFusion's records to books in your folder or Calibre library when
no BookFusion id links them. BookFusion drops colons and cuts long titles; series names are
shared by many books and must never decide a match on their own.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher


def _variants(t: str) -> set[str]:
    t = re.sub(r"_\d+$", "", t.strip())
    t = re.sub(r"\.(pdf|epub|mobi|azw3?)$", "", t, flags=re.I)
    t = t.replace("_", ":").lower()
    t = re.sub(r"\(.*?\)|\[.*?\]", "", t)
    t = re.sub(r"[(\[].*$", "", t)                    # an unclosed, truncated "(..."
    t = re.split(r"\s[-–]{1,2}\s| by ", t)[0]     # " - Author", " -- publisher"
    out = set()
    for form in (t, t.split(":")[0]):
        form = re.sub(r"^(the|a|an)\s+", "", form.strip())
        form = re.sub(r"[^a-z0-9]+", "", form)
        if form:
            out.add(form)
    return out


def norm_title(t: str) -> str:
    v = _variants(t)
    return min(v, key=len) if v else ""


def _squash(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", re.sub(r"^(the|a|an)\s+", "", t.strip().lower()))


def title_parts(title: str) -> set[str]:
    """Pieces of a title split at colons and brackets, minus series numbering:
    "Dungeon Crawler Carl Book 2: Carl's Doom" -> {"dungeoncrawlercarl", "carlsdoom"}."""
    out = set()
    for part in re.split(r"[:()\[\]]", title):
        p = _squash(re.sub(r"\b(book|vol(ume)?|part|no)\.?\s*\d+\b|#\d+", "", part, flags=re.I))
        if len(p) > 3:
            out.add(p)
    return out


def own_parts(title: str, series: str = "") -> set[str]:
    """The parts of a title that name this book rather than its series."""
    parts = title_parts(title)
    raw = [p for p in title.split(":") if p.strip()]
    if len(raw) > 1:                                  # "Series Book 2: Title": drop the series
        first = title_parts(raw[0])
        if parts - first:
            parts -= first
    for note in re.findall(r"[(\[]([^)\]]*\d[^)\]]*)[)\]]", title):   # "(Series 3)"
        if parts - title_parts(note):
            parts -= title_parts(note)
    s = _squash(series)
    return {p for p in parts if p != s} or parts


def same_book(a: str, b: str, b_series: str = "") -> bool:
    """True when the titles share a part naming the book itself. The requested title `a` may
    be cut off; a candidate that is only the start of `a` is a series name, not a match."""
    series = _squash(b_series)
    for p in own_parts(a):
        for q in own_parts(b, b_series):
            if p == q:
                return True
            if len(p) >= 8 and q.startswith(p) and p != series:   # cut off, but not a series name
                return True
            # one title's own part inside the other after a colon-less series prefix, but
            # never at the start, where the series name sits
            for x, y in ((p, q), (q, p)):
                if len(x) >= 12 and len(y) > len(x) and y.find(x) > 0:
                    return True
    return False


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, norm_title(a), norm_title(b)).ratio()


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{4,}", text.lower()))
