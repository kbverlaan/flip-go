"""OGS-pot in de browser: de logica van GameScene in main.py, zonder tekenen.

state() geeft dezelfde vorm als web/game.Game, plus namen, klokken en fase. Zetten gaan via de
realtime-socket (ogs.submit_move); na een eigen zet wacht een draad op de zet van de ander
(push). Verversen gebeurt alleen zolang de browser kijkt (touch), zodat een vergeten tabblad
de server niet laat pollen.
"""
import threading
import time

import analyse
import goban
import ogs

LOOK = 120          # seconden na het laatste verzoek van de browser dat de pot nog ververst


def fmt_time(sec):
    """Seconden -> '2d' / '23h' / '4:32' (zoals retro.fmt_time; retro heeft pygame nodig)."""
    if sec is None:
        return ""
    sec = max(0, int(sec))
    if sec >= 86400:
        return f"{sec // 86400}d"
    if sec >= 3600:
        return f"{sec // 3600}h"
    return f"{sec // 60}:{sec % 60:02d}"


class OnlineGame:
    kind = "ogs"

    def __init__(self, gid):
        self.gid = gid
        self.snap = None            # laatste stand van OGS (dict), None tot de eerste load
        self.busy = False
        self.note = "Loading..."    # melding die de standaardtekst vervangt
        self.lock = threading.Lock()
        self.active = True
        self.touched = time.monotonic()
        self._loading = False
        self._polled = 0.0
        self._ended = False
        threading.Thread(target=self._load, daemon=True).start()
        threading.Thread(target=self._poll, daemon=True).start()

    # ---------- OGS ----------
    def _load(self):
        self._loading = True
        try:
            gd = ogs.api(f"games/{self.gid}").get("gamedata", {})
            pl = gd.get("players", {})
            size = gd.get("width", 9)
            moves = gd.get("moves", [])
            handicap = gd.get("handicap", 0)
            board, cb, cw, last = goban.from_moves(size, moves, handicap)
            me_id = ogs.me().get("id")
            black_id = pl.get("black", {}).get("id")
            clk = gd.get("clock", {})
            cur = clk.get("current_player")
            phase = gd.get("phase", "play")

            def side(k):              # bedenktijd bij de laatste zet (+ byo-yomi-periodes)
                t = clk.get(k)
                if isinstance(t, dict):
                    return {"main": t.get("thinking_time"), "periods": t.get("periods") or 0,
                            "ptime": t.get("period_time") or 0}
                return {"main": t if isinstance(t, (int, float)) else None, "periods": 0, "ptime": 0}
            exp = clk["expiration"] / 1000 if clk.get("expiration") else None
            clock = {"sides": [side("black_time"), side("white_time")], "exp": exp,
                     "run": (1 if cur == black_id else 2) if phase == "play" and exp else None}
            mine = cur == me_id
            passed = bool(moves) and moves[-1][0] < 0 and phase == "play"
            self.snap = dict(
                size=size, board=board, caps=[cb, cw], last=list(last) if last else None,
                nmoves=len(moves), handicap=handicap,
                names=[pl.get("black", {}).get("username", "?"), pl.get("white", {}).get("username", "?")],
                ranks=[ogs.rank_label(pl.get(c, {}).get("rank")) for c in ("black", "white")],
                komi=float(gd.get("komi", 6.5)), rules=gd.get("rules", goban.RULES),
                speed=ogs.speed_label(gd.get("time_control", {}).get("speed", "")),
                phase=phase, outcome=gd.get("outcome", ""), winner_id=gd.get("winner"),
                black_id=black_id, me_id=me_id, human=1 if black_id == me_id else 2,
                my_turn=mine and phase == "play", turn=1 if cur == black_id else 2,
                clock=clock,
                msg=("The end." if phase == "finished" else "Counting" if phase == "stone removal" else
                     "Opp passed" if passed and mine else "Your move." if mine else "Waiting..."))
            self.note = None
            if phase == "finished" and not self._ended:
                self._ended = True
                analyse.worker.first(self.gid)        # review op de achtergrond, zoals op de Flip
        except Exception as e:
            print("ogs game:", self.gid, e, flush=True)
            self.note = "Load failed"
        finally:
            self._loading = False

    def _poll(self):
        """Ververs zolang de browser kijkt: de ander aan zet (live 3 s, daily 30 s) of tellen."""
        while self.active:
            time.sleep(1)
            s = self.snap
            if (not s or self.busy or self._loading or s["phase"] == "finished"
                    or time.monotonic() - self.touched > LOOK):
                continue
            if s["phase"] == "stone removal" or not s["my_turn"]:
                every = 3 if s["speed"] in ("live", "blitz") else 30
                if time.monotonic() - self._polled >= every:
                    self._polled = time.monotonic()
                    self._load()

    def act(self, action):
        """('move', x, y) | ('pass',) | ('resign',) | ('accept',). -> False als het nu niet mag."""
        with self.lock:
            s = self.snap
            if self.busy or not s:
                return False
            if action[0] == "accept":
                if s["phase"] != "stone removal":
                    return False
            elif s["phase"] != "play":
                return False
            elif action[0] in ("move", "pass") and not s["my_turn"]:
                return False
            if action[0] == "move":
                x, y = action[1], action[2]
                if not (0 <= x < s["size"] and 0 <= y < s["size"]) or s["board"][y][x]:
                    return False
            self.busy = True
            self.note = "Sending..."
        threading.Thread(target=self._do, args=(action,), daemon=True).start()
        return True

    def _do(self, action):
        try:
            if action[0] == "move":
                ogs.submit_move(self.gid, action[1], action[2])
            elif action[0] == "pass":
                ogs.pass_move(self.gid)
            elif action[0] == "resign":
                ogs.resign(self.gid)
            elif action[0] == "accept":
                ogs.accept_removal(self.gid)
            self._load()
        except Exception as e:
            print("ogs", action[0], "failed:", e, flush=True)
            self.note = f"{action[0]} failed"
            self.busy = False
            return
        self.busy = False
        s = self.snap or {}
        if action[0] in ("move", "pass") and s.get("phase") == "play" and not s.get("my_turn"):
            threading.Thread(target=self._await_opponent, args=(s.get("nmoves", 0),), daemon=True).start()

    def _await_opponent(self, nmoves):
        """Na de eigen zet: de socket open tot de ander zet (push i.p.v. pollen)."""
        try:
            if ogs.wait_for_move(self.gid, nmoves):
                self._load()
        except Exception as e:
            print("await opponent:", e, flush=True)

    def leave(self):
        self.active = False

    # ---------- voor de browser ----------
    @property
    def key(self):
        return f"ogs-{self.gid}"

    def review_state(self):
        """None tijdens de pot; daarna analysing/done/error (de worker doet de review)."""
        s = self.snap
        if not s or s["phase"] != "finished":
            return None
        if self.key in analyse.done_keys():
            return {"state": "done"}
        st = analyse.worker.status.get(self.gid)
        if isinstance(st, float):
            return {"state": "analysing", "p": st}
        if st in (None, "queued"):
            return {"state": "analysing", "p": 0.0}
        return {"state": "error", "error": "game too short" if st == "too short" else st}

    @staticmethod
    def _clock(s):
        """Resterende tijd per kleur op dit moment. OGS geeft de tijd bij de laatste zet en
        'expiration': wanneer de klok van wie aan zet is afloopt, byo-yomi-periodes inbegrepen.
        left < 0 = zoveel seconden in de periodes (de pagina rekent periode en rest uit)."""
        k = s["clock"]
        left = [sd["main"] for sd in k["sides"]]
        if k["run"]:
            sd = k["sides"][k["run"] - 1]
            left[k["run"] - 1] = k["exp"] - time.time() - sd["periods"] * sd["ptime"]
        return {"left": left, "periods": [sd["periods"] for sd in k["sides"]],
                "ptime": [sd["ptime"] for sd in k["sides"]], "run": k["run"]}

    def state(self):
        self.touched = time.monotonic()
        s = self.snap
        if not s:
            return {"kind": "ogs", "gid": self.gid, "size": 9, "board": [[0] * 9 for _ in range(9)],
                    "caps": [0, 0], "last": None, "turn": 1, "my_turn": False, "busy": True,
                    "msg": self.note or "Loading...", "moves": 0, "names": ["", ""], "times": ["", ""],
                    "phase": "play", "result": None, "review": None, "human": 1, "loading": None}
        result, clk = None, self._clock(s)
        if s["phase"] == "finished":
            won_black = s["winner_id"] == s["black_id"]
            result = {"winner": 1 if won_black else 2,
                      "how": ogs.format_outcome(won_black, s["outcome"])}
        return {
            "kind": "ogs", "gid": self.gid, "key": self.key, "size": s["size"],
            "handicap": s["handicap"], "komi": s["komi"], "rules": s["rules"], "speed": s["speed"],
            "human": s["human"], "names": s["names"], "ranks": s["ranks"], "clock": clk,
            "times": [fmt_time(v) for v in clk["left"]],
            "board": s["board"], "caps": s["caps"], "last": s["last"], "turn": s["turn"],
            "my_turn": s["my_turn"] and not self.busy, "busy": self.busy,
            "msg": self.note or s["msg"], "moves": s["nmoves"], "phase": s["phase"],
            "result": result, "review": self.review_state(), "loading": None,
        }
