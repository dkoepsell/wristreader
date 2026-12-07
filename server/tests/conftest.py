import zipfile
from pathlib import Path

import pytest

from wristreader.config import Config
from wristreader.library import Library
from wristreader.sources import FolderSource
from wristreader.store import Store


def make_epub(path: Path, title: str, chapters: list[tuple[str, str]], series: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml",
                   '<container><rootfiles><rootfile full-path="OEBPS/content.opf"/></rootfiles></container>')
        items = "".join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>'
                        for i in range(len(chapters)))
        spine = "".join(f'<itemref idref="c{i}"/>' for i in range(len(chapters)))
        meta = f'<meta name="calibre:series" content="{series}"/>' if series else ""
        z.writestr("OEBPS/content.opf",
                   f'<package><metadata><dc:title>{title}</dc:title><dc:creator>A. Writer</dc:creator>'
                   f'{meta}</metadata><manifest>{items}</manifest><spine>{spine}</spine></package>')
        for i, (h, body) in enumerate(chapters):
            z.writestr(f"OEBPS/c{i}.xhtml", f"<html><body><h1>{h}</h1><p>{body}</p></body></html>")
    return path


LONG = " ".join(f"Sentence number {i} goes on — and “quotes” too." for i in range(400))


@pytest.fixture
def setup(tmp_path):
    books = tmp_path / "Books"
    make_epub(books / "Series" / "Carl 2.epub",
              "Dungeon Crawler Carl Book 2 Carl's Doomsday Scenario",
              [("One", LONG), ("Two", "The internal point of view matters. " + LONG)],
              series="Dungeon Crawler Carl")
    make_epub(books / "Carl 1.epub", "Dungeon Crawler Carl", [("Start", LONG)],
              series="Dungeon Crawler Carl")
    make_epub(books / "Hart.epub", "The Concept of Law", [("Intro", LONG)])
    cfg = Config()
    cfg.server.data_dir = str(tmp_path / "data")
    cfg.server.token = "t0k"
    cfg.folder.path = str(books)
    store = Store(cfg.data_path / "state.db")
    lib = Library(cfg, store, sources=[FolderSource(str(books))], bookfusion=None)
    return cfg, store, lib


def ready(lib, book_id):
    import time
    for _ in range(200):
        if lib.text(book_id) is not None:
            return lib.text(book_id)
        time.sleep(0.01)
    raise AssertionError(lib._errors.get(book_id))


def find(lib, title):
    return next(e.id for e in lib.catalogue().values() if e.title == title)
