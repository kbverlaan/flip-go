"""flip-go: retro OGS-client voor de Miyoo Flip (en de Mac om te testen).

Run:            python main.py
Screenshots:    python main.py --shot   (headless, schrijft out/*.png)

Besturing (Mac-test = Flip-mapping):
  pijltjes = D-pad   Enter/X = A   Backspace/Z = B   S = Start   R = refresh
In een pot: S opent het menu (Pass / Resign / Info / Quit).
"""
import os
import random
import subprocess
import sys
import threading
import time

if "--shot" in sys.argv:
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"

import pygame
import retro

sys.stdout.reconfigure(line_buffering=True)    # log.txt per regel bijwerken (naar een bestand buffert
                                               # Python anders per blok en mis je meldingen)
from retro import PAL, W, H

import goban
import analyse
import gtp
import json
import ogs
import paths
import review

_BG = {}


def board_bg(n):
    """Statisch bord (hout, raster, hoshi) 1x gerenderd per bordmaat (gedeeld)."""
    if n not in _BG:
        c = board_geom(n)[0]
        span = c * (n - 1)
        o = (212 - span) // 2
        bg = pygame.Surface((212, 212))
        bg.fill(PAL["wood"])
        pygame.draw.rect(bg, PAL["line"], (0, 0, 212, 212), 1)
        for i in range(n):
            pygame.draw.line(bg, PAL["line"], (o, o + i * c), (o + span, o + i * c))
            pygame.draw.line(bg, PAL["line"], (o + i * c, o), (o + i * c, o + span))
        e = goban.star_line(n)
        hoshi = [(a, b) for a in (e, n - 1 - e) for b in (e, n - 1 - e)] + [(n // 2, n // 2)]
        if n == 19:
            hoshi += [(3, 9), (15, 9), (9, 3), (9, 15)]
        if n in (9, 13, 19):
            for hx, hy in hoshi:
                pygame.draw.rect(bg, PAL["line"], (o + hx * c - 1, o + hy * c - 1, 3, 3))
        # coördinaten in de rand: cijfers links, letters onder. Op 19x19 passen ze naast een
        # randsteen; op 9x9 en 13x13 staan ze onder de buitenkant ervan, zodat die steen ze afdekt.
        r = board_geom(n)[3]
        roomy = o - r >= 9
        ly = o + span + r + (o - r - 5) // 2 if roomy else o + span + r - 5
        for i in range(n):
            num = str(n - i)
            x = (o - r - retro.tiny_w(num)) // 2 if roomy else o - r + 1
            retro.tiny(bg, num, x, o + i * c - 2)
            retro.tiny(bg, goban.COLS[i], o + i * c - 1, ly)
        _BG[n] = bg
    return _BG[n]


def board_geom(n):
    c = min(23, 192 // max(1, n - 1))
    span = c * (n - 1)
    return c, 4 + (212 - span) // 2, 14 + (212 - span) // 2, max(4, c * 2 // 5 + 1)

# build.txt = commit van de geïnstalleerde code (update.py); version.txt als die er nog niet is
_VF = next((f for f in (os.path.join(paths.HERE, n) for n in ("build.txt", "version.txt"))
            if os.path.exists(f)), None)
VERSION = open(_VF).read().strip()[:7] if _VF else "dev"

SCALE = 2  # 640x480 venster; op de Flip fullscreen 2x
A_KEYS = (pygame.K_RETURN, pygame.K_x)
B_KEYS = (pygame.K_BACKSPACE, pygame.K_z)

# Flip-gamepad -> toetsen (X360-schema; zet Controls in het PM-menu op X360)
# Miyoo Flip (Knulli): A=0 B=1 X=2 Y=3 schouders=4-7 select=8 start=9 dpad=13-16
PAD_BUTTONS = {0: pygame.K_RETURN, 1: pygame.K_BACKSPACE, 2: pygame.K_r,
               3: pygame.K_ESCAPE, 8: pygame.K_s, 9: pygame.K_s,
               13: pygame.K_UP, 14: pygame.K_DOWN,
               15: pygame.K_LEFT, 16: pygame.K_RIGHT}
HAT_KEYS = {(0, 1): pygame.K_UP, (0, -1): pygame.K_DOWN,
            (-1, 0): pygame.K_LEFT, (1, 0): pygame.K_RIGHT}


_axis_state = {}


def pad_translate(ev):
    """Gamepad-event -> synthetisch KEYDOWN-event (of None).
    Logt elke knop/as naar stdout voor kalibratie op nieuwe apparaten."""
    if ev.type == pygame.JOYBUTTONDOWN:
        print(f"pad: button {ev.button}")
        k = PAD_BUTTONS.get(ev.button)
        return pygame.event.Event(pygame.KEYDOWN, key=k) if k else None
    if ev.type == pygame.JOYHATMOTION and ev.value in HAT_KEYS:
        return pygame.event.Event(pygame.KEYDOWN, key=HAT_KEYS[ev.value])
    if ev.type == pygame.JOYAXISMOTION:
        prev = _axis_state.get(ev.axis, 0)
        cur = 1 if ev.value > 0.6 else (-1 if ev.value < -0.6 else 0)
        _axis_state[ev.axis] = cur
        if cur != prev and cur:
            print(f"pad: axis {ev.axis} {'+' if cur > 0 else '-'}")
            if ev.axis in (0, 2):
                return pygame.event.Event(
                    pygame.KEYDOWN, key=pygame.K_RIGHT if cur > 0 else pygame.K_LEFT)
            if ev.axis in (1, 3):
                return pygame.event.Event(
                    pygame.KEYDOWN, key=pygame.K_DOWN if cur > 0 else pygame.K_UP)
    return None

_stone_snd = None


def play_stone():
    global _stone_snd
    try:
        if _stone_snd is None:
            _stone_snd = pygame.mixer.Sound(str(retro.ASSETS / "stone.wav"))
        _stone_snd.play()
    except Exception:
        pass


_dev = {"t": 0.0, "v": (None, False, None)}


def device_status():
    """(batterij%, aan lader, wifi) — None = niet beschikbaar (bv. op de Mac)."""
    now = time.time()
    if now - _dev["t"] > 5:
        batt, charging, wifi = None, False, None
        try:
            batt = int(open("/sys/class/power_supply/battery/capacity").read().strip())
            charging = "harging" in open("/sys/class/power_supply/battery/status").read()
        except Exception:
            pass
        try:
            wifi = any(":" in l and "wlan" in l for l in open("/proc/net/wireless"))
        except Exception:
            pass
        _dev["t"], _dev["v"] = now, (batt, charging, wifi)
    return _dev["v"]


def bar(s, x, y, w, p):
    pygame.draw.rect(s, PAL["box_dk"], (x, y, w, 8), 1)
    pygame.draw.rect(s, PAL["green"], (x + 2, y + 2, int((w - 4) * p), 4))


def load_bar(s, x, y, w):
    """Laadbalk voor KataGo (zie gtp.load_progress); -> False als er niets laadt."""
    p = gtp.load_progress()
    if p is None:
        return False
    bar(s, x, y, w, p)
    return True


def draw_status(s):
    """Batterij + wifi als pixel-iconen rechtsboven (alleen op het apparaat)."""
    batt, charging, wifi = device_status()
    if batt is not None:
        col = PAL["accent"] if batt < 20 and not charging else PAL["text_dim"]
        pygame.draw.rect(s, col, (298, 5, 14, 8), 1)
        pygame.draw.rect(s, col, (312, 7, 2, 4))
        w = max(1, 10 * batt // 100)
        pygame.draw.rect(s, PAL["green"] if charging else col, (300, 7, w, 4))
    if wifi is True:
        for i, h in enumerate((2, 4, 6)):
            pygame.draw.rect(s, PAL["text_dim"], (282 + i * 4, 13 - h, 3, h))
    elif wifi is False:
        pygame.draw.rect(s, PAL["accent"], (282, 7, 3, 6))


_net = {"down": False}      # laatste OGS-verzoek mislukt (ook op de Mac, zonder wifi-sensor)


def draw_nowifi(s):
    """'no wifi' rechtsonder op de menupagina's, zoals in HISTORY."""
    if _net["down"]:
        retro.status(s, "no wifi", PAL["accent"])


arrow = retro.arrow


class TitleScene:
    def __init__(self):
        self.t0 = time.monotonic()

    def handle(self, ev):
        if ev.type == pygame.KEYDOWN and ev.key in (pygame.K_RETURN, pygame.K_s, pygame.K_x):
            return GamesScene()
        return self

    def draw(self, s):
        s.fill(PAL["screen"])
        bx, by, cell = 104, 62, 14
        pygame.draw.rect(s, PAL["wood"], (bx - 10, by - 10, cell * 8 + 20, cell * 8 + 20))
        for i in range(9):
            pygame.draw.line(s, PAL["line"], (bx, by + i * cell), (bx + cell * 8, by + i * cell))
            pygame.draw.line(s, PAL["line"], (bx + i * cell, by), (bx + i * cell, by + cell * 8))
        for gx, gy, c in ((2, 2, "B"), (6, 2, "W"), (4, 4, "B"), (2, 6, "W"), (6, 6, "B")):
            retro.stone(s, bx + gx * cell, by + gy * cell, 6, c)
        retro.text_c(s, "FLIP GO", W // 2, 16, PAL["box"], 16)
        retro.text_c(s, "an OGS client", W // 2, 38, PAL["text_dim"])
        if int((time.monotonic() - self.t0) * 2) % 2 == 0:     # 0,5 s aan, 0,5 s uit
            retro.text_c(s, "PRESS START", W // 2, 205, PAL["box"])
        retro.foot(s, "{Y} quit")
        retro.status(s, f"v {VERSION}")
        draw_status(s)


class GamesScene:
    """Je potten + open challenges + NEW GAME."""

    def __init__(self):
        self.games = None
        self.seeking = []
        self.sel = 0
        self.t0 = time.monotonic()
        self.cancelq = None      # challenge-id in bevestiging
        self.stopping = None     # challenge-id die geannuleerd wordt
        self.me_label = None
        self.fsel = 0            # footer: 0 = NEW GAME, 1 = HISTORY
        self._changes = ogs.seeker.changes
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self):
        try:
            self.games = ogs.my_games()
            self.seeking = ogs.my_challenges()
            m = ogs.me()
            self.me_label = f"{m.get('username')} - {ogs.rank_label(m.get('ranking'))}"
            _net["down"] = False
        except Exception:
            self.games = []
            _net["down"] = True

    def _rows(self):
        """-> lijst ('offline'|'game'|'seek', data); footer staat er los onder"""
        if not hasattr(self, "_offline"):
            sv = load_save(SAVE)
            bot = saved_bot(sv)
            self._offline = (sv, bot) if bot else None
            self._local = load_save(LOCAL_SAVE) if local_engine_bot() else None
        rows = [("offline", self._offline)] if self._offline else []
        rows += [("local", self._local)] if self._local else []
        rows += [("game", g) for g in (self.games or [])]
        rows += [("seek", c) for c in self.seeking]
        return rows

    def handle(self, ev):
        if ev.type != pygame.KEYDOWN or self.stopping:
            return self
        if self.cancelq:
            if ev.key in A_KEYS:
                self.stopping = self.cancelq
                self.cancelq = None
                threading.Thread(target=self._cancel, args=(self.stopping,), daemon=True).start()
            elif ev.key in B_KEYS:
                self.cancelq = None
            return self
        rows = self._rows()
        if ev.key == pygame.K_DOWN:
            self.sel = min(len(rows), self.sel + 1)
        elif ev.key == pygame.K_UP:
            self.sel = max(0, self.sel - 1)
        elif ev.key in (pygame.K_LEFT, pygame.K_RIGHT) and self.sel == len(rows):
            self.fsel = 1 - self.fsel
        elif ev.key in A_KEYS:
            if self.sel == len(rows):
                if self.fsel == 1:
                    return HistoryScene()
                return NewGameScene()
            kind, data = rows[self.sel]
            if kind == "offline":
                return resume_offline(data[0]) or self
            if kind == "local":
                return resume_local(data)
            if kind == "game":
                return GameScene(data["id"])
            if kind == "seek":
                self.cancelq = data["id"]
        elif ev.key in B_KEYS:
            return TitleScene()
        elif ev.key == pygame.K_r:
            return GamesScene()
        return self

    def _cancel(self, cid):
        try:
            ogs.cancel_challenge(cid)
        except Exception:
            pass
        self._load()
        self.stopping = None
        self.sel = 0

    def draw(self, s):
        s.fill(PAL["screen"])
        retro.title(s, "YOUR GAMES")
        if self.me_label:
            retro.subtitle(s, self.me_label)
        draw_status(s)
        if self.games is None:
            retro.status(s, "loading" + "." * (int((time.monotonic() - self.t0) * 3) % 4))
            return
        if ogs.seeker.changes != self._changes:     # zoekopdracht gevonden of weg: lijst opnieuw
            self._changes = ogs.seeker.changes
            threading.Thread(target=self._load, daemon=True).start()
        rows = self._rows()
        self.sel = min(self.sel, len(rows))         # lijst kan korter worden ('seeking' weg)
        off = max(0, min(self.sel - 3, len(rows) - 6))          # 6 zichtbaar, scrollt
        for i, (kind, data) in enumerate(rows[off:off + 6]):
            y, sel = retro.row_y(i), i + off == self.sel
            lab, val, lcol, vcol, size = None, None, None, None, None
            if kind == "offline":
                lab, val, size = f"vs {data[1][0][:13]}", "offline", data[0].get("size")
            elif kind == "local":
                lab, val, size = f"vs {LocalGameScene.opp_name}", "local", data.get("size")
            elif kind == "game":
                lab, size = f"vs {data['opp'][:13]}", data.get("size")
                if data["my_turn"] and data.get("left"):
                    val, vcol = retro.fmt_time(data["left"]), PAL["text"]
                elif data["my_turn"]:
                    val, vcol = "*", PAL["accent"]
                else:
                    val = data["speed"]
            elif self.stopping == data["id"]:
                lab, lcol = "stopping...", PAL["text_dim"]
            elif self.cancelq == data["id"]:
                lab, lcol = "stop seeking? A/B", PAL["accent"]
            else:
                lab, val, lcol, size = "seeking", data["speed"], PAL["text_dim"], data.get("size")
            x, ty = retro.row(s, y, lab, val, selected=sel, wide=True, label_col=lcol, value_col=vcol)
            if size:
                retro.text(s, f"{size}x{size}", x + retro.SIZE_COL, ty, PAL["text_dim"])
        on_footer = self.sel == len(rows)
        for f, (bx, label) in enumerate(((8, "NEW GAME"), (162, "HISTORY"))):
            retro.button(s, bx, 150, label, on_footer and self.fsel == f)
        draw_nowifi(s)


CONF = paths.CONF


def read_pref(name, default, cast=str):
    """Voorkeur uit conf/<name>.txt (bordmaat, handicap, weergave), anders default."""
    try:
        return cast(open(os.path.join(CONF, name + ".txt")).read().strip())
    except (OSError, ValueError):
        return default


def write_pref(name, value):
    try:
        os.makedirs(CONF, exist_ok=True)
        with open(os.path.join(CONF, name + ".txt"), "w") as f:
            f.write(str(value))
    except OSError:
        pass


BOARD_SIZES = (9, 13)
new_size = read_pref("size", 9, int)     # laatst gekozen maat: KataGo laadt meteen op die maat


def set_size(n):
    global new_size
    new_size = n
    write_pref("size", n)


class NewGameScene:
    """Nieuwe pot: daily, live (open challenge), een bot van de bloemenladder, een lokale bot, of
    met z'n tweeën op dit apparaat. Zonder verbinding staan de online-opties er niet (niet grijs):
    A blijft gewoon werken."""
    ONLINE = (("daily", ogs.time_label("daily")),
              ("live", ogs.time_label("live")),
              ("bots", "ogs ladder"))
    LOCAL = (("offline", "local bot"), ("local", "2 players"))

    @property
    def options(self):
        return self.LOCAL if _net["down"] else self.ONLINE + self.LOCAL

    def __init__(self, back=None):
        self.back = back or GamesScene
        self.sel = 0
        self.busy = False
        self.msg = None
        self.goto = None

    def handle(self, ev):
        if ev.type != pygame.KEYDOWN:
            return self
        if ev.key in B_KEYS:
            return self.back()
        if self.busy:
            return self
        self.sel = min(self.sel, len(self.options) - 1)       # lijst kan korter worden (geen wifi)
        if ev.key == pygame.K_DOWN:
            self.sel = min(len(self.options) - 1, self.sel + 1)
        elif ev.key == pygame.K_UP:
            self.sel = max(0, self.sel - 1)
        elif ev.key in (pygame.K_LEFT, pygame.K_RIGHT):
            i = BOARD_SIZES.index(new_size) + (1 if ev.key == pygame.K_RIGHT else -1)
            set_size(BOARD_SIZES[i % len(BOARD_SIZES)])
        elif ev.key in A_KEYS:
            if self.options[self.sel][0] == "bots":
                return BotScene()
            if self.options[self.sel][0] == "offline":
                return OfflineScene()
            if self.options[self.sel][0] == "local":
                return LocalScene()
            self.busy = True
            self.msg = "posting..."
            threading.Thread(target=self._create, daemon=True).start()
        return self

    def _create(self):
        try:
            ogs.create_challenge(self.options[self.sel][0], new_size)
            self.goto = GamesScene()            # daar staat de zoekopdracht als 'seeking'
        except Exception:
            self.msg = "failed"
        self.busy = False

    def draw(self, s):
        s.fill(PAL["screen"])
        retro.title(s, "NEW GAME")
        retro.subtitle(s, f"{{l}} {new_size}x{new_size} {{r}}" + ("" if _net["down"] else f" ranked - {goban.RULES}"))
        self.sel = min(self.sel, len(self.options) - 1)
        for i, (name, desc) in enumerate(self.options):
            retro.row(s, retro.row_y(i), name.upper(), desc, selected=i == self.sel)
        if self.msg:
            retro.status(s, self.msg, PAL["accent"] if self.msg == "failed" else None)
        else:
            draw_nowifi(s)


class BotScene:
    """De bloemenladder: challenge een bot, die accepteert vanzelf."""

    def __init__(self, back=None):
        self.back = back or NewGameScene
        self.flowers = ogs.FLOWERS
        self.sel = 3      # Bouvardia, de vaste sparringspartner
        self.busy = False
        self.msg = None
        self.ranks = {}
        self.goto = None
        threading.Thread(target=self._load_ranks, daemon=True).start()

    def _load_ranks(self):
        for name, pid in self.flowers:
            try:
                d = ogs.api(f"players/{pid}")
                rating = (d.get("ratings") or {}).get("overall", {}).get("rating")
                self.ranks[pid] = ogs.rating_to_rank(rating)
                _net["down"] = False
            except Exception:
                _net["down"] = True

    def handle(self, ev):
        if ev.type != pygame.KEYDOWN:
            return self
        if ev.key in B_KEYS:
            return self.back()
        if self.busy:
            return self
        if ev.key == pygame.K_DOWN:
            self.sel = min(len(self.flowers) - 1, self.sel + 1)
        elif ev.key == pygame.K_UP:
            self.sel = max(0, self.sel - 1)
        elif ev.key in A_KEYS:
            self.busy = True
            self.msg = "challenging..."
            threading.Thread(target=self._challenge, daemon=True).start()
        return self

    def _challenge(self):
        try:
            name, pid = self.flowers[self.sel]
            ogs.challenge_player(pid, "daily", new_size)
            self.msg = "starting..."
            known = {g["id"] for g in ogs.my_games() if g["opp"] != name}
            for _ in range(20):     # bot accepteert doorgaans binnen seconden
                time.sleep(1)
                for g in ogs.my_games():
                    if g["opp"] == name and g["id"] not in known:
                        self.goto = GameScene(g["id"])
                        self.busy = False
                        return
            self.msg = "no response"
        except Exception:
            self.msg = "failed"
        self.busy = False

    def draw(self, s):
        s.fill(PAL["screen"])
        retro.title(s, "FLOWER LADDER")
        retro.subtitle(s, f"{new_size}x{new_size}")
        for i, (name, pid) in enumerate(self.flowers):
            retro.row(s, retro.row_y(i), name, self.ranks.get(pid), selected=i == self.sel)
        if self.msg:
            retro.status(s, self.msg, PAL["accent"] if self.msg == "failed" else None)
        else:
            draw_nowifi(s)


class PastGame:
    """Afgelopen pot (OGS of offline) als 'game' voor GameReviewScene/WalkScene. De review komt
    uit conf/reviews/ of, als die er nog niet is, van de achtergrond-analyse (analyse.worker)."""

    def __init__(self, row, back):
        self.row, self.back = row, back
        self.key = row["key"]
        self.gid = row.get("id")
        self.size = row.get("size") or 9
        self.bot = (row["opp"],)
        self._r = analyse.load(self.key)
        self._sync()

    def _sync(self):
        r = self._r
        if r:
            self.moves = [tuple(m) for m in r["game_moves"]]
            self.size, self.human = r["size"], r.get("human", 1)
            self.result = (self.human if r.get("won") else goban.other(self.human),)
        else:
            self.moves, self.human = [], 1
            self.result = (1 if self.row.get("won") else 2,)

    @property
    def review(self):
        if self._r is None and self.gid is not None:
            st = analyse.worker.status.get(self.gid)
            if st == "done":
                self._r = analyse.load(self.key)
                self._sync()
            elif isinstance(st, str) and st != "queued":
                return {"error": st}
        return self._r

    @property
    def analysing(self):
        st = analyse.worker.status.get(self.gid) if self._r is None else None
        return st if isinstance(st, float) else (0.0 if st == "queued" else None)

    def _leave(self):
        return self.back


class HistoryScene:
    """Alle afgeronde potten (OGS + offline met review), nieuwste eerst. A = review (analyseert
    zo nodig eerst), bovenaan ANALYSE ALL, START = stats. Analyses lopen door op de achtergrond."""
    PAGE = 20

    def __init__(self):
        self.ogs, self.rows, self.sel, self.page, self.more = None, None, 0, 0, True
        self.offline = False
        self.t0 = time.monotonic()
        self._fetching = False
        self._fetch()

    def _fetch(self):
        if self._fetching or not self.more:
            return
        self._fetching = True
        def go():
            try:
                got = ogs.my_history(self.PAGE, self.page + 1)
                self.page += 1
                self.more = len(got) == self.PAGE
            except Exception as e:             # geen wifi/OGS: lokaal bewaarde lijst
                print("history:", e)
                got, self.more, self.offline = [], False, True
            _net["down"] = self.offline
            for g in got:
                g.update(key=f"ogs-{g['id']}", src="ogs", ts=analyse._iso_ts(g.get("ended")))
            if got:
                analyse.cache_history(got)
            self.ogs = (self.ogs or []) + got if not self.offline else analyse.cached_history()
            self._merge()
            self._fetching = False
        threading.Thread(target=go, daemon=True).start()

    def _merge(self):
        games = {g["key"]: g for g in analyse.local_games()}
        games.update({g["key"]: g for g in self.ogs or []})     # OGS-regel heeft de uitslag
        games = sorted(games.values(), key=lambda g: -(g.get("ts") or 0))
        self.rows = [{"key": "all"}] + games

    def _todo(self):
        if self.offline:
            return []
        done = analyse.done_keys()
        return [g["id"] for g in self.rows or [] if g.get("src") == "ogs" and g["key"] not in done
                and g.get("size") in (9, 13, 19)]

    def handle(self, ev):
        if ev.type != pygame.KEYDOWN:
            return self
        if ev.key in B_KEYS:
            return GamesScene()
        if ev.key == pygame.K_s:
            return StatsScene(self)
        if ev.key == X_KEY:
            toggle_view()
        rows = self.rows or []
        if ev.key == pygame.K_DOWN and rows:
            self.sel = min(len(rows) - 1, self.sel + 1)
            if self.sel >= len(rows) - 3:
                self._fetch()                  # verder terug in de tijd
        elif ev.key == pygame.K_UP and rows:
            self.sel = max(0, self.sel - 1)
        elif ev.key in A_KEYS and rows:
            row = rows[self.sel]
            if row["key"] == "all":
                analyse.worker.add(self._todo())
                return self
            if row["key"] not in analyse.done_keys() and row.get("src") == "ogs":
                analyse.worker.first(row["id"])
            return GameReviewScene(PastGame(row, self))
        return self

    def draw(self, s):
        s.fill(PAL["screen"])
        retro.title(s, "HISTORY", data=True)
        if self.rows is None:
            retro.status(s, "loading" + "." * (int((time.monotonic() - self.t0) * 3) % 4))
            return
        if time.monotonic() - getattr(self, "_seen", 0) > 1:      # bestanden 1x/s lezen, niet per frame
            self._seen = time.monotonic()
            self._done = analyse.done_keys()
            self._lpm = {r.get("key"): (r["loss_per_move"], review.accuracy(r))
                         for r in review.history(analyse.REVIEWS, n=100000)}
        done, lpm = self._done, self._lpm
        off = max(0, min(self.sel - 3, len(self.rows) - 8))      # 8 zichtbaar, scrollt
        for i, r in enumerate(self.rows[off:off + 8]):
            x, y = retro.row(s, retro.row_y(i, top=retro.DATA_Y), None, selected=i + off == self.sel, wide=True)
            if r["key"] == "all":
                todo = len(self._todo())
                w = analyse.worker
                retro.text(s, "ANALYSE ALL", 28, y)
                if w.busy():
                    p = w.status.get(w.cur)
                    retro.text_r(s, f"{len(w.queue) + (w.cur is not None)} to go", 304, y, PAL["text_dim"])
                    if isinstance(p, float):
                        bar(s, 150, y, 70, p)
                else:
                    msg = "needs wifi" if self.offline else (f"{todo} new" if todo else "all done")
                    retro.text_r(s, msg, 304, y, PAL["text_dim"])
                continue
            retro.text(s, "won " if r.get("won") else "lost", 28, y,
                       PAL["green"] if r.get("won") else PAL["accent"])
            retro.text(s, f"{r['opp'][:11]}", 68, y)
            n = r.get("size")
            retro.text(s, (f"{n}x{n}" if n else "?") + ("" if r.get("src") == "ogs" else "*"), x + retro.SIZE_COL, y,
                       PAL["text_dim"])
            st = analyse.worker.status.get(r.get("id")) if r.get("src") == "ogs" else None
            if r["key"] in done:
                v = lpm.get(r["key"])
                txt = (f"{v[1]:.0f}%" if view_pct and v[1] is not None else f"{v[0]:.1f}/mv") if v else "ok"
                retro.text_r(s, txt, 304, y)
            elif isinstance(st, float):
                bar(s, 234, y, 70, st)
            elif st == "queued":
                retro.text_r(s, "queued", 304, y, PAL["text_dim"])
            elif st:
                retro.text_r(s, st[:9], 304, y, PAL["text_dim"])
            else:
                retro.text_r(s, r.get("result", "")[:9], 304, y, PAL["text_dim"])
        retro.foot(s, "{A} review  {START} stats  {X} " + ("pts" if view_pct else "%"))
        if self.offline:
            draw_nowifi(s)
        else:
            retro.status(s, "* offline")


class GameScene:
    """Echte OGS-pot (of mock als gid None). A = zet (met bevestiging),
    S = menu: Pass / Resign / Info / Quit."""
    MENU = ("PASS", "RESIGN", "INFO", "QUIT")
    can_review = False             # OfflineGameScene: alleen met KataGo

    def __init__(self, gid, back=None):
        self.gid = gid
        self._ended = False      # einde al afgehandeld (analyse gestart)
        self.back = back or GamesScene
        self.size = 9
        self.cx = self.cy = 4
        self._polled = time.monotonic()   # laatste poll-moment
        self.board = [[0] * 9 for _ in range(9)]
        self.caps = (0, 0)
        self.last = None
        self.names = ("black", "white")
        self.komi = 6.5
        self.times = ("", "")
        self.rules = goban.RULES
        self.speed = ""
        self.my_color = 1
        self.my_turn = False
        self.turn_color = 1
        self.phase = "play"
        self.outcome = ""
        self.winner_id = None
        self.me_id = None
        self.black_id = None
        self.nmoves = 0
        self.confirm = None      # ("move",x,y) | ("pass",) | ("resign",)
        self._snap = None        # door _load gepubliceerd, door draw overgenomen
        self._loading = False
        self.menu = None         # None | cursor-index
        self.info = False
        self.busy = False
        self.msg = "Loading..."
        if gid:
            threading.Thread(target=self._load, daemon=True).start()
        else:
            for x, y, c in ((4, 4, 1), (2, 6, 1), (6, 2, 2), (2, 2, 1), (6, 6, 2), (5, 3, 2)):
                self.board[y][x] = c
            self.names = ("kiemsan_", "amybot")
            self.my_turn = True
            self.msg = "Mock board"

    # ---------- data ----------
    def _load(self):
        self._loading = True
        try:
            gd = ogs.api(f"games/{self.gid}").get("gamedata", {})
            pl = gd.get("players", {})
            size = gd.get("width", 9)
            moves = gd.get("moves", [])
            board, cb, cw, last = goban.from_moves(size, moves, gd.get("handicap", 0))
            me_id = ogs.me().get("id")
            black_id = pl.get("black", {}).get("id")
            clk = gd.get("clock", {})
            cur = clk.get("current_player")
            phase = gd.get("phase", "play")

            def side_time(k):
                t = clk.get(k)
                if isinstance(t, dict):
                    return t.get("thinking_time")
                return t if isinstance(t, (int, float)) else None
            bt, wt = side_time("black_time"), side_time("white_time")
            if clk.get("expiration"):
                rem = clk["expiration"] / 1000 - time.time()
                if cur == black_id:
                    bt = rem
                else:
                    wt = rem
            passed = bool(moves) and moves[-1][0] < 0 and phase == "play"
            if len(moves) > self.nmoves and self.nmoves:
                play_stone()          # nieuwe zet binnengekomen
            # alles in één publicatie; draw neemt hem op de main thread over
            self._snap = dict(
                size=size, board=board, caps=(cb, cw), last=last, nmoves=len(moves),
                **({"cx": size // 2, "cy": size // 2} if size != self.size else {}),
                names=(pl.get("black", {}).get("username", "?"),
                       pl.get("white", {}).get("username", "?")),
                komi=float(gd.get("komi", 6.5)), rules=gd.get("rules", goban.RULES),
                speed=ogs.speed_label(gd.get("time_control", {}).get("speed", "")),
                phase=phase, outcome=gd.get("outcome", ""),
                winner_id=gd.get("winner"), black_id=black_id, me_id=me_id,
                my_color=1 if black_id == me_id else 2, my_turn=cur == me_id,
                turn_color=1 if cur == black_id else 2,
                times=(retro.fmt_time(bt), retro.fmt_time(wt)),
                msg=("The end." if phase == "finished" else
                     "Counting" if phase == "stone removal" else
                     "Opp passed" if passed and cur == me_id else
                     "Your move." if cur == me_id else "Waiting..."))
        except Exception:
            self._snap = {"msg": "Load failed"}
        finally:
            self._loading = False

    def _do(self, action):
        try:
            if action[0] == "move":
                ogs.submit_move(self.gid, action[1], action[2])
                self.nmoves += 1     # eigen zet: _load mag niet nogmaals plokken
            elif action[0] == "pass":
                ogs.pass_move(self.gid)
                self.nmoves += 1
            elif action[0] == "resign":
                ogs.resign(self.gid)
            elif action[0] == "accept":
                ogs.accept_removal(self.gid)
            self._load()
        except Exception:
            self.msg = f"{action[0]} failed"[:10]
            self.busy = False
            return
        self.busy = False
        snap = self._snap or {}
        if action[0] in ("move", "pass") and snap.get("phase") == "play" and not snap.get("my_turn"):
            threading.Thread(target=self._await_opponent, args=(snap.get("nmoves", 0),),
                             daemon=True).start()

    def _await_opponent(self, nmoves):
        """Na eigen zet: socket open houden tot de tegenstander zet (push)."""
        try:
            if ogs.wait_for_move(self.gid, nmoves):
                self._load()
        except Exception as e:
            print("await opponent:", e)

    # ---------- input ----------
    def handle(self, ev):
        if ev.type != pygame.KEYDOWN or self.busy:
            return self
        if self.info:
            self.info = False
            return self
        if self.confirm:
            return self._handle_confirm(ev)
        if self.menu is not None:
            return self._handle_menu(ev)
        if self.phase == "finished" and ev.key in A_KEYS + B_KEYS:
            if not self.gid:
                return TitleScene()
            return self.review_scene() if ev.key in A_KEYS else self.back()
        if self.phase == "stone removal":
            if ev.key in A_KEYS:
                self.busy = True
                self.msg = "Sending..."
                threading.Thread(target=self._do, args=(("accept",),), daemon=True).start()
            elif ev.key in B_KEYS:
                return GamesScene()
            return self
        dx = (ev.key == pygame.K_RIGHT) - (ev.key == pygame.K_LEFT)
        dy = (ev.key == pygame.K_DOWN) - (ev.key == pygame.K_UP)
        if dx or dy:
            self.cx = max(0, min(self.size - 1, self.cx + dx))
            self.cy = max(0, min(self.size - 1, self.cy + dy))
        elif ev.key in A_KEYS:
            if self.my_turn and self.phase == "play" and self.board[self.cy][self.cx] == 0:
                x, y = self.cx, self.cy
                self.board[y][x] = self.my_color if self.gid else 1
                play_stone()
                if self.gid:
                    self.busy = True
                    self.msg = "Sending..."
                    threading.Thread(target=self._do, args=(("move", x, y),),
                                     daemon=True).start()
                else:
                    self.msg = "You: " + self._coord(x, y)
        elif ev.key == pygame.K_s:
            if self.gid and self.phase == "play":
                self.menu = 0
        elif ev.key == pygame.K_r:
            if self.gid:
                self.msg = "..."
                threading.Thread(target=self._load, daemon=True).start()
        elif ev.key in B_KEYS:
            return self.back() if self.gid else TitleScene()
        return self

    def _handle_confirm(self, ev):
        """Alleen pass/resign vragen bevestiging; zetten plaatsen direct."""
        if ev.key in A_KEYS:
            action = self.confirm
            self.confirm = None
            self.busy = True
            self.msg = "Sending..."
            threading.Thread(target=self._do, args=(action,), daemon=True).start()
        elif ev.key in B_KEYS:
            self.confirm = None
            self.msg = "Your move."
        return self

    def _handle_menu(self, ev):
        if ev.key == pygame.K_DOWN:
            self.menu = (self.menu + 1) % len(self.MENU)
        elif ev.key == pygame.K_UP:
            self.menu = (self.menu - 1) % len(self.MENU)
        elif ev.key in A_KEYS:
            item = self.MENU[self.menu]
            self.menu = None
            if item == "PASS":
                self.confirm = ("pass",)
                self.msg = "Pass? A/B"
            elif item == "RESIGN":
                self.confirm = ("resign",)
                self.msg = "Resign?A/B"
            elif item == "INFO":
                self.info = True
            elif item == "QUIT":
                return self.back()
        elif ev.key in B_KEYS + (pygame.K_s,):
            self.menu = None
        return self

    def _coord(self, x, y):
        return goban.to_gtp(x, y, self.size)

    # ---------- draw ----------
    def _plate(self, s, y, color, name, caps, to_move):
        retro.dialog_box(s, (224, y, 92, 34))
        if to_move and self.phase == "play":
            arrow(s, 227, y + 7, PAL["accent"])
        retro.stone(s, 238, y + 11, 4, goban.letter(color))
        retro.text(s, name[:8], 244, y + 7)
        retro.text(s, f"c:{caps}", 238, y + 20, PAL["text_dim"])
        retro.text_r(s, self.times[color - 1], 312, y + 20,
                     PAL["text"] if to_move and self.phase == "play" else PAL["text_dim"])

    def _result_title(self, won):
        return "YOU WON" if won else "YOU LOST"

    def _game_over(self):
        """OGS-pot klaar: de analyse begint meteen op de achtergrond, zoals na een offline pot."""
        if self.gid:
            analyse.worker.first(self.gid)

    def review_scene(self):
        """A na de pot: REVIEW (analysing met balk tot de achtergrond klaar is); B daar = terug hier."""
        opp = self.names[1] if self.my_color == 1 else self.names[0]
        row = {"key": f"ogs-{self.gid}", "id": self.gid, "opp": opp, "size": self.size,
               "won": self.winner_id == self.me_id, "src": "ogs"}
        return GameReviewScene(PastGame(row, self))

    def draw(self, s):
        if self._snap:               # atomaire overname van een verse load
            self.__dict__.update(self._snap)
            self._snap = None
        if self.phase == "finished" and not self._ended:
            self._ended = True
            self._game_over()
        s.fill(PAL["screen"])
        n = self.size
        c, ox, oy, r = board_geom(n)
        _draw_board(s, n, self.board, [("last", self.last, None)])
        if self.menu is None and not self.info:
            px, py = ox + self.cx * c, oy + self.cy * c
            can_play = (self.my_turn and self.phase == "play" and not self.busy
                        and self.board[self.cy][self.cx] == 0)
            if can_play:
                retro.stone(s, px, py, r, goban.letter(self.my_color))
            else:
                a = PAL["accent"]
                d, k = c // 2 - 1, (4 if c >= 20 else 3)
                for sx in (-1, 1):
                    for sy in (-1, 1):
                        x0, y0 = px + sx * d, py + sy * d
                        pygame.draw.line(s, a, (x0, y0), (x0 - sx * k, y0))
                        pygame.draw.line(s, a, (x0, y0), (x0, y0 - sy * k))
        # plates: zwart boven, wit onder — Go-conventie, direct onder elkaar
        playing = self.phase == "play"
        self._plate(s, 14, 1, self.names[0], self.caps[0], playing and self.turn_color == 1)
        self._plate(s, 52, 2, self.names[1], self.caps[1], playing and self.turn_color == 2)
        retro.dialog_box(s, (224, 198, 92, 28))
        retro.text(s, self.msg[:10], 230, 203)
        if self.busy and load_bar(s, 230, 215, 80):
            pass
        elif self.gid and playing and self.menu is None:
            retro.hint(s, "{START} menu", 230, 214, PAL["text_dim"], bg=PAL["box"])
        # menu tussen plates en berichtvak (Pokemon-pauzemenu)
        if self.menu is not None:
            retro.dialog_box(s, (224, 96, 92, 92))
            for i, item in enumerate(self.MENU):
                y = 104 + i * 20
                if i == self.menu:
                    arrow(s, 230, y)
                retro.text(s, item, 240, y)
        if self.info:
            retro.dialog_box(s, (224, 96, 92, 92))
            retro.text(s, self.speed or "local", 232, 104)
            retro.text(s, self.rules[:10], 232, 118, PAL["text_dim"])
            retro.text(s, f"komi {self.komi:g}", 232, 136)
            retro.text(s, f"move {self.nmoves}", 232, 150)
            retro.text(s, "B close", 232, 168, PAL["text_dim"])
        if self.phase == "finished" and self.gid:
            won = self.winner_id == self.me_id
            retro.dialog_box(s, (224, 96, 92, 92))
            retro.text_c(s, self._result_title(won), 270, 112)
            retro.text_c(s, ogs.format_outcome(self.winner_id == self.black_id,
                                               self.outcome), 270, 132)
            retro.text_c(s, "A back" if self.speed == "offline" and not self.can_review else "A review",
                         270, 156, PAL["text_dim"])
        elif self.phase == "stone removal" and not self.busy:
            retro.dialog_box(s, (224, 96, 92, 92))
            retro.text_c(s, "COUNTING", 270, 112)
            retro.text_c(s, "A accept", 270, 132)
            retro.text_c(s, "B games", 270, 156, PAL["text_dim"])
        poll = 3 if self.speed in ("live", "blitz") else 30    # seconden
        if time.monotonic() - self._polled >= poll:
            self._polled = time.monotonic()
            if (self.gid and not self._loading and
                    (self.phase == "stone removal" or (playing and not self.my_turn))):
                threading.Thread(target=self._load, daemon=True).start()


SAVE = os.path.join(paths.CONF, "offline.json")
LOCAL_SAVE = os.path.join(paths.CONF, "local.json")       # pot met z'n tweeën op dit apparaat


def opp_rank(name):
    """Kyu van een lokale bot ('20k'); None voor GNU Go of een bot die niet meer in de ladder staat."""
    bot = next((b for b in gtp.BOTS if b[0] == name), None)
    return gtp.level(bot) if bot and bot[1] == "katago" else None


def saved_bot(sv):
    """Bot van een opgeslagen pot, of None (geen pot, of die bot staat niet meer in de ladder)."""
    return sv and next((b for b in gtp.BOTS if b[0] == sv.get("bot")), None)


def resume_offline(sv):
    bot = saved_bot(sv)
    return bot and OfflineGameScene(bot, sv["size"], sv["moves"], sv.get("handicap", 0),
                                    sv.get("human", 1))


def resume_local(sv):
    return LocalGameScene(sv["size"], sv["moves"], sv.get("handicap", 0))


def setup_keys(ev):
    """Bordmaat (links/rechts) en handicap (X) op OFFLINE en LOCAL. -> True als de toets op ging."""
    if ev.key in (pygame.K_LEFT, pygame.K_RIGHT):
        i = BOARD_SIZES.index(new_size) + (1 if ev.key == pygame.K_RIGHT else -1)
        set_size(BOARD_SIZES[i % len(BOARD_SIZES)])
        gtp.preload(new_size)          # warme KataGo alvast naar deze maat
    elif ev.key == X_KEY:              # handicap: even, 2, 3, ... (max 5 op 9x9, 9 op 13x13)
        opts = HANDICAPS.get(new_size, (0,))
        set_handicap(opts[(opts.index(handicap_for(new_size)) + 1) % len(opts)])
    else:
        return False
    return True


def draw_setup(s, title):
    """Kop van OFFLINE en LOCAL: titel, bordmaat, handicap en komi."""
    retro.title(s, title)
    hc = handicap_for(new_size)
    komi = f"komi {OfflineGameScene.komi_for(hc):g}"
    retro.subtitle(s, f"{{l}} {new_size}x{new_size} {{r}}  " + (f"{hc} stones - {komi}" if hc else
                   f"even - {komi}"), PAL["accent"] if hc else None)


def draw_engine_status(s, katago):
    """Onderste regel rechts: laadbalk zolang KataGo laadt, anders no wifi."""
    if katago and not gtp.is_warm():
        if not load_bar(s, 236, retro.FOOT_Y, 80):
            retro.status(s, "loading bot...")
    else:
        draw_nowifi(s)


def local_engine_bot():
    """KataGo-instelling voor een pot met z'n tweeën: alleen voor ko/zelfmoord, telling en review."""
    return next((b for b in gtp.available() if b[1] == "katago"), None)


def load_save(path):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


HANDICAPS = {9: (0, 2, 3, 4, 5), 13: (0, 2, 3, 4, 5, 6, 7, 8, 9)}
new_handicap = read_pref("handicap", 0, int)


def handicap_for(size):
    return new_handicap if new_handicap in HANDICAPS.get(size, (0,)) else 0


def set_handicap(n):
    global new_handicap
    new_handicap = n
    write_pref("handicap", n)


class OfflineScene:
    """Lokale bot kiezen (engine op het apparaat), of de lopende pot hervatten."""

    def __init__(self, back=None):
        self.back = back or NewGameScene
        self.saved = load_save(SAVE)
        gtp.preload(new_size)
        self.rows = ([("continue", None)] if self.saved else []) + \
                    [("bot", b) for b in gtp.available()]
        self.sel = 0

    def handle(self, ev):
        if ev.type != pygame.KEYDOWN:
            return self
        if ev.key == pygame.K_s:
            return StatsScene(self)
        if ev.key in B_KEYS:
            return self.back()
        if ev.key == pygame.K_DOWN:
            self.sel = min(len(self.rows) - 1, self.sel + 1)
        elif ev.key == pygame.K_UP:
            self.sel = max(0, self.sel - 1)
        elif setup_keys(ev):
            pass
        elif ev.key in A_KEYS and self.rows:
            kind, bot = self.rows[self.sel]
            if kind == "continue":
                return resume_offline(self.saved) or self
            else:
                return OfflineGameScene(bot, new_size, handicap=handicap_for(new_size))
        return self

    def draw(self, s):
        s.fill(PAL["screen"])
        draw_setup(s, "OFFLINE")
        if not self.rows:
            retro.text_c(s, "no engine installed", W // 2, 100, PAL["text_dim"])
        off = max(0, min(self.sel - 3, len(self.rows) - 7))      # 7 zichtbaar, scrollt
        for i, (kind, bot) in enumerate(self.rows[off:off + 7], off):
            y, sel = retro.row_y(i - off), i == self.sel
            if kind == "continue":
                sv = self.saved
                hc = f" H{sv['handicap']}" if sv.get("handicap") else ""
                retro.row(s, y, "CONTINUE", f"{sv['size']}x{sv['size']}{hc}", selected=sel)
            else:
                retro.row(s, y, bot[0], gtp.level(bot), selected=sel)
        retro.foot(s, "{START} stats  {X} stones")
        draw_engine_status(s, any(b[1] == "katago" for _, b in self.rows if b))


class OfflineGameScene(GameScene):
    """Pot tegen een lokale engine; stand in conf/offline.json. Jouw kleur wordt bij een
    nieuwe pot geloot; met handicap ben je zwart (de stenen zijn voor jou).
    LocalGameScene hergebruikt dit voor twee spelers via de haakjes hieronder."""
    SAVE_PATH, SRC, HAS_BOT = SAVE, "off", True

    @property
    def opp_name(self):
        return self.bot[0]

    def _mover(self):
        """Wie de knoppen bedient: hier altijd jij."""
        return self.human

    def _reply(self):
        """Na jouw zet of pass: de bot speelt."""
        self._bot_move()

    def _status_msg(self, mine):
        passed = bool(self.moves) and self.moves[-1][0] < 0
        return ("The end." if self.result else "Bot passed" if mine and passed else
                "Your move." if mine else "Thinking...")

    def _leave(self):
        if self.eng and self.eng.kind == "gnugo":     # KataGo blijft warm
            threading.Thread(target=self.eng.close, daemon=True).start()
        return OfflineScene()

    @staticmethod
    def komi_for(handicap):
        return 0.5 if handicap else 6.5     # altijd .5: judge.score rondt af op halve punten

    def __init__(self, bot, size, moves=None, handicap=0, human=None):
        super().__init__(None)
        self.back = self._leave        # engine netjes afsluiten bij teruggaan
        self.gid = "offline"           # truthy: menu, pass/resign en _do werken zoals online
        self.bot, self.size, self.moves = bot, size, list(moves or [])
        self.handicap = handicap       # eerste N zetten = zwarte stenen, dan begint wit (OGS-vorm)
        if handicap and not self.moves:
            self.moves = [list(p) for p in review.handicap_stones(size, handicap)]
        self.board = [[0] * size for _ in range(size)]
        self.cx = self.cy = size // 2
        self.human = 1 if handicap and self.HAS_BOT else human or random.choice((1, 2))
        self.names = ("you", self.opp_name[:8]) if self.human == 1 else (self.opp_name[:8], "you")
        self.me_id, self.black_id = self.human, 1
        self.komi = self.komi_for(handicap)
        self.rules, self.speed = goban.RULES, "offline"
        self.result = None             # (winner_kleur, 'x points'|'Resignation')
        self.review = None
        self.eng = None
        self.busy = True
        self.msg = "Loading..."          # laadbalk eronder (gtp.load_progress)
        analyse.worker.stop()            # oude potten analyseren kost de bot CPU
        threading.Thread(target=self._start, daemon=True).start()

    def _start(self):
        try:
            self.eng = gtp.get_engine(self.bot[1], self.bot[2], self.size, self.komi)
            for i, (x, y) in enumerate(self.moves):
                self.eng.play(goban.letter(goban.color_at(i, self.handicap)), x, y)
            if self.HAS_BOT and self._turn() != self.human:
                self._bot_move()
            elif self.can_review:
                self.eng.eval_async()          # stand voor de mens alvast beoordelen (review)
            self._load()
        except Exception as e:
            print("offline: engine start failed:", e)
            self._snap = {"msg": "Bot failed"}
        self.busy = False

    @property
    def can_review(self):
        """Alleen KataGo met scheidsrechter beoordeelt stellingen (GNU Go niet)."""
        return hasattr(self.eng, "evals")

    def _turn(self):
        return goban.color_at(len(self.moves), self.handicap)

    def _passes(self):
        return len(self.moves) >= 2 and self.moves[-1][0] < 0 and self.moves[-2][0] < 0

    def _finish(self, winner=None, how=None):
        if winner is None:             # twee keer gepast: engine telt
            sc = self.eng.score() or goban.letter(self.human) + "+0"
            winner = 1 if sc[0] == "B" else 2
            how = f"{sc[2:]} points"
        self.result = (winner, how)
        try:
            os.remove(self.SAVE_PATH)
        except OSError:
            pass
        self.review = self.analysing = None
        self._after_finish()

    def _after_finish(self):
        """Na de pot: review op de achtergrond (LocalGameScene wacht tot je kiest welke kleur jij was)."""
        threading.Thread(target=self._make_review, daemon=True).start()

    def _make_review(self):
        """Na de pot: ontbrekende stellingen aanvullen, alle eigen mistakes/blunders nauwkeuriger
        doorrekenen (30 visits) en de review in conf/reviews.jsonl bewaren."""
        e = self.eng
        if not self.can_review:
            self.review = {"error": "review: KataGo bots only"}
            return
        try:
            moves, gtp_moves = list(self.moves), list(e.moves)
            # voortgang in werkeenheden: stelling op 8 visits = 1, op 30 visits = DEEP.
            # Het aantal fouten om opnieuw door te rekenen volgt al uit de beoordelingen
            # van tijdens de pot, dus het totaal staat vooraf (bijna) vast.
            DEEP = analyse.DEEP
            H = self.handicap
            r0 = review.compute(self.size, moves, dict(e.evals), human=self.human, handicap=H)
            n_deep = len(review.recheck(r0["rows"])) if r0 else 0
            missing = sum(1 for t in range(H, len(moves) + 1) if t not in e.evals)
            work = {"base": 0.0, "done": 0, "total": max(1, missing + 2 * DEEP * n_deep)}

            def step(w=1):                        # balk loopt nooit terug, ook als het totaal wijzigt
                work["done"] += w
                self.analysing = min(0.99, work["base"] + (1 - work["base"]) * work["done"] / work["total"])
            self.analysing = 0.0
            ev = e.fill_missing(step, start=H)    # momentopname van déze pot (8 visits, uniform)
            r = review.compute(self.size, moves, ev, human=self.human, handicap=H)
            if r:                                 # eigen fouten nauwkeuriger, in een APARTE dict
                evd, todo = {}, review.recheck(r["rows"])
                work.update(base=self.analysing, done=0, total=max(1, 2 * DEEP * len(todo)))
                for t in todo:
                    e.deep(t, ev=evd, moves=gtp_moves, step=lambda: step(DEEP))
                r = review.compute(self.size, moves, ev, human=self.human, deep=evd, handicap=H)
            if not r:
                self.review = {"error": "game too short"}
                return
            ts = int(time.time())
            r.update(size=self.size, bot=self.opp_name, opp_rank=opp_rank(self.opp_name),
                     won=self.result[0] == self.human, human=self.human,
                     date=time.strftime("%Y-%m-%d"), src=self.SRC, ts=ts)
            analyse.store(f"{self.SRC}-{ts}", r, [list(m) for m in moves])
            self.review = r
        except Exception as ex:
            print("review:", ex)
            self.review = {"error": "review failed"}

    def _bot_move(self):
        bot = goban.other(self.human)
        self._snap = {"msg": "Thinking...", "my_turn": False, "turn_color": bot}
        mv = self.eng.genmove(goban.letter(bot))
        if mv == "resign":
            self._finish(self.human, "Resignation")
            return
        self.moves.append([-1, -1] if mv == "pass" else list(mv))
        if mv != "pass":
            play_stone()
        if self._passes():
            self._finish()

    def _save(self):
        if self.result:
            return
        os.makedirs(os.path.dirname(self.SAVE_PATH), exist_ok=True)
        with open(self.SAVE_PATH, "w") as f:
            json.dump({"bot": self.bot[0], "size": self.size, "moves": self.moves,
                       "handicap": self.handicap, "human": self.human}, f)

    def _load(self):
        board, cb, cw, last = goban.from_moves(self.size, [m + [0] for m in self.moves], self.handicap)
        if len(self.moves) <= self.handicap:
            last = None                         # handicapstenen zijn geen 'laatste zet'
        mine = self._turn() == self._mover() and not self.result
        self._snap = dict(
            board=board, caps=(cb, cw), last=last, nmoves=len(self.moves),
            phase="finished" if self.result else "play",
            outcome=self.result[1] if self.result else "",
            winner_id=self.result[0] if self.result else None,
            my_color=self._mover(), my_turn=mine, turn_color=self._turn(),
            times=("", ""), msg=self._status_msg(mine))

    def _do(self, action):
        try:
            me = goban.letter(self._mover())
            if action[0] == "move":
                if not self.eng.play(me, action[1], action[2]):
                    self._load()
                    self._snap["msg"] = "Illegal"
                    self.busy = False
                    return
                self.moves.append([action[1], action[2]])
                self._reply()
            elif action[0] == "pass":
                self.eng.play(me, -1, -1)
                self.moves.append([-1, -1])
                if self._passes():
                    self._finish()
                else:
                    self._reply()
            elif action[0] == "resign":
                self._finish(goban.other(self._mover()), "Resignation")
            self._save()
            self._load()
        except OSError as e:          # engine gestorven: opnieuw starten, zetten herspelen
            print("offline: engine lost, restarting:", e)
            self._snap = {"msg": "Loading..."}
            self._start()
            return
        except Exception as e:
            print("offline:", e)
            self._snap = {"msg": f"{action[0]} failed"[:10]}
        self.busy = False

    def _game_over(self):
        pass                         # de review maakt _finish al

    def review_scene(self):
        return GameReviewScene(self) if self.can_review else self.back()     # GNU Go: geen review


class LocalScene:
    """Met z'n tweeën op dit apparaat: bordmaat en handicap, of de lopende pot hervatten. Wie zwart
    speelt, spreek je aan tafel af; welke kleur jij was, kies je pas bij de review."""

    def __init__(self, back=None):
        self.back = back or NewGameScene
        self.saved = load_save(LOCAL_SAVE)
        self.ok = local_engine_bot() is not None
        gtp.preload(new_size)
        self.rows = (([("continue", None)] if self.saved else []) + [("start", None)]) if self.ok else []
        self.sel = 0

    def handle(self, ev):
        if ev.type != pygame.KEYDOWN:
            return self
        if ev.key in B_KEYS:
            return self.back()
        if ev.key == pygame.K_DOWN:
            self.sel = min(len(self.rows) - 1, self.sel + 1)
        elif ev.key == pygame.K_UP:
            self.sel = max(0, self.sel - 1)
        elif setup_keys(ev):
            pass
        elif ev.key in A_KEYS and self.rows:
            if self.rows[self.sel][0] == "continue":
                return resume_local(self.saved)
            return LocalGameScene(new_size, handicap=handicap_for(new_size))
        return self

    def draw(self, s):
        s.fill(PAL["screen"])
        draw_setup(s, "LOCAL")
        if not self.ok:
            retro.text_c(s, "no engine installed", W // 2, 100, PAL["text_dim"])
        hc = handicap_for(new_size)
        for i, (kind, _) in enumerate(self.rows):
            y, sel = retro.row_y(i), i == self.sel
            if kind == "continue":
                sv = self.saved
                h = f" H{sv['handicap']}" if sv.get("handicap") else ""
                retro.row(s, y, "CONTINUE", f"{sv['size']}x{sv['size']}{h}", selected=sel)
            else:                     # met handicap krijgt zwart de stenen en begint wit
                retro.row(s, y, "START", f"black +{hc}" if hc else "black starts", selected=sel)
        retro.foot(s, "{X} stones")
        draw_engine_status(s, self.ok)


class LocalGameScene(OfflineGameScene):
    """Met z'n tweeën op één apparaat, om de beurt (de Flip doorgeven). KataGo doet geen zetten:
    hij controleert ko en zelfmoord, telt aan het eind en beoordeelt de stellingen voor de review.
    Na de pot kies je welke kleur jij was; die zetten telt de review. Stand in conf/local.json."""
    SAVE_PATH, SRC, HAS_BOT = LOCAL_SAVE, "local", False
    opp_name = "guest"

    def __init__(self, size, moves=None, handicap=0):
        super().__init__(local_engine_bot(), size, moves, handicap, human=1)   # 'jij' pas bij de review
        self.speed = "local"
        self.names = ("black", "white")
        self._reviewed = False

    def _result_title(self, won):
        return ("BLACK" if self.winner_id == 1 else "WHITE") + " WON"

    def _after_finish(self):
        pass                          # de review wacht tot je kiest welke kleur jij was

    def review_scene(self):
        if not self.can_review:
            return self.back()
        return GameReviewScene(self) if self._reviewed else LocalSideScene(self)

    def review_as(self, col):
        """Review voor de kleur die jij was (de stellingen zijn tijdens de pot al beoordeeld)."""
        self.human, self._reviewed = col, True
        threading.Thread(target=self._make_review, daemon=True).start()
        return GameReviewScene(self)

    def _mover(self):
        return self._turn()           # wie aan zet is, bedient de knoppen

    def _reply(self):
        if self.can_review:
            self.eng.eval_async()     # stand voor de volgende zet alvast beoordelen (review)

    def _status_msg(self, mine):
        if self.result:
            return "The end."
        last = self.moves[-1] if len(self.moves) > self.handicap else None
        if last and last[0] < 0:
            return f"{'B' if goban.other(self._turn()) == 1 else 'W'} passed"
        return f"{'Black' if self._turn() == 1 else 'White'} move"

    def _leave(self):
        return LocalScene()


class LocalSideScene:
    """Na een pot met z'n tweeën: welke kleur was jij? Die zetten telt de review."""

    def __init__(self, game):
        self.game, self.sel = game, 0

    def handle(self, ev):
        if ev.type != pygame.KEYDOWN:
            return self
        if ev.key in B_KEYS:
            return self.game
        if ev.key in (pygame.K_UP, pygame.K_DOWN):
            self.sel = 1 - self.sel
        elif ev.key in A_KEYS:
            return self.game.review_as(self.sel + 1)
        return self

    def draw(self, s):
        s.fill(PAL["screen"])
        retro.title(s, "REVIEW")
        retro.subtitle(s, "which side were you?")
        for i, col in enumerate((1, 2)):
            won = self.game.result and self.game.result[0] == col
            retro.row(s, retro.row_y(i), "BLACK" if col == 1 else "WHITE", "won" if won else "lost",
                      selected=i == self.sel)


TINT_GOOD, TINT_BAD = (214, 232, 204), (240, 214, 206)     # vlak onder de scorelijn
X_KEY = pygame.K_r                 # knop X: overal wisselen tussen punten en procenten
view_pct = read_pref("view", "pts") == "pct"


def toggle_view():
    global view_pct
    view_pct = not view_pct
    write_pref("view", "pct" if view_pct else "pts")
# zetklassen: groen -> olijf -> geel -> oranje -> rood (tint loopt af, best -> blunder)
CLS_COL = {"best": "green", "good": "olive", "inacc": "yellow", "mistake": "orange", "blunder": "accent"}


def _coord(pt, n):
    return goban.to_gtp(*pt, n) if pt else "pass"


def _draw_board(s, n, board, marks=()):
    """Bord links (zoals GameScene). marks: (kind, pt, extra) — 'last', 'played', 'ring', 'num'."""
    s.blit(board_bg(n), (4, 14))
    c, ox, oy, rr = board_geom(n)
    for y in range(n):
        for x in range(n):
            if board[y][x]:
                retro.stone(s, ox + x * c, oy + y * c, rr, goban.letter(board[y][x]))
    for kind, pt, extra in marks:
        if not pt:
            continue
        x, y = ox + pt[0] * c, oy + pt[1] * c
        if kind == "last":
            col = PAL["white_sh"] if board[pt[1]][pt[0]] == 1 else PAL["black_hi"]
            pygame.draw.rect(s, col, (x - 2, y - 2, 5, 5))
        elif kind == "played":            # extra = (kleur 'B'/'W', markeerkleur)
            retro.stone(s, x, y, rr, extra[0])
            pygame.draw.rect(s, PAL[extra[1]], (x - 2, y - 2, 5, 5))
        elif kind == "ring":
            pygame.draw.circle(s, PAL["green"], (x, y), rr + 1, 2)
        elif kind == "num":               # extra = (kleur, nummer)
            retro.stone(s, x, y, rr, extra[0])
            retro.text_c(s, str(extra[1]), x + 1, y - 3, PAL["box"] if extra[0] == "B" else PAL["text"])


class GameReviewScene:
    """REVIEW per pot: scoreverloop, zetklassen jij/bot, verlies/zet, fouttypes."""

    def __init__(self, game):
        self.game = game

    def handle(self, ev):
        if ev.type != pygame.KEYDOWN:
            return self
        r = self.game.review
        if ev.key in B_KEYS:
            return self.game._leave()
        if ev.key in A_KEYS and r and r.get("rows"):
            return WalkScene(self, r, self.game.size)
        if ev.key == pygame.K_s:
            return StatsScene(self, self.game.size)
        if ev.key == X_KEY:
            toggle_view()
        return self

    def draw(self, s):
        s.fill(PAL["screen"])
        g, r = self.game, self.game.review
        human = getattr(g, "human", 1)
        res = "won" if g.result and g.result[0] == human else "lost"
        retro.title(s, "REVIEW", data=True)
        name = getattr(g, "opp_name", None) or g.bot[0]
        rk = (r or {}).get("opp_rank") or getattr(g, "row", {}).get("opp_rank") or opp_rank(name)
        opp = f"{name[:14]} {rk}" if rk else name
        retro.text_c(s, f"vs {opp}  {g.size}x{g.size}  {res}", W // 2, 20, PAL["text_dim"])
        if r is None or r.get("error"):
            retro.text_c(s, r["error"] if r else "analysing", W // 2, 110, PAL["text_dim"])
            if r is None and getattr(g, "analysing", None) is not None:
                bar(s, 110, 124, 100, g.analysing)
            return
        # stand (jouw perspectief: omhoog = jij voor), as in punten, vlak groen/rood
        retro.dialog_box(s, (8, 32, 304, 58))
        retro.text(s, "SCORE (pts)", 14, 36)
        retro.text_r(s, "up = you ahead", 306, 36, PAL["text_dim"])
        sg = 1 if human == 1 else -1            # leads zijn zwart-perspectief
        L = [sg * v for v in r["leads"]]
        if len(L) > 1:
            x0, x1, ym, hh = 40, 306, 67, 15
            m = max(abs(v) for v in L)
            cap = next(k for k in (10, 20, 30, 50, 80, 160) if m <= k or k == 160)
            for v in (cap, 0, -cap):
                retro.text_r(s, f"{v:+d}" if v else "0", 36, ym - int(v / cap * hh) - 3, PAL["text_dim"])
            pts = [(x0 + int(i * (x1 - x0) / (len(L) - 1)), ym - int(max(-cap, min(cap, v)) / cap * hh))
                   for i, v in enumerate(L)]
            for px, py in pts:
                pygame.draw.line(s, TINT_GOOD if py < ym else TINT_BAD, (px, ym), (px, py))
            pygame.draw.line(s, PAL["box_dk"], (x0, ym), (x1, ym))
            pygame.draw.lines(s, PAL["text"], False, pts, 1)
            for row in r["rows"]:
                i = row["t"] - r.get("handicap", 0)
                if row["col"] == human and row["cls"] in review.ERRORS and 0 <= i < len(pts):
                    px, py = pts[i]
                    pygame.draw.rect(s, PAL[CLS_COL[row["cls"]]], (px - 2, py - 2, 5, 5))
        # zetklassen jij | bot
        retro.dialog_box(s, (8, 94, 150, 96))
        retro.text(s, "MOVES", 14, 100)
        retro.text_r(s, "you", 154, 100, PAL["text_dim"])
        for i, (k, lab, sym, _) in enumerate(review.CLASSES):
            y = 116 + i * 14
            col = PAL[CLS_COL[k]]
            retro.text(s, (lab + " " + sym).strip(), 14, y, col)
            for side, xr, col in (("me", 154, PAL["text"]),):
                v = r[side].get(k, 0)
                retro.text_r(s, f"{100 * v / max(1, sum(r[side].values())):.0f}%" if view_pct else str(v),
                             xr, y, col)
        # verlies/zet + fouttypes
        retro.dialog_box(s, (162, 94, 150, 96))
        retro.text(s, "LOSS/MOVE", 168, 100)
        retro.text_r(s, f"{r['loss_per_move']:.1f}", 306, 100)
        retro.text(s, "ACCURACY", 168, 114)
        retro.text_r(s, f"{review.accuracy(r):.0f}%", 306, 114)
        retro.text(s, "TYPES", 168, 130)
        types = {}
        for k in ("blunder", "mistake"):
            for c, v in r["types"].get(k, {}).items():
                types[c] = types.get(c, 0) + v
        for i, (c, v) in enumerate(sorted(types.items(), key=lambda kv: -kv[1])[:3]):
            retro.text(s, review.CATS.get(c, (c,))[0], 168, 144 + i * 14)
            retro.text_r(s, f"{100 * v / sum(types.values()):.0f}%" if view_pct else f"x{v}", 306, 144 + i * 14,
                         PAL["text_dim"])
        if not types:
            retro.text(s, "no mistakes", 168, 144, PAL["text_dim"])
        retro.foot(s, "{A} walk  {START} stats  {X} " + ("pts" if view_pct else "%"))


class WalkScene:
    """Zet voor zet door de pot. <> zet, ^v vorige/volgende fout van jou, A betere variant."""

    def __init__(self, parent, r, size, start=None):
        self.parent, self.r, self.n = parent, r, size
        self.rows = {row["t"]: row for row in r["rows"]}
        self.T = r["moves"]
        self.H = r.get("handicap", 0)
        self.t = start if start is not None else self.H     # beginstenen overslaan
        self.better = False
        self.boards = self._boards()

    def _boards(self):
        """Stand vóór elke zet (voor 13x13 ~250 kleine lijsten: goedkoop)."""
        g = self.parent.game
        b = [[0] * self.n for _ in range(self.n)]
        out = []
        for t, (x, y) in enumerate(g.moves):
            out.append([row[:] for row in b])
            if x >= 0:
                goban.apply_move(b, x, y, goban.color_at(t, self.H))
        out.append(b)
        return out

    def _bad(self):
        h = self.r.get("human", 1)
        return sorted(t for t, row in self.rows.items()
                      if row["col"] == h and row["cls"] in review.BAD)

    def handle(self, ev):
        if ev.type != pygame.KEYDOWN:
            return self
        if ev.key in B_KEYS:
            return self.parent
        bad = self._bad()
        if ev.key in A_KEYS:
            self.better = not self.better
            return self
        if ev.key == pygame.K_RIGHT:
            self.t = min(self.T - 1, self.t + 1)
        elif ev.key == pygame.K_LEFT:
            self.t = max(self.H, self.t - 1)
        elif ev.key == pygame.K_DOWN:
            nxt = [t for t in bad if t > self.t]
            self.t = nxt[0] if nxt else (bad[0] if bad else self.t)
        elif ev.key == pygame.K_UP:
            prv = [t for t in bad if t < self.t]
            self.t = prv[-1] if prv else (bad[-1] if bad else self.t)
        self.better = False
        return self

    def draw(self, s):
        g, n, t = self.parent.game, self.n, self.t
        mine = goban.color_at(t, self.H) == self.r.get("human", 1)
        row = self.rows.get(t) if mine else None      # bot-zet: geen klasse, ring of fouttype
        x, y = g.moves[t]
        played = None if x < 0 else (x, y)
        c = goban.color_at(t, self.H)
        col_me, col_op = goban.letter(c), goban.letter(goban.other(c))
        marks = []
        cls = row["cls"] if row else None
        if self.better and row and row["answer"]:
            line = MomentScene_line(row)
            marks += [("num", p, (col_me if k % 2 == 0 else col_op, k + 1)) for k, p in enumerate(line)]
            marks += [("ring", row["answer"], None)]
        else:
            marks += [("played", played, (col_me, CLS_COL.get(cls, "text_dim")))]
            if row and row["answer"] and row["answer"] != played and cls in review.BAD:
                marks += [("ring", row["answer"], None)]
        s.fill(PAL["screen"])
        _draw_board(s, n, self.boards[t], marks)
        # zijpaneel
        retro.dialog_box(s, (224, 14, 92, 48))
        retro.text(s, f"#{t - self.H + 1} {_coord(played, n)}", 228, 20)
        other = "bot" if self.r.get("src", "off") == "off" else "opp"
        retro.text(s, ("you" if mine else other) + f"  {t - self.H + 1}/{self.T - self.H}", 228, 34, PAL["text_dim"])
        leads = self.r.get("leads") or []
        k = t - self.H + 1                              # stand na deze zet
        if k < len(leads):
            lead = leads[k] * (1 if self.r.get("human", 1) == 1 else -1)
            who, col = ("you", PAL["green"]) if lead >= 0 else (other, PAL["accent"])
            retro.text(s, f"{who} +{abs(lead):.1f}", 228, 48, col)
        if row:
            retro.dialog_box(s, (224, 66, 92, 50))
            lab, sym = next((l, sy) for k, l, sy, _ in review.CLASSES if k == cls)
            retro.text(s, (lab + " " + sym).strip(), 228, 72, PAL[CLS_COL[cls]])
            retro.text(s, f"-{max(0, row['lost']):.1f} pts" if cls != "best" else "top move", 228, 86,
                       PAL["text_dim"])
            if row["answer"] and cls in review.BAD:
                retro.text(s, f"best {_coord(row['answer'], n)}", 228, 100, PAL["green"])
        elif mine:
            retro.dialog_box(s, (224, 66, 92, 50))
            retro.text(s, "no eval", 228, 72, PAL["text_dim"])
        if row and row.get("cat"):
            cat = review.CATS.get(row["cat"], (row["cat"], "", ""))
            retro.dialog_box(s, (224, 120, 92, 52))
            retro.text(s, cat[0], 228, 126)
            retro.text(s, cat[1], 228, 140, PAL["text_dim"])
            retro.text(s, cat[2], 228, 154, PAL["text_dim"])
        retro.dialog_box(s, (224, 176, 92, 50))
        retro.hint(s, "{l}{r} move", 228, 182, PAL["text_dim"], bg=PAL["box"])
        retro.hint(s, "{u}{d} mistake", 228, 196, PAL["text_dim"], bg=PAL["box"])
        if row and row["answer"]:
            retro.hint(s, "{A} " + ("played" if self.better else "better"), 228, 210, PAL["text_dim"],
                       bg=PAL["box"])


def MomentScene_line(row):
    """Betere zet + vervolg (max 3), stopt bij de eerste pass in de variant."""
    pv = []
    for p in (row.get("pv") or [])[:3]:
        if not p:
            break
        pv.append(tuple(p))
    if row["answer"] and (not pv or pv[0] != tuple(row["answer"])):
        pv = [tuple(row["answer"])] + pv[:2]
    return pv


class StatsScene:
    """Hoog-over per bordmaat (laatste 20 potten): trend verlies/zet, per fase, fouten per pot,
    meest gemaakte typen blunders en mistakes."""

    SRC = ((None, "all"), ("ogs", "OGS"), ("off", "offline"))

    def __init__(self, parent, size=None):
        self.parent = parent
        have = {r.get("size") for r in review.history(analyse.REVIEWS, n=100000)}
        self.sizes = tuple(sorted(have | set(BOARD_SIZES)))
        self.size = size if size in self.sizes else new_size
        self.src = 0

    def handle(self, ev):
        if ev.type != pygame.KEYDOWN:
            return self
        if ev.key in B_KEYS or ev.key == pygame.K_s:
            return self.parent
        if ev.key in (pygame.K_LEFT, pygame.K_RIGHT):
            i = self.sizes.index(self.size) + (1 if ev.key == pygame.K_RIGHT else -1)
            self.size = self.sizes[i % len(self.sizes)]
        elif ev.key in (pygame.K_UP, pygame.K_DOWN):
            self.src = (self.src + (1 if ev.key == pygame.K_DOWN else -1)) % len(self.SRC)
        elif ev.key == X_KEY:
            toggle_view()
        return self

    def draw(self, s):
        s.fill(PAL["screen"])
        src, lab = self.SRC[self.src]
        h = review.history(analyse.REVIEWS, self.size, 20, src)
        retro.title(s, "STATS", data=True)
        retro.hint(s, f"{{l}} {self.size}x{self.size} {{r}}  {{u}} {lab} {{d}}  {len(h)} games", W // 2, 20,
                   PAL["text_dim"], "c")
        if not h:
            retro.text_c(s, "no reviews yet", W // 2, 110, PAL["text_dim"])
            return
        mean = lambda v: sum(v) / len(v) if v else None
        pct = view_pct
        # 1. trend: verlies/zet (0 boven) of accuracy; omhoog = beter; stip = pot, lijn = gem. 5
        retro.dialog_box(s, (8, 32, 304, 60))
        if pct:
            pairs = [(review.accuracy(r), r) for r in h]
            pairs = [p for p in pairs if p[0] is not None] or [(0, {})]
            ticks, ytop, ybot = (100, 50, 0), 100, 0
            retro.text(s, "ACCURACY", 14, 36)
        else:
            pairs = [(r["loss_per_move"], r) for r in h]
            ticks, ytop, ybot = (0, 4, 8), 0, 8
            retro.text(s, "LOSS/MOVE", 14, 36)
        vals, hs = [p[0] for p in pairs], [p[1] for p in pairs]
        roll = [mean(vals[max(0, i - 4):i + 1]) for i in range(len(vals))]
        fmt = (lambda v: f"{v:.0f}%") if pct else (lambda v: f"{v:.1f}")
        retro.text_r(s, f"last {fmt(vals[-1])}  avg5 {fmt(roll[-1])}", 306, 36, PAL["text_dim"])
        x0, x1, top, bot = 40, 304, 52, 84
        y = lambda v: top + int((min(max(v, min(ytop, ybot)), max(ytop, ybot)) - ytop) / (ybot - ytop) * (bot - top))
        for t in ticks:
            retro.text_r(s, str(t), 34, y(t) - 3, PAL["text_dim"])
            for xx in range(x0, x1, 6):
                pygame.draw.line(s, PAL["box_dk"], (xx, y(t)), (xx + 1, y(t)))
        X = lambda i: x0 + (int(i * (x1 - x0) / (len(vals) - 1)) if len(vals) > 1 else (x1 - x0) // 2)
        for i, (v, r) in enumerate(zip(vals, hs)):
            pygame.draw.rect(s, PAL["green"] if r.get("won") else PAL["box_dk"], (X(i) - 1, y(v) - 1, 3, 3))
        if len(vals) > 1:
            pygame.draw.lines(s, PAL["text"], False, [(X(i), y(v)) for i, v in enumerate(roll)], 2)
        # 2. per fase: laatste 5 vs de 5 daarvoor (groen = beter)
        retro.dialog_box(s, (8, 96, 150, 64))
        retro.text(s, "BY PHASE", 14, 102)
        if len(h) >= 10:
            retro.text_r(s, "vs prev", 152, 102, PAL["text_dim"])
        for i, ph in enumerate(("open", "mid", "end")):
            if pct:
                series = [v for v in (review.phase_acc(r, ph) for r in h) if v is not None]
            else:
                series = [r["phases"][ph] for r in h if r.get("phases", {}).get(ph) is not None]
            now, before = mean(series[-5:]), mean(series[-10:-5])
            yy = 116 + i * 14
            retro.text(s, ph, 14, yy)
            if now is not None:
                retro.text_r(s, f"{now:.0f}%" if pct else f"{now:.1f}", 96, yy)
                if before is not None and len(h) >= 10:
                    d = now - before
                    better = d > 1 if pct else d < -0.2
                    worse = d < -1 if pct else d > 0.2
                    retro.text_r(s, f"{d:+.0f}" if pct else f"{d:+.1f}", 152, yy,
                                 PAL["green"] if better else PAL["accent"] if worse else PAL["text_dim"])
        # 3. fouten per pot (aantal) of als deel van je zetten (%)
        retro.dialog_box(s, (162, 96, 150, 64))
        retro.text(s, "PER GAME" if not pct else "OF MOVES", 168, 102)
        for i, k in enumerate(("blunder", "mistake", "inacc")):
            lab, sym = next((l, sy) for kk, l, sy, _ in review.CLASSES if kk == k)
            if pct:
                tot = sum(sum(r["me"].values()) for r in h)
                txt = f"{100 * sum(r['me'].get(k, 0) for r in h) / max(1, tot):.0f}%"
            else:
                txt = f"{mean([r['me'].get(k, 0) for r in h]):.1f}"
            retro.text(s, (lab + " " + sym).strip(), 168, 116 + i * 14, PAL[CLS_COL[k]])
            retro.text_r(s, txt, 306, 116 + i * 14)
        # 4. meest gemaakte typen
        retro.dialog_box(s, (8, 164, 304, 54))
        for j, (k, title) in enumerate((("blunder", "BLUNDERS"), ("mistake", "MISTAKES"))):
            tot = {}
            for r in h:
                for c, v in (r.get("types", {}).get(k) or {}).items():
                    tot[c] = tot.get(c, 0) + v
            x = 14 + j * 152
            retro.text(s, title, x, 170, PAL[CLS_COL[k]])
            n = sum(tot.values())
            for i, (c, v) in enumerate(sorted(tot.items(), key=lambda kv: -kv[1])[:2]):
                retro.text(s, review.CATS.get(c, (c,))[0], x, 186 + i * 14)
                retro.text_r(s, f"{100 * v / n:.0f}%" if pct else f"x{v}", x + 142, 186 + i * 14, PAL["text_dim"])
            if not tot:
                retro.text(s, "-", x, 186, PAL["text_dim"])
        retro.hint(s, "{l}{r} board  {u}{d} src  {X} " + ("pts" if pct else "%"), 4, 228, PAL["text_dim"])
        pygame.draw.rect(s, PAL["green"], (282, 230, 3, 3))
        retro.text_r(s, "won", 316, 228, PAL["text_dim"])



REMOTE = "/tmp/flipgo-remote"     # dev: bestaat deze map, dan stuurt Claude toetsen + vraagt shots
REMOTE_KEYS = {"A": pygame.K_RETURN, "B": pygame.K_BACKSPACE, "START": pygame.K_s,
               "UP": pygame.K_UP, "DOWN": pygame.K_DOWN, "LEFT": pygame.K_LEFT,
               "RIGHT": pygame.K_RIGHT, "X": pygame.K_r, "Y": pygame.K_ESCAPE}


def remote_poll(canvas):
    """Lees toetsen uit REMOTE/keys (één per regel); SHOT bewaart het scherm."""
    f = os.path.join(REMOTE, "keys")
    if not os.path.exists(f):
        return []
    try:
        os.rename(f, f + ".busy")          # atomisch overnemen
        lines = open(f + ".busy").read().split()
        os.remove(f + ".busy")
    except OSError:
        return []
    evs = []
    for k in lines:
        if k.upper() == "SHOT":
            pygame.image.save(canvas, os.path.join(REMOTE, "shot.png"))
        elif k.upper() in REMOTE_KEYS:
            evs.append(pygame.event.Event(pygame.KEYDOWN, key=REMOTE_KEYS[k.upper()]))
    return evs


def power_balanced():
    """Knulli zet de CPU soms op 'powersaver' (vast 408 MHz): de bots rekenen dan ~4x trager.
    'balanced' (schedutil) schaalt mee: snel als de bot denkt, zuinig als hij wacht."""
    pm = "/usr/bin/knulli-power-mode"
    if os.path.exists(pm):
        try:
            subprocess.run([pm, "balanced"], timeout=5, capture_output=True)
        except Exception as e:
            print("power mode:", e)


_notified = None        # pot waarvoor de melding al geklonken heeft


def found_notice(s, scene):
    """Tegenstander gevonden voor een zoekopdracht: melding op de onderste regel van elk scherm,
    Y = naar de pot. Weg zodra die pot open is (ook via YOUR GAMES) of niet meer loopt."""
    global _notified
    if type(scene) is GameScene:
        ogs.seeker.seen(scene.gid)
    f = ogs.seeker.found
    if not f:
        return
    if _notified != f["game"]:
        _notified = f["game"]
        play_stone()
    retro.notice(s, f"{{Y}} play {f['opp'][:12]} ({f['speed']})")


def switch_to_found(scene):
    """Y bij een melding: naar de gevonden pot. Een offline pot is al opgeslagen (na elke zet)."""
    f = ogs.seeker.take()
    if isinstance(scene, OfflineGameScene):
        scene._leave()                     # GNU Go netjes dicht; KataGo blijft warm
    return GameScene(f["game"])


def main():
    power_balanced()
    pygame.init()
    try:
        pygame.mixer.init()
    except Exception:
        pass
    pygame.joystick.init()
    for i in range(pygame.joystick.get_count()):
        pygame.joystick.Joystick(i).init()
    print("pad: joysticks at start:", pygame.joystick.get_count(),
          [pygame.joystick.Joystick(i).get_name()
           for i in range(pygame.joystick.get_count())])
    shot = "--shot" in sys.argv
    icon = os.path.join(paths.ASSETS, "icon.png")
    if os.path.exists(icon):    # vóór set_mode, anders toont het Dock op de Mac het pygame-icoon
        pygame.display.set_icon(pygame.image.load(icon))
    win = pygame.display.set_mode((W * SCALE, H * SCALE))
    pygame.display.set_caption("flip-go")
    canvas = pygame.Surface((W, H))
    if shot:
        os.makedirs("out", exist_ok=True)
        game = GameScene(None)
        game.menu = 1
        for name, scene in (("title", TitleScene()), ("game", game),
                            ("newgame", NewGameScene())):
            scene.draw(canvas)
            pygame.image.save(pygame.transform.scale(canvas, (W * 2, H * 2)),
                              f"out/{name}.png")
        print("shots: out/title.png out/game.png out/newgame.png")
        return
    ogs.seeker.start()                     # volgt zoekopdrachten, ook tijdens een botpot
    scene = TitleScene()
    clock = pygame.time.Clock()
    last_frame, fresh, last_input = None, 0, 0.0
    while True:
        remote = remote_poll(canvas) if os.path.isdir(REMOTE) else []
        for ev in pygame.event.get() + remote:
            if ev.type == pygame.QUIT:
                return
            if ev.type == pygame.JOYDEVICEADDED:
                j = pygame.joystick.Joystick(ev.device_index)
                j.init()
                print("pad: joystick added:", j.get_name())
            ev = pad_translate(ev) or ev
            if ev.type == pygame.KEYDOWN:
                last_input = time.monotonic()
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE and ogs.seeker.found:
                scene = switch_to_found(scene)     # Y bij een melding: naar de gevonden pot
                continue
            if ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE:
                if isinstance(scene, TitleScene):
                    return
                ev = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_BACKSPACE)
            scene = scene.handle(ev)
        nxt = getattr(scene, "goto", None)
        if nxt is not None:
            scene.goto = None
            scene = nxt
        scene.draw(canvas)
        found_notice(canvas, scene)
        # alleen schalen + flippen als het canvas veranderde (2x: dubbele buffer)
        frame = canvas.get_buffer().raw
        if frame != last_frame:
            last_frame, fresh = frame, 2
        if fresh:
            fresh -= 1
            pygame.transform.scale(canvas, win.get_size(), win)
            pygame.display.flip()
        # 60 fps vlak na input; rust 20 fps (spaart accu, achtergrond-updates
        # binnen 50 ms); bot denkt / laadt: 15 fps laat de CPU aan de engine
        if getattr(scene, "busy", False):
            clock.tick(15)
        else:
            clock.tick(60 if time.monotonic() - last_input < 1 else 20)


if __name__ == "__main__":
    main()
