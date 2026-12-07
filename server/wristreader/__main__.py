"""wristreader init | token | check | books | serve"""
from __future__ import annotations

import argparse
import logging
import re
import secrets
import sys
import time
from importlib import resources
from pathlib import Path

from . import config as config_mod


def _example() -> str:
    return resources.files("wristreader").joinpath("config.example.toml").read_text()


def cmd_init(cfg_path: Path, args) -> int:
    if cfg_path.exists() and not args.force:
        print(f"{cfg_path} already exists (use --force to overwrite)")
        return 1
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    text = _example().replace('token = ""', f'token = "{secrets.token_hex(24)}"', 1)
    if args.folder:
        text = text.replace('path = ""', f'path = "{args.folder}"', 1)
    cfg_path.write_text(text)
    cfg_path.chmod(0o600)
    print(f"Wrote {cfg_path}\nEdit it to point at your books, then: wristreader check")
    return 0


def cmd_token(cfg_path: Path, args) -> int:
    cfg = config_mod.load(cfg_path)
    if cfg.server.token and not args.new:
        print(cfg.server.token)
        return 0
    new = secrets.token_hex(24)
    if cfg_path.exists():
        text = cfg_path.read_text()
        text, n = re.subn(r'(?m)^(token\s*=\s*)"[^"]*"', rf'\g<1>"{new}"', text, count=1)
        if n:
            cfg_path.write_text(text)
            print(f"{new}\n(saved in {cfg_path}; restart the server, then enter it in the watch app's settings)")
            return 0
    print(f"{new}\n(put this in [server] token in {cfg_path})")
    return 0


def _lib(cfg):
    from .library import Library
    from .store import Store
    return Library(cfg, Store(cfg.data_path / "state.db"))


def cmd_check(cfg_path: Path, args) -> int:
    cfg = config_mod.load(cfg_path)
    ok = True
    print(f"config: {cfg_path}" + ("" if cfg_path.exists() else "  (missing: run `wristreader init`)"))
    print(f"token:  {'set' if cfg.server.token else 'MISSING (wristreader token)'}")
    ok &= bool(cfg.server.token)
    lib = _lib(cfg)
    if not lib.sources:
        print("books:  no source; set [folder] path or [calibre] url")
        ok = False
    for s in lib.sources:
        try:
            n = len(s.entries())
            print(f"{s.name}: {n} readable books")
        except Exception as exc:
            print(f"{s.name}: FAILED: {exc}")
            ok = False
    if lib.bf:
        try:
            books, cursor = lib.bf.changed(lib.store.get("bfcursor"))
            from .bookfusion import record_changes
            record_changes(lib.store, books, cursor)
            print(f"BookFusion: OK ({len(books)} books reported)")
        except Exception as exc:
            print(f"BookFusion: FAILED: {exc}")
            ok = False
    else:
        print("BookFusion: not configured (optional)")
    return 0 if ok else 1


def cmd_books(cfg_path: Path, args) -> int:
    cfg = config_mod.load(cfg_path)
    lib = _lib(cfg)
    for bid, title, sub in lib.shelf():
        print(f"{bid:>11}  {title:<40}  {sub}")
    return 0


def cmd_serve(cfg_path: Path, args) -> int:
    from .server import serve
    cfg = config_mod.load(cfg_path)
    serve(cfg)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="wristreader", description="Stream your books to a Garmin watch.")
    ap.add_argument("-c", "--config", type=Path, help="config file (default ~/.config/wristreader/config.toml)")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="write a starter config with a fresh token")
    p.add_argument("--folder", help="your book folder")
    p.add_argument("--force", action="store_true")
    p = sub.add_parser("token", help="show the token (or --new to make another)")
    p.add_argument("--new", action="store_true")
    sub.add_parser("check", help="test the config, book sources and BookFusion")
    sub.add_parser("books", help="print the shelf the watch will show")
    sub.add_parser("serve", help="run the server")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.Formatter.converter = time.localtime
    cfg_path = args.config or config_mod.default_path()
    try:
        return {"init": cmd_init, "token": cmd_token, "check": cmd_check, "books": cmd_books,
                "serve": cmd_serve}[args.cmd](cfg_path, args)
    except (RuntimeError, ValueError) as exc:
        print(f"wristreader: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
