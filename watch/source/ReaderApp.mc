using Toybox.Application;
using Toybox.Communications;
using Toybox.Graphics;
using Toybox.Lang;
using Toybox.PersistedContent;
using Toybox.Timer;
using Toybox.WatchUi;

// WristReader: your books, streamed from your own WristReader server a few screens at a time.
//   library  -> GET /books
//   reading  -> GET /read, /toc, /mark   (see PageView.mc and docs/API.md)

// Screen sizes differ: positions are designed for a 176-pixel screen and scaled from there.
function sc(dc, v) {
    return (v * dc.getHeight() / 176.0).toNumber();
}

function configured() {
    var u = Application.Properties.getValue("serverUrl");
    var t = Application.Properties.getValue("token");
    return u != null && u.toString().length() > 8 && t != null && t.toString().length() > 0;
}

// One GET to the server with the token; callback gets (code, data).
function serverGet(path as Lang.String, params as Lang.Dictionary or Null, cb as Lang.Method) as Void {
    var base = Application.Properties.getValue("serverUrl");
    var token = Application.Properties.getValue("token");
    Communications.makeWebRequest(
        base + path,
        params,
        {
            :method => Communications.HTTP_REQUEST_METHOD_GET,
            :headers => { "Authorization" => "Bearer " + token },
            :responseType => Communications.HTTP_RESPONSE_CONTENT_TYPE_JSON
        },
        cb
    );
}

// Colors: white on black (default) or black on white, chosen in the reading menu.
function inverted() {
    return Application.Storage.getValue("invert") == true;
}
function fgColor() {
    return inverted() ? Graphics.COLOR_BLACK : Graphics.COLOR_WHITE;
}
function bgColor() {
    return inverted() ? Graphics.COLOR_WHITE : Graphics.COLOR_BLACK;
}

function netError(code) {
    if (code == -104) { return "Phone not connected. Open Garmin Connect, then START."; }
    if (code == -300) { return "Timed out. START to retry."; }
    if (code == 401) { return "The server refused the token. Check it in the app settings."; }
    if (code == 404) { return "Wrong server URL? Check it in the app settings."; }
    if (code == -400 || code == -402) { return "The server's reply wasn't understood. Is the URL right?"; }
    return "Error " + code.format("%d") + ". START to retry.";
}

class ReaderApp extends Application.AppBase {

    function initialize() {
        AppBase.initialize();
    }

    function getInitialView() {
        var v = new LibraryLoadingView();
        return [ v, new LibraryLoadingDelegate(v) ];
    }
}

// ------------------------------------------------------------------ library

class LibraryLoadingView extends WatchUi.View {

    var msg = "Loading library...";
    var fSmall;

    function initialize() {
        View.initialize();
    }

    function onLayout(dc) {
        fSmall = WatchUi.loadResource(Rez.Fonts.Small);
    }

    function onShow() {
        load();
    }

    function load() as Void {
        if (!configured()) {
            msg = "Set the server URL and token in this app's settings in Garmin Connect on your phone.";
            WatchUi.requestUpdate();
            return;
        }
        if (msg.find("Checking") == null) { msg = "Loading library..."; }
        WatchUi.requestUpdate();
        serverGet("/books", null, method(:onBooks));
    }

    function onBooks(code as Lang.Number, data as Null or Lang.ByteArray or Lang.Dictionary or Lang.String or PersistedContent.Iterator) as Void {
        if (code == 200 && data instanceof Lang.Dictionary && data["wait"] != null) {
            msg = (data["msg"] != null) ? data["msg"].toString() : "One moment...";
            WatchUi.requestUpdate();
            var t = new Timer.Timer();
            t.start(method(:load), 2500, false);
            return;
        }
        if (code != 200 || !(data instanceof Lang.Dictionary) || !(data["books"] instanceof Lang.Array)) {
            msg = netError(code);
            WatchUi.requestUpdate();
            return;
        }
        var books = data["books"];
        if (books.size() == 0) {
            msg = "No books yet. Add EPUBs to your book folder or Calibre library.";
            WatchUi.requestUpdate();
            return;
        }
        var menu = new WatchUi.Menu2({ :title => "WristReader" });
        for (var i = 0; i < books.size(); i++) {
            var b = books[i];
            menu.addItem(new WatchUi.MenuItem(b[1].toString(), b[2].toString(), b[0], null));
        }
        menu.addItem(new WatchUi.MenuItem("Refresh list", null, :refresh, null));
        WatchUi.switchToView(menu, new LibraryDelegate(), WatchUi.SLIDE_IMMEDIATE);
    }

    function onUpdate(dc) {
        dc.setColor(fgColor(), bgColor());
        dc.clear();
        drawWrapped(dc, msg, fSmall, sc(dc, 78), sc(dc, 136));
    }
}

class LibraryLoadingDelegate extends WatchUi.BehaviorDelegate {
    var _v;
    function initialize(v) {
        BehaviorDelegate.initialize();
        _v = v;
    }
    function onSelect() {
        _v.load();
        return true;
    }
}

class LibraryDelegate extends WatchUi.Menu2InputDelegate {

    function initialize() {
        Menu2InputDelegate.initialize();
    }

    function onSelect(item) {
        var id = item.getId();
        if (id == :refresh) {
            reloadLibrary();
            return;
        }
        if (id == null || id == 0) {
            var m = new MessageView("No readable copy of this book (EPUB, AZW3, MOBI or PDF).");
            WatchUi.pushView(m, new MessageDelegate(), WatchUi.SLIDE_LEFT);
            return;
        }
        var v = new PageView(id, item.getLabel());
        WatchUi.pushView(v, new PageDelegate(v), WatchUi.SLIDE_LEFT);
    }
}

// Replace the library on top of the stack with a fresh load from the server.
function reloadLibrary() {
    var v = new LibraryLoadingView();
    WatchUi.switchToView(v, new LibraryLoadingDelegate(v), WatchUi.SLIDE_IMMEDIATE);
}

// After leaving a book: dismiss the "Saved at" note and reload the library under it,
// so its percentages show where you just stopped.
class ExitDelegate extends WatchUi.BehaviorDelegate {
    function initialize() {
        BehaviorDelegate.initialize();
    }
    function done() {
        WatchUi.popView(WatchUi.SLIDE_RIGHT);
        reloadLibrary();
        return true;
    }
    function onSelect() { return done(); }
    function onBack() { return done(); }
}

// ------------------------------------------------------------------ small shared views

// Centered, word-wrapped text in a box of width w starting at y.
function drawWrapped(dc, text, font, y, w) {
    var lines = [];
    var line = "";
    var rest = text;
    while (rest.length() > 0) {
        var i = rest.find(" ");
        var word;
        if (i == null) { word = rest; rest = ""; }
        else { word = rest.substring(0, i); rest = rest.substring(i + 1, rest.length()); }
        var cand = (line.length() == 0) ? word : line + " " + word;
        if (dc.getTextWidthInPixels(cand, font) <= w || line.length() == 0) { line = cand; }
        else { lines.add(line); line = word; }
    }
    if (line.length() > 0) { lines.add(line); }
    var lh = dc.getFontHeight(font);
    dc.setColor(fgColor(), Graphics.COLOR_TRANSPARENT);
    for (var k = 0; k < lines.size(); k++) {
        dc.drawText(dc.getWidth() / 2, y + k * lh, font, lines[k], Graphics.TEXT_JUSTIFY_CENTER);
    }
}

class MessageView extends WatchUi.View {
    var _msg;
    var fSmall;
    function initialize(msg) {
        View.initialize();
        _msg = msg;
    }
    function onLayout(dc) {
        fSmall = WatchUi.loadResource(Rez.Fonts.Small);
    }
    function onUpdate(dc) {
        dc.setColor(fgColor(), bgColor());
        dc.clear();
        drawWrapped(dc, _msg, fSmall, sc(dc, 76), sc(dc, 136));
    }
}

class MessageDelegate extends WatchUi.BehaviorDelegate {
    function initialize() {
        BehaviorDelegate.initialize();
    }
    function onSelect() {
        WatchUi.popView(WatchUi.SLIDE_RIGHT);
        return true;
    }
}
