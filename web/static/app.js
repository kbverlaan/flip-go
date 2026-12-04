"use strict";
// FlipGo in de browser: dezelfde schermen als op de Flip (main.py), in dezelfde stijl (retro.py).
// De server (web/server.py) speelt, rekent en praat met OGS; dit bestand tekent en stuurt.
// Toetsen zoals FlipGo op de Mac: pijltjes, Enter/X = A, Backspace/Z/Esc = B, R = X, Y = Y, S = START.
// Muis en touch: klik/tik op regels, knoppen en de hints onderaan.

const COLS = "ABCDEFGHJKLMNOPQRST";
const PAL = {
  screen: [24, 32, 28], wood: [222, 178, 106], line: [110, 74, 30], black: [44, 44, 52], black_hi: [92, 92, 104],
  white: [242, 242, 234], white_sh: [188, 188, 178], box: [248, 248, 240], box_dk: [96, 104, 112],
  text: [48, 56, 64], text_dim: [136, 144, 152], accent: [204, 64, 48], green: [88, 152, 72],
  olive: [120, 148, 56], orange: [224, 132, 40], yellow: [196, 164, 40],
  tint_good: [214, 232, 204], tint_bad: [240, 214, 206],
  // bord: hout, nerf (nauwelijks anders dan de grond), rand, schaduw, coördinaten
  grain: [[214, 170, 100], [229, 186, 114]], wood_hi: [234, 196, 128], wood_lo: [196, 150, 84],
  shade: [186, 140, 76], coord: [150, 108, 54],
  // stenen: tinten van donker naar licht (rand, banden, glimlicht)
  stone1: [[14, 14, 18], [26, 26, 32], [36, 36, 44], [48, 48, 58], [62, 62, 74], [124, 124, 138]],
  stone2: [[132, 130, 120], [196, 194, 184], [218, 216, 206], [234, 232, 224], [246, 245, 238], [255, 255, 252]],
};
const CLS_COL = { best: "green", good: "olive", inacc: "yellow", mistake: "orange", blunder: "accent" };
const rgb = (c) => `rgb(${c[0]},${c[1]},${c[2]})`;
const css = (k) => `var(--${k.replace("_", "-")})`;
const app = document.getElementById("app"), foot = document.getElementById("foot"), pop = document.getElementById("pop");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const clip = (s, n) => esc(String(s ?? "").slice(0, n));
const U = () => parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--u")) || 2;
const narrow = () => window.innerWidth <= 700;

// ---------- voorkeuren (gemak; mag ontbreken) ----------
const prefs = { size: 9, hc: {}, pct: true, src: "" };
try { Object.assign(prefs, JSON.parse(localStorage.getItem("flipgo") || "{}")); } catch (e) { /* privévenster */ }
function savePrefs() { try { localStorage.setItem("flipgo", JSON.stringify(prefs)); } catch (e) { /* idem */ } }

// ---------- server ----------
async function api(path, body) {
  const opt = body === undefined ? {} :
    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  try {
    const r = await fetch(path, opt);
    document.getElementById("offline").hidden = true;
    let data = null;
    try { data = await r.json(); } catch (e) { /* leeg antwoord */ }
    return { ok: r.ok, status: r.status, data };
  } catch (e) {
    document.getElementById("offline").hidden = false;
    return { ok: false, status: 0, data: null };
  }
}
let S = null, S_AT = 0;      // laatste /api/state: {home, game, found}, en wanneer die binnenkwam
async function loadState() { const r = await api("/api/state"); if (r.ok) { S = r.data; S_AT = performance.now(); setFound(S.found); } return S; }

// ---------- scènes (zoals op de Flip: één scherm tegelijk) ----------
let scene = null, timer = null, gen = 0;
function go(sc) {
  scene = sc;
  window.scrollTo(0, 0);
  if (sc.enter) sc.enter();
  draw();
  tick();
}
function draw() { if (scene) { scene.draw(); drawFoot(); } }
// Laad wat de scène nodig heeft en teken; daarna opnieuw na scene.every() ms (0 = niet).
// De stand opvragen telt op de server niet als activiteit: zo gaan de engines uit als je weg bent.
async function tick() {
  clearTimeout(timer);
  const my = ++gen, sc = scene;
  if (sc.load) await sc.load();
  if (my !== gen || sc !== scene) return;
  draw();
  const ms = sc.every ? sc.every() : 0;
  if (ms && !document.hidden) timer = setTimeout(tick, ms);
}

// ---------- invoer ----------
const KEYMAP = {
  ArrowUp: "u", ArrowDown: "d", ArrowLeft: "l", ArrowRight: "r", Enter: "A", " ": "A", x: "A", X: "A",
  Backspace: "B", Escape: "B", z: "B", Z: "B", r: "X", R: "X", y: "Y", Y: "Y", s: "START", S: "START",
  Home: "home", End: "end",
};
// Wat er op het scherm staat volgt het apparaat: op een pc de echte toets, op een telefoon geen
// toetsnaam (tikken op het woord of op het ding zelf).
const TOUCH = matchMedia("(hover: none) and (pointer: coarse)").matches;
document.documentElement.classList.toggle("touch", TOUCH);
const KEYNAME = { A: "ENTER", B: "ESC", X: "R", Y: "Y", START: "S" };
const kb = (k, label) => (TOUCH ? label : `${KEYNAME[k]} ${label}`);   // knoplabel in een kader
document.addEventListener("keydown", (ev) => {
  if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const k = KEYMAP[ev.key];
  if (!k || !scene) return;
  ev.preventDefault();
  press(k);
});
function press(k) {
  if (!pop.hidden) {                      // popup open: alleen spelen of later
    if (k === "Y") return takeFound();
    if (k === "B") { shut = FOUND.game; showPop(); draw(); }
    return;
  }
  if (k === "Y" && scene.menu && FOUND) return takeFound();
  if (scene.key) scene.key(k);
}
function onClick(ev) {
  const t = ev.target.closest("[data-k],[data-i],[data-b]");
  if (!t || !scene) return;
  if (t.dataset.k) press(t.dataset.k);
  else if (t.dataset.i !== undefined && scene.pick) scene.pick(+t.dataset.i);
  else if (t.dataset.b !== undefined && scene.button) scene.button(t.dataset.b);
}
app.addEventListener("click", onClick);
foot.addEventListener("click", onClick);
pop.addEventListener("click", onClick);
app.addEventListener("pointerover", (ev) => {      // muis over een regel = de pijl erheen (zoals de cursor)
  if (ev.pointerType !== "mouse") return;            // bij tikken niet: dan verdwijnt het doel van de klik
  const t = ev.target.closest("[data-i]");
  if (t && scene && scene.hover && scene.sel !== +t.dataset.i) scene.hover(+t.dataset.i);
});
let resizeT = null;
window.addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(draw, 80); });
document.addEventListener("visibilitychange", () => { if (!document.hidden && scene) tick(); });

const stoneSound = new Audio("/stone.wav");
function sound() { try { stoneSound.currentTime = 0; stoneSound.play().catch(() => {}); } catch (e) { /* geen geluid */ } }
// Pot gevonden: twee korte piepjes (blokgolf, past bij de pixelstijl). iOS speelt geluid pas na een
// tik van jou; de eerste tik of toets ontgrendelt het daarom alvast.
let AC = null;
function unlockAudio() {
  try { AC = AC || new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { return; }
  if (AC.state === "suspended") AC.resume();
}
document.addEventListener("pointerdown", unlockAudio);
document.addEventListener("keydown", unlockAudio);
function chime() {
  if (!AC || AC.state !== "running") return sound();
  const t0 = AC.currentTime + 0.02;
  for (const [f, d] of [[660, 0], [990, 0.13]]) {
    const o = AC.createOscillator(), v = AC.createGain();
    o.type = "square"; o.frequency.value = f;
    v.gain.setValueAtTime(0.06, t0 + d);
    v.gain.exponentialRampToValueAtTime(0.001, t0 + d + 0.12);
    o.connect(v).connect(AC.destination);
    o.start(t0 + d); o.stop(t0 + d + 0.13);
  }
}

// ---------- bouwstenen (retro.py) ----------
const ar = (d) => `<span class="ar ${d}"></span>`;
// '{A} review  {l}{r} size' (twee spaties ertussen) -> knopjes; elke toets is aanklikbaar (data-k)
// Telefoon: A-acties en pijltjes hebben al een eigen tikbaar ding op het scherm (regel, knop,
// pijltje naast de maat), dus die vallen weg; de rest wordt een woordknop zonder toetsnaam.
function hints(s) {
  return s.split(/\s{2,}/).filter(Boolean).map((part) => {
    const keys = [], label = part.replace(/\{(A|B|X|Y|START|l|r|u|d)\}/g, (m, k) => { keys.push(k); return ""; }).trim();
    if (TOUCH) {
      if (keys[0] === "A" || "lrud".includes(keys[0])) return "";
      return `<button class="hint" data-k="${keys[0]}"><span>${esc(label)}</span></button>`;
    }
    const ks = keys.map((k) => `<span class="k" data-k="${k}">${"lrud".includes(k) ? ar(k) : KEYNAME[k]}</span>`).join("");
    return `<button class="hint" data-k="${keys[0]}">${ks}<span>${esc(label)}</span></button>`;
  }).join("");
}
function drawFoot() {
  if (scene.menu && FOUND) {
    const f = FOUND;
    foot.className = "notice";
    foot.innerHTML = `<div class="hints">${hints(`{Y} play ${f.opp} (${f.speed})`)}</div>`;
    return;
  }
  foot.className = "";
  const st = scene.status ? scene.status() : "";
  foot.innerHTML = `<div class="hints">${scene.foot ? hints(scene.foot()) : ""}</div><div class="status">${st || ""}</div>`;
}
async function takeFound() {
  FOUND = null; pop.hidden = true;
  const r = await api("/api/found", {});
  if (r.ok) go(new GameScene());
  else { await loadState(); draw(); }
}
const bar = (p) => `<span class="bar"><i style="width:${Math.round(Math.max(0, Math.min(1, p || 0)) * 100)}%"></i></span>`;
function row(i, sel, lab, val = "", o = {}) {
  return `<div class="row box${i === sel ? " sel" : ""}" data-i="${i}"><span class="lab ${o.labCls || ""}">${lab}</span>` +
    (o.size !== undefined ? `<span class="sz">${o.size}</span>` : "") +
    (val !== "" ? `<span class="val ${o.valCls || ""}">${val}</span>` : "") + `</div>`;
}
function page(title, sub, body, o = {}) {
  app.className = o.data ? "data" : o.center ? "center" : "";
  app.innerHTML = `<div class="title${o.big ? " big" : ""}">${title}</div>` +
    (sub ? `<div class="sub ${o.subCls || ""}">${sub}</div>` : "") + body;
  fitText(app);
}
// Tekst in een regel die niet past: inkorten op hele letters met een punt, nooit half afgeknipt.
function fitText(root) {
  for (const el of root.querySelectorAll(".row .lab")) {
    if (el.children.length || el.scrollWidth <= el.clientWidth) continue;
    const full = el.textContent;
    for (let n = full.length; el.scrollWidth > el.clientWidth && n > 3;) el.textContent = full.slice(0, --n) + ".";
  }
}
// Telefoon: veeg over het bord om te bladeren (naar links = volgende zet).
function swipe(el, fn) {
  let x0 = null;
  el.addEventListener("touchstart", (e) => { x0 = e.touches[0].clientX; }, { passive: true });
  el.addEventListener("touchend", (e) => {
    if (x0 === null) return;
    const dx = e.changedTouches[0].clientX - x0;
    x0 = null;
    if (Math.abs(dx) > 30) fn(dx);
  });
}
const sizeSel = (n, rest) => `<span class="k" data-k="l">${ar("l")}</span> ${n}x${n} <span class="k" data-k="r">${ar("r")}</span> ${rest}`;
function scrollSel() { const el = app.querySelector(".sel"); if (el && el.scrollIntoView) el.scrollIntoView({ block: "nearest" }); }

// ---------- pixel-graphics ----------
// Het bord heeft zijn eigen, fijnere pixelraster (~480 pixels breed, zoals een groter scherm dan de
// Flip): elke pixel is een geheel aantal schermpixels, dus scherp, maar met ruimte voor detail.
function mkCanvas(w, h, cls = "") { const c = document.createElement("canvas"); c.width = w; c.height = h; c.className = cls; return c; }
let ARTK = 3;                                     // schermpixels per bordpixel (laatst gebruikt)
function sizeCanvas(cv, cssW, cssH, k) {
  const dpr = window.devicePixelRatio || 1;
  k = k || ARTK;
  const w = Math.max(16, Math.floor(cssW * dpr / k)), h = Math.max(8, Math.floor((cssH ?? cssW) * dpr / k));
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
  cv.style.width = (w * k / dpr) + "px";
  cv.style.height = (h * k / dpr) + "px";
}
function fitBoard(cv, cssMax) {
  const dpr = window.devicePixelRatio || 1;
  ARTK = Math.max(1, Math.round(cssMax * dpr / 480));
  sizeCanvas(cv, cssMax, cssMax, ARTK);
}
function px(ctx, col, x, y, w = 1, h = 1) { ctx.fillStyle = rgb(col); ctx.fillRect(x, y, w, h); }
function line(ctx, col, x0, y0, x1, y1, t = 1) {      // Bresenham: lijnen van hele pixels
  ctx.fillStyle = rgb(col);
  let dx = Math.abs(x1 - x0), dy = -Math.abs(y1 - y0), sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1, e = dx + dy;
  for (;;) {
    ctx.fillRect(x0, y0, t, t);
    if (x0 === x1 && y0 === y1) break;
    const e2 = 2 * e;
    if (e2 >= dy) { e += dy; x0 += sx; }
    if (e2 <= dx) { e += dx; y0 += sy; }
  }
}
function disk(ctx, col, X, Y, R) {
  for (let dy = -R; dy <= R; dy++) for (let dx = -R; dx <= R; dx++) if (dx * dx + dy * dy <= R * R + R) px(ctx, col, X + dx, Y + dy);
}
// Stenen: belicht van linksboven in schone tintbanden (geen dithering: rust), een donkere rand
// zoals op de Flip, zwart met een glimlicht. Schaduw apart, zodat hij nooit over een buursteen valt.
const SPR = {};
function sprite(r, col) {
  const key = r + ":" + col;
  if (SPR[key]) return SPR[key];
  const n = 2 * r + 1, cv = mkCanvas(n, n), ctx = cv.getContext("2d"), T = PAL["stone" + col];
  const inside = (x, y) => x * x + y * y <= r * r + r;
  for (let y = -r; y <= r; y++) for (let x = -r; x <= r; x++) {
    if (!inside(x, y)) continue;
    const rim = ![[1, 0], [-1, 0], [0, 1], [0, -1]].every(([a, b]) => inside(x + a, y + b));
    let c;
    if (rim) c = col === 1 ? T[0] : (x + y > 0 ? T[0] : T[1]);
    else {
      const nx = x / r, ny = y / r, nz = Math.sqrt(Math.max(0, 1 - nx * nx - ny * ny));
      const v = Math.max(0, Math.min(1, (-0.5 * nx - 0.55 * ny + 0.67 * nz + 0.15) / 1.15));   // 0 = schaduwkant
      c = T[1 + Math.min(3, Math.floor(v * v * 4))];               // vier banden, licht alleen bovenin
      if (col === 2 && v > 0.78) c = T[5];
      if (col === 1) {                                                // glimlicht: klein ovaaltje
        const hx = (x + 0.4 * r) / (0.2 * r), hy = (y + 0.45 * r) / (0.13 * r);
        if (hx * hx + hy * hy <= 1) c = T[5];
      }
    }
    px(ctx, c, x + r, y + r);
  }
  return (SPR[key] = cv);
}
const SHADOW = {};
function shadow(r) {                                 // slagschaduw op het hout
  if (SHADOW[r]) return SHADOW[r];
  const n = 2 * r + 1, cv = mkCanvas(n, n), ctx = cv.getContext("2d");
  disk(ctx, PAL.shade, r, r, r);
  return (SHADOW[r] = cv);
}
const STONE_URL = {};
const stoneImg = (col) => `<img class="px" src="${STONE_URL[col] || (STONE_URL[col] = sprite(5, col).toDataURL())}" alt="">`;

// Tekst op het bord in het pixelfont van de app (P2, 8 px = één pixel per fontpixel), zonder
// halftinten: wat de browser half tekent wordt heel of niets. Bijgesneden tot de letters zelf.
const PT = {};
function ptext(t, col) {
  const key = t + "|" + col;
  if (PT[key]) return PT[key];
  const W = 8 * t.length + 4, H = 12, tmp = mkCanvas(W, H), x = tmp.getContext("2d");
  x.font = "8px P2"; x.textBaseline = "top"; x.fillStyle = "#000"; x.fillText(t, 2, 2);
  const d = x.getImageData(0, 0, W, H).data, on = (i, j) => d[(j * W + i) * 4 + 3] >= 128;
  let x0 = W, y0 = H, x1 = -1, y1 = -1;
  for (let j = 0; j < H; j++) for (let i = 0; i < W; i++) if (on(i, j)) { x0 = Math.min(x0, i); x1 = Math.max(x1, i); y0 = Math.min(y0, j); y1 = Math.max(y1, j); }
  const out = mkCanvas(Math.max(1, x1 - x0 + 1), Math.max(1, y1 - y0 + 1)), o = out.getContext("2d");
  for (let j = y0; j <= y1; j++) for (let i = x0; i <= x1; i++) if (on(i, j)) px(o, col, i - x0, j - y0);
  return (PT[key] = out);
}
function drawText(ctx, t, cx, cy, col, sc = 1) {    // gecentreerd op (cx, cy), sc = pixelgrootte
  const im = ptext(t, col), w = im.width * sc, h = im.height * sc;
  ctx.drawImage(im, Math.round(cx - w / 2), Math.round(cy - h / 2), w, h);
}

// bord: L x L pixels. Buiten de stenen een rand = coördinaten (7 hoog, schaal sc) plus lucht
// aan beide kanten; sc groeit mee met het vak. plain = zonder coördinaten (titel).
function geomN(n, L, plain) {
  const fit = (pad) => Math.floor((L - 2 * pad) / (n - 1 + 0.94));
  const c0 = fit(20), sc = Math.max(1, Math.round(c0 * 0.22 / 7)), gap = Math.max(3, Math.round(c0 * 0.1));
  const pad = plain ? 6 : 7 * sc + 2 * gap, c = fit(pad), span = c * (n - 1);
  return { c, span, sc, o: Math.floor((L - span) / 2), r: Math.max(3, Math.floor(c * 0.47)) };
}
const BG = {};
function boardBG(n, L, plain) {
  const key = n + ":" + L + ":" + !!plain;
  if (BG[key]) return BG[key];
  const cv = mkCanvas(L, L), ctx = cv.getContext("2d"), { c, span, o, r, sc } = geomN(n, L, plain);
  px(ctx, PAL.wood, 0, 0, L, L);
  let seed = 1234567;                                // houtnerf: vast patroon, lang en zacht
  const rnd = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff);
  for (let y = 2; y < L - 2; y += 2 + Math.floor(rnd() * 4)) {
    let x = Math.floor(rnd() * 60) - 30;
    while (x < L) {
      const len = 40 + Math.floor(rnd() * 140);
      px(ctx, PAL.grain[rnd() < 0.5 ? 0 : 1], x, y, len, 1);
      x += len + 20 + Math.floor(rnd() * 80);
    }
  }
  px(ctx, PAL.wood_hi, 2, 1, L - 4, 1); px(ctx, PAL.wood_hi, 1, 2, 1, L - 4);              // rand: licht boven/links
  px(ctx, PAL.wood_lo, 2, L - 2, L - 4, 1); px(ctx, PAL.wood_lo, L - 2, 2, 1, L - 4);      // donker onder/rechts
  px(ctx, PAL.line, 2, 0, L - 4, 1); px(ctx, PAL.line, 2, L - 1, L - 4, 1);                // omlijning met
  px(ctx, PAL.line, 0, 2, 1, L - 4); px(ctx, PAL.line, L - 1, 2, 1, L - 4);                // afgesneden hoeken,
  for (const [x, y] of [[1, 1], [L - 2, 1], [1, L - 2], [L - 2, L - 2]]) px(ctx, PAL.line, x, y);   // zoals de kaders
  ctx.clearRect(0, 0, 1, 1); ctx.clearRect(L - 1, 0, 1, 1); ctx.clearRect(0, L - 1, 1, 1); ctx.clearRect(L - 1, L - 1, 1, 1);
  ctx.clearRect(1, 0, 1, 1); ctx.clearRect(0, 1, 1, 1); ctx.clearRect(L - 2, 0, 1, 1); ctx.clearRect(L - 1, 1, 1, 1);
  ctx.clearRect(0, L - 2, 1, 1); ctx.clearRect(1, L - 1, 1, 1); ctx.clearRect(L - 1, L - 2, 1, 1); ctx.clearRect(L - 2, L - 1, 1, 1);
  for (let i = 0; i < n; i++) { px(ctx, PAL.line, o, o + i * c, span + 1, 1); px(ctx, PAL.line, o + i * c, o, 1, span + 1); }
  const e = n < 13 ? 2 : 3;
  const hoshi = [[e, e], [e, n - 1 - e], [n - 1 - e, e], [n - 1 - e, n - 1 - e], [n >> 1, n >> 1]];
  if (n === 19) hoshi.push([3, 9], [15, 9], [9, 3], [9, 15]);
  if ([9, 13, 19].includes(n)) for (const [hx, hy] of hoshi) disk(ctx, PAL.line, o + hx * c, o + hy * c, Math.max(1, Math.round(c / 16)));
  if (!plain) {                                      // links en onder, midden tussen rand en stenen
    const m = (o - r) / 2;
    for (let i = 0; i < n; i++) {
      drawText(ctx, String(n - i), m, o + i * c, PAL.coord, sc);
      drawText(ctx, COLS[i], o + i * c, L - m, PAL.coord, sc);
    }
  }
  return (BG[key] = cv);
}
function ring(ctx, X, Y, R, col, t) {
  for (let dy = -R - t; dy <= R + t; dy++) for (let dx = -R - t; dx <= R + t; dx++) {
    const d = Math.sqrt(dx * dx + dy * dy);
    if (d <= R + 0.5 && d > R + 0.5 - t) px(ctx, col, X + dx, Y + dy);
  }
}
// o: {plain, last:[x,y], marks:[{kind:'played'|'ring'|'num', p:[x,y], c, color, num}], cursor:{x,y,c,alpha,corners}}
function drawBoard(cv, n, board, o = {}) {
  const L = cv.width, ctx = cv.getContext("2d"), { c, o: off, r } = geomN(n, L, o.plain), P = (i) => off + i * c;
  const sd = Math.max(1, Math.round(r / 9)), q = Math.max(3, Math.floor(r * 0.3)) | 1;
  ctx.imageSmoothingEnabled = false;
  ctx.globalAlpha = 1;
  ctx.clearRect(0, 0, L, L);
  ctx.drawImage(boardBG(n, L, o.plain), 0, 0);
  const stones = [];
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (board[y][x]) stones.push([x, y, board[y][x]]);
  for (const m of o.marks || []) if (m.p && (m.kind === "played" || m.kind === "num")) stones.push([m.p[0], m.p[1], m.c]);
  for (const [x, y] of stones) ctx.drawImage(shadow(r), P(x) - r + sd, P(y) - r + sd);
  for (const [x, y, s] of stones) ctx.drawImage(sprite(r, s), P(x) - r, P(y) - r);
  const sq = (X, Y, col) => px(ctx, col, X - (q >> 1), Y - (q >> 1), q, q);
  if (o.last && board[o.last[1]] && board[o.last[1]][o.last[0]]) {
    const [x, y] = o.last;
    sq(P(x), P(y), board[y][x] === 1 ? PAL.stone2[3] : PAL.stone1[3]);
  }
  for (const m of o.marks || []) {
    if (!m.p) continue;
    const X = P(m.p[0]), Y = P(m.p[1]);
    if (m.kind === "played") sq(X, Y, PAL[m.color]);
    else if (m.kind === "ring") ring(ctx, X, Y, r + 1, PAL.green, Math.max(2, Math.round(c / 14)));
    else if (m.kind === "num") drawText(ctx, String(m.num), X, Y, m.c === 1 ? PAL.box : PAL.text, Math.max(1, Math.floor(r / 9)));
  }
  const k = o.cursor;
  if (k) {
    const X = P(k.x), Y = P(k.y);
    if (k.c && !board[k.y][k.x]) { ctx.globalAlpha = k.alpha ?? 1; ctx.drawImage(sprite(r, k.c), X - r, Y - r); ctx.globalAlpha = 1; }
    if (k.corners) {                             // main.py: hoekjes in accent
      const d = Math.floor(c / 2) - 1, kk = Math.round(c * 0.18), t = Math.max(1, Math.round(c / 24));
      for (const sx of [-1, 1]) for (const sy of [-1, 1]) {
        const x0 = X + sx * d - (sx > 0 ? t - 1 : 0), y0 = Y + sy * d - (sy > 0 ? t - 1 : 0);
        px(ctx, PAL.accent, sx > 0 ? x0 - kk + t : x0, y0, kk, t);
        px(ctx, PAL.accent, x0, sy > 0 ? y0 - kk + t : y0, t, kk);
      }
    }
  }
}
function pointAt(cv, n, ev, clamp) {
  const rc = cv.getBoundingClientRect(), L = cv.width, { c, o } = geomN(n, L);
  const lx = (ev.clientX - rc.left) * L / rc.width, ly = (ev.clientY - rc.top) * L / rc.height;
  let x = Math.round((lx - o) / c), y = Math.round((ly - o) / c);
  if (clamp) { x = Math.max(0, Math.min(n - 1, x)); y = Math.max(0, Math.min(n - 1, y)); }
  return x >= 0 && y >= 0 && x < n && y < n ? { x, y } : null;
}
const coord = (p, n) => (p && p[0] >= 0 ? `${COLS[p[0]]}${n - p[1]}` : "pass");

// ---------- Go-regels voor de review (zoals goban.apply_move) ----------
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
function applyMove(b, x, y, c) {
  if (x < 0) return;
  const n = b.length, clear = (g) => { for (const k of g.seen) b[Math.floor(k / n)][k % n] = 0; };
  b[y][x] = c;
  for (const [nx, ny] of nbrs(x, y, n)) if (b[ny][nx] === 3 - c) { const g = group(b, nx, ny); if (!g.libs) clear(g); }
  const g = group(b, x, y);
  if (!g.libs) clear(g);
}
function fmtTime(sec) {
  if (sec == null) return "";
  sec = Math.max(0, Math.floor(sec));
  if (sec >= 86400) return `${Math.floor(sec / 86400)}d`;
  if (sec >= 3600) return `${Math.floor(sec / 3600)}h`;
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
}
// Klok van een online pot. De server geeft de resterende tijd op het moment van de stand; de pagina
// telt voor wie aan zet is zelf per seconde door. Byo-yomi: '28s (3)' = deze periode + periodes over.
function clockText(g, c) {
  const k = g.clock;
  if (!k) return g.times[c - 1] || "";
  let left = k.left[c - 1];
  if (left == null) return "";
  if (k.run === c) left -= (performance.now() - S_AT) / 1000;
  const per = k.periods[c - 1], pt = k.ptime[c - 1];
  if (per && pt && left <= 0) {
    const p = per - Math.floor(-left / pt);
    return p > 0 ? `${Math.ceil(pt - (-left % pt))}s (${p})` : "0:00";
  }
  return fmtTime(left);
}
setInterval(() => {                       // alleen de lopende klok bijwerken, niet het hele scherm
  const g = S && S.game, k = g && g.clock;
  if (!k || !k.run || !(scene instanceof GameScene)) return;
  const el = document.querySelector(`#p${k.run} .t`);
  if (el) el.textContent = clockText(g, k.run);
}, 500);
function setSize(d, sizes) {
  const i = sizes.indexOf(prefs.size);
  prefs.size = sizes[Math.max(0, Math.min(sizes.length - 1, (i < 0 ? 0 : i) + d))];
  savePrefs();
}

// ======================================================================
// TITLE
class TitleScene {
  draw() {
    page("FLIP GO", "an OGS client", `<div id="tb" class="tboard" data-k="START"></div><div class="press blink" data-k="START">${TOUCH ? "TAP TO START" : "PRESS ENTER"}</div>`, { big: true, center: true });
    const cv = mkCanvas(1, 1, "board"), b = Array.from({ length: 9 }, () => Array(9).fill(0));
    for (const [x, y, c] of [[2, 2, 1], [6, 2, 2], [4, 4, 1], [2, 6, 2], [6, 6, 1]]) b[y][x] = c;
    document.getElementById("tb").appendChild(cv);
    fitBoard(cv, Math.min(window.innerWidth - 40, window.innerHeight * 0.45, 420));
    drawBoard(cv, 9, b, { plain: true });
  }
  status() { return S ? `v ${esc(S.home.version)}` : ""; }
  key(k) { if (k === "A" || k === "START") go(new GamesScene()); }
}

// ======================================================================
// YOUR GAMES: offline pot, OGS-potten, eigen zoekopdrachten; NEW GAME / HISTORY
class GamesScene {
  constructor() { this.menu = true; this.sel = 0; this.fsel = 0; this.G = null; this.at = 0; this.cancelq = null; this.stopping = null; }
  every() { return 5000; }
  async load() {
    if (!this.G || Date.now() - this.at > 20000) {
      const r = await api("/api/games");
      this.G = r.ok ? r.data : { games: [], seeking: [], net_down: true };
      this.at = Date.now();
    }
    await loadState();
  }
  rows() {
    const out = [];
    const sv = S && S.home.saved;
    if (sv) out.push({ kind: "offline", d: sv });
    if (this.G) {
      for (const g of this.G.games) out.push({ kind: "game", d: g });
      for (const c of this.G.seeking) out.push({ kind: "seek", d: c });
    }
    return out;
  }
  draw() {
    const rows = this.rows();
    this.sel = Math.min(this.sel, rows.length);
    let body = `<div class="list wide">`;
    rows.forEach((r, i) => {
      const d = r.d, sz = d.size ? `${d.size}x${d.size}` : "";
      if (r.kind === "offline") body += row(i, this.sel, `vs ${clip(d.bot, 13)}`, "offline", { size: sz });
      else if (r.kind === "game") {
        const val = d.my_turn && d.left ? fmtTime(d.left) : d.my_turn ? "*" : esc(d.speed);
        body += row(i, this.sel, `vs ${clip(d.opp, 13)}`, val, { size: sz, valCls: d.my_turn ? (d.left ? "" : "acc") : "" });
      } else if (this.stopping === d.id) body += row(i, this.sel, "stopping...", "", { labCls: "dim" });
      else if (this.cancelq === d.id) body += row(i, this.sel,
        `stop seeking? <span class="yn" data-k="A">${kb("A", "yes")}</span> <span class="yn" data-k="B">${kb("B", "no")}</span>`, "", { labCls: "acc" });
      else body += row(i, this.sel, "seeking", esc(d.speed), { labCls: "dim", size: sz });
    });
    body += `</div><div class="btns dock">` +
      ["NEW GAME", "HISTORY"].map((l, f) => `<div class="row box${this.sel === rows.length && this.fsel === f ? " sel" : ""}" data-b="${f}">${l}</div>`).join("") +
      `</div>`;
    page("YOUR GAMES", this.G && this.G.me ? esc(this.G.me) : "", body);
    scrollSel();
  }
  status() {
    if (!this.G) return "loading...";
    if (this.G.net_down) return `<span class="acc">${S && S.home.ogs ? "no wifi" : "no OGS login"}</span>`;
    return "";
  }
  foot() { return "{A} open  {B} title  {X} refresh"; }
  hover(i) { this.sel = i; draw(); }
  pick(i) {
    const r = this.rows()[i];
    if (this.cancelq && !(r && r.d && r.d.id === this.cancelq)) return this.key("B");   // andere regel = nee
    this.sel = i; this.key("A");
  }
  button(f) { if (this.cancelq) return this.key("B"); this.sel = this.rows().length; this.fsel = +f; this.key("A"); }
  async key(k) {
    if (this.stopping) return;
    const rows = this.rows();
    if (this.cancelq) {
      if (k === "A") {
        this.stopping = this.cancelq; this.cancelq = null; draw();
        await api("/api/cancel", { id: this.stopping });
        this.stopping = null; this.G = null; this.sel = 0; tick();
      } else if (k === "B") { this.cancelq = null; draw(); }
      return;
    }
    if (k === "d") this.sel = Math.min(rows.length, this.sel + 1);
    else if (k === "u") this.sel = Math.max(0, this.sel - 1);
    else if ((k === "l" || k === "r") && this.sel === rows.length) this.fsel = 1 - this.fsel;
    else if (k === "B") return go(new TitleScene());
    else if (k === "X") { this.G = null; draw(); return tick(); }
    else if (k === "A") {
      if (this.sel === rows.length) return go(this.fsel ? new HistoryScene() : new NewGameScene());
      const r = rows[this.sel];
      if (r.kind === "offline") { if ((await api("/api/continue", {})).ok) return go(new GameScene()); }
      else if (r.kind === "game") { if ((await api("/api/open", { gid: r.d.id })).ok) return go(new GameScene()); }
      else this.cancelq = r.d.id;
    }
    draw();
  }
}

// ======================================================================
// NEW GAME: DAILY / LIVE (zoekopdracht op OGS), BOTS (bloemenladder), OFFLINE (KataGo hier)
class NewGameScene {
  constructor() { this.menu = true; this.sel = 0; this.msg = ""; }
  every() { return 5000; }
  load() { return loadState(); }
  opts() {
    const h = S.home;
    const all = [["DAILY", h.time.daily, "daily"], ["LIVE", h.time.live, "live"], ["BOTS", "ogs ladder", "bots"], ["OFFLINE", "local bot", "offline"]];
    return h.ogs ? all : all.slice(3);
  }
  draw() {
    if (!S) return page("NEW GAME", "", "");
    const o = this.opts();
    this.sel = Math.min(this.sel, o.length - 1);
    page("NEW GAME", sizeSel(prefs.size, `ranked - ${esc(S.home.rules)}`),
      `<div class="list">${o.map(([l, v], i) => row(i, this.sel, l, esc(v))).join("")}</div>`);
  }
  status() { return this.msg; }
  foot() { return "{A} choose  {B} back  {l}{r} size"; }
  hover(i) { this.sel = i; draw(); }
  pick(i) { this.sel = i; this.key("A"); }
  async key(k) {
    if (!S || this.msg === "posting...") return;
    const o = this.opts();
    if (k === "d") this.sel = Math.min(o.length - 1, this.sel + 1);
    else if (k === "u") this.sel = Math.max(0, this.sel - 1);
    else if (k === "l" || k === "r") setSize(k === "l" ? -1 : 1, S.home.sizes);
    else if (k === "B") return go(new GamesScene());
    else if (k === "A") {
      const what = o[this.sel][2];
      if (what === "bots") return go(new FlowerScene());
      if (what === "offline") return go(new OfflineScene());
      this.msg = "posting..."; draw();
      const r = await api("/api/seek", { speed: what, size: prefs.size });
      this.msg = r.ok ? "" : "failed";
      if (r.ok) return go(new GamesScene());
    }
    draw();
  }
}

// ======================================================================
// FLOWER LADDER: OGS-bots van zwak naar sterk; A = uitdagen (daily)
class FlowerScene {
  constructor() { this.menu = true; this.sel = 3; this.F = null; this.msg = ""; }
  every() { return this.F && this.F.some((f) => !f.rank) ? 2000 : 8000; }
  async load() { const r = await api("/api/flowers"); if (r.ok) this.F = r.data; await loadState(); }
  draw() {
    const F = this.F || [];
    this.sel = Math.min(this.sel, Math.max(0, F.length - 1));
    page("FLOWER LADDER", sizeSel(prefs.size, "daily"),
      `<div class="list">${F.map((f, i) => row(i, this.sel, esc(f.name), f.rank ? esc(f.rank) : "...")).join("")}</div>`);
    scrollSel();
  }
  status() { return this.F ? this.msg : "loading..."; }
  foot() { return "{A} challenge  {B} back  {l}{r} size"; }
  hover(i) { this.sel = i; draw(); }
  pick(i) { this.sel = i; this.key("A"); }
  async key(k) {
    if (!this.F || this.msg === "challenging...") return;
    if (k === "d") this.sel = Math.min(this.F.length - 1, this.sel + 1);
    else if (k === "u") this.sel = Math.max(0, this.sel - 1);
    else if (k === "l" || k === "r") setSize(k === "l" ? -1 : 1, S.home.sizes);
    else if (k === "B") return go(new NewGameScene());
    else if (k === "A") {
      this.msg = "challenging..."; draw();
      const r = await api("/api/challenge", { pid: this.F[this.sel].pid, size: prefs.size });
      if (r.ok) return go(new GameScene());
      this.msg = r.status === 409 ? "no response" : "failed";
    }
    draw();
  }
}

// ======================================================================
// OFFLINE: KataGo op de server; CONTINUE + de bots met hun niveau
class OfflineScene {
  constructor() { this.menu = true; this.sel = 0; }
  enter() { api("/api/preload", { size: prefs.size }); }
  every() { return S && S.home.loading != null ? 400 : 5000; }
  load() { return loadState(); }
  hc() { const h = S.home.handicaps[prefs.size] || [0], v = prefs.hc[prefs.size] || 0; return h.includes(v) ? v : 0; }
  rows() { return (S.home.saved ? [{ cont: true }] : []).concat(S.home.bots.map((b) => ({ bot: b }))); }
  draw() {
    if (!S) return page("OFFLINE", "", "");
    const h = this.hc(), rows = this.rows();
    const komi = h ? S.home.komi.handicap : S.home.komi.even;
    this.sel = Math.min(this.sel, rows.length - 1);
    const sv = S.home.saved;
    page("OFFLINE", sizeSel(prefs.size, `${h ? h + " stones" : "even"} - komi ${komi}`),
      `<div class="list">${rows.map((r, i) => r.cont ?
        row(i, this.sel, "CONTINUE", `${clip(sv.bot, 8)} ${sv.size}x${sv.size}`) :
        row(i, this.sel, esc(r.bot.name), esc(r.bot.level || ""))).join("")}</div>`, { subCls: h ? "acc" : "" });
    scrollSel();
  }
  status() { return S && S.home.loading != null ? `loading ${bar(S.home.loading)}` : ""; }
  foot() { return "{A} play  {B} back  {X} stones  {START} stats"; }
  hover(i) { this.sel = i; draw(); }
  pick(i) { this.sel = i; this.key("A"); }
  async key(k) {
    if (!S) return;
    const rows = this.rows();
    if (k === "d") this.sel = Math.min(rows.length - 1, this.sel + 1);
    else if (k === "u") this.sel = Math.max(0, this.sel - 1);
    else if (k === "l" || k === "r") { setSize(k === "l" ? -1 : 1, S.home.sizes); api("/api/preload", { size: prefs.size }).then(tick); }
    else if (k === "X") {
      const hs = S.home.handicaps[prefs.size] || [0];
      prefs.hc[prefs.size] = hs[(hs.indexOf(this.hc()) + 1) % hs.length]; savePrefs();
    } else if (k === "B") return go(new NewGameScene());
    else if (k === "START") return go(new StatsScene(() => go(new OfflineScene())));
    else if (k === "A") {
      const r = rows[this.sel];
      const res = r.cont ? await api("/api/continue", {}) :
        await api("/api/new", { bot: r.bot.name, size: prefs.size, handicap: this.hc() });
      if (res.ok) return go(new GameScene());
    }
    draw();
  }
}

// ======================================================================
// De pot (OGS of offline): bord links, zijpaneel rechts; START = menu PASS / RESIGN / INFO / QUIT
const MENU = ["PASS", "RESIGN", "INFO", "QUIT"];
class GameScene {
  constructor() {
    this.cursor = null; this.keyCursor = false; this.touch = null; this.optim = null;
    this.menuSel = null; this.ask = null; this.info = false; this.lastN = -1; this.heard = -1; this.cv = null;
  }
  every() {
    const g = S && S.game;
    if (!g) return 1000;
    if (g.busy || g.loading != null) return 400;
    if (g.review && g.review.state === "analysing") return 1000;
    if (g.kind === "ogs") return g.my_turn ? 5000 : 1500;
    return 0;
  }
  async load() { await loadState(); this.loaded = true; }
  mount() {
    app.className = "data";
    app.innerHTML = `<div class="game"><div id="bw"></div><div class="side">
      <div class="plate box" id="p1"></div><div class="plate box" id="p2"></div>
      <div id="mid"></div><div class="msg box" id="msg"></div><div id="act"></div></div></div>`;
    this.cv = mkCanvas(212, 212, "board");
    this.cv.style.touchAction = "none";
    document.getElementById("bw").appendChild(this.cv);
    this.wire(this.cv);
  }
  draw() {
    const g = S && S.game;
    if (!g) {                                    // pas terug als de server zegt dat er geen pot is
      if (this.loaded) return go(new GamesScene());
      app.innerHTML = "";
      return;
    }
    if (!this.cv || !document.body.contains(this.cv)) this.mount();
    const u = U();
    fitBoard(this.cv, narrow() ? Math.min(window.innerWidth - 12 * u, window.innerHeight * 0.62)
      : Math.min(window.innerHeight - 40 * u, window.innerWidth - 150 * u));
    if (this.optim && (!g.busy || g.board[this.optim.y][this.optim.x])) this.optim = null;
    if (this.lastN >= 0 && g.moves > Math.max(this.lastN, this.heard)) sound();   // eigen zet klonk al bij het neerzetten
    this.lastN = g.moves;
    this.drawBoard();
    const playing = g.phase === "play";
    for (const c of [1, 2]) {
      const el = document.getElementById("p" + c), on = playing && g.turn === c;
      el.innerHTML = `${on ? '<span class="tri mv"></span>' : ""}<div class="l1">${stoneImg(c)}<span class="nm">${clip(g.names[c - 1], 12)}</span>` +
        `<span class="dim">${esc((g.ranks || [])[c - 1] || "")}</span></div>` +
        `<div class="l2"><span>c:${g.caps[c - 1]}</span><span class="t${on ? " on" : ""}">${esc(clockText(g, c))}</span></div>`;
      // past naam + rang niet op één regel: naam inkorten op hele letters, de rang blijft staan
      const l1 = el.querySelector(".l1"), nm = l1.querySelector(".nm"), full = String(g.names[c - 1] ?? "").slice(0, 12);
      for (let n = full.length; l1.scrollWidth > l1.clientWidth && n > 3;) nm.textContent = full.slice(0, --n) + ".";
    }
    document.getElementById("mid").innerHTML = this.midHtml(g);
    let m = `<div>${esc(g.msg)}</div>`;
    if (g.busy && g.loading != null) m += `<div>${bar(g.loading)}</div>`;
    document.getElementById("msg").innerHTML = m;
    const canPlay = this.cursor && this.cursor.touch && this.canPlay(this.cursor);
    document.getElementById("act").innerHTML = canPlay ? `<div class="playbtn box go" data-b="play">PLAY ${coord([this.cursor.x, this.cursor.y], g.size)}</div>` : "";
  }
  midHtml(g) {
    const box = (inner, cls = "pane c") => `<div class="box ${cls}">${inner}</div>`;
    if (this.ask) return box(`<div>${this.ask}?</div><div data-k="A">${kb("A", "yes")}</div><div class="dim" data-k="B">${kb("B", "no")}</div>`);
    if (this.menuSel !== null) return box(MENU.map((it, i) => `<div class="${i === this.menuSel ? "sel" : ""}" data-i="${i}">${it}</div>`).join(""), "menu");
    if (this.info) return box(`<div>${esc(g.speed || "offline")}</div><div class="dim">${clip(g.rules, 10)}</div>` +
      `<div>komi ${g.komi}</div><div>move ${g.moves}</div><div class="dim" data-k="B">${kb("B", "close")}</div>`, "pane");
    if (g.phase === "finished" && g.result) {
      const won = g.result.winner === g.human, rv = g.review;
      let tail = `<div class="dim" data-k="B">${kb("B", "games")}</div>`;
      if (rv && rv.state === "analysing") tail = `<div class="dim">analysing</div><div>${bar(rv.p)}</div>`;
      else if (rv && rv.state === "done") tail = `<div class="dim" data-k="A">${kb("A", "review")}</div>`;
      else if (rv && rv.error) tail = `<div class="dim">${esc(rv.error)}</div>` + tail;
      return box(`<div>${won ? "YOU WON" : "YOU LOST"}</div><div>${esc(g.result.how)}</div>${tail}`);
    }
    if (g.phase === "stone removal" && !g.busy) return box(`<div>COUNTING</div><div data-k="A">${kb("A", "accept")}</div><div class="dim" data-k="B">${kb("B", "games")}</div>`);
    return "";
  }
  canPlay(p) { const g = S.game; return !!p && g.phase === "play" && g.my_turn && !g.busy && !this.optim && !g.board[p.y][p.x]; }
  drawBoard() {
    const g = S.game, b = g.board.map((r) => r.slice());
    if (this.optim) b[this.optim.y][this.optim.x] = this.optim.c;
    let cur = null;
    if (this.cursor && this.menuSel === null && !this.info && !this.ask && g.phase === "play") {
      const ok = this.canPlay(this.cursor);
      if (this.cursor.touch) cur = { ...this.cursor, c: ok ? g.human : 0, corners: true };
      else if (this.keyCursor) cur = { ...this.cursor, c: ok ? g.human : 0, corners: !ok };
      else if (ok) cur = { ...this.cursor, c: g.human, alpha: 0.6 };
    }
    drawBoard(this.cv, g.size, b, { last: this.optim ? [this.optim.x, this.optim.y] : g.last, cursor: cur });
  }
  wire(cv) {
    const n = () => S.game.size;
    cv.addEventListener("pointerdown", (ev) => {
      if (!S.game || ev.pointerType === "mouse") return;
      const p = pointAt(cv, n(), ev, true);
      if (!p) return;
      cv.setPointerCapture(ev.pointerId);
      this.keyCursor = false;
      this.touch = { same: !!this.cursor && this.cursor.touch && this.cursor.x === p.x && this.cursor.y === p.y, moved: false };
      this.cursor = { ...p, touch: true };
      this.draw();
    });
    cv.addEventListener("pointermove", (ev) => {
      if (!S.game) return;
      if (ev.pointerType === "mouse") {
        const p = pointAt(cv, n(), ev, false);
        if (this.keyCursor && !p) return;
        this.keyCursor = false;
        if ((p && this.cursor && p.x === this.cursor.x && p.y === this.cursor.y) || (!p && !this.cursor)) return;
        this.cursor = p; this.drawBoard();
      } else if (this.touch) {
        const p = pointAt(cv, n(), ev, true);
        if (p && (p.x !== this.cursor.x || p.y !== this.cursor.y)) { this.cursor = { ...p, touch: true }; this.touch.moved = true; this.draw(); }
      }
    });
    cv.addEventListener("pointerleave", (ev) => {
      if (ev.pointerType === "mouse" && !this.keyCursor && this.cursor) { this.cursor = null; this.drawBoard(); }
    });
    cv.addEventListener("pointerup", (ev) => {
      if (!S.game) return;
      if (ev.pointerType === "mouse") { if (ev.button === 0) this.play(pointAt(cv, n(), ev, false)); }
      else if (this.touch) { const t = this.touch; this.touch = null; if (t.same && !t.moved) this.play(this.cursor); }
    });
    cv.addEventListener("pointercancel", () => { this.touch = null; });
  }
  async play(p) {
    if (!this.canPlay(p)) return;
    const g = S.game;
    this.optim = { x: p.x, y: p.y, c: g.human };
    this.heard = g.moves + 1;
    sound();
    if (!this.keyCursor) this.cursor = null;
    this.draw();
    const r = await api("/api/move", { x: p.x, y: p.y });
    if (!r.ok) this.optim = null;
    tick();
  }
  async act(what) { this.ask = null; this.draw(); await api("/api/" + what, {}); tick(); }
  leave() { api("/api/leave", {}); go(new GamesScene()); }
  foot() {
    const g = S && S.game;
    if (!g) return "";
    if (g.phase === "finished") return g.review && g.review.state === "done" ? "{A} review  {B} games" : "{B} games";
    if (g.phase === "stone removal") return "{A} accept  {B} games";
    return narrow() ? "{START} menu  {B} games" : "{A} play  {START} menu  {B} games";
  }
  pick(i) { if (this.menuSel !== null) { this.menuSel = i; this.key("A"); } }
  hover(i) { if (this.menuSel !== null) { this.menuSel = i; this.draw(); } }
  button(b) { if (b === "play" && this.cursor) this.play(this.cursor); }
  key(k) {
    const g = S && S.game;
    if (!g) return;
    if (this.ask) {
      if (k === "A") this.act(this.ask === "PASS" ? "pass" : "resign");
      else if (k === "B") { this.ask = null; this.draw(); }
      return;
    }
    if (this.info) { if (k === "A" || k === "B") { this.info = false; this.draw(); } return; }
    if (this.menuSel !== null) {
      if (k === "d") this.menuSel = (this.menuSel + 1) % MENU.length;
      else if (k === "u") this.menuSel = (this.menuSel + MENU.length - 1) % MENU.length;
      else if (k === "B" || k === "START") this.menuSel = null;
      else if (k === "A") {
        const it = MENU[this.menuSel];
        this.menuSel = null;
        if (it === "PASS") { if (g.my_turn) this.ask = "PASS"; }
        else if (it === "RESIGN") this.ask = "RESIGN";
        else if (it === "INFO") this.info = true;
        else if (it === "QUIT") return this.leave();
      }
      return this.draw();
    }
    if (g.phase === "finished") {
      if (k === "A" && g.review && g.review.state === "done") go(new ReviewScene(g.key, () => go(new GameScene())));
      else if (k === "B") this.leave();
      return;
    }
    if (g.phase === "stone removal") { if (k === "A") this.act("accept"); else if (k === "B") this.leave(); return; }
    if (k === "START") { this.menuSel = 0; if (!this.keyCursor) this.cursor = null; return this.draw(); }
    if (k === "B") return this.leave();
    if ("udlr".includes(k)) {
      const n = g.size;
      const c = this.cursor && !this.cursor.touch ? this.cursor : { x: g.last ? g.last[0] : n >> 1, y: g.last ? g.last[1] : n >> 1 };
      const d = this.keyCursor ? { u: [0, -1], d: [0, 1], l: [-1, 0], r: [1, 0] }[k] : [0, 0];
      this.cursor = { x: Math.max(0, Math.min(n - 1, c.x + d[0])), y: Math.max(0, Math.min(n - 1, c.y + d[1])) };
      this.keyCursor = true;
      return this.draw();
    }
    if (k === "A" && this.cursor && (this.cursor.touch || this.keyCursor)) return this.play(this.cursor);
  }
}

// ======================================================================
// REVIEW: samenvatting (grafiek, accuracy, zetklassen, fases) en zet voor zet, zoals chess.com
const PHASES = [["open", "Opening"], ["mid", "Middle"], ["end", "Endgame"]];
const moveAcc = (lost) => 100 * Math.exp(-Math.max(0, lost) / 5);      // review.move_acc
class ReviewScene {
  constructor(key, back) {
    this.rkey = key; this.back = back; this.R = null; this.st = null;
    this.walk = false; this.t = 0; this.better = false;
  }
  every() { return this.R ? 0 : 1000; }
  async load() {
    if (this.R) return;
    const r = await api("/api/review" + (this.rkey ? "?key=" + encodeURIComponent(this.rkey) : ""));
    if (!r.ok) { this.st = { state: "error", error: "failed" }; return; }
    this.st = r.data;
    if (r.data.state === "done") this.prep(r.data.review);
  }
  prep(R) {
    this.R = R;
    const n = R.size, H = R.handicap || 0, b = Array.from({ length: n }, () => Array(n).fill(0));
    this.boards = [];
    R.game_moves.forEach(([x, y], t) => { this.boards.push(b.map((r) => r.slice())); applyMove(b, x, y, colorAt(t, H)); });
    this.final = b;
    this.rows = {};
    for (const row of R.rows) this.rows[row.t] = row;
    this.H = H; this.T = R.game_moves.length; this.human = R.human || 1;
    this.t = H;
    const side = (mine) => R.rows.filter((r) => (r.col === this.human) === mine);
    const acc = (rs) => (rs.length ? rs.reduce((s, r) => s + moveAcc(r.lost), 0) / rs.length : null);
    this.acc = { me: R.accuracy ?? acc(side(true)), opp: acc(side(false)) };
    this.phase = {};
    for (const [ph] of PHASES) this.phase[ph] = { me: acc(side(true).filter((r) => r.phase === ph)), opp: acc(side(false).filter((r) => r.phase === ph)) };
  }
  names() {
    const opp = this.R.bot || "opp";
    return this.human === 1 ? ["you", opp] : [opp, "you"];
  }
  draw() {
    if (!this.R) {
      const st = this.st, err = st && st.state === "error";
      return page("REVIEW", "", `<div class="list"><div class="row box"><span class="lab">${err ? esc(st.error) : "analysing"}</span>` +
        (st && st.state === "analysing" ? bar(st.p) : "") + `</div></div>`, { data: true });
    }
    const R = this.R, nm = this.names();
    app.className = "data";
    const pl = (c) => {
      const me = c === this.human, a = me ? this.acc.me : this.acc.opp;
      return `<div class="rv-pl">${stoneImg(c)}<span>${clip(nm[c - 1], 14)}</span>` +
        `<span class="dim">${!me && R.opp_rank ? esc(R.opp_rank) + " " : ""}${a != null ? Math.round(a) + "%" : ""}</span></div>`;
    };
    const top = this.human === 1 ? 2 : 1;
    app.innerHTML = `<div class="rv"><div class="rv-left">${pl(top)}<div class="rv-brd"><div class="evalbar" id="ev"><i></i><b></b></div><div id="bw"></div></div>${pl(3 - top)}</div>` +
      `<div class="rv-panel">${this.walk ? this.walkPanel() : this.summary()}</div></div>`;
    const cv = mkCanvas(212, 212, "board");
    document.getElementById("bw").appendChild(cv);
    const u = U();
    fitBoard(cv, narrow() ? Math.min(window.innerWidth - 24 * u, window.innerHeight * 0.6)
      : Math.min(window.innerHeight - 72 * u, window.innerWidth - 230 * u));
    this.drawBoard(cv);
    if (this.walk) { cv.style.touchAction = "pan-y"; swipe(cv, (dx) => this.key(dx < 0 ? "r" : "l")); }
    const ev = document.getElementById("ev");
    ev.style.height = cv.style.height;
    this.drawEval(ev);
    const gc = document.getElementById("graph");
    if (gc) {
      const g = mkCanvas(16, 16, "graph");
      gc.appendChild(g);
      sizeCanvas(g, gc.clientWidth, 40 * u);
      drawGraph(g, R, this.human, this.walk ? this.t - this.H + 1 : null);
      g.addEventListener("click", (e) => {
        const rc = g.getBoundingClientRect(), L = (R.leads || []).length;
        if (L < 2) return;
        const i = Math.round((e.clientX - rc.left) / rc.width * (L - 1));
        if (!this.walk) window.scrollTo(0, 0);
        this.walk = true; this.better = false;
        this.t = Math.max(this.H, Math.min(this.T - 1, this.H + i - 1));
        draw();
      });
    }
    const cur = app.querySelector(".moves .cur");
    if (cur) { const box = cur.parentElement; box.scrollTop = Math.max(0, cur.offsetTop - box.offsetTop - box.clientHeight / 2); }
  }
  drawEval(ev) {
    const L = this.R.leads || [];
    const i = this.walk ? this.t - this.H + 1 : L.length - 1;
    const lead = L[Math.max(0, Math.min(L.length - 1, i))] || 0;            // zwart-perspectief
    const share = 0.5 + 0.5 * Math.tanh(lead / 12);
    ev.querySelector("i").style.height = `calc(${(share * 100).toFixed(1)}% - 2 * var(--u))`;
    const b = ev.querySelector("b");
    b.textContent = Math.abs(lead) >= 10 ? Math.round(Math.abs(lead)) : Math.abs(lead).toFixed(1);
    b.style.top = lead >= 0 ? "calc(3 * var(--u))" : "auto";             // getal aan de kant van wie voor staat
    b.style.bottom = lead >= 0 ? "auto" : "calc(3 * var(--u))";
    b.style.color = css(lead >= 0 ? "box" : "text");
  }
  drawBoard(cv) {
    const R = this.R, n = R.size;
    if (!this.walk) {
      const last = R.game_moves.length ? R.game_moves[R.game_moves.length - 1] : null;
      return drawBoard(cv, n, this.final, { last: last && last[0] >= 0 ? last : null });
    }
    const t = this.t, row = this.rows[t], [x, y] = R.game_moves[t], c = colorAt(t, this.H);
    const played = x < 0 ? null : [x, y], marks = [];
    if (this.better && row && row.answer) {
      betterLine(row).forEach((p, k) => marks.push({ kind: "num", p, c: k % 2 === 0 ? c : 3 - c, num: k + 1 }));
      marks.push({ kind: "ring", p: row.answer });
    } else {
      marks.push({ kind: "played", p: played, c, color: row ? CLS_COL[row.cls] : "text_dim" });
      if (row && row.answer && R.bad.includes(row.cls) && !(played && row.answer[0] === played[0] && row.answer[1] === played[1]))
        marks.push({ kind: "ring", p: row.answer });
    }
    drawBoard(cv, n, this.boards[t], { marks });
  }
  summary() {
    const R = this.R, nm = this.names(), me = this.human, f = (v) => (v == null ? "-" : Math.round(v));
    let t = `<div class="box pane"><div class="hd"><span>GAME REVIEW</span><span class="${R.won ? "grn" : "acc"}">${R.won ? "won" : "lost"}</span></div><div id="graph"></div></div>`;
    t += this.tables();
    t += `<div class="box startbtn" data-k="A">START REVIEW</div>`;
    return t;
  }
  // Accuracy per speler en per fase; tijdens het bladeren staat de fase van de huidige zet voorop.
  tables(cur = null) {
    const R = this.R, nm = this.names(), me = this.human, f = (v) => (v == null ? "-" : Math.round(v));
    const head = `<span></span><span class="nm">${clip(nm[me - 1], 8)}</span><span class="nm">${clip(nm[2 - me], 8)}</span>`;
    let t = `<div class="box pane"><div class="tbl">${cur ? "" : head}` +
      `<span>Accuracy</span><span class="accb me">${f(this.acc.me)}</span><span class="accb">${f(this.acc.opp)}</span>` +
      R.classes.map(([k, lab]) => `<span class="lb"><span class="sq" style="background:${css(CLS_COL[k])}"></span>${esc(lab)}</span>` +
        `<span class="r">${(R.me || {})[k] || 0}</span><span class="r">${(R.opp || {})[k] || 0}</span>`).join("") + `</div></div>`;
    const phases = `<div class="box pane"><div class="tbl">${cur ? head : ""}` + PHASES.map(([ph, lab]) => {
      const d = cur && ph !== cur ? ' class="dim"' : "", r = cur && ph !== cur ? ' class="r dim"' : ' class="r"';
      return `<span${d}>${ph === cur ? '<span class="tri"></span> ' : ""}${lab}</span>` +
        `<span${r}>${f(this.phase[ph].me)}</span><span${r}>${f(this.phase[ph].opp)}</span>`;
    }).join("") + `</div></div>`;
    return cur ? phases + t : t + phases;        // bladeren: eerst hoe deze fase ging
  }
  walkPanel() {
    const R = this.R, n = R.size, t = this.t, row = this.rows[t], c = colorAt(t, this.H);
    const who = c === this.human ? "you" : clip(R.bot || "opp", 10);
    let p = `<div class="box pane">`;
    if (row) {
      const [, lab, sym] = R.classes.find((k) => k[0] === row.cls);
      p += `<div class="cls"><span class="badge" style="background:${css(CLS_COL[row.cls])}">${esc(sym || (row.cls === "best" ? "*" : "+"))}</span>` +
        `<span style="color:${css(CLS_COL[row.cls])}">${esc(lab)}</span><span class="pts">${row.cls === "best" ? "top" : "-" + Math.max(0, row.lost).toFixed(1)}</span></div>`;
    } else p += `<div class="cls dim">no eval</div>`;
    p += `<div class="kv"><span>#${t - this.H + 1} ${coord(R.game_moves[t], n)}</span><span class="dim">${who}</span></div>`;
    if (row && row.answer && R.bad.includes(row.cls)) p += `<div class="kv"><span class="grn">best ${coord(row.answer, n)}</span>` +
      (row.cat ? `<span class="dim">${esc((R.cats[row.cat] || [row.cat])[0])}</span>` : "") + `</div>`;
    p += `</div>`;
    p += `<div class="tools"><div class="box${this.better ? " on" : ""}" data-k="A">BEST</div><div class="box" data-k="d">MISTAKE ${ar("d")}</div></div>`;
    p += `<div class="box pane"><div id="graph"></div></div>`;
    let mv = "";
    for (let k = this.H; k < this.T; k += 2) {
      mv += `<span class="n">${(k - this.H) / 2 + 1}.</span>`;
      for (const u of [k, k + 1]) {
        if (u >= this.T) { mv += "<span></span>"; continue; }
        const r = this.rows[u], cls = r && R.bad.includes(r.cls) ? r.cls : "";
        mv += `<span class="m ${cls}${u === t ? " cur" : ""}" data-i="${u}">${cls ? `<span class="sq" style="background:${css(CLS_COL[cls])}"></span>` : ""}${coord(R.game_moves[u], n)}</span>`;
      }
    }
    p += `<div class="box moves">${mv}</div>`;
    p += `<div class="nav"><div class="box" data-k="home"><span class="bar-ic"></span>${ar("l")}</div><div class="box" data-k="l">${ar("l")}</div>` +
      `<div class="box" data-k="r">${ar("r")}</div><div class="box" data-k="end">${ar("r")}<span class="bar-ic"></span></div></div>`;
    p += this.tables(row ? row.phase : null);       // de samenvatting eronder, met de fase van deze zet
    return p;
  }
  bad() { return Object.values(this.rows).filter((r) => r.col === this.human && this.R.bad.includes(r.cls)).map((r) => r.t).sort((a, b) => a - b); }
  foot() {
    if (!this.R) return "{B} back";
    return this.walk ? (narrow() ? "{A} best  {B} summary" : "{l}{r} move  {u}{d} mistake  {A} best  {B} summary") : "{A} start review  {B} back";
  }
  pick(i) { this.t = i; this.better = false; draw(); }
  key(k) {
    if (!this.R) { if (k === "B") this.back(); return; }
    if (!this.walk) {
      if (k === "A" || k === "r") { this.walk = true; this.t = this.H; this.better = false; window.scrollTo(0, 0); draw(); }
      else if (k === "B") this.back();
      return;
    }
    const bad = this.bad(), t = this.t;
    if (k === "r") this.t = Math.min(this.T - 1, t + 1);
    else if (k === "l") this.t = Math.max(this.H, t - 1);
    else if (k === "home") this.t = this.H;
    else if (k === "end") this.t = this.T - 1;
    else if (k === "d") { const nx = bad.filter((u) => u > t); this.t = nx.length ? nx[0] : (bad[0] ?? t); }
    else if (k === "u") { const pv = bad.filter((u) => u < t); this.t = pv.length ? pv[pv.length - 1] : (bad[bad.length - 1] ?? t); }
    else if (k === "A") { const row = this.rows[t]; if (row && row.answer) this.better = !this.better; return draw(); }
    else if (k === "B") { this.walk = false; window.scrollTo(0, 0); return draw(); }
    else return;
    this.better = false;
    draw();
  }
}
function betterLine(row) {               // zoals MomentScene_line: betere zet + vervolg (max 3)
  const pv = [];
  for (const p of (row.pv || []).slice(0, 3)) { if (!p) break; pv.push(p); }
  const a = row.answer;
  if (a && (!pv.length || pv[0][0] !== a[0] || pv[0][1] !== a[1])) return [a, ...pv.slice(0, 2)];
  return pv;
}
// stand in jouw perspectief (omhoog = jij voor), zoals GameReviewScene; cur = index in leads
function drawGraph(cv, R, human, cur) {
  const ctx = cv.getContext("2d"), W = cv.width, Hh = cv.height;
  px(ctx, PAL.box, 0, 0, W, Hh);
  const sg = human === 1 ? 1 : -1, L = (R.leads || []).map((v) => v * sg);
  const ym = Math.floor(Hh / 2), hh = ym - 3;
  if (L.length < 2) { px(ctx, PAL.box_dk, 0, ym, W, 1); return; }
  const m = Math.max(...L.map(Math.abs)), cap = [10, 20, 30, 50, 80, 160].find((k) => m <= k) || 160;
  const X = (i) => Math.round(i * (W - 1) / (L.length - 1));
  const Y = (v) => ym - Math.round(Math.max(-cap, Math.min(cap, v)) / cap * hh);
  for (let x = 0; x < W; x++) {                      // vlak onder de lijn: groen = jij voor, rood = achter
    const f = x * (L.length - 1) / (W - 1), i = Math.min(L.length - 2, Math.floor(f));
    const y = Y(L[i] + (L[i + 1] - L[i]) * (f - i));
    if (y < ym) px(ctx, PAL.tint_good, x, y, 1, ym - y); else if (y > ym) px(ctx, PAL.tint_bad, x, ym + 1, 1, y - ym);
  }
  px(ctx, PAL.box_dk, 0, ym, W, 1);
  for (let i = 1; i < L.length; i++) line(ctx, PAL.text, X(i - 1), Y(L[i - 1]), X(i), Y(L[i]));
  for (const row of R.rows) {
    const i = row.t - (R.handicap || 0) + 1;            // stand na deze zet
    if (row.col === human && R.errors.includes(row.cls) && i >= 0 && i < L.length) px(ctx, PAL[CLS_COL[row.cls]], X(i) - 2, Y(L[i]) - 2, 5, 5);
  }
  if (cur != null && cur >= 0 && cur < L.length) { px(ctx, PAL.accent, X(cur), 0, 1, Hh); px(ctx, PAL.accent, X(cur) - 1, Y(L[cur]) - 1, 3, 3); }
}

// ======================================================================
// HISTORY: OGS-potten + offline potten met review; ANALYSE ALL bovenaan
class HistoryScene {
  constructor(sel = 0) { this.menu = true; this.sel = sel; this.H = null; this.fresh = true; this.more = false; }
  every() { const a = this.H && this.H.all; return a && a.busy ? 1500 : 8000; }
  async load() {
    if (this.more) { await api("/api/history/more", {}); this.more = false; }
    const r = await api("/api/history" + (this.fresh ? "?fresh=1" : ""));
    if (r.ok) { this.H = r.data; this.fresh = false; }
    await loadState();
  }
  draw() {
    if (!this.H) return page("HISTORY", "", "", { data: true });
    const rows = this.H.rows, all = this.H.all;
    const allVal = all.busy ? `${all.togo} to go${all.p != null ? " " + bar(all.p) : ""}`
      : this.H.offline ? "needs wifi" : all.todo ? `${all.todo} new` : "all done";
    let body = `<div class="list wide">` + row(0, this.sel, "ANALYSE ALL", allVal);
    rows.forEach((g, j) => {
      const n = g.size;
      let val;
      if (g.status === "done") val = prefs.pct && g.acc != null ? `${Math.round(g.acc)}%` : g.lpm != null ? `${g.lpm.toFixed(1)}/mv` : "ok";
      else if (g.status === "analysing") val = bar(g.p);
      else val = clip(g.status || g.result, 9);
      body += row(j + 1, this.sel, `<span class="${g.won ? "grn" : "acc"}">${g.won ? "won " : "lost"}</span> ${clip(g.opp, narrow() ? 7 : 11)}`, val,
        { size: (n ? `${n}x${n}` : "?") + (g.src === "ogs" ? "" : "*"), valCls: g.status === "done" ? "" : "dim" });
    });
    if (this.H.more) body += `<div class="row box" data-b="more"><span class="lab dim">more...</span></div>`;
    page("HISTORY", "", body + `</div>`, { data: true });
    scrollSel();
  }
  status() { return this.H && this.H.offline ? `<span class="acc">no wifi</span>` : "* offline"; }
  foot() { return `{A} review  {START} stats  {X} ${prefs.pct ? "pts" : "%"}  {B} back`; }
  hover(i) { this.sel = i; draw(); }
  pick(i) { this.sel = i; this.key("A"); }
  button(b) { if (b === "more") { this.more = true; tick(); } }
  async key(k) {
    if (!this.H) { if (k === "B") go(new GamesScene()); return; }
    const N = this.H.rows.length;
    if (k === "d") {
      this.sel = Math.min(N, this.sel + 1);
      if (this.sel >= N - 2 && this.H.more && !this.more) { this.more = true; tick(); }
    } else if (k === "u") this.sel = Math.max(0, this.sel - 1);
    else if (k === "X") { prefs.pct = !prefs.pct; savePrefs(); }
    else if (k === "START") return go(new StatsScene(() => go(new HistoryScene(this.sel))));
    else if (k === "B") return go(new GamesScene());
    else if (k === "A") {
      if (this.sel === 0) { await api("/api/analyse", { all: true }); return tick(); }
      const g = this.H.rows[this.sel - 1], sel = this.sel;
      return go(new ReviewScene(g.key, () => go(new HistoryScene(sel))));
    }
    draw();
  }
}

// ======================================================================
// STATS: accuracy per pot, per fase, fouten per pot, meest gemaakte fouttypes
const SRCS = [["", "all"], ["ogs", "ogs"], ["off", "offline"]];
class StatsScene {
  constructor(back) { this.back = back; this.D = null; }
  async load() {
    const r = await api(`/api/stats?size=${prefs.size}&src=${prefs.src}`);
    if (r.ok) this.D = r.data;
  }
  draw() {
    const sub = sizeSel(prefs.size, (SRCS.find((s) => s[0] === prefs.src) || SRCS[0])[1]), D = this.D;
    if (!D) return page("STATS", sub, "", { data: true });
    const G = D.games.slice().reverse();          // oud -> nieuw
    if (!G.length) return page("STATS", sub, `<div class="st"><div class="box pane dim">no reviewed games</div></div>`, { data: true });
    const avg = (a) => (a.length ? a.reduce((s, v) => s + v, 0) / a.length : null);
    const accs = G.map((g) => g.acc).filter((v) => v != null);
    let body = `<div class="st"><div class="box pane"><div class="hd"><span>ACCURACY</span><span class="dim">&nbsp;last ${G.length}</span></div><div id="trend"></div>` +
      `<div class="kv"><span class="dim">avg 5</span><span>${accs.length ? Math.round(avg(accs.slice(-5))) + "%" : "-"}</span></div></div>`;
    const last5 = G.slice(-5), prev5 = G.slice(-10, -5);
    body += `<div class="two"><div class="box pane"><div>BY PHASE</div>` + PHASES.map(([ph, lab]) => {
      const a = avg(last5.map((g) => g.phase_acc[ph]).filter((v) => v != null)), b = avg(prev5.map((g) => g.phase_acc[ph]).filter((v) => v != null));
      const d = a != null && b != null ? Math.round(a - b) : null;
      return `<div class="kv"><span>${lab.slice(0, 3).toLowerCase()}</span><span>${a == null ? "-" : Math.round(a) + "%"}` +
        `${d == null ? "" : ` <span class="${d >= 0 ? "grn" : "acc"}">${d >= 0 ? "+" : ""}${d}</span>`}</span></div>`;
    }).join("") + `</div>`;
    body += `<div class="box pane"><div>PER GAME</div>` + ["blunder", "mistake", "inacc"].map((k) => {
      const v = avg(G.slice(-10).map((g) => g.me[k] || 0));
      return `<div class="kv"><span style="color:${css(CLS_COL[k])}">${k.slice(0, 7)}</span><span>${v == null ? "-" : v.toFixed(1)}</span></div>`;
    }).join("") + `</div></div>`;
    const types = {};
    for (const g of G) for (const k of ["blunder", "mistake"]) for (const [c, v] of Object.entries(g.types[k] || {})) types[c] = (types[c] || 0) + v;
    const top = Object.entries(types).sort((a, b) => b[1] - a[1]).slice(0, 4);
    body += `<div class="box pane"><div>MOST COMMON</div>` + (top.length ? top.map(([c, v]) =>
      `<div class="kv"><span>${esc((D.cats[c] || [c])[0])}</span><span class="dim">x${v}</span></div>`).join("") : `<div class="dim">no mistakes</div>`) + `</div></div>`;
    page("STATS", sub, body, { data: true });
    const el = document.getElementById("trend"), cv = mkCanvas(16, 16);
    el.appendChild(cv);
    sizeCanvas(cv, el.clientWidth, 48 * U(), Math.max(1, Math.round((window.devicePixelRatio || 1) * 1.5)));
    drawTrend(cv, G);
  }
  foot() { return "{l}{r} size  {X} source  {B} back"; }
  key(k) {
    if (k === "l" || k === "r") { setSize(k === "l" ? -1 : 1, this.D ? this.D.sizes : [9, 13]); this.D = null; draw(); tick(); }
    else if (k === "X") { const i = SRCS.findIndex((s) => s[0] === prefs.src); prefs.src = SRCS[(i + 1) % SRCS.length][0]; savePrefs(); this.D = null; draw(); tick(); }
    else if (k === "B") this.back();
  }
}
function drawTrend(cv, G) {
  const ctx = cv.getContext("2d"), W = cv.width, Hh = cv.height, pad = 4;
  px(ctx, PAL.box, 0, 0, W, Hh);
  const Y = (v) => Hh - pad - Math.round(v / 100 * (Hh - 2 * pad));
  for (const v of [25, 50, 75]) for (let x = 0; x < W; x += 4) px(ctx, PAL.white_sh, x, Y(v));
  const X = (i) => (G.length < 2 ? W >> 1 : pad + Math.round(i * (W - 2 * pad) / (G.length - 1)));
  const pts = [];
  G.forEach((g, i) => {
    if (g.acc == null) return;
    const w = G.slice(Math.max(0, i - 4), i + 1).map((h) => h.acc).filter((v) => v != null);
    pts.push([X(i), Y(w.reduce((s, v) => s + v, 0) / w.length)]);
  });
  for (let i = 1; i < pts.length; i++) line(ctx, PAL.text, pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1]);
  G.forEach((g, i) => { if (g.acc != null) px(ctx, g.won ? PAL.green : PAL.accent, X(i) - 2, Y(g.acc) - 2, 5, 5); });
}

// ---------- melding: er is een pot gestart (zoals de Flip, maar als popup over elk scherm) ----------
// De server volgt je zoekopdrachten ook als de browser dicht is. De pagina vraagt elke 3 s of er een
// pot klaarstaat, ook midden in een botpot (die pollt zelf niet als jij aan zet bent).
// Eén keer geluid per pot; 'later' sluit de popup, de melding onderaan de menu's blijft (Y = spelen).
let FOUND = null, heardPop = null, shut = null;
function setFound(f) { FOUND = f || null; showPop(); }
function showPop() {
  const f = FOUND;
  if (!f || f.game === shut) { pop.hidden = true; return; }
  if (f.game !== heardPop) { heardPop = f.game; chime(); }
  const what = [f.size && `${f.size}x${f.size}`, f.speed].filter(Boolean).join(" ");
  pop.innerHTML = `<div class="box"><div class="acc">new game!</div><div>vs ${clip(f.opp, 12)}</div>` +
    `<div class="dim">${esc(what)}</div><div class="btns"><span data-k="Y">${kb("Y", "play")}</span>` +
    `<span class="dim" data-k="B">${kb("B", "later")}</span></div></div>`;
  pop.hidden = false;
}
async function watchFound() {
  if (!document.hidden) {
    const r = await api("/api/found");
    if (r.ok) setFound(r.data.found);
  }
  setTimeout(watchFound, 3000);
}

// ---------- start ----------
(async () => {
  try { await document.fonts.load('8px "P2"'); } catch (e) { /* tekent dan met het reservefont */ }
  await loadState();
  watchFound();
  go(S && S.game && S.game.phase !== "finished" ? new GameScene() : new TitleScene());
})();
