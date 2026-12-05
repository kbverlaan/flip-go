"""FlipGo in de browser: dezelfde schermen als op de Flip (OGS en offline), de browser tekent.

Eén speler, één pot tegelijk. De rekenlogica is die van FlipGo (goban, gtp, judge, review,
analyse, ogs); alleen het tekenen gebeurt in de browser (web/static).

    python web/server.py            # lokaal, met engines/ naast de code (zoals FlipGo op de Mac)

OGS: het token staat in conf/ogs/token.json (eigen login, niet dat van de Mac of de Flip delen:
OGS vernieuwt tokens en dan valt de ander eruit). Zonder token werkt alles behalve OGS.

Zuinig met de CPU (de server deelt de machine): KataGo rekent met 1 thread voor de bot, 1 voor
de scheidsrechter en 1 voor het analyseren van oude potten; na IDLE_MINUTES zonder verkeer gaan
de engines uit (komen terug bij de volgende zet).
"""
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

WEB = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(WEB))       # FlipGo-modules
sys.path.insert(0, WEB)

import paths     # noqa: E402
import ogs       # noqa: E402
ogs.TOKEN_FILE = Path(paths.CONF) / "ogs" / "token.json"      # state-map, niet ~/.config
ogs.CHALL_FILE = ogs.TOKEN_FILE.parent / "challenges.json"
import analyse   # noqa: E402
analyse.THREADS = 1                                           # de Flip gebruikt 4
import goban     # noqa: E402
import gtp       # noqa: E402
import review    # noqa: E402
import game as G     # noqa: E402
import online as O   # noqa: E402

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
    "/manifest.webmanifest": (os.path.join(WEB, "static", "manifest.webmanifest"), "application/manifest+json"),
}

cur = None                    # lopende pot (G.Game of O.OnlineGame) of None
last_seen = time.monotonic()  # laatste verzoek van de browser
hist = None                   # HISTORY-lijst (blijft staan tussen bezoeken, zoals op de Flip)
_ranks, _ranks_busy = {}, [False]


def have_ogs():
    return ogs.TOKEN_FILE.exists()


# ---------- schermen ----------
def home():
    sv = G.load_save()
    saved = sv if sv and G.find_bot(sv.get("bot")) else None
    return {
        "bots": [{"name": b[0], "level": gtp.level(b)} for b in gtp.available()],
        "saved": saved and {"bot": saved["bot"], "size": saved["size"],
                            "handicap": saved.get("handicap", 0)},
        "sizes": G.SIZES, "handicaps": G.HANDICAPS,
        "komi": {"even": G.komi_for(0), "handicap": G.komi_for(2)},
        "loading": gtp.load_progress(), "version": VERSION, "ogs": have_ogs(), "rules": goban.RULES,
        "time": {sp: ogs.time_label(sp) for sp in ("daily", "live")},
    }


def your_games():
    """YOUR GAMES: OGS-potten en eigen zoekopdrachten (de offline pot staat in home)."""
    out = {"games": [], "seeking": [], "me": None, "net_down": not have_ogs()}
    if not have_ogs():
        return out
    ogs.seeker.start()
    try:
        out["games"] = ogs.my_games()
        out["seeking"] = ogs.my_challenges()
        m = ogs.me()
        out["me"] = f"{m.get('username')} - {ogs.rank_label(m.get('ranking'))}"
    except Exception as e:
        print("games:", e, flush=True)
        out["net_down"] = True
    return out


def flowers():
    """FLOWER LADDER; de rangen komen op de achtergrond binnen (zoals BotScene)."""
    def load():
        try:
            for name, pid in ogs.FLOWERS:
                if pid not in _ranks:
                    d = ogs.api(f"players/{pid}")
                    _ranks[pid] = ogs.rating_to_rank((d.get("ratings") or {}).get("overall", {}).get("rating"))
        except Exception as e:
            print("flowers:", e, flush=True)
        _ranks_busy[0] = False
    if have_ogs() and len(_ranks) < len(ogs.FLOWERS) and not _ranks_busy[0]:
        _ranks_busy[0] = True
        threading.Thread(target=load, daemon=True).start()
    return [{"name": n, "pid": pid, "rank": _ranks.get(pid)} for n, pid in ogs.FLOWERS]


def challenge(pid, size):
    """Bot van de bloemenladder uitdagen (daily); hij accepteert doorgaans binnen seconden."""
    name = next(n for n, p in ogs.FLOWERS if p == pid)
    ogs.challenge_player(pid, "daily", size)
    known = {g["id"] for g in ogs.my_games() if g["opp"] != name}
    for _ in range(20):
        time.sleep(1)
        for g in ogs.my_games():
            if g["opp"] == name and g["id"] not in known:
                open_online(g["id"])
                return g["id"]
    return None


class History:
    """HISTORY: OGS-potten (per pagina) + alles met een review, nieuwste eerst."""
    PAGE = 20

    def __init__(self):
        self.ogs, self.page, self.more, self.offline = None, 0, True, False
        self.lock = threading.Lock()

    def fetch(self):
        with self.lock:
            if not self.more:
                return
            try:
                if not have_ogs():
                    raise OSError("no OGS account")
                got = ogs.my_history(self.PAGE, self.page + 1)
                self.page += 1
                self.more = len(got) == self.PAGE
            except Exception as e:             # geen OGS: lokaal bewaarde lijst
                print("history:", e, flush=True)
                got, self.more, self.offline = [], False, True
            for g in got:
                g.update(key=f"ogs-{g['id']}", src="ogs", ts=analyse._iso_ts(g.get("ended")))
            if got:
                analyse.cache_history(got)
            self.ogs = (self.ogs or []) + got if not self.offline else analyse.cached_history()

    def games(self):
        games = {g["key"]: g for g in analyse.local_games()}
        games.update({g["key"]: g for g in self.ogs or []})     # OGS-regel heeft de uitslag
        return sorted(games.values(), key=lambda g: -(g.get("ts") or 0))

    def todo(self, games, done):
        if self.offline:
            return []
        return [g["id"] for g in games if g.get("src") == "ogs" and g["key"] not in done
                and g.get("size") in (9, 13, 19)]

    def view(self):
        games, done, w = self.games(), analyse.done_keys(), analyse.worker
        summ = {r.get("key"): (r["loss_per_move"], review.accuracy(r))
                for r in review.history(analyse.REVIEWS, n=100000)}
        rows = []
        for g in games:
            row = {k: g.get(k) for k in ("key", "id", "src", "opp", "opp_rank", "won", "result", "size", "ts")}
            st = w.status.get(g.get("id")) if g.get("src") == "ogs" else None
            if g["key"] in done:
                row["status"] = "done"
                row["lpm"], row["acc"] = summ.get(g["key"], (None, None))
            elif isinstance(st, float):
                row["status"], row["p"] = "analysing", st
            elif st:
                row["status"] = st
            rows.append(row)
        p = w.status.get(w.cur)
        return {"rows": rows, "more": self.more, "offline": self.offline,
                "all": {"todo": len(self.todo(games, done)), "busy": w.busy(),
                        "togo": len(w.queue) + (w.cur is not None),
                        "p": p if isinstance(p, float) else None}}


def pack(r):
    """Review + wat de browser nodig heeft om hem te tonen (klassen, fouttypes)."""
    return dict(r, cats=review.CATS, classes=[c[:3] for c in review.CLASSES],
                bad=review.BAD, errors=review.ERRORS)


def review_of(key):
    """Review van de lopende pot (key None) of een afgelopen pot. -> {state, p | review | error}."""
    if key is None:
        if cur is None:
            return {"state": "error", "error": "no game"}
        rv = cur.state().get("review")
        if not rv:
            return {"state": "error", "error": "game not finished"}
        if rv["state"] != "done":
            return rv
        if cur.kind == "offline":
            return {"state": "done", "review": pack(cur.review_data())}
        key = cur.key
    r = analyse.load(key)
    if r:
        return {"state": "done", "review": pack(r)}
    if key.startswith("ogs-"):
        gid = int(key[4:])
        st = analyse.worker.status.get(gid)
        if st is None:
            analyse.worker.first(gid)
            st = "queued"
        if isinstance(st, float) or st == "queued":
            return {"state": "analysing", "p": st if isinstance(st, float) else 0.0}
        return {"state": "error", "error": "game too short" if st == "too short" else st}
    return {"state": "error", "error": "no review"}


def stats(size, src):
    allr = review.history(analyse.REVIEWS, n=100000)
    h = review.history(analyse.REVIEWS, size, 20, src or None)
    return {
        "sizes": sorted({r.get("size") for r in allr if r.get("size")} | set(G.SIZES)),
        "games": [{"lpm": r["loss_per_move"], "acc": review.accuracy(r), "won": bool(r.get("won")),
                   "phases": r.get("phases") or {},
                   "phase_acc": {ph: review.phase_acc(r, ph) for ph in ("open", "mid", "end")},
                   "me": r.get("me") or {}, "types": r.get("types") or {}} for r in h],
        "classes": [c[:3] for c in review.CLASSES], "cats": review.CATS,
    }


# ---------- potten ----------
def leave():
    global cur
    if cur:
        cur.leave()
    cur = None
    return True


def new_game(bot_name, size, handicap):
    global cur
    bot = G.find_bot(bot_name)
    if not bot or size not in G.SIZES or handicap not in G.HANDICAPS[size]:
        return False
    leave()
    cur = G.Game(bot, size, handicap=handicap)
    return True


def resume():
    global cur
    sv = G.load_save()
    bot = sv and G.find_bot(sv.get("bot"))
    if not bot:
        return False
    leave()
    cur = G.Game(bot, sv["size"], sv["moves"], sv.get("handicap", 0), sv.get("human", 1))
    return True


def open_online(gid):
    global cur
    if isinstance(cur, O.OnlineGame) and cur.gid == gid:
        return True
    leave()
    cur = O.OnlineGame(gid)
    ogs.seeker.seen(gid)
    return True


def idle_reaper():
    """Engines uit na een rustpauze: KataGo houdt ~1 GB vast. Niet midden in een zet of review."""
    while True:
        time.sleep(60)
        if time.monotonic() - last_seen < IDLE_S:
            continue
        if cur and (cur.busy or getattr(cur, "analysing", None) is not None):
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
        if "/api/state" not in self.path:        # de browser vraagt de stand vaak op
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
        global last_seen, hist
        u = urlparse(self.path)
        if u.path == "/api/review":       # pollen (stand, lijsten) telt niet: dan gaan de engines uit
            last_seen = time.monotonic()
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        path = u.path
        try:
            if path == "/health":
                return self._send(200, f"ok {VERSION}".encode(), "text/plain")
            if path == "/api/state":
                found = ogs.seeker.found if have_ogs() else None
                return self._send(200, {"home": home(), "game": cur.state() if cur else None, "found": found})
            if path == "/api/found":         # alleen de melding: de pagina vraagt dit elke paar seconden
                return self._send(200, {"found": ogs.seeker.found if have_ogs() else None})
            if path == "/api/games":
                return self._send(200, your_games())
            if path == "/api/flowers":
                return self._send(200, flowers())
            if path == "/api/history":
                if hist is None or q.get("fresh"):
                    hist = History()
                    hist.fetch()
                return self._send(200, hist.view())
            if path == "/api/review":
                return self._send(200, review_of(q.get("key")))
            if path == "/api/stats":
                return self._send(200, stats(int(q.get("size", 9)), q.get("src")))
        except (KeyError, TypeError, ValueError):
            return self._send(400, {"error": "bad request"})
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
        extra = {}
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
            elif path == "/api/open":
                ok = have_ogs() and open_online(int(body["gid"]))
            elif path == "/api/found":
                f = ogs.seeker.take() if have_ogs() else None
                ok = bool(f) and open_online(f["game"])
            elif path == "/api/leave":
                ok = leave()
            elif path == "/api/move":
                ok = bool(cur) and cur.act(("move", int(body["x"]), int(body["y"])))
            elif path in ("/api/pass", "/api/resign", "/api/accept"):
                ok = bool(cur) and cur.act((path[5:],))
            elif path == "/api/seek":
                speed, size = str(body.get("speed")), int(body.get("size", 9))
                ok = have_ogs() and speed in ("daily", "live") and size in G.SIZES
                if ok:
                    ogs.create_challenge(speed, size)
                    ogs.seeker.start()
            elif path == "/api/cancel":
                ok = have_ogs()
                if ok:
                    ogs.cancel_challenge(int(body["id"]))
            elif path == "/api/challenge":
                pid, size = int(body["pid"]), int(body.get("size", 9))
                ok = have_ogs() and size in G.SIZES and any(p == pid for _, p in ogs.FLOWERS)
                if ok:
                    gid = challenge(pid, size)
                    ok, extra = gid is not None, {"gid": gid}
            elif path == "/api/analyse":
                if body.get("all") and hist:
                    analyse.worker.add(hist.todo(hist.games(), analyse.done_keys()))
                elif body.get("gid"):
                    analyse.worker.first(int(body["gid"]))
                ok = True
            elif path == "/api/history/more":
                if hist:
                    hist.fetch()
                ok = True
            else:
                return self._send(404, {"error": "not found"})
        except (KeyError, TypeError, ValueError):
            return self._send(400, {"error": "bad request"})
        except Exception as e:                       # OGS/netwerk: de browser toont 'failed'
            print("web:", path, e, flush=True)
            return self._send(502, {"ok": False, "error": str(e)[:80]})
        self._send(200 if ok else 409, dict({"ok": bool(ok)}, **extra))


def main():
    threading.Thread(target=idle_reaper, daemon=True).start()
    if have_ogs():
        ogs.seeker.start()                     # volgt zoekopdrachten, ook als de browser dicht is
    host = os.environ.get("HOST", "0.0.0.0")   # '::' = IPv4 én IPv6 (privénetwerk van Railway)

    class Server(ThreadingHTTPServer):
        address_family = socket.AF_INET6 if ":" in host else socket.AF_INET

    srv = Server((host, PORT), Handler)
    print(f"web: http://[{host}]:{PORT}  bots: {[b[0] for b in gtp.available()]}  ogs: {have_ogs()}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
