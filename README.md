# WristReader

Read your own ebooks on a Garmin watch. A small server you run at home streams the text of
your EPUB, MOBI, AZW3 and PDF files to a Connect IQ app a few screens at a time, and
remembers where you stopped.

- **Page mode**: text laid out to fit the round screen, around the subscreen if your watch has one.
- **Speed mode**: one word at a time (two when that is faster to draw), 100 to 300 words a minute, paced by the clock so the speed you set is the speed you get.
- **Focus bolding** (optional): the opening letters of each word in bold, so the eye has somewhere to land.
- **White on black or black on white**, chapter list, minutes left in the chapter.
- **Your place**: saved when you leave a book; with the optional BookFusion link, books also open where you last read on your phone or tablet.

Books come from a **folder** of files, a **Calibre** library (through Calibre's content
server), or both. No book leaves your own machines except through your own HTTPS link to
your watch. Books with DRM can't be read.

Tested on the **Instinct 3 Solar 45 mm**. The manifest also lists eleven round
Fenix, Epix, Forerunner, Venu and Vivoactive models: these should work but are untested.
Please report how they look in an issue.

```
 books (folder / Calibre)        your server                   phone             watch
 ───────────────────────►  wristreader serve  ◄── HTTPS ──  Garmin Connect  ◄──  WristReader
                             (+ BookFusion)                    (relay)
```

## Quick start (about 10 minutes)

**1. Run the server** (Python 3.11 or newer; Linux, macOS, Windows or a Raspberry Pi):

```sh
pip install "wristreader[all] @ git+https://github.com/dkoepsell/wristreader#subdirectory=server"
wristreader init --folder ~/Books      # writes ~/.config/wristreader/config.toml with a fresh token
wristreader check                      # finds your books?
wristreader serve
```

`[all]` adds PDF and MOBI/AZW3 support; EPUB alone needs nothing extra. To use Calibre
instead of (or as well as) a folder, start Calibre's content server (Preferences > Sharing
over the net) and set `[calibre] url` in the config.

**2. Give it an HTTPS address.** The watch reaches the server through Garmin's phone app,
which only connects to HTTPS addresses with a valid certificate. The easiest free option is
Tailscale Funnel: `tailscale funnel --bg 8788` gives you `https://<machine>.<tailnet>.ts.net`.
See [docs/https.md](docs/https.md) for Cloudflare Tunnel and other options.

Check it from your phone's browser: `https://your-address/health` should say `{"ok": true}`.

**3. Install the watch app** and enter the address and token. See
[watch/README.md](watch/README.md): build it with the Connect IQ SDK, then either install
it as a private beta app (settings editable in Garmin Connect) or copy it over USB.

**4. Read.** Open WristReader on the watch, pick a book.

## Controls

| Button | Page mode | Speed mode |
|---|---|---|
| START | next page | play / pause |
| DOWN | next page | slower |
| UP | previous page | faster |
| Hold UP (menu) | mode, chapters, colors, focus bold, save | same |
| BACK | save your place and leave | same |

On touch watches, the same actions map to taps and swipes the usual way.

## Keep it running

`server/systemd/wristreader.service` runs it as a user service on Linux (instructions in the
file). Any process manager works: it is one command, `wristreader serve`.

## BookFusion (optional)

If you read in [BookFusion](https://www.bookfusion.com), WristReader can open each book where
you left off there, even if you last read it on a tablet. It reads your progress through the
endpoint BookFusion provides for its Obsidian plugin, using your own token. That endpoint is
not a documented public API and could change. See [docs/bookfusion.md](docs/bookfusion.md).

## More

- [docs/API.md](docs/API.md): the four HTTP routes, if you want to write your own server
- [docs/https.md](docs/https.md): HTTPS options
- `wristreader books` prints the shelf the watch will show; `wristreader token --new` replaces the token

## Notes

"Bionic Reading" is a trademark of Bionic Reading AG; WristReader's focus bolding is a
simple, independent implementation of the long-standing idea of emphasising word openings
and is not affiliated with them.

The watch fonts are rendered from DejaVu ([license](watch/FONTS-LICENSE.txt)). WristReader
itself is MIT licensed.
