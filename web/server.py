"""FlipGo offline in de browser: bots, scheidsrechter en review als webapp.

Eén speler, één pot tegelijk. De rekenlogica is die van FlipGo (goban, gtp, judge, review,
analyse); alleen het tekenen gebeurt in de browser (web/static). Geen extra pakketten nodig
behalve wat analyse/ogs al importeren (requests).

    python web/server.py            # lokaal, met engines/ naast de code (zoals FlipGo op de Mac)

Zuinig met de CPU (de server deelt de machine): KataGo rekent met 1 thread voor de bot en 1 voor
de scheidsrechter, de review loopt via dezelfde scheidsrechter, en na IDLE_MINUTES zonder
verkeer gaan de engines uit (komen terug bij de volgende zet).
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

WEB = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(WEB))       # FlipGo-modules
sys.path.insert(0, WEB)

import gtp       # noqa: E402
import paths     # noqa: E402
import game as G  # noqa: E402

VERSION = os.environ.get("FLIPGO_VERSION", "dev")   # image-tag <datum>-<sha>, gezet bij de build
PORT = int(os.environ.get("PORT", "8080"))
IDLE_S = float(os.environ.get("IDLE_MINUTES", "20")) * 60
STATIC = {        # pad -> (bestand, type); alleen deze worden geserveerd
    "/": (os.path.join(WEB, "static", "index.html"), "text/html; charset=utf-8"),
    "/app.js": (os.path.join(WEB, "static", "app.js"), "text/javascript; charset=utf-8"),
    "/style.css": (os.path.join(WEB, "static", "style.css"), "text/css; charset=utf-8"),
    "/stone.wav": (os.path.join(paths.ASSETS, "stone.wav"), "audio/wav"),
    "/font.ttf": (os.path.join(paths.ASSETS, "PressStart2P.ttf"), "font/ttf"),
    "/icon.png": (os.path.join(paths.ASSETS, "icon.png"), "image/png"),
}

cur = None                    # lopende pot (G.Game) of None
last_seen = time.monotonic()  # laatste verzoek van de browser


def home():
    sv = G.load_save()
    saved = sv if sv and G.find_bot(sv.get("bot")) else None
    return {
        "bots": [{"name": b[0], "level": gtp.level(b)} for b in gtp.available()],
        "saved": saved and {"bot": saved["bot"], "size": saved["size"],
                            "handicap": saved.get("handicap", 0)},
        "sizes": G.SIZES, "handicaps": G.HANDICAPS,
        "komi": {"even": G.komi_for(0), "handicap": G.komi_for(2)},
        "loading": gtp.load_progress(),
        "version": VERSION,
    }


def new_game(bot_name, size, handicap):
    global cur
    bot = G.find_bot(bot_name)
    if not bot or size not in G.SIZES or handicap not in G.HANDICAPS[size]:
        return False
    if cur:
        cur.leave()
    cur = G.Game(bot, size, handicap=handicap)
    return True


def resume():
    global cur
    sv = G.load_save()
    bot = sv and G.find_bot(sv.get("bot"))
    if not bot:
        return False
    if cur:
        cur.leave()
    cur = G.Game(bot, sv["size"], sv["moves"], sv.get("handicap", 0), sv.get("human", 1))
    return True


def leave():
    global cur
    if cur:
        cur.leave()
    cur = None
    return True


def idle_reaper():
    """Engines uit na een rustpauze: KataGo houdt ~1 GB vast. Niet midden in een zet of review."""
    while True:
        time.sleep(60)
        if time.monotonic() - last_seen < IDLE_S:
            continue
        if cur and (cur.busy or cur.analysing is not None):
            continue
        with gtp._warm_lock:
            if gtp._warm is not None:
                print("web: idle, KataGo uit", flush=True)
                gtp._warm.close()
                gtp._warm = None
            if gtp._judge is not None:
                gtp._judge.close()
                gtp._judge = None


class Handler(BaseHTTPRequestHandler):
    server_version = "flipgo-web"

    def log_message(self, fmt, *args):
        if "/api/state" not in self.path:        # de browser vraagt elke halve seconde de stand
            super().log_message(fmt, *args)

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        global last_seen
        last_seen = time.monotonic()
        path = self.path.split("?")[0]
        if path == "/health":
            return self._send(200, f"ok {VERSION}".encode(), "text/plain")
        if path == "/api/state":
            return self._send(200, {"home": home(), "game": cur.state() if cur else None})
        if path == "/api/review":
            r = cur.review_data() if cur else None
            return self._send(200, r) if r else self._send(404, {"error": "no review"})
        if path in STATIC:
            fn, ctype = STATIC[path]
            try:
                with open(fn, "rb") as f:
                    return self._send(200, f.read(), ctype)
            except OSError:
                pass
        self._send(404, {"error": "not found"})

    def do_POST(self):
        global last_seen
        last_seen = time.monotonic()
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        except ValueError:
            return self._send(400, {"error": "bad json"})
        path = self.path.split("?")[0]
        try:
            if path == "/api/preload":
                size = int(body.get("size", 9))
                if size in G.SIZES:
                    gtp.preload(size)
                ok = True
            elif path == "/api/new":
                ok = new_game(str(body.get("bot")), int(body.get("size", 9)), int(body.get("handicap", 0)))
            elif path == "/api/continue":
                ok = resume()
            elif path == "/api/leave":
                ok = leave()
            elif path == "/api/move":
                ok = bool(cur) and cur.act(("move", int(body["x"]), int(body["y"])))
            elif path == "/api/pass":
                ok = bool(cur) and cur.act(("pass",))
            elif path == "/api/resign":
                ok = bool(cur) and cur.act(("resign",))
            else:
                return self._send(404, {"error": "not found"})
        except (KeyError, TypeError, ValueError):
            return self._send(400, {"error": "bad request"})
        self._send(200 if ok else 409, {"ok": ok})


def main():
    threading.Thread(target=idle_reaper, daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"web: http://0.0.0.0:{PORT}  bots: {[b[0] for b in gtp.available()]}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
