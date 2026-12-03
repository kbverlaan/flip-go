"use strict";
// FlipGo in de browser. De server (web/server.py) speelt en rekent; dit bestand tekent en
// stuurt zetten. Muis: klik = zet. Touch: tik = voorbeeldsteen, nog een keer tikken of PLAY = zet,
// slepen schuift de steen. Toetsen zoals FlipGo op de Mac: pijltjes, Enter, Backspace, R, P.

const $ = (s) => document.querySelector(s);
const COLS = "ABCDEFGHJKLMNOPQRST";
const CLS_COL = { best: "green", good: "olive", inacc: "yellow", mistake: "orange", blunder: "accent" };
const css = getComputedStyle(document.documentElement);
const C = (name) => css.getPropertyValue("--" + name).trim();

let S = null;               // laatste /api/state
let view = "home";          // home | play | review | walk
let sel = 0;                // geselecteerde regel in het menu
let rows = [];
let cursor = null;          // {x, y}: voorbeeldsteen / cursor in de pot
let keyCursor = false;      // cursor via toetsen (blijft staan na een zet)
let touch = null;           // {same, moved} tijdens een aanraking
let ask = null;             // "pass" | "resign": wacht op bevestiging
let optimistic = null;      // eigen zet die de server nog niet terugmeldde
let lastCount = -1;         // aantal zetten bij de vorige stand (geluid bij nieuwe stenen)
let R = null;               // review van de server
let W = null;               // walk: {t, better, boards}
let pollTimer = null;

// ---------- voorkeuren (alleen gemak; mag ontbreken) ----------
const prefs = { size: 9, handicap: 0 };
try { Object.assign(prefs, JSON.parse(localStorage.getItem("go.prefs") || "{}")); } catch (e) { /* privévenster */ }
function savePrefs() { try { localStorage.setItem("go.prefs", JSON.stringify(prefs)); } catch (e) { /* idem */ } }

// ---------- server ----------
async function api(path, body) {
  const opt = body === undefined ? {} :
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(path, opt);
  let data = null;
  try { data = await r.json(); } catch (e) { /* leeg antwoord */ }
  return { ok: r.ok, data };
}

async function refresh() {
  clearTimeout(pollTimer);
  try {
    S = (await api("/api/state")).data;
    $("#offline").hidden = true;
  } catch (e) {
    $("#offline").hidden = false;
    pollTimer = setTimeout(refresh, 3000);
    return;
  }
  sync();
  render();
  if (pending()) pollTimer = setTimeout(refresh, 400);
}

// Alleen pollen zolang er iets loopt: zo merkt de server dat het stil is en zet hij de engines uit.
function pending() {
  const g = S.game;
  if (!g) return S.home.loading != null;
  return g.busy || g.loading != null || (g.review && g.review.state === "analysing");
}

function sync() {
  const g = S.game;
  if (!g) {
    if (view !== "home") { view = "home"; preload(); }
    lastCount = -1;
    return;
  }
  if (view === "home") view = "play";
  if (lastCount >= 0 && g.moves > lastCount && g.last) sound();
  lastCount = Math.max(lastCount, g.moves);
  // eigen steen blijft staan tot de server hem meldt (of de zet afwees: dan is hij niet meer bezig)
  if (optimistic && (g.moves >= optimistic.count || !g.busy)) optimistic = null;
}

function preload() { api("/api/preload", { size: prefs.size }).then(refresh).catch(() => {}); }

const stoneSound = new Audio("/stone.wav");
function sound() { try { stoneSound.currentTime = 0; stoneSound.play().catch(() => {}); } catch (e) { /* geen geluid */ } }

// ---------- schermen ----------
function show(id) {
  for (const s of ["home", "play", "review", "walk"]) $("#" + s).hidden = s !== id;
}

function render() {
  show(view);
  if (view === "home") renderHome();
  else if (view === "play") renderPlay();
  else if (view === "review") renderReview();
  else if (view === "walk") renderWalk();
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}

function bar(node, p) {
  node.hidden = p == null;
  if (p != null) node.firstElementChild.style.width = Math.round(p * 100) + "%";
}

// ---------- menu ----------
function hcFor() {
  const opts = S.home.handicaps[prefs.size] || [0];
  return opts.includes(prefs.handicap) ? prefs.handicap : 0;
}

function renderHome() {
  const h = S.home;
  if (!h.sizes.includes(prefs.size)) prefs.size = h.sizes[0];
  const n = prefs.size, hc = hcFor();
  $("#size-label").textContent = `${n}x${n}`;
  const komi = hc ? h.komi.handicap : h.komi.even;
  $("#hcap").textContent = hc ? `${hc} stones · komi ${komi}` : `even · komi ${komi}`;
  $("#hcap").classList.toggle("on", hc > 0);

  rows = [];
  if (h.saved) rows.push({ kind: "continue", name: "CONTINUE",
    r: `${h.saved.size}x${h.saved.size}` + (h.saved.handicap ? ` H${h.saved.handicap}` : "") + ` · ${h.saved.bot}` });
  for (const b of h.bots) rows.push({ kind: "bot", name: b.name, r: b.level === "GNU" ? "" : b.level });
  sel = Math.max(0, Math.min(sel, rows.length - 1));

  const ul = $("#rows");
  ul.replaceChildren();
  if (!rows.length) ul.append(el("li", "empty", "no engine installed"));
  rows.forEach((row, i) => {
    const li = el("li", i === sel ? "sel" : "");
    li.append(el("span", "", row.name), el("span", "r", row.r));
    li.onclick = () => { sel = i; start(); };
    ul.append(li);
  });

  const st = $("#home-status");
  st.replaceChildren();
  if (h.loading != null) {
    const b = el("div", "bar"); b.append(el("i"));
    st.append(el("span", "", "loading bot"), b);
    bar(b, h.loading);
  } else {
    st.append(el("span", "", `v ${h.version}`));     // zoals FlipGo op het titelscherm
  }
}

function setSize(d) {
  const sizes = S.home.sizes;
  prefs.size = sizes[(sizes.indexOf(prefs.size) + d + sizes.length) % sizes.length];
  savePrefs(); preload(); renderHome();
}

function cycleHandicap() {
  const opts = S.home.handicaps[prefs.size] || [0];
  prefs.handicap = opts[(opts.indexOf(hcFor()) + 1) % opts.length];
  savePrefs(); renderHome();
}

async function start() {
  const row = rows[sel];
  if (!row) return;
  const res = row.kind === "continue" ? await api("/api/continue", {}) :
    await api("/api/new", { bot: row.name, size: prefs.size, handicap: hcFor() });
  if (res.ok) { view = "play"; cursor = null; keyCursor = false; ask = null; lastCount = -1; }
  refresh();
}

$("#size-prev").onclick = () => setSize(-1);
$("#size-next").onclick = () => setSize(1);
$("#hcap").onclick = cycleHandicap;

// ---------- bord ----------
function geom(cv, n) {
  const w = cv.clientWidth;
  const cell = w / (n + 1);                // rand = één vak: ruimte voor de coördinaten
  return { w, m: cell, cell, r: cell * 0.47 };
}

function ctxFor(cv) {
  const dpr = window.devicePixelRatio || 1;
  const px = Math.round(cv.clientWidth * dpr);
  if (cv.width !== px) { cv.width = px; cv.height = px; }
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return ctx;
}

function starLine(n) { return n < 13 ? 2 : 3; }

function drawStone(ctx, x, y, r, c) {
  ctx.save();
  ctx.shadowColor = "rgba(0,0,0,.28)"; ctx.shadowBlur = r * 0.15; ctx.shadowOffsetY = r * 0.08;
  const g = ctx.createRadialGradient(x - r * .35, y - r * .35, r * .1, x, y, r);
  if (c === 1) { g.addColorStop(0, C("black-hi")); g.addColorStop(1, C("black")); }
  else { g.addColorStop(0, "#ffffff"); g.addColorStop(1, C("white")); }
  ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fillStyle = g; ctx.fill();
  ctx.restore();
  if (c === 2) { ctx.beginPath(); ctx.arc(x, y, r - .5, 0, Math.PI * 2); ctx.strokeStyle = C("white-sh"); ctx.lineWidth = 1; ctx.stroke(); }
}

function ring(ctx, x, y, r, color, lw) {
  ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
  ctx.strokeStyle = color; ctx.lineWidth = lw; ctx.stroke();
}

// o: {last:[x,y], cursor:{x,y,c}, marks:[{kind:'played'|'ring'|'num', p:[x,y], c, color, num}]}
function drawBoard(cv, n, board, o = {}) {
  const ctx = ctxFor(cv), { w, m, cell, r } = geom(cv, n);
  const P = (i) => m + i * cell;
  ctx.fillStyle = C("wood"); ctx.fillRect(0, 0, w, w);
  ctx.strokeStyle = C("line"); ctx.lineWidth = 1;
  ctx.beginPath();
  for (let i = 0; i < n; i++) {
    ctx.moveTo(P(0), P(i)); ctx.lineTo(P(n - 1), P(i));
    ctx.moveTo(P(i), P(0)); ctx.lineTo(P(i), P(n - 1));
  }
  ctx.stroke();
  const e = starLine(n), hoshi = [[e, e], [e, n - 1 - e], [n - 1 - e, e], [n - 1 - e, n - 1 - e], [n >> 1, n >> 1]];
  ctx.fillStyle = C("line");
  for (const [x, y] of hoshi) { ctx.beginPath(); ctx.arc(P(x), P(y), Math.max(2, cell * .08), 0, Math.PI * 2); ctx.fill(); }
  // coördinaten: cijfers links, letters onder (zoals FlipGo)
  ctx.font = `${Math.max(9, cell * .3)}px system-ui, sans-serif`;
  ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.globalAlpha = .7;
  for (let i = 0; i < n; i++) {
    ctx.fillText(String(n - i), m * .42, P(i));
    ctx.fillText(COLS[i], P(i), w - m * .42);
  }
  ctx.globalAlpha = 1;

  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (board[y][x]) drawStone(ctx, P(x), P(y), r, board[y][x]);

  if (o.last) {
    const [x, y] = o.last, c = board[y][x];
    if (c) ring(ctx, P(x), P(y), r * .38, c === 1 ? C("white") : C("black"), Math.max(1.5, r * .1));
  }
  for (const mk of o.marks || []) {
    if (!mk.p) continue;
    const [x, y] = mk.p;
    if (mk.kind === "played") {
      drawStone(ctx, P(x), P(y), r, mk.c);
      ring(ctx, P(x), P(y), r + 1.5, C(mk.color), Math.max(2.5, r * .16));
    } else if (mk.kind === "ring") {
      ring(ctx, P(x), P(y), r * .9, C("green"), Math.max(2.5, r * .16));
    } else if (mk.kind === "num") {
      drawStone(ctx, P(x), P(y), r, mk.c);
      ctx.fillStyle = mk.c === 1 ? C("white") : C("black");
      ctx.font = `600 ${r}px system-ui, sans-serif`;
      ctx.fillText(String(mk.num), P(x), P(y) + 1);
    }
  }
  if (o.cursor) {
    const { x, y, c } = o.cursor;
    if (!board[y][x]) drawStone(ctx, P(x), P(y), r, c);     // voorbeeld = een volle steen
    const s = cell * .5, k = cell * .2, cx = P(x), cy = P(y);
    ctx.strokeStyle = C("accent"); ctx.lineWidth = Math.max(2, cell * .07); ctx.beginPath();
    for (const [dx, dy] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) {
      ctx.moveTo(cx + dx * s, cy + dy * (s - k)); ctx.lineTo(cx + dx * s, cy + dy * s); ctx.lineTo(cx + dx * (s - k), cy + dy * s);
    }
    ctx.stroke();
  }
}

function pointAt(cv, n, ev, clamp) {
  const rc = cv.getBoundingClientRect(), { m, cell } = geom(cv, n);
  let x = Math.round((ev.clientX - rc.left - m) / cell), y = Math.round((ev.clientY - rc.top - m) / cell);
  if (clamp) { x = Math.max(0, Math.min(n - 1, x)); y = Math.max(0, Math.min(n - 1, y)); }
  return x >= 0 && y >= 0 && x < n && y < n ? { x, y } : null;
}

// ---------- pot ----------
function renderPlay() {
  const g = S.game, n = g.size;
  for (const c of [1, 2]) {
    const p = $("#plate-" + c);
    p.querySelector(".name").textContent = c === g.human ? "you" : (g.level === "GNU" ? g.bot : `${g.bot} ${g.level}`);
    const cp = p.querySelector(".caps");
    cp.replaceChildren(document.createTextNode(String(g.caps[c - 1])), el("span", "caps-lbl", " captured"));
    p.classList.toggle("active", !g.result && g.turn === c);
  }
  const msg = $("#msg"), sub = $("#sub");
  if (g.result) {
    msg.textContent = g.result.winner === g.human ? "YOU WON" : "YOU LOST";
    msg.className = "msg big";
    sub.textContent = g.result.how === "Resignation" ? "by resignation" : `by ${g.result.how}`;
  } else {
    msg.textContent = g.msg; msg.className = "msg"; sub.textContent = "";
  }
  bar($("#bar"), g.result ? null : g.loading);
  $("#meta").textContent = `${n}x${n}` + (g.handicap ? ` · H${g.handicap}` : "") + ` · komi ${g.komi} · move ${Math.max(0, g.moves)}`;
  renderActions(g);
  drawPlay();
}

function drawPlay() {
  const g = S.game, board = g.board.map((r) => r.slice());
  if (optimistic) board[optimistic.y][optimistic.x] = g.human;
  const show = cursor && g.my_turn && !optimistic;
  drawBoard($("#board"), g.size, board, {
    last: optimistic ? [optimistic.x, optimistic.y] : g.last,
    cursor: show ? { ...cursor, c: g.human } : null,
  });
}

function button(label, fn, cls = "", disabled = false) {
  const b = el("button", "btn " + cls, label);
  b.disabled = disabled;
  b.onclick = fn;
  return b;
}

function renderActions(g) {
  const a = $("#actions");
  a.replaceChildren();
  if (g.result) {
    const rv = g.review || {};
    if (rv.state === "analysing") {
      const b = button("ANALYSING", null, "full primary", true);
      a.append(b);
    } else if (rv.state === "done") {
      a.append(button("REVIEW", openReview, "full primary"));
    } else if (rv.state === "error") {
      a.append(el("div", "ask", rv.error));
    }
    a.append(button("NEW GAME", leave, "full"));
    if (rv.state === "analysing") { const b = el("div", "bar full"); b.append(el("i")); b.style.flexBasis = "100%"; a.append(b); bar(b, rv.p); }
    return;
  }
  if (ask) {
    a.append(el("div", "ask", ask === "pass" ? "Pass?" : "Resign?"),
      button("YES", () => act(ask), "primary"), button("NO", () => { ask = null; renderPlay(); }));
    return;
  }
  const mine = g.my_turn;
  if (cursor && mine && !keyCursor && !S.game.board[cursor.y][cursor.x] && matchMedia("(pointer: coarse)").matches) {
    a.append(button(`PLAY ${COLS[cursor.x]}${g.size - cursor.y}`, () => play(cursor), "full primary"));
  }
  a.append(button("PASS", () => { ask = "pass"; renderPlay(); }, "", !mine),
    button("RESIGN", () => { ask = "resign"; renderPlay(); }, "", !mine),
    button("BACK", leave));
}

async function play(p) {
  const g = S.game;
  if (!g || !g.my_turn || !p || g.board[p.y][p.x] || optimistic) return;
  const res = await api("/api/move", { x: p.x, y: p.y });
  if (res.ok) {
    optimistic = { x: p.x, y: p.y, count: g.moves + 1 };
    lastCount = g.moves + 1;              // eigen steen klinkt nu, niet nog eens bij de volgende stand
    sound();
    if (!keyCursor) cursor = null;
    g.my_turn = false;
    renderPlay();
  }
  refresh();
}

async function act(kind) {
  ask = null;
  await api("/api/" + kind, {});
  refresh();
}

async function leave() {
  await api("/api/leave", {});
  view = "home"; R = null; W = null; cursor = null; ask = null;
  preload();
}

const board = $("#board");
board.addEventListener("pointerdown", (ev) => {
  if (view !== "play" || !S.game || ev.pointerType === "mouse") return;
  const p = pointAt(board, S.game.size, ev, true);
  if (!p) return;
  board.setPointerCapture(ev.pointerId);
  keyCursor = false;
  touch = { same: !!cursor && cursor.x === p.x && cursor.y === p.y, moved: false };
  cursor = p;
  renderPlay();
});
board.addEventListener("pointermove", (ev) => {
  if (view !== "play" || !S.game) return;
  if (ev.pointerType === "mouse") {
    const p = pointAt(board, S.game.size, ev, false);
    if (keyCursor && !p) return;
    keyCursor = false;
    if ((p && cursor && p.x === cursor.x && p.y === cursor.y) || (!p && !cursor)) return;
    cursor = p; drawPlay();
  } else if (touch) {
    const p = pointAt(board, S.game.size, ev, true);
    if (p && (p.x !== cursor.x || p.y !== cursor.y)) { cursor = p; touch.moved = true; renderPlay(); }
  }
});
board.addEventListener("pointerleave", (ev) => {
  if (ev.pointerType === "mouse" && !keyCursor && cursor) { cursor = null; if (S.game) drawPlay(); }
});
board.addEventListener("pointerup", (ev) => {
  if (view !== "play" || !S.game) return;
  if (ev.pointerType === "mouse") {
    if (ev.button === 0) play(pointAt(board, S.game.size, ev, false));
  } else if (touch) {
    const t = touch; touch = null;
    if (t.same && !t.moved) play(cursor);
  }
});
board.addEventListener("pointercancel", () => { touch = null; });

// ---------- review ----------
async function openReview() {
  const res = await api("/api/review");
  if (!res.ok) return;
  R = res.data; view = "review"; render();
}

function renderReview() {
  const r = R, me = r.human;
  const opp = r.opp_rank ? `${r.bot} ${r.opp_rank}` : r.bot;
  $("#rv-sub").textContent = `vs ${opp} · ${r.size}x${r.size} · ${r.won ? "won" : "lost"}`;
  drawGraph($("#graph"), r);

  const mv = $("#rv-moves");
  mv.replaceChildren(el("div", "lbl", "MOVES (you)"));
  for (const [k, lab, sym] of r.classes) {
    const row = el("div", "kv");
    const l = el("span", "cls-line", (lab + " " + sym).trim());
    l.style.color = C(CLS_COL[k]);
    row.append(l, el("span", "v", String(r.me[k] || 0)));
    mv.append(row);
  }

  const st = $("#rv-stats");
  st.replaceChildren(el("div", "lbl", "YOUR GAME"));
  const kv = (k, v, cls = "v") => { const d = el("div", "kv"); d.append(el("span", "", k), el("span", cls, v)); return d; };
  st.append(kv("Loss per move", r.loss_per_move.toFixed(1)), kv("Accuracy", `${Math.round(r.accuracy)}%`));
  const types = {};
  for (const k of ["blunder", "mistake"]) for (const [c, v] of Object.entries(r.types[k] || {})) types[c] = (types[c] || 0) + v;
  const top = Object.entries(types).sort((a, b) => b[1] - a[1]).slice(0, 3);
  const tl = el("div", "lbl", "MISTAKE TYPES"); tl.style.marginTop = "10px"; st.append(tl);
  if (!top.length) st.append(el("div", "kv d", "no mistakes"));
  for (const [c, v] of top) st.append(kv((r.cats[c] || [c])[0], `x${v}`, "d"));
}

function drawGraph(cv, r) {
  const dpr = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
  cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr);
  const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const sg = r.human === 1 ? 1 : -1, L = r.leads.map((v) => sg * v);   // leads = zwart-perspectief
  if (L.length < 2) return;
  const x0 = 34, x1 = w - 4, ym = h / 2, hh = h / 2 - 8;
  const mx = Math.max(...L.map(Math.abs));
  const cap = [10, 20, 30, 50, 80, 160].find((k) => mx <= k) || 160;
  const X = (i) => x0 + i * (x1 - x0) / (L.length - 1);
  const Y = (v) => ym - Math.max(-cap, Math.min(cap, v)) / cap * hh;
  ctx.font = "11px system-ui, sans-serif"; ctx.fillStyle = C("dim"); ctx.textAlign = "right"; ctx.textBaseline = "middle";
  for (const v of [cap, 0, -cap]) ctx.fillText(v ? (v > 0 ? "+" : "") + v : "0", x0 - 6, Y(v));
  const stepw = (x1 - x0) / (L.length - 1);
  L.forEach((v, i) => {
    ctx.fillStyle = v >= 0 ? C("tint-good") : C("tint-bad");
    const y = Y(v);
    ctx.fillRect(X(i) - stepw / 2, Math.min(y, ym), stepw + .5, Math.abs(y - ym));
  });
  ctx.strokeStyle = C("box-dk"); ctx.lineWidth = 1;
  ctx.beginPath(); ctx.moveTo(x0, ym); ctx.lineTo(x1, ym); ctx.stroke();
  ctx.strokeStyle = C("text"); ctx.lineWidth = 1.5; ctx.beginPath();
  L.forEach((v, i) => (i ? ctx.lineTo(X(i), Y(v)) : ctx.moveTo(X(i), Y(v))));
  ctx.stroke();
  for (const row of r.rows) {
    const i = row.t - (r.handicap || 0);
    if (row.col === r.human && r.errors.includes(row.cls) && i >= 0 && i < L.length) {
      ctx.fillStyle = C(CLS_COL[row.cls]); ctx.fillRect(X(i) - 3, Y(L[i]) - 3, 6, 6);
    }
  }
}

$("#rv-walk").onclick = () => openWalk();
$("#rv-back").onclick = () => { view = "play"; render(); };

// ---------- walk ----------
const colorAt = (t, h) => (h ? (t < h ? 1 : ((t - h) % 2 === 0 ? 2 : 1)) : (t % 2 === 0 ? 1 : 2));
function nbrs(x, y, n) { return [[x + 1, y], [x - 1, y], [x, y + 1], [x, y - 1]].filter(([a, b]) => a >= 0 && b >= 0 && a < n && b < n); }
function group(b, x, y) {
  const n = b.length, c = b[y][x], seen = new Set([y * n + x]), st = [[x, y]];
  let libs = false;
  while (st.length) {
    const [cx, cy] = st.pop();
    for (const [nx, ny] of nbrs(cx, cy, n)) {
      const v = b[ny][nx];
      if (v === 0) libs = true;
      else if (v === c && !seen.has(ny * n + nx)) { seen.add(ny * n + nx); st.push([nx, ny]); }
    }
  }
  return { seen, libs };
}
function applyMove(b, x, y, c) {          // zoals goban.apply_move
  if (x < 0) return;
  const n = b.length, clear = (g) => { for (const k of g.seen) b[Math.floor(k / n)][k % n] = 0; };
  b[y][x] = c;
  for (const [nx, ny] of nbrs(x, y, n)) if (b[ny][nx] === 3 - c) { const g = group(b, nx, ny); if (!g.libs) clear(g); }
  const g = group(b, x, y);
  if (!g.libs) clear(g);
}

function openWalk(start) {
  const n = R.size, H = R.handicap || 0, b = Array.from({ length: n }, () => Array(n).fill(0)), boards = [];
  R.game_moves.forEach(([x, y], t) => { boards.push(b.map((r) => r.slice())); applyMove(b, x, y, colorAt(t, H)); });
  const rowsByT = {};
  for (const row of R.rows) rowsByT[row.t] = row;
  W = { t: start ?? H, better: false, boards, rows: rowsByT, H, T: R.moves };
  view = "walk"; render();
}

function badTurns() {
  return Object.values(W.rows).filter((r) => r.col === R.human && R.bad.includes(r.cls)).map((r) => r.t).sort((a, b) => a - b);
}

function walkStep(kind) {
  const bad = badTurns(), t = W.t;
  if (kind === "next") W.t = Math.min(W.T - 1, t + 1);
  else if (kind === "prev") W.t = Math.max(W.H, t - 1);
  else if (kind === "nmis") { const nx = bad.filter((u) => u > t); W.t = nx.length ? nx[0] : (bad[0] ?? t); }
  else if (kind === "pmis") { const pv = bad.filter((u) => u < t); W.t = pv.length ? pv[pv.length - 1] : (bad[bad.length - 1] ?? t); }
  W.better = false;
  renderWalk();
}

function betterLine(row) {               // zoals MomentScene_line: betere zet + vervolg (max 3)
  const pv = [];
  for (const p of (row.pv || []).slice(0, 3)) { if (!p) break; pv.push(p); }
  const a = row.answer;
  if (a && (!pv.length || pv[0][0] !== a[0] || pv[0][1] !== a[1])) return [a, ...pv.slice(0, 2)];
  return pv;
}

const coord = (p, n) => (p ? `${COLS[p[0]]}${n - p[1]}` : "pass");

function renderWalk() {
  const r = R, n = r.size, t = W.t, H = W.H, c = colorAt(t, H), mine = c === r.human;
  const row = mine ? W.rows[t] : null;     // bot-zet: geen klasse, ring of fouttype
  const [x, y] = r.game_moves[t], played = x < 0 ? null : [x, y];
  const cls = row ? row.cls : null;
  const marks = [];
  if (W.better && row && row.answer) {
    betterLine(row).forEach((p, k) => marks.push({ kind: "num", p, c: k % 2 === 0 ? c : 3 - c, num: k + 1 }));
    marks.push({ kind: "ring", p: row.answer });
  } else {
    marks.push({ kind: "played", p: played, c, color: CLS_COL[cls] || "dim" });
    if (row && row.answer && cls && r.bad.includes(cls) && !(played && played[0] === row.answer[0] && played[1] === row.answer[1]))
      marks.push({ kind: "ring", p: row.answer });
  }
  drawBoard($("#wboard"), n, W.boards[t], { marks });

  const other = "bot";
  const mv = $("#w-move");
  mv.replaceChildren(el("div", "msg", `#${t - H + 1} ${coord(played, n)}`),
    el("div", "sub", `${mine ? "you" : other} · ${t - H + 1}/${W.T - H}`));
  const k = t - H + 1;
  if (k < r.leads.length) {
    const lead = r.leads[k] * (r.human === 1 ? 1 : -1);
    const d = el("div", "", `${lead >= 0 ? "you" : other} +${Math.abs(lead).toFixed(1)}`);
    d.style.color = C(lead >= 0 ? "green" : "accent"); d.style.marginTop = "4px"; d.style.fontWeight = "600";
    mv.append(d);
  }

  const cb = $("#w-cls");
  cb.replaceChildren();
  if (row) {
    const [, lab, sym] = r.classes.find((q) => q[0] === cls);
    const l = el("div", "cls-line", (lab + " " + sym).trim()); l.style.color = C(CLS_COL[cls]);
    cb.append(l, el("div", "sub", cls !== "best" ? `-${Math.max(0, row.lost).toFixed(1)} pts` : "top move"));
    if (row.answer && r.bad.includes(cls)) { const b = el("div", "", `best ${coord(row.answer, n)}`); b.style.color = C("green"); cb.append(b); }
  } else if (mine) cb.append(el("div", "sub", "no eval"));

  const cat = $("#w-cat");
  cat.replaceChildren();
  if (row && row.cat) {
    const cc = r.cats[row.cat] || [row.cat, "", ""];
    cat.append(el("div", "cls-line", cc[0]), el("div", "sub", `${cc[1]} ${cc[2]}`.trim()));
  }
  cb.hidden = !cb.childElementCount; cat.hidden = !cat.childElementCount;
  const bt = $("#w-better");
  bt.hidden = !(row && row.answer);
  bt.textContent = W.better ? "PLAYED" : "BETTER";
}

$("#w-prev").onclick = () => walkStep("prev");
$("#w-next").onclick = () => walkStep("next");
$("#w-pmis").onclick = () => walkStep("pmis");
$("#w-nmis").onclick = () => walkStep("nmis");
$("#w-better").onclick = () => { W.better = !W.better; renderWalk(); };
$("#w-back").onclick = () => { view = "review"; render(); };

// ---------- toetsen ----------
document.addEventListener("keydown", (ev) => {
  if (!S || ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const k = ev.key;
  const enter = k === "Enter" || k === " ", back = k === "Backspace" || k === "Escape";
  let used = true;
  if (view === "home") {
    if (k === "ArrowDown") { sel = Math.min(rows.length - 1, sel + 1); renderHome(); }
    else if (k === "ArrowUp") { sel = Math.max(0, sel - 1); renderHome(); }
    else if (k === "ArrowLeft") setSize(-1);
    else if (k === "ArrowRight") setSize(1);
    else if (k === "r" || k === "R") cycleHandicap();
    else if (enter) start();
    else used = false;
  } else if (view === "play") {
    const g = S.game, n = g.size;
    if (ask) {
      if (enter) act(ask);
      else if (back) { ask = null; renderPlay(); }
      else used = false;
    } else if (g.result) {
      if (enter && g.review && g.review.state === "done") openReview();
      else if (back) leave();
      else used = false;
    } else if (k.startsWith("Arrow")) {
      if (!cursor) cursor = { x: n >> 1, y: n >> 1 };
      else {
        const d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[k];
        cursor = { x: Math.max(0, Math.min(n - 1, cursor.x + d[0])), y: Math.max(0, Math.min(n - 1, cursor.y + d[1])) };
      }
      keyCursor = true; renderPlay();
    } else if (enter && cursor) play(cursor);
    else if ((k === "p" || k === "P") && g.my_turn) { ask = "pass"; renderPlay(); }
    else if (back) leave();
    else used = false;
  } else if (view === "review") {
    if (enter) openWalk();
    else if (back) { view = "play"; render(); }
    else used = false;
  } else if (view === "walk") {
    if (k === "ArrowRight") walkStep("next");
    else if (k === "ArrowLeft") walkStep("prev");
    else if (k === "ArrowDown") walkStep("nmis");
    else if (k === "ArrowUp") walkStep("pmis");
    else if (enter) { if (!$("#w-better").hidden) { W.better = !W.better; renderWalk(); } }
    else if (back) { view = "review"; render(); }
    else used = false;
  }
  if (used) ev.preventDefault();
});

window.addEventListener("resize", () => { if (S) render(); });
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });

refresh().then(() => { if (view === "home") preload(); });
