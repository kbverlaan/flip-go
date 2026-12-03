"""Offline pot tegen een lokale bot, zonder pygame.

Dezelfde regels als OfflineGameScene in main.py (kleur loten, handicap = jij zwart, komi,
twee keer passen = tellen, review na de pot), maar zonder tekenen: de browser vraagt de
stand op met state(). Eén pot tegelijk; de stand staat in conf/offline.json, net als op
de Flip, zodat CONTINUE na een herstart werkt.
"""
import json
import os
import random
import threading
import time

import analyse
import goban
import gtp
import review
from paths import CONF

SAVE = os.path.join(CONF, "offline.json")
SIZES = (9, 13)
HANDICAPS = {9: (0, 2, 3, 4, 5), 13: (0, 2, 3, 4, 5, 6, 7, 8, 9)}


def komi_for(handicap):
    return 0.5 if handicap else 6.5     # altijd .5: judge.score rondt af op halve punten


def load_save():
    try:
        with open(SAVE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def find_bot(name):
    """Bot uit de ladder die op deze machine kan draaien, of None."""
    return next((b for b in gtp.available() if b[0] == name), None)


def opp_rank(bot):
    return gtp.level(bot) if bot[1] == "katago" else None


class Game:
    kind = "offline"

    def __init__(self, bot, size, moves=None, handicap=0, human=None):
        self.bot, self.size, self.handicap = bot, size, handicap
        self.moves = [list(m) for m in moves or []]
        if handicap and not self.moves:
            self.moves = [list(p) for p in review.handicap_stones(size, handicap)]
        self.human = 1 if handicap else (human or random.choice((1, 2)))
        self.komi = komi_for(handicap)
        self.result = None          # (winnaar 1/2, '3.5 points' | 'Resignation')
        self.review = None          # dict van review.compute, of {"error": ...}
        self.analysing = None       # 0..1 zolang de review loopt
        self.eng = None
        self.busy = True
        self.note = "Loading..."    # melding die de standaardtekst vervangt (Illegal, Bot failed)
        self.lock = threading.Lock()
        self.key = None             # sleutel van de bewaarde review (off-<ts>)
        analyse.worker.stop()       # oude OGS-potten analyseren kost de bot CPU (zoals op de Flip)
        threading.Thread(target=self._start, daemon=True).start()

    # ---------- engine ----------
    def _start(self):
        try:
            self._connect()
            if self._turn() != self.human:
                self._bot_move()
            elif self.can_review:
                self.eng.eval_async()      # stand voor de mens alvast beoordelen (review)
            self._save()
            self.note = None
        except Exception as e:
            print("web: engine start failed:", e, flush=True)
            self.note = "Bot failed"
        self.busy = False

    def _connect(self):
        """Engine ophalen (warm of vers) en de zetten van deze pot naspelen."""
        self.eng = gtp.get_engine(self.bot[1], self.bot[2], self.size, self.komi)
        for i, (x, y) in enumerate(self.moves):
            self.eng.play(goban.letter(goban.color_at(i, self.handicap)), x, y)

    def _alive(self):
        """Na een rustpauze zet de server de engines uit (server.py): dan eerst opnieuw verbinden."""
        e = self.eng
        if e is None or e.p.poll() is not None:
            return False
        j = getattr(e, "judge", None)
        return j is None or j.p.poll() is None

    @property
    def can_review(self):
        """Alleen KataGo met scheidsrechter beoordeelt stellingen (GNU Go niet)."""
        return hasattr(self.eng, "evals")

    def _turn(self):
        return goban.color_at(len(self.moves), self.handicap)

    def _passes(self):
        return len(self.moves) >= 2 and self.moves[-1][0] < 0 and self.moves[-2][0] < 0

    # ---------- zetten ----------
    def act(self, action):
        """('move', x, y) | ('pass',) | ('resign',) van de mens. -> False als het nu niet kan."""
        with self.lock:
            if self.busy or self.result or self.eng is None or self._turn() != self.human:
                return False
            if action[0] == "move":
                x, y = action[1], action[2]
                board = goban.from_moves(self.size, [m + [0] for m in self.moves], self.handicap)[0]
                if not (0 <= x < self.size and 0 <= y < self.size) or board[y][x]:
                    return False
            self.busy, self.note = True, None
        threading.Thread(target=self._do, args=(action,), daemon=True).start()
        return True

    def _do(self, action):
        try:
            if not self._alive():
                self.note = "Loading..."
                self._connect()
                self.note = None
            me = goban.letter(self.human)
            if action[0] == "move":
                if not self.eng.play(me, action[1], action[2]):
                    self.note = "Illegal"
                    self.busy = False
                    return
                self.moves.append([action[1], action[2]])
                self._bot_move()
            elif action[0] == "pass":
                self.eng.play(me, -1, -1)
                self.moves.append([-1, -1])
                if self._passes():
                    self._finish()
                else:
                    self._bot_move()
            elif action[0] == "resign":
                self._finish(goban.other(self.human), "Resignation")
            self._save()
        except OSError as e:          # engine gestorven: opnieuw starten, zetten herspelen
            print("web: engine lost, restarting:", e, flush=True)
            self.note = "Loading..."
            self._start()
            return
        except Exception as e:
            print("web:", action[0], e, flush=True)
            self.note = f"{action[0]} failed"
        self.busy = False

    def _bot_move(self):
        mv = self.eng.genmove(goban.letter(goban.other(self.human)))
        if mv == "resign":
            self._finish(self.human, "Resignation")
            return
        self.moves.append([-1, -1] if mv == "pass" else list(mv))
        if self._passes():
            self._finish()

    def _finish(self, winner=None, how=None):
        if winner is None:             # twee keer gepast: engine telt
            sc = self.eng.score() or goban.letter(self.human) + "+0"
            winner = 1 if sc[0] == "B" else 2
            how = f"{sc[2:]} points"
        self.result = (winner, how)
        try:
            os.remove(SAVE)
        except OSError:
            pass
        threading.Thread(target=self._make_review, daemon=True).start()

    def _save(self):
        if self.result:
            return
        os.makedirs(CONF, exist_ok=True)
        with open(SAVE + ".tmp", "w") as f:
            json.dump({"bot": self.bot[0], "size": self.size, "moves": self.moves,
                       "handicap": self.handicap, "human": self.human}, f)
        os.replace(SAVE + ".tmp", SAVE)

    # ---------- review ----------
    def _make_review(self):
        """Zoals OfflineGameScene._make_review: ontbrekende stellingen aanvullen, eigen
        mistakes/blunders nauwkeuriger doorrekenen (30 visits) en bewaren in conf/reviews."""
        e = self.eng
        if not self.can_review:
            self.review = {"error": "review: KataGo bots only"}
            return
        try:
            moves, gtp_moves, H = list(self.moves), list(e.moves), self.handicap
            DEEP = analyse.DEEP
            r0 = review.compute(self.size, moves, dict(e.evals), human=self.human, handicap=H)
            n_deep = len(review.recheck(r0["rows"])) if r0 else 0
            missing = sum(1 for t in range(H, len(moves) + 1) if t not in e.evals)
            work = {"base": 0.0, "done": 0, "total": max(1, missing + 2 * DEEP * n_deep)}

            def step(w=1):                 # balk loopt nooit terug
                work["done"] += w
                self.analysing = min(0.99, work["base"] + (1 - work["base"]) * work["done"] / work["total"])
            self.analysing = 0.0
            ev = e.fill_missing(step, start=H)
            r = review.compute(self.size, moves, ev, human=self.human, handicap=H)
            if r:
                evd, todo = {}, review.recheck(r["rows"])
                work.update(base=self.analysing, done=0, total=max(1, 2 * DEEP * len(todo)))
                for t in todo:
                    e.deep(t, ev=evd, moves=gtp_moves, step=lambda: step(DEEP))
                r = review.compute(self.size, moves, ev, human=self.human, deep=evd, handicap=H)
            if not r:
                self.review = {"error": "game too short"}
                return
            ts = int(time.time())
            r.update(size=self.size, bot=self.bot[0], opp_rank=opp_rank(self.bot),
                     won=self.result[0] == self.human, human=self.human,
                     date=time.strftime("%Y-%m-%d"), src="off", ts=ts)
            analyse.store(f"off-{ts}", r, [list(m) for m in moves])
            self.key = f"off-{ts}"
            self.review = r
        except Exception as ex:
            print("web: review:", ex, flush=True)
            self.review = {"error": "review failed"}
        finally:
            self.analysing = None

    def leave(self):
        """Terug naar het menu. De stand blijft bewaard (CONTINUE); GNU Go gaat uit, KataGo blijft warm."""
        if self.eng is not None and self.eng.kind == "gnugo":
            threading.Thread(target=self.eng.close, daemon=True).start()

    # ---------- voor de browser ----------
    def state(self):
        board, cb, cw, last = goban.from_moves(self.size, [m + [0] for m in self.moves], self.handicap)
        if len(self.moves) <= self.handicap:
            last = None                 # handicapstenen zijn geen 'laatste zet'
        turn = self._turn()
        mine = turn == self.human and not self.result and not self.busy and self.eng is not None
        bot_passed = len(self.moves) > self.handicap and self.moves[-1][0] < 0
        msg = self.note or ("The end." if self.result else "Bot passed" if mine and bot_passed
                            else "Your move." if mine else "Thinking...")
        if self.review is None:
            rv = {"state": "analysing", "p": self.analysing or 0.0} if self.result else None
        else:
            rv = {"state": "error", "error": self.review["error"]} if "error" in self.review else {"state": "done"}
        you, opp = "you", self.bot[0]
        return {
            "kind": "offline", "key": self.key, "names": [you, opp] if self.human == 1 else [opp, you],
            "ranks": ["", gtp.level(self.bot) or ""] if self.human == 1 else [gtp.level(self.bot) or "", ""],
            "times": ["", ""], "speed": "offline", "rules": goban.RULES,
            "phase": "finished" if self.result else "play",
            "bot": self.bot[0], "level": gtp.level(self.bot), "size": self.size,
            "handicap": self.handicap, "komi": self.komi, "human": self.human,
            "board": board, "caps": [cb, cw], "last": list(last) if last else None,
            "turn": turn, "my_turn": mine, "busy": self.busy, "msg": msg,
            "moves": len(self.moves) - self.handicap,
            "loading": gtp.load_progress(),
            "result": {"winner": self.result[0], "how": self.result[1]} if self.result else None,
            "review": rv,
        }

    def review_data(self):
        """Volledige review plus de zetten (voor WALK), of None als hij er (nog) niet is."""
        if not self.review or "error" in self.review:
            return None
        return dict(self.review, game_moves=self.moves, cats=review.CATS,
                    classes=[c[:3] for c in review.CLASSES], bad=review.BAD, errors=review.ERRORS)
