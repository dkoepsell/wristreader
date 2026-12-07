# Server API

The watch app needs only these routes, so any server that answers them will work. All
are `GET` (Garmin's phone relay drops some POSTs) and return JSON. Every route except
`/health` needs the header `Authorization: Bearer <token>`.

Text must be plain ASCII: the watch fonts have no other characters.

## `GET /health`

`{"ok": true}`. No token. Handy for checking the HTTPS address from a browser.

## `GET /books`

The shelf, in the order to show it:

```json
{"books": [[1000123456, "The Concept of Law", "37%  watch"],
           [42, "Dungeon Crawler Carl", "new"]]}
```

Each entry is `[book id, title, subtitle]`. Ids are integers below 2^31 (the watch uses
32-bit numbers). An id of 0 means "listed but not readable".

Or, while the server needs a moment: `{"wait": true, "msg": "Checking BookFusion..."}`.
The watch shows `msg` and asks again after 2.5 seconds.

## `GET /read?book=<id>[&pos=<n>][&back=1]`

About 700 characters of text starting at character `pos` (or ending at `pos` with
`back=1`), cut at word boundaries:

```json
{"text": "...", "pos": 5120, "next": 5815, "len": 412233,
 "pct": 1, "ch": "Chapter 3", "chEnd": 9100, "from": "W"}
```

- `pos`, `next`: where this text starts and where the next request should start
- `len`: the book's length in characters; `pct`: `pos` as a percentage
- `ch`, `chEnd`: the chapter at `pos` and where the next chapter starts
- `from` (only when `pos` was omitted): where the opening place came from: `"W"` the
  watch, `"BF"` BookFusion, `""` the start of the book

Without `pos` the server picks the place to open at. Paragraphs are separated by `\n`.

`{"wait": true, "msg": "..."}` while the book is being prepared, or
`{"error": "..."}` if it can't be read.

## `GET /toc?book=<id>`

`{"chs": [["Chapter 1", 0], ["Chapter 2", 18234], ...]}`: titles (24 characters at most)
and start positions. At most 80.

## `GET /mark?book=<id>&pos=<n>`

Save the reading position. `{"ok": true, "pct": 37, "phrase": "the first words there"}`.
