"""The shelf, the text, and where to start reading."""
from __future__ import annotations

import logging
import threading
import time
from pathlib import Path

from .bookfusion import BookFusion, record_changes
from .config import Config
from .sources import Entry, build_sources
from .store import Store
from .text import BookText, find_phrase, fold
from .titles import norm_title, same_book, similar, words

log = logging.getLogger(__name__)

FINISHED = 0.97
SETTLE_MAX = 20        # seconds a book's opening may wait for a fresh BookFusion check


class Library:
    def __init__(self, cfg: Config, store: Store, sources: list | None = None, bookfusion=None):
        self.cfg, self.store = cfg, store
        self.sources = build_sources(cfg) if sources is None else sources
        self.texts = cfg.data_path / "texts"
        self.texts.mkdir(parents=True, exist_ok=True)
        self.bf = bookfusion if bookfusion is not None else (
            BookFusion(cfg) if cfg.bookfusion.token else None)
        self._cache: dict[int, tuple[str, BookText]] = {}
        self._loading: set[int] = set()
        self._errors: dict[int, str] = {}
        self._bf = {"running": False, "started": 0.0, "done": 0.0}
        self._matches: dict[str, tuple[float, str, int | None]] = {}   # bf id -> (when, title, entry)
        self._index: tuple[int, dict[str, set[int]]] = (0, {})
        self._lock = threading.Lock()
        self.last_source = ""

    # ---------------------------------------------------------------- catalogue
    def catalogue(self) -> dict[int, Entry]:
        out: dict[int, Entry] = {}
        for s in self.sources:
            for k, e in s.entries().items():
                out.setdefault(k, e)
        return out

    def _word_index(self, cat: dict[int, Entry]) -> dict[str, set[int]]:
        key = hash(tuple(sorted(cat)))
        if self._index[0] != key:
            idx: dict[str, set[int]] = {}
            for e in cat.values():
                for w in words(f"{e.title} {e.series}"):
                    idx.setdefault(w, set()).add(e.id)
            self._index = (key, idx)
        return self._index[1]

    def match(self, bf_key: str, rec: dict, cat: dict[int, Entry] | None = None) -> int | None:
        """The book in your library that a BookFusion record is about, or None."""
        hit = self._matches.get(bf_key)
        if hit and hit[1] == rec.get("title") and time.time() - hit[0] < 600:
            return hit[2]
        cat = self.catalogue() if cat is None else cat
        found = None
        if rec.get("bf_id"):
            found = next((e.id for e in cat.values() if e.bookfusion == rec["bf_id"]), None)
        if found is None:
            title = rec.get("title") or ""
            idx = self._word_index(cat)
            cands = set().union(*(idx.get(w, set()) for w in words(title))) if words(title) else set()
            q = norm_title(title)
            best = (0.0, None)
            found = next((eid for eid in cands if norm_title(cat[eid].title) == q), None)
            for eid in ([] if found is not None else cands):
                e = cat[eid]
                if same_book(title, e.title, e.series):
                    found = eid
                    break
                prefix_only = len(q) > len(norm_title(e.title)) + 4 and q.startswith(norm_title(e.title))
                score = similar(title, e.title)
                if score >= 0.9 and not prefix_only and score > best[0]:
                    best = (score, eid)
            found = found if found is not None else best[1]
        self._matches[bf_key] = (time.time(), rec.get("title"), found)
        return found

    # ---------------------------------------------------------------- places
    def places(self, book_id: int, cat: dict[int, Entry] | None = None) -> list[dict]:
        """Every known place in this book, newest first: {"at", "src", "frac", "pos", "phrase"}."""
        cat = self.catalogue() if cat is None else cat
        out = []
        w = self.store.get(f"pos:{book_id}")
        if w:
            out.append({"at": w["at"], "src": "W", "frac": w["pos"] / max(1, w["len"]),
                        "pos": int(w["pos"]), "phrase": None})
        entry = cat.get(book_id)
        if entry is not None:
            mine = words(f"{entry.title} {entry.series}")
            for key, rec in self.store.prefix("bf:").items():
                if rec.get("progress") is None and not rec.get("bookmark"):
                    continue
                linked = entry.bookfusion and rec.get("bf_id") == entry.bookfusion
                if not linked and not (mine & words(rec.get("title", ""))):
                    continue                     # cheap filter before matching
                if linked or self.match(key, rec, cat) == book_id:
                    out.append({"at": rec.get("at") or 0.0, "src": "BF", "frac": rec.get("progress"),
                                "pos": None, "phrase": rec.get("bookmark")})
        out.sort(key=lambda p: (-p["at"], -(p["frac"] or 0)))
        return out

    def start_pos(self, book_id: int, bt: BookText) -> int:
        """The place read most recently on any device; a marked highlight is exact."""
        places = self.places(book_id)
        if places:
            # A BookFusion place of unknown age that is further along than the newest place
            # wins: the newest may be a watch session that only opened at the wrong spot.
            newest = places[0]
            ahead = [p for p in places[1:] if p["src"] == "BF" and p["at"] == 0
                     and (p["frac"] or 0) > (newest["frac"] or 0) + 0.01]
            places = ahead + places
        self.last_source = ""
        L = len(bt.text)
        for p in places:
            self.last_source = p["src"]
            if p["pos"] is not None:
                return min(p["pos"], max(0, L - 1))
            if p["phrase"]:
                at = find_phrase(bt.text, p["phrase"])
                if at >= 0:
                    return at
            if p["frac"] is not None:
                return bt.word_start(int(p["frac"] * L))
        self.last_source = ""
        return 0

    # ---------------------------------------------------------------- shelf
    def shelf(self) -> list[list]:
        """[[id, title, subtitle], ...]: books being read (newest first), then new arrivals."""
        cat = self.catalogue()
        now = time.time()
        recent = self.cfg.bookfusion.recent_days * 86400
        reading: dict[int, float] = {}
        for k, w in self.store.prefix("pos:").items():
            bid = int(k)
            if bid in cat and w.get("pct", 0) < 97:
                reading[bid] = w["at"]
        dated, undated = [], []
        for key, rec in self.store.prefix("bf:").items():
            p = rec.get("progress") or 0
            if not (0 < p < FINISHED) and not rec.get("bookmark"):
                continue
            if rec.get("at"):
                if now - rec["at"] < recent:
                    dated.append((key, rec))
            else:
                undated.append((key, rec))
        for key, rec in dated + undated[:40]:
            bid = self.match(key, rec, cat)
            if bid is not None:
                reading[bid] = max(reading.get(bid, 0.0), rec.get("at") or 0.0)
        out, seen = [], set()
        for bid in sorted(reading, key=lambda b: -reading[b])[:12]:
            places = self.places(bid, cat)
            sub = ""
            if places and places[0]["frac"] is not None:
                sub = f"{round(100 * places[0]['frac'])}%  " + ("BookFusion" if places[0]["src"] == "BF" else "watch")
            out.append([bid, fold(cat[bid].title)[:40], sub])
            seen.add(bid)
        for e in sorted(cat.values(), key=lambda e: -e.added)[:15]:
            if e.id not in seen:
                out.append([e.id, fold(e.title)[:40], "new"])
                seen.add(e.id)
        return out

    def shelf_or_wait(self) -> dict:
        if self.bf and self._bf["done"] == 0 and self._settling():
            return {"wait": True, "msg": "Checking BookFusion..."}
        if self.bf and time.time() - self._bf["done"] > 90:
            self.refresh_bookfusion()          # fresh by the time a book is opened
        return {"books": self.shelf()}

    # ---------------------------------------------------------------- text
    def text(self, book_id: int) -> BookText | None:
        """The book's text if ready; otherwise start preparing it and return None."""
        entry = self.catalogue().get(book_id)
        if entry is None:
            raise LookupError("book not found")
        hit = self._cache.get(book_id)
        if hit and hit[0] == entry.version:
            return hit[1]
        f = self.texts / f"{book_id}.json"
        if f.exists():
            import json
            d = json.loads(f.read_text())
            if d.get("version") == entry.version:
                bt = BookText(d["title"], d["text"], d["chapters"])
                self._cache[book_id] = (entry.version, bt)
                return bt
        with self._lock:
            if book_id not in self._loading:
                self._loading.add(book_id)
                self._errors.pop(book_id, None)
                threading.Thread(target=self._prepare, args=(entry,), daemon=True).start()
        return None

    def _prepare(self, entry: Entry) -> None:
        src = next(s for s in self.sources if s.name == entry.source)
        path, temp = None, False
        try:
            path, temp = src.fetch(entry, self.texts / "tmp")
            bt = BookText.from_file(Path(path), fold(entry.title))
            if not bt.text:
                raise ValueError("the book has no readable text")
            (self.texts / f"{entry.id}.json").write_text(bt.to_json(version=entry.version))
            self._cache[entry.id] = (entry.version, bt)
            log.info("Prepared %s (%d characters)", entry.title, len(bt.text))
        except Exception as exc:
            log.exception("Could not prepare %s", entry.title)
            self._errors[entry.id] = fold(str(exc))[:120]
        finally:
            if temp and path:
                Path(path).unlink(missing_ok=True)
            self._loading.discard(entry.id)

    def read(self, book_id: int, pos: int | None, back: bool = False) -> dict:
        bt = self.text(book_id)
        if bt is None:
            err = self._errors.get(book_id)
            return {"error": err} if err else {"wait": True, "msg": "Preparing book..."}
        if pos is not None:
            return bt.chunk(pos, back=back)
        if self.bf and self._settling():
            return {"wait": True, "msg": "Checking BookFusion..."}
        out = bt.chunk(self.start_pos(book_id, bt), back=back)
        out["from"] = self.last_source
        return out

    def toc(self, book_id: int) -> dict:
        bt = self.text(book_id)
        if bt is None:
            return {"wait": True}
        return {"chs": [[t[:24], p] for t, p in bt.chapters[:80]]}

    def mark(self, book_id: int, pos: int) -> dict:
        bt = self.text(book_id)
        if bt is None:
            return {"ok": False}
        L = max(1, len(bt.text))
        pos = max(0, min(pos, L))
        self.store.put(f"pos:{book_id}", {"title": bt.title, "pos": pos, "len": L,
                                          "pct": round(100 * pos / L), "at": time.time(),
                                          "phrase": bt.phrase_at(pos)})
        return {"ok": True, "pct": round(100 * pos / L), "phrase": bt.phrase_at(pos)}

    # ---------------------------------------------------------------- BookFusion
    def refresh_bookfusion(self) -> None:
        """Ask BookFusion what changed since last time, in the background."""
        with self._lock:
            if not self.bf or self._bf["running"]:
                return
            self._bf.update(running=True, started=time.time())
        threading.Thread(target=self._refresh_bf, daemon=True).start()

    def _refresh_bf(self) -> None:
        t0 = time.time()
        try:
            books, cursor = self.bf.changed(self.store.get("bfcursor"))
            n = record_changes(self.store, books, cursor)
            log.info("BookFusion checked: %d books reported, %d moved (%.1f s)",
                     len(books), n, time.time() - t0)
        except Exception:
            log.exception("BookFusion check failed")
        finally:
            self._bf.update(running=False, done=time.time())

    def _settling(self) -> bool:
        """True while a fresh BookFusion check should hold a book's opening."""
        now = time.time()
        if self._bf["running"]:
            return now - self._bf["started"] < SETTLE_MAX
        if now - self._bf["done"] > 90:
            self.refresh_bookfusion()
            return True
        return False

    def poll_forever(self) -> None:
        """Keep BookFusion records fresh (started by the server)."""
        while True:
            time.sleep(max(1, self.cfg.bookfusion.poll_minutes) * 60)
            self.refresh_bookfusion()
