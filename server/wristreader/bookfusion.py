"""Optional: where you are in each book according to BookFusion.

This uses the sync endpoint BookFusion provides for its Obsidian plugin, with your own
token from that plugin's setup. It is read only and carries progress and highlights, never
book text. It is not a documented public API and may change without notice.
"""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .config import Config

log = logging.getLogger(__name__)


@dataclass
class BFBook:
    id: str                         # BookFusion's page id for the book
    title: str
    progress: float | None          # 0..1
    bookmarks: list[str] = field(default_factory=list)    # @here highlight passages, newest last
    bf_id: str = ""                 # BookFusion's own book number


def parse_frontmatter(fm: str | None) -> dict[str, str]:
    out = {}
    for line in (fm or "").splitlines():
        m = re.match(r"^([A-Za-z_.]+):\s*(.*)$", line.strip())
        if m:
            out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out


def parse_progress(value) -> float | None:
    if value in (None, ""):
        return None
    m = re.search(r"\d+(?:\.\d+)?", str(value))
    if not m:
        return None
    x = float(m.group(0))
    if "%" in str(value) or x > 1:
        x /= 100
    return min(max(x, 0.0), 1.0)


def _clean(text: str) -> str:
    t = re.sub(r"\^[\w-]+\s*$", "", text, flags=re.M)
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"^[>\-*\s]+", "", t, flags=re.M)
    t = re.sub(r"[*_`#]+", "", t)
    return re.sub(r"\s+", " ", t).strip()


def highlight_quote(block: str, marker: str) -> str:
    """The highlighted passage itself, without the note that holds the marker."""
    lines = [ln for ln in block.splitlines() if marker.lower() not in ln.lower()]
    quoted = [ln for ln in lines if ln.lstrip().startswith(">")]
    text = _clean("\n".join(quoted or lines))
    return re.sub(r"^(Highlight|Note|Quote)s?:\s*", "", text, flags=re.I)


def parse_book(page: dict, marker: str) -> BFBook | None:
    if page.get("type") != "book":
        return None
    fm = parse_frontmatter(page.get("frontmatter"))
    title = fm.get("title") or re.sub(r"\.md$", "", page.get("filename") or "")
    title = re.sub(r"-\d{4,}$", "", title).strip()
    title = re.sub(r"\.(pdf|epub|docx?)$", "", title, flags=re.I)
    marks = [highlight_quote(b.get("content") or "", marker) for b in page.get("highlights") or []
             if marker.lower() in (b.get("content") or "").lower()]
    m = re.search(r"-(\d{4,})(?:\.md)?$", page.get("filename") or "")
    bf_id = (fm.get("bookfusion.book_id") or (m.group(1) if m else "")).strip()
    return BFBook(id=str(page.get("id") or title), title=title, bf_id=bf_id,
                  progress=parse_progress(fm.get("progress")),
                  bookmarks=[x for x in marks if len(x) >= 12])


class BookFusion:
    def __init__(self, cfg: Config, post=None):
        self.cfg = cfg.bookfusion
        self._post = post or self._http_post

    def _http_post(self, body: dict) -> dict:
        req = urllib.request.Request(self.cfg.sync_url, data=json.dumps(body).encode(), headers={
            "Content-Type": "application/json", "X-Token": self.cfg.token, "API-Version": "1"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise PermissionError("BookFusion rejected the token in [bookfusion]")
            raise

    def changed(self, cursor: str | None) -> tuple[list[BFBook], str | None]:
        """Books changed since `cursor` (all of them when None) and the cursor for next time."""
        books, seen, page_cursor, next_cursor = [], set(), cursor, cursor
        for _ in range(200):
            data = self._post({"cursor": page_cursor})
            for p in data.get("pages") or []:
                b = parse_book(p, self.cfg.marker)
                if b:
                    books.append(b)
            nxt = data.get("cursor")
            if not nxt or nxt == page_cursor or nxt in seen:
                next_cursor = data.get("next_sync_cursor") or next_cursor
                break
            seen.add(nxt)
            page_cursor = nxt
        return books, next_cursor


def record_changes(store, books: list[BFBook], cursor: str | None, now: float | None = None) -> int:
    """Save what BookFusion reported. A record's "at" is when we first saw it change; a book
    seen once and never seen to change has at = 0 (its age is unknown)."""
    now = now or time.time()
    old = store.prefix("bf:")
    items, changed = {}, 0
    for b in books:
        prev = old.get(b.id)
        mark = b.bookmarks[-1] if b.bookmarks else None
        if prev is None:
            at = 0.0
        elif mark != prev.get("bookmark") or abs((b.progress or 0) - (prev.get("progress") or 0)) >= 0.002:
            at, changed = now, changed + 1
        else:
            at = prev["at"]
        items[f"bf:{b.id}"] = {"title": b.title, "progress": b.progress, "bookmark": mark,
                               "at": at, "bf_id": b.bf_id}
    if cursor:
        items["bfcursor"] = cursor
    store.put_many(items)
    return changed
