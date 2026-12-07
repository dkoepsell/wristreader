using Toybox.Application;
using Toybox.Graphics;
using Toybox.Lang;
using Toybox.Math;
using Toybox.PersistedContent;
using Toybox.System;
using Toybox.Timer;
using Toybox.WatchUi;

// The reading screen. A buffer of book text (buf, starting at absolute position bufStart)
// is refilled from the server ahead of where you are, so turning pages never waits on
// Bluetooth. Page mode lays text out row by row to fit the screen (round or square) and stay
// clear of a subscreen if the watch has one; speed mode shows one or two words at a time.
// Positions are designed for a 176-pixel screen and scaled with sc() for others.
class PageView extends WatchUi.View {

    var bookId;
    var title;
    var fRead;
    var fWord;
    var fSmall;
    var fMid;
    var fBold;
    var fWordReg;
    var focus = true;        // Jiffy Reader-style bold word openings

    var buf = "";
    var bufStart = 0;
    var bufEnd = 0;          // absolute end of buf
    var total = 0;           // book length in characters
    var chapters = [];       // [[pos, title, chapterEnd]] for chunks seen
    var curPos = -1;         // first character on screen (or the current word)
    var nextPos = 0;         // first character of the next page (set by layout)
    var history = [];        // previous page starts, for UP
    var fetching = false;
    var status = "Opening...";
    var turns = 0;
    var fromSrc = "";        // where the opening place came from: BF, rM or W
    var openPos = -1;        // where this session started; unmoved sessions save nothing

    var rows = [];           // [y, left, right] for each text row
    var lh = 17;
    var sub = null;          // the subscreen box [x, y, w] or null: then status goes on top

    var wordMode = false;
    var playing = false;
    var wpm = 280;
    var word = "";
    var timer = null;
    // Speed-mode clock: each word is due at playStart + (weights so far) x base, so drawing
    // time never piles up, and pauses at punctuation come out of the stated speed.
    var playStart = 0;
    var weightSum = 0.0;
    var wordsPlayed = 0;
    const AVG_WEIGHT = 1.12;
    var drawMs = 120.0;      // how long a speed-mode frame takes to draw (running average)    // typical prose: ~1 in 12 words ends a sentence, ~1 in 10 a clause

    function initialize(id, t) {
        View.initialize();
        bookId = id;
        title = t;
        var saved = Application.Storage.getValue("wpm");
        if (saved != null) { wpm = saved; }
        if (wpm > 300) { wpm = 300; }
        focus = Application.Storage.getValue("focus") != false;
        var m = Application.Storage.getValue("mode");
        wordMode = (m != null && m.equals("word"));
    }

    function onLayout(dc) {
        fRead = WatchUi.loadResource(Rez.Fonts.Read);
        fWord = WatchUi.loadResource(Rez.Fonts.Word);
        fSmall = WatchUi.loadResource(Rez.Fonts.Small);
        fMid = WatchUi.loadResource(Rez.Fonts.Mid);
        fBold = WatchUi.loadResource(Rez.Fonts.ReadBold);
        fWordReg = WatchUi.loadResource(Rez.Fonts.WordReg);
        lh = dc.getFontHeight(fRead);
        var w = dc.getWidth();
        var h = dc.getHeight();
        // Rows: inside the round lens (or the rectangle), with any subscreen cut out.
        sub = null;
        var ringY = -1;
        var ringX = w;
        if (WatchUi has :getSubscreen) {
            var box = WatchUi.getSubscreen();
            if (box != null) {
                sub = [box.x, box.y, box.width];
                ringY = box.y + box.height + 8;
                ringX = box.x - 9;
            }
        }
        var top = sc(dc, 6);
        if (sub == null) { top = sc(dc, 10) + dc.getFontHeight(fSmall) + sc(dc, 4); }   // status line on top
        var rect = System.getDeviceSettings().screenShape == System.SCREEN_SHAPE_RECTANGLE;
        var c = w / 2;
        var cy = h / 2;
        var R = c;
        rows = [];
        var y = top;
        while (y + lh <= h - sc(dc, 4)) {
            var l = sc(dc, 6);
            var r = w - sc(dc, 6);
            var ok = true;
            if (!rect) {
                var dy = (y - cy).abs();
                var dy2 = (y + lh - cy).abs();
                if (dy2 > dy) { dy = dy2; }
                ok = dy < R;
                if (ok) {
                    var half = Math.sqrt(R * R - dy * dy) - sc(dc, 5);
                    l = (c - half).toNumber();
                    r = (c + half).toNumber();
                }
            }
            if (ok) {
                if (y < ringY && r > ringX) { r = ringX; }
                if (r - l >= sc(dc, 70)) { rows.add([y, l, r]); }
            }
            y += lh;
        }
    }

    function onShow() {
        if (curPos < 0 && !fetching) { fetch(null, false, :open); }
    }

    function onHide() {
        stopTimer();
    }

    // ---------------------------------------------------------------- network

    var _pendingKind = null;

    function fetch(pos, back, kind) {
        fetching = true;
        _pendingKind = kind;
        var p = { "book" => bookId };
        if (pos != null) { p["pos"] = pos; }
        if (back) { p["back"] = 1; }
        serverGet("/read", p, method(:onChunk));
    }

    function retryOpen() as Void {
        fetch(null, false, :open);
    }

    function onChunk(code as Lang.Number, data as Null or Lang.ByteArray or Lang.Dictionary or Lang.String or PersistedContent.Iterator) as Void {
        fetching = false;
        var kind = _pendingKind;
        if (code != 200 || !(data instanceof Lang.Dictionary)) {
            if (curPos < 0 || kind == :jump) { status = netError(code); }
            WatchUi.requestUpdate();
            return;
        }
        if (data["wait"] != null) {
            status = (data["msg"] != null) ? data["msg"].toString()
                                           : "Preparing this book (first time only)...";
            WatchUi.requestUpdate();
            var t = new Timer.Timer();
            t.start(method(:retryOpen), 2500, false);
            return;
        }
        if (data["error"] != null) {
            status = data["error"].toString();
            WatchUi.requestUpdate();
            return;
        }
        var text = data["text"].toString();
        var pos = data["pos"];
        var nxt = data["next"];
        total = data["len"];
        chapters.add([pos, data["ch"] == null ? "" : data["ch"].toString(), data["chEnd"]]);
        if (chapters.size() > 6) { chapters = chapters.slice(chapters.size() - 6, null); }

        if (kind == :open) {
            fromSrc = (data["from"] != null) ? data["from"].toString() : "";
            openPos = pos;
        }
        if (kind == :open || kind == :jump) {
            buf = text;
            bufStart = pos;
            bufEnd = nxt;
            curPos = pos;
            history = [];
            status = "";
        } else if (kind == :ahead) {
            // keep a little behind the current page, drop the rest
            var keepFrom = curPos - 400;
            if (keepFrom < bufStart) { keepFrom = bufStart; }
            buf = buf.substring(keepFrom - bufStart, buf.length()) + text;
            bufStart = keepFrom;
            bufEnd = nxt;
        } else if (kind == :behind) {
            buf = text + buf;
            bufStart = pos;
            if (buf.length() > 2400) {
                buf = buf.substring(0, 2400);
                bufEnd = bufStart + 2400;
            }
            goBack();
        }
        WatchUi.requestUpdate();
    }

    function needAhead() {
        if (!fetching && bufEnd < total && bufEnd - (wordMode ? curPos : nextPos) < 350) {
            fetch(bufEnd, false, :ahead);
        }
    }

    function moved() {
        if (curPos < 0) { return false; }
        if (openPos == -100) { return true; }          // jumped to a chapter
        return openPos >= 0 && (curPos - openPos).abs() > 40;
    }

    function save() {
        if (moved()) {
            serverGet("/mark", { "book" => bookId, "pos" => curPos }, method(:onMarked));
        }
    }

    var lastPhrase = "";
    var exiting = false;

    function onMarked(code as Lang.Number, data as Null or Lang.ByteArray or Lang.Dictionary or Lang.String or PersistedContent.Iterator) as Void {
        if (!exiting) { return; }
        var msg = "Couldn't save your place (" + code.format("%d") + ").";
        if (code == 200 && data instanceof Lang.Dictionary && data["ok"] == true) {
            msg = "Saved at " + data["pct"].format("%d") + "%.";
            if (data["phrase"] != null) { msg += " Near: \"" + data["phrase"].toString() + "\""; }
        }
        WatchUi.switchToView(new MessageView(msg), new ExitDelegate(), WatchUi.SLIDE_IMMEDIATE);
    }

    function exit() {
        stopTimer();
        if (!moved()) {                     // only looked: leave every device's place alone
            WatchUi.popView(WatchUi.SLIDE_RIGHT);
            return;
        }
        exiting = true;
        status = "Saving...";
        WatchUi.requestUpdate();
        save();
    }

    // ---------------------------------------------------------------- paging

    function forward() {
        if (curPos < 0 || nextPos <= curPos) { return; }
        if (nextPos >= total) { return; }
        if (nextPos >= bufEnd) { needAhead(); return; }   // still arriving
        history.add(curPos);
        fromSrc = "";
        if (history.size() > 40) { history = history.slice(1, null); }
        curPos = nextPos;
        turns += 1;
        if (turns % 15 == 0 && !fetching) { save(); }    // keep the server current
        WatchUi.requestUpdate();
    }

    function backward() {
        if (curPos <= 0) { return; }
        if (history.size() > 0) {
            curPos = history[history.size() - 1];
            history = history.slice(0, history.size() - 1);
            WatchUi.requestUpdate();
            return;
        }
        if (curPos - bufStart < 200 && bufStart > 0) {
            if (!fetching) { fetch(bufStart, true, :behind); }
            return;
        }
        goBack();
        WatchUi.requestUpdate();
    }

    // Without history (we opened mid-book): step back about one page, to a word start.
    function goBack() {
        var target = curPos - 150;
        if (target < bufStart) { target = bufStart; }
        var seg = buf.substring(target - bufStart, curPos - bufStart);
        var sp = seg.find(" ");
        curPos = (sp != null && target > bufStart) ? target + sp + 1 : target;
    }

    // ---------------------------------------------------------------- focus bolding
    // Jiffy Reader / Bionic Reading style: the opening letters of each word in bold, so
    // the eye lands on them. 1-3 letters: the first; longer words: the first half.
    function isAlnum(ch) {
        var n = ch.toNumber();
        return (n >= 48 && n <= 57) || (n >= 65 && n <= 90) || (n >= 97 && n <= 122);
    }

    function splitWord(w) {
        var cs = w.toCharArray();
        var i = 0;
        while (i < cs.size() && !isAlnum(cs[i])) { i++; }     // leading quotes etc.
        var letters = 0;
        for (var j = i; j < cs.size(); j++) { if (isAlnum(cs[j])) { letters++; } }
        if (letters == 0) { return [w, ""]; }
        var k = (letters <= 3) ? 1 : (letters + 1) / 2;
        var c = 0;
        while (i < cs.size() && c < k) {
            if (isAlnum(cs[i])) { c++; }
            i++;
        }
        return [w.substring(0, i), w.substring(i, w.length())];
    }

    function wordWidth(dc, w) {
        if (!focus) { return dc.getTextWidthInPixels(w, fRead); }
        var p = splitWord(w);
        return dc.getTextWidthInPixels(p[0], fBold) + dc.getTextWidthInPixels(p[1], fRead);
    }

    // Lay out one page from curPos: [[y, l, r, [words], width]], and set nextPos.
    function layout(dc) {
        var out = [];
        var off = curPos - bufStart;
        var lim = off + 420;
        if (lim > buf.length()) { lim = buf.length(); }
        if (off < 0 || off >= lim) { nextPos = curPos; return out; }
        var s = buf.substring(off, lim);
        var cs = s.toCharArray();
        var n = cs.size();
        var sp = dc.getTextWidthInPixels(" ", fRead);
        var ri = 0;
        var words = [];
        var lw = 0;
        var i = 0;
        var consumed = 0;
        while (ri < rows.size()) {
            while (i < n && cs[i] == ' ') { i++; }
            if (i >= n) { break; }
            var a = i;
            while (i < n && cs[i] != ' ' && cs[i] != '\n') { i++; }
            if (i >= n && lim < buf.length()) { break; }      // word cut by the window
            if (i >= n && bufEnd < total) { break; }          // or by the buffer: wait for more
            var w = s.substring(a, i);
            var nl = (i < n && cs[i] == '\n');
            var row = rows[ri];
            var ww = wordWidth(dc, w);
            var add = (words.size() == 0) ? ww : lw + sp + ww;
            if (add <= row[2] - row[1] || words.size() == 0) {
                words.add(w);
                lw = add;
                consumed = i;
                if (nl) {
                    out.add([row[0], row[1], row[2], words, lw]);
                    ri++;
                    words = [];
                    lw = 0;
                    i++;
                    consumed = i;
                }
            } else {
                out.add([row[0], row[1], row[2], words, lw]);
                ri++;
                words = [];
                lw = 0;
                i = a;                                        // this word starts the next row
                consumed = a;
            }
        }
        if (words.size() > 0 && ri < rows.size()) {
            out.add([rows[ri][0], rows[ri][1], rows[ri][2], words, lw]);
        }
        nextPos = curPos + consumed;
        return out;
    }

    function drawRow(dc, r) {
        var sp = dc.getTextWidthInPixels(" ", fRead);
        var x = (r[1] + r[2]) / 2 - r[4] / 2;
        var words = r[3];
        for (var k = 0; k < words.size(); k++) {
            var w = words[k];
            if (focus) {
                var p = splitWord(w);
                dc.drawText(x, r[0], fBold, p[0], Graphics.TEXT_JUSTIFY_LEFT);
                x += dc.getTextWidthInPixels(p[0], fBold);
                dc.drawText(x, r[0], fRead, p[1], Graphics.TEXT_JUSTIFY_LEFT);
                x += dc.getTextWidthInPixels(p[1], fRead);
            } else {
                dc.drawText(x, r[0], fRead, w, Graphics.TEXT_JUSTIFY_LEFT);
                x += dc.getTextWidthInPixels(w, fRead);
            }
            x += sp;
        }
    }

    // ---------------------------------------------------------------- speed mode

    function resetClock() {
        playStart = System.getTimer();
        weightSum = 0.0;
        wordsPlayed = 0;
    }

    function startWords() {
        wordMode = true;
        playing = true;
        Application.Storage.setValue("mode", "word");
        resetClock();
        tick();
    }

    function stopTimer() {
        if (timer != null) { timer.stop(); }
        playing = false;
    }

    function schedule(ms) {
        if (timer == null) { timer = new Timer.Timer(); } else { timer.stop(); }
        timer.start(method(:tick), ms, false);
    }

    function wordWeight(w) {
        if (w.length() == 0) { return 1.0; }
        var last = w.substring(w.length() - 1, w.length());
        if (last.equals(".") || last.equals("?") || last.equals("!")) { return 1.8; }
        if (last.equals(",") || last.equals(";") || last.equals(":")) { return 1.3; }
        return 1.0;
    }

    // The next word at or after buffer offset off: [word, offset after it], or null if the
    // buffer may have cut it (more text still to come).
    function nextWord(off) {
        var lim = off + 40;
        if (lim > buf.length()) { lim = buf.length(); }
        var s = buf.substring(off, lim);
        var cs = s.toCharArray();
        var i = 0;
        while (i < cs.size() && (cs[i] == ' ' || cs[i] == '\n')) { i++; }
        var a = i;
        while (i < cs.size() && cs[i] != ' ' && cs[i] != '\n') { i++; }
        if (i >= cs.size() && bufEnd < total && lim == buf.length()) { return null; }
        return [s.substring(a, i), off + i];
    }

    function pageMode() {
        stopTimer();
        wordMode = false;
        history = [];
        Application.Storage.setValue("mode", "page");
        WatchUi.requestUpdate();
    }

    function tick() as Void {
        if (!playing) { return; }
        var off = curPos - bufStart;
        var first = (off >= 0 && off < buf.length()) ? nextWord(off) : null;
        if (first == null) {
            needAhead();                                       // waiting for text: try soon
            schedule(400);
            return;
        }
        word = first[0];
        var weight = wordWeight(word);
        var used = first[1];
        var base = 60000.0 / wpm / AVG_WEIGHT;
        // Too fast to draw one word per frame? Show two short words together: the words per
        // minute stay true and each frame gets twice the time.
        if (drawMs + 40 > base * 0.85 && word.length() <= 8 && weight == 1.0
                && used < buf.length()) {
            var second = nextWord(used);
            if (second != null && second[0].length() > 0 && second[0].length() <= 8) {
                word = word + " " + second[0];
                weight += wordWeight(second[0]);
                used = second[1];
                wordsPlayed += 1;
            }
        }
        curPos = bufStart + used;
        if (curPos >= total) { playing = false; }
        needAhead();
        WatchUi.requestUpdate();

        weightSum += weight;
        wordsPlayed += 1;
        var now = System.getTimer();
        var due = playStart + (weightSum * base).toNumber();
        var ms = due - now;
        if (ms < -1500) {                     // fell far behind (waiting on the phone): restart
            resetClock();
            ms = (base * weight).toNumber();
        }
        if (ms < 15) { ms = 15; }
        if (playing) { schedule(ms); }
    }

    function togglePlay() {
        if (playing) { stopTimer(); WatchUi.requestUpdate(); }
        else { playing = true; resetClock(); tick(); }
    }

    // Words per minute actually shown since play (or the last speed change).
    function measured() {
        var el = System.getTimer() - playStart;
        if (wordsPlayed < 15 || el <= 0) { return null; }
        return (wordsPlayed * 60000.0 / el).toNumber();
    }

    function speed(delta) {
        wpm += delta;
        if (wpm < 100) { wpm = 100; }
        if (wpm > 300) { wpm = 300; }
        Application.Storage.setValue("wpm", wpm);
        resetClock();
        WatchUi.requestUpdate();
    }

    // ---------------------------------------------------------------- drawing

    function chapterInfo() {
        var ch = "";
        var end = total;
        for (var i = 0; i < chapters.size(); i++) {
            if (chapters[i][0] <= curPos) {
                ch = chapters[i][1];
                end = chapters[i][2];
            }
        }
        return [ch, end];
    }

    function onUpdate(dc) {
        dc.setColor(fgColor(), bgColor());
        dc.clear();
        if (curPos < 0 || status.length() > 0) {
            drawWrapped(dc, title, fSmall, sc(dc, 40), sc(dc, 120));
            drawWrapped(dc, status, fSmall, sc(dc, 80), sc(dc, 140));
            drawSub(dc);
            return;
        }
        if (wordMode) {
            var t0 = System.getTimer();
            drawWord(dc);
            drawSub(dc);
            drawMs = drawMs * 0.8 + (System.getTimer() - t0) * 0.2;
            return;
        } else {
            var lines = layout(dc);
            dc.setColor(fgColor(), Graphics.COLOR_TRANSPARENT);
            for (var i = 0; i < lines.size(); i++) {
                drawRow(dc, lines[i]);
            }
            if (lines.size() == 0) {
                drawWrapped(dc, nextPos >= total ? "The end." : "Loading...", fSmall, sc(dc, 80), sc(dc, 140));
            }
            needAhead();
        }
        drawSub(dc);
    }

    function drawWord(dc) {
        var w = dc.getWidth();
        var c = w / 2;
        var cy = dc.getHeight() / 2;
        var big = dc.getTextWidthInPixels(word, fWord) <= w - sc(dc, 16);
        var fB = big ? fWord : fBold;            // bold part
        var fR = big ? fWordReg : fRead;         // regular part
        var yy = cy - sc(dc, big ? 18 : 10);
        dc.setColor(fgColor(), Graphics.COLOR_TRANSPARENT);
        dc.drawLine(c, cy - sc(dc, 26), c, cy - sc(dc, 20));
        dc.drawLine(c, cy + sc(dc, 16), c, cy + sc(dc, 22));
        if (word.find(" ") != null) {
            drawPair(dc, c, w);
        } else if (focus) {
            // The boundary between bold and regular sits under the marks: a fixed focus point.
            var p = splitWord(word);
            var wb = dc.getTextWidthInPixels(p[0], fB);
            var wr = dc.getTextWidthInPixels(p[1], fR);
            var x = c - wb;
            var m = sc(dc, 8);
            if (x < m) { x = m; }
            if (x + wb + wr > w - m) { x = w - m - wb - wr; }
            dc.drawText(x, yy, fB, p[0], Graphics.TEXT_JUSTIFY_LEFT);
            dc.drawText(x + wb, yy, fR, p[1], Graphics.TEXT_JUSTIFY_LEFT);
        } else {
            dc.drawText(c, yy, big ? fWord : fRead, word, Graphics.TEXT_JUSTIFY_CENTER);
        }
        var hint = wpm.format("%d") + " wpm";
        var real = measured();
        if (real != null) { hint += " (" + real.format("%d") + ")"; }
        if (!playing) { hint = "paused  " + hint; }
        dc.drawText(c, cy + sc(dc, 36), fSmall, hint, Graphics.TEXT_JUSTIFY_CENTER);
        // progress bar
        var bx = sc(dc, 30);
        var by = cy + sc(dc, 56);
        dc.setColor(fgColor(), bgColor());
        dc.drawRectangle(bx, by, w - 2 * bx, sc(dc, 5));
        if (total > 0) {
            var fw = ((w - 2 * bx - 4) * curPos / total).toNumber();
            if (fw > 0) { dc.fillRectangle(bx + 2, by + 2, fw, sc(dc, 5) - 4 > 0 ? sc(dc, 5) - 4 : 1); }
        }
    }

    // Two words together, centred; big type if they fit, else the reading size.
    function drawPair(dc, c, w) {
        var parts = [word.substring(0, word.find(" ")), word.substring(word.find(" ") + 1, word.length())];
        var cy = dc.getHeight() / 2;
        var sets = [[fWord, fWordReg, cy - sc(dc, 18)], [fBold, fRead, cy - sc(dc, 10)]];
        for (var k = 0; k < sets.size(); k++) {
            var fB = sets[k][0];
            var fR = sets[k][1];
            var sp = dc.getTextWidthInPixels(" ", fR);
            var total2 = sp;
            var pieces = [];
            for (var j = 0; j < 2; j++) {
                var pr = focus ? splitWord(parts[j]) : ["", parts[j]];
                pieces.add(pr);
                total2 += dc.getTextWidthInPixels(pr[0], fB) + dc.getTextWidthInPixels(pr[1], fR);
            }
            if (total2 <= w - sc(dc, 16) || k == sets.size() - 1) {
                var x = c - total2 / 2;
                for (var j = 0; j < 2; j++) {
                    dc.drawText(x, sets[k][2], fB, pieces[j][0], Graphics.TEXT_JUSTIFY_LEFT);
                    x += dc.getTextWidthInPixels(pieces[j][0], fB);
                    dc.drawText(x, sets[k][2], fR, pieces[j][1], Graphics.TEXT_JUSTIFY_LEFT);
                    x += dc.getTextWidthInPixels(pieces[j][1], fR) + sp;
                }
                return;
            }
        }
    }

    // Percent read and minutes left in the chapter: in the subscreen if the watch has one,
    // otherwise on a line across the top.
    function drawSub(dc) {
        var line = "...";
        var pct = null;
        if (total > 0 && curPos >= 0) {
            pct = (100 * curPos / total).toNumber();
            var info = chapterInfo();
            var rate = (wordMode ? wpm : 250) * 6;                 // characters a minute
            var left = ((info[1] - curPos) / rate.toFloat()).toNumber();
            if (left < 0) { left = 0; }
            var src = {"BF" => "from BookFusion", "rM" => "from reMarkable", "W" => "from watch"};
            line = (fromSrc.length() > 0 && src[fromSrc] != null) ? src[fromSrc]
                                                                  : left.format("%d") + " min";
        }
        if (sub == null) {
            var top = (pct == null) ? line : pct.format("%d") + "%   " + line;
            dc.setColor(fgColor(), Graphics.COLOR_TRANSPARENT);
            dc.drawText(dc.getWidth() / 2, sc(dc, 10), fSmall, top, Graphics.TEXT_JUSTIFY_CENTER);
            return;
        }
        var bw = sub[2];
        var x = sub[0] + bw / 2;
        var y = sub[1] + bw / 2;
        dc.setColor(fgColor(), fgColor());                 // the opposite of the page
        dc.fillCircle(x, y, bw / 2);
        dc.setColor(bgColor(), Graphics.COLOR_TRANSPARENT);
        if (pct == null) {
            dc.drawText(x, y - 10, fSmall, "...", Graphics.TEXT_JUSTIFY_CENTER);
            return;
        }
        dc.drawText(x, y - 22, fMid, pct.format("%d") + "%", Graphics.TEXT_JUSTIFY_CENTER);
        dc.drawText(x, y + 4, fSmall, line, Graphics.TEXT_JUSTIFY_CENTER);
    }

    // ---------------------------------------------------------------- chapters

    function openChapters() {
        stopTimer();
        serverGet("/toc", { "book" => bookId }, method(:onToc));
    }

    function onToc(code as Lang.Number, data as Null or Lang.ByteArray or Lang.Dictionary or Lang.String or PersistedContent.Iterator) as Void {
        if (code != 200 || !(data instanceof Lang.Dictionary) || !(data["chs"] instanceof Lang.Array)) {
            return;
        }
        var chs = data["chs"];
        var m = new WatchUi.Menu2({ :title => "Chapters" });
        for (var i = 0; i < chs.size(); i++) {
            m.addItem(new WatchUi.MenuItem(chs[i][0].toString(), null, chs[i][1], null));
        }
        WatchUi.pushView(m, new ChapterDelegate(self), WatchUi.SLIDE_LEFT);
    }

    function jump(pos) {
        openPos = -100;                     // a deliberate jump: saving it is wanted
        curPos = -1;
        status = "Opening chapter...";
        chapters = [];
        fetch(pos, false, :jump);
        WatchUi.requestUpdate();
    }
}

// ------------------------------------------------------------------ input

class PageDelegate extends WatchUi.BehaviorDelegate {
    var v;
    function initialize(view) {
        BehaviorDelegate.initialize();
        v = view;
    }
    function onNextPage() {                 // DOWN
        if (v.wordMode) { v.speed(-10); } else { v.forward(); }
        return true;
    }
    function onPreviousPage() {             // UP
        if (v.wordMode) { v.speed(10); } else { v.backward(); }
        return true;
    }
    function onSelect() {                   // START
        if (v.curPos < 0) { v.retryOpen(); return true; }
        if (v.wordMode) { v.togglePlay(); } else { v.forward(); }
        return true;
    }
    function onBack() {                     // BACK: save and leave
        v.exit();
        return true;
    }
    function onMenu() {                     // hold UP (MENU)
        v.stopTimer();
        var m = new WatchUi.Menu2({ :title => v.title });
        m.addItem(new WatchUi.MenuItem(v.wordMode ? "Page mode" : "Speed mode", null, :mode, null));
        m.addItem(new WatchUi.MenuItem("Chapters", null, :chapters, null));
        m.addItem(new WatchUi.MenuItem(inverted() ? "White on black" : "Black on white", null, :colors, null));
        m.addItem(new WatchUi.MenuItem(v.focus ? "Focus bold: off" : "Focus bold: on", null, :focus, null));
        m.addItem(new WatchUi.MenuItem("Save place", null, :save, null));
        m.addItem(new WatchUi.MenuItem("Save and exit", null, :exit, null));
        WatchUi.pushView(m, new ReaderMenuDelegate(v), WatchUi.SLIDE_UP);
        return true;
    }
}

class ReaderMenuDelegate extends WatchUi.Menu2InputDelegate {
    var v;
    function initialize(view) {
        Menu2InputDelegate.initialize();
        v = view;
    }
    function onSelect(item) {
        var id = item.getId();
        WatchUi.popView(WatchUi.SLIDE_DOWN);
        if (id == :mode) {
            if (v.wordMode) { v.pageMode(); } else { v.startWords(); }
        } else if (id == :chapters) {
            v.openChapters();
        } else if (id == :focus) {
            v.focus = !v.focus;
            Application.Storage.setValue("focus", v.focus);
            WatchUi.requestUpdate();
        } else if (id == :colors) {
            Application.Storage.setValue("invert", !inverted());
            WatchUi.requestUpdate();
        } else if (id == :save) {
            v.save();
        } else if (id == :exit) {
            v.exit();
        }
    }
}

class ChapterDelegate extends WatchUi.Menu2InputDelegate {
    var v;
    function initialize(view) {
        Menu2InputDelegate.initialize();
        v = view;
    }
    function onSelect(item) {
        WatchUi.popView(WatchUi.SLIDE_RIGHT);
        v.jump(item.getId());
    }
}
