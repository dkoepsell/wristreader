"""Settings, read from a TOML file (see config.example.toml)."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path


@dataclass
class ServerCfg:
    host: str = "127.0.0.1"          # put a HTTPS tunnel or proxy in front (see docs/https.md)
    port: int = 8788
    token: str = ""                  # the watch sends "Authorization: Bearer <token>"
    data_dir: str = "~/.local/share/wristreader"


@dataclass
class FolderCfg:
    path: str = ""                   # a folder of EPUB / MOBI / AZW3 / PDF files (subfolders too)


@dataclass
class CalibreCfg:
    url: str = ""                    # Calibre's content server, e.g. http://localhost:8080
    username: str = ""
    password: str = ""
    library_id: str = ""             # blank: the server's default library
    exclude_tags: list[str] = field(default_factory=lambda: ["News", "Periodical"])


@dataclass
class BookFusionCfg:
    token: str = ""                  # optional; see docs/bookfusion.md
    sync_url: str = "https://www.bookfusion.com/obsidian-api/sync"
    marker: str = "@here"            # a highlight whose note holds this marks your exact place
    recent_days: int = 30
    poll_minutes: int = 10


@dataclass
class Config:
    server: ServerCfg = field(default_factory=ServerCfg)
    folder: FolderCfg = field(default_factory=FolderCfg)
    calibre: CalibreCfg = field(default_factory=CalibreCfg)
    bookfusion: BookFusionCfg = field(default_factory=BookFusionCfg)
    path: Path | None = None

    @property
    def data_path(self) -> Path:
        p = Path(os.path.expanduser(self.server.data_dir))
        p.mkdir(parents=True, exist_ok=True)
        return p


def default_path() -> Path:
    env = os.environ.get("WRISTREADER_CONFIG")
    if env:
        return Path(env).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or "~/.config"
    return Path(base).expanduser() / "wristreader" / "config.toml"


def _fill(obj, data: dict, where: str):
    known = {f.name for f in fields(obj)}
    for k, v in data.items():
        if k not in known:
            raise ValueError(f"unknown setting [{where}] {k}")
        setattr(obj, k, v)
    return obj


def load(path: Path | None = None) -> Config:
    path = path or default_path()
    cfg = Config(path=path)
    if path.exists():
        data = tomllib.loads(path.read_text())
        for section in ("server", "folder", "calibre", "bookfusion"):
            _fill(getattr(cfg, section), data.pop(section, {}) or {}, section)
        if data:
            raise ValueError(f"unknown section(s) in {path}: {', '.join(data)}")
    return cfg
