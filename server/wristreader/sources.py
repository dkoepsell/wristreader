"""Where books come from: a folder of files, or Calibre's content server (read only)."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config
from .text import FORMATS, epub_meta

log = logging.getLogger(__name__)

EXTS = {"." + f.lower() for f in FORMATS}
FOLDER_ID_BASE = 1_000_000_000          # folder ids sit above Calibre's; both fit the watch's
                                        # 32-bit numbers


@dataclass
class Entry:
    id: int
    title: str
    author: str = ""
    series: str = ""
    formats: list[str] = field(default_factory=list)
    added: float = 0.0                  # for "recently added"
    version: str = ""                   # changes when the file changes (cache key)
    bookfusion: str = ""                # BookFusion's own book number, if known
    source: str = ""


def folder_id(rel: str) -> int:
    return FOLDER_ID_BASE + (zlib.crc32(rel.encode()) & 0x3FFFFFFF)


class FolderSource:
    """Every EPUB / MOBI / AZW3 / PDF under a folder. Several formats of one book (same name)
    count once, preferring EPUB."""
    name = "folder"

    def __init__(self, path: str):
        self.root = Path(os.path.expanduser(path))
        self._entries: dict[int, Entry] = {}
        self._paths: dict[int, Path] = {}
        self._meta: dict[str, tuple[float, dict]] = {}
        self._at = 0.0
        self._lock = threading.Lock()

    def entries(self) -> dict[int, Entry]:
        with self._lock:
            if time.time() - self._at > 60:
                self._scan()
            return self._entries

    def _scan(self) -> None:
        if not self.root.is_dir():
            log.warning("Book folder %s does not exist", self.root)
            self._entries, self._paths, self._at = {}, {}, time.time()
            return
        groups: dict[str, list[Path]] = {}
        for p in self.root.rglob("*"):
            if p.suffix.lower() in EXTS and p.is_file() and not p.name.startswith("."):
                groups.setdefault(str(p.with_suffix("").relative_to(self.root)), []).append(p)
        entries, paths = {}, {}
        for rel, files in groups.items():
            files.sort(key=lambda f: FORMATS.index(f.suffix.lstrip(".").upper()))
            best = files[0]
            st = best.stat()
            meta = {}
            if best.suffix.lower() == ".epub":
                cached = self._meta.get(str(best))
                if cached and cached[0] == st.st_mtime:
                    meta = cached[1]
                else:
                    meta = epub_meta(best)
                    self._meta[str(best)] = (st.st_mtime, meta)
            bid = folder_id(rel)
            entries[bid] = Entry(
                id=bid, title=meta.get("title") or best.stem.replace("_", " "),
                author=meta.get("author", ""), series=meta.get("series", ""),
                formats=[f.suffix.lstrip(".").upper() for f in files], added=st.st_mtime,
                version=f"{st.st_mtime:.0f}-{st.st_size}", source=self.name)
            paths[bid] = best
        self._entries, self._paths, self._at = entries, paths, time.time()

    def fetch(self, entry: Entry, tmp: Path) -> tuple[Path, bool]:
        """(path to the file, whether it is a temporary copy to delete)."""
        self.entries()
        return self._paths[entry.id], False


class CalibreSource:
    """Books from Calibre's content server. The catalogue is re-read every 30 minutes."""
    name = "calibre"

    def __init__(self, cfg: Config, opener=None):
        self.cfg = cfg.calibre
        self.base = self.cfg.url.rstrip("/")
        self._opener = opener or self._make_opener()
        self._entries: dict[int, Entry] = {}
        self._at = 0.0
        self._lock = threading.Lock()
        self._lib = ""

    def _make_opener(self):
        if not self.cfg.username:
            return urllib.request.build_opener()
        mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
        mgr.add_password(None, self.base, self.cfg.username, self.cfg.password)
        return urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(mgr),
                                           urllib.request.HTTPBasicAuthHandler(mgr))

    def _get(self, path: str, **params) -> bytes:
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        try:
            with self._opener.open(url, timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise PermissionError("Calibre refused the username or password in [calibre]")
            raise

    def library_id(self) -> str:
        if not self._lib:
            if self.cfg.library_id:
                self._lib = self.cfg.library_id
            else:
                info = json.loads(self._get("/ajax/library-info"))
                self._lib = info.get("default_library") or next(iter(info.get("library_map") or {}), "")
        return self._lib

    def entries(self) -> dict[int, Entry]:
        with self._lock:
            if time.time() - self._at > 1800 or not self._entries:
                try:
                    self._load()
                except Exception:
                    log.exception("Could not read the Calibre catalogue")
                    self._at = time.time() - 1800 + 60          # try again in a minute
            return self._entries

    def _load(self) -> None:
        lib = urllib.parse.quote(self.library_id())
        ids = json.loads(self._get(f"/ajax/search/{lib}", query="", num=1_000_000,
                                   sort="id")).get("book_ids") or []
        skip = {t.lower() for t in self.cfg.exclude_tags}
        out = {}
        for i in range(0, len(ids), 200):
            data = json.loads(self._get(f"/ajax/books/{lib}", ids=",".join(map(str, ids[i:i + 200]))))
            for k, m in (data or {}).items():
                if not m or {t.lower() for t in m.get("tags") or []} & skip:
                    continue
                formats = [f.upper() for f in m.get("formats") or []]
                if not any(f in FORMATS for f in formats):
                    continue
                idents = m.get("identifiers") or {}
                bf = next((str(v) for kk, v in idents.items() if "bookfusion" in kk.lower()), "")
                for kk, v in (m.get("user_metadata") or {}).items():
                    if not bf and "bookfusion" in kk.lower() and isinstance(v, dict) and v.get("#value#"):
                        bf = str(v["#value#"])
                bid = int(k)
                out[bid] = Entry(id=bid, title=m.get("title") or "",
                                 author=", ".join((m.get("authors") or [])[:2]),
                                 series=m.get("series") or "", formats=formats, added=bid,
                                 version=str(m.get("last_modified") or ""), bookfusion=bf,
                                 source=self.name)
        self._entries, self._at = out, time.time()
        log.info("Calibre catalogue read: %d readable books", len(out))

    def fetch(self, entry: Entry, tmp: Path) -> tuple[Path, bool]:
        fmt = next(f for f in FORMATS if f in entry.formats)
        lib = urllib.parse.quote(self.library_id())
        tmp.mkdir(parents=True, exist_ok=True)
        path = tmp / f"{entry.id}.{fmt.lower()}"
        path.write_bytes(self._get(f"/get/{fmt}/{entry.id}/{lib}"))
        return path, True


def build_sources(cfg: Config) -> list:
    out = []
    if cfg.calibre.url:
        out.append(CalibreSource(cfg))
    if cfg.folder.path:
        out.append(FolderSource(cfg.folder.path))
    return out

