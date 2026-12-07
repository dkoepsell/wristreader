import json
import threading
import time
import urllib.request

import pytest

from conftest import find, ready
from wristreader.bookfusion import BookFusion, parse_book, record_changes
from wristreader.server import build
from wristreader.text import find_phrase, fold
from wristreader.titles import same_book


def test_folder_catalogue_and_text(setup):
    cfg, store, lib = setup
    cat = lib.catalogue()
    assert len(cat) == 3 and all(1_000_000_000 <= k < 2**31 for k in cat)
    bid = find(lib, "The Concept of Law")
    assert lib.read(bid, None)["wait"] is True                 # preparing in the background
    bt = ready(lib, bid)
    r = lib.read(bid, 0)
    assert r["pos"] == 0 and r["ch"] == "Intro" and len(r["text"]) <= 700
    assert '"quotes"' in r["text"] and "—" not in r["text"]      # folded to ASCII
    back = lib.read(bid, r["next"], back=True)
    assert back["next"] == r["next"]


def test_mark_then_open_where_you_left_off(setup):
    cfg, store, lib = setup
    bid = find(lib, "The Concept of Law")
    bt = ready(lib, bid)
    lib.mark(bid, 5000)
    r = lib.read(bid, None)
    assert r["from"] == "W" and abs(r["pos"] - 5000) < 400
    assert lib.shelf()[0][0] == bid


def test_cache_rebuilt_when_file_changes(setup, tmp_path):
    from conftest import make_epub
    cfg, store, lib = setup
    bid = find(lib, "The Concept of Law")
    ready(lib, bid)
    make_epub(tmp_path / "Books" / "Hart.epub", "The Concept of Law", [("New", "Fresh text. " * 50)])
    import os
    os.utime(tmp_path / "Books" / "Hart.epub", (time.time() + 5, time.time() + 5))
    lib.sources[0]._at = 0                                     # rescan now
    bt = ready(lib, bid)
    assert "Fresh text" in bt.text and "Sentence number" not in bt.text


def test_series_titles_match_the_right_book():
    t2 = "Dungeon Crawler Carl Book 2 Carl's Doomsday Scenario"
    assert same_book("Dungeon Crawler Carl Book 2 Carl's Doomsday Scenario (RR version, sans pug ministory)",
                     t2, "Dungeon Crawler Carl")
    assert same_book("Carl's Doomsday Scen", t2)                       # cut off by BookFusion
    assert not same_book(t2, "Dungeon Crawler Carl", "Dungeon Crawler Carl")   # series name only
    assert not same_book("Dungeon Crawler Carl", t2, "Dungeon Crawler Carl")


def _page(title, progress, bf_id="9528359", note=None):
    hl = [{"id": "h1", "content": f"> {note}\n\n@here"}] if note else []
    return {"type": "book", "id": f"p{bf_id}", "filename": f"{title}-{bf_id}.md",
            "frontmatter": f"title: {title}\nprogress: {progress}%", "highlights": hl}


def test_bookfusion_place_wins_and_marked_highlight_is_exact(setup):
    cfg, store, lib = setup
    bid = find(lib, "Dungeon Crawler Carl Book 2 Carl's Doomsday Scenario")
    bt = ready(lib, bid)
    title = "Dungeon Crawler Carl Book 2 Carl's Doomsday Scenario (RR version, sans pug ministory)"
    record_changes(store, [parse_book(_page(title, 10), "@here")], "c1")    # first sight: age unknown
    lib.mark(bid, len(bt.text) // 3)                    # read further on the watch, yesterday
    store.put(f"pos:{bid}", {**store.get(f"pos:{bid}"), "at": time.time() - 86400})
    r = lib.read(bid, None)
    assert r["from"] == "W"
    # read on another device: BookFusion now reports a highlight marked @here
    book = parse_book(_page(title, 51, note="The “internal point of view” matters."), "@here")
    assert record_changes(store, [book], "c2") == 1
    r = lib.read(bid, None)
    assert r["from"] == "BF" and r["text"].startswith("The internal point of view matters.")
    assert store.get("bfcursor") == "c2"


def test_unknown_age_bookfusion_place_ahead_beats_stale_watch_open(setup):
    cfg, store, lib = setup
    bid = find(lib, "Dungeon Crawler Carl Book 2 Carl's Doomsday Scenario")
    bt = ready(lib, bid)
    lib.mark(bid, 0)                                                 # opened at the start
    record_changes(store, [parse_book(_page("Carl's Doomsday Scenario", 60), "@here")], None)
    r = lib.read(bid, None)
    assert r["from"] == "BF" and r["pct"] >= 55


def test_series_book_1_not_confused_with_book_2(setup):
    cfg, store, lib = setup
    one = find(lib, "Dungeon Crawler Carl")
    two = find(lib, "Dungeon Crawler Carl Book 2 Carl's Doomsday Scenario")
    ready(lib, one)
    record_changes(store, [parse_book(_page("Dungeon Crawler Carl Book 2 Carl's Doomsday Scenario", 40), "@here")], None)
    assert all(p["src"] != "BF" for p in lib.places(one))
    assert any(p["src"] == "BF" for p in lib.places(two))


def test_bookfusion_link_by_id_beats_title(setup):
    cfg, store, lib = setup
    hart = find(lib, "The Concept of Law")
    lib.catalogue()[hart].bookfusion = "7777"
    record_changes(store, [parse_book(_page("Totally Different Name", 30, bf_id="7777"), "@here")], None)
    assert any(p["src"] == "BF" for p in lib.places(hart))


def test_bookfusion_paging_and_cursor():
    calls = []

    def post(body):
        calls.append(body["cursor"])
        if body["cursor"] in (None, "old"):
            return {"pages": [_page("A Book", 20, "1111")], "cursor": "p2"}
        return {"pages": [_page("B Book", 30, "2222")], "cursor": "p2", "next_sync_cursor": "new"}
    from wristreader.config import Config
    books, cur = BookFusion(Config(), post=post).changed("old")
    assert [b.title for b in books] == ["A Book", "B Book"] and cur == "new" and calls == ["old", "p2"]


def test_find_phrase_ignores_punctuation():
    text = fold("He said “the internal point of view” — then left.")
    assert find_phrase(text, "the INTERNAL point, of view") == text.index("the internal")


def test_http_api(setup):
    cfg, store, lib = setup
    cfg.server.port = 0
    srv, _ = build(cfg, lib)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def get(path, token="t0k"):
        req = urllib.request.Request(base + path, headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    try:
        assert get("/health", token="")[0] == 200
        assert get("/books", token="nope")[0] == 401
        code, body = get("/books")
        assert code == 200 and len(body["books"]) == 3 and body["books"][0][2] == "new"
        bid = body["books"][0][0]
        ready(lib, bid)
        code, body = get(f"/read?book={bid}&pos=0")
        assert code == 200 and body["pos"] == 0
        assert get(f"/toc?book={bid}")[1]["chs"][0][1] == 0
        assert get(f"/mark?book={bid}&pos=10")[1]["ok"] is True
        assert get("/read?book=abc")[0] == 400
        assert "error" in get("/read?book=5")[1]
    finally:
        srv.shutdown()


def test_calibre_source_with_fake_server(tmp_path):
    from conftest import make_epub
    from wristreader.config import Config
    from wristreader.sources import CalibreSource
    epub = make_epub(tmp_path / "x.epub", "Hart", [("I", "Text of the book. " * 10)]).read_bytes()

    class Resp:
        def __init__(self, data): self.data = data
        def read(self): return self.data
        def __enter__(self): return self
        def __exit__(self, *a): pass

    class Opener:
        def open(self, url, timeout=0):
            if "/ajax/library-info" in url:
                return Resp(b'{"default_library": "Lib"}')
            if "/ajax/search/" in url:
                return Resp(b'{"book_ids": [5, 6]}')
            if "/ajax/books/" in url:
                return Resp(json.dumps({
                    "5": {"title": "Hart", "authors": ["H"], "formats": ["epub"], "tags": [],
                          "identifiers": {"bookfusion": "42"}},
                    "6": {"title": "Daily News", "formats": ["epub"], "tags": ["News"]}}).encode())
            assert "/get/EPUB/5/Lib" in url
            return Resp(epub)
    cfg = Config()
    cfg.calibre.url = "http://calibre:8080"
    src = CalibreSource(cfg, opener=Opener())
    e = src.entries()
    assert list(e) == [5] and e[5].bookfusion == "42"            # News excluded by tag
    path, temp = src.fetch(e[5], tmp_path / "tmp")
    assert temp and path.read_bytes() == epub
