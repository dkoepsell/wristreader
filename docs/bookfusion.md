# BookFusion (optional)

With a BookFusion token, the server checks your BookFusion reading progress (every 10
minutes, and again whenever you open a book on the watch) so a book opens where you last
read it, on any device.

**What it uses.** BookFusion's sync endpoint for its Obsidian plugin, with your own token.
It is read only and returns your books' titles, progress and highlights, never their text,
so books must also be in your folder or Calibre library to be read on the watch. This is not
a documented public API: BookFusion may change it, and then this feature stops working
until WristReader is updated. Use it within BookFusion's terms of service.

**Getting the token.** In BookFusion's web app, open the integrations or Obsidian plugin
settings and create a token for the Obsidian plugin. Put it in the config:

```toml
[bookfusion]
token = "..."
```

then restart the server and run `wristreader check`.

**How books are matched.** By BookFusion's book id when your Calibre library has one in a
`bookfusion` identifier or custom column (the BookFusion Calibre plugin adds it); otherwise
by title, allowing for BookFusion's habit of dropping colons and cutting long titles. A
series name alone never matches, so book 2 of a series won't open at book 1's place.

**Exact places.** BookFusion reports progress as a percentage, which the watch turns into an
approximate place. For an exact one, highlight a few words where you stopped and put
`@here` in the highlight's note: the watch opens at that passage.

**Which place wins.** The most recent one. BookFusion's progress for a book you haven't
touched since the server started has no date; it wins if it is further along than the
watch's own place.
