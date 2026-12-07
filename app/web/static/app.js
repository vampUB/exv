"use strict";
/* ===================================================================
   Круиз — сайт покупателя. Пишешь запрос → он уходит в чат продавцов →
   ответы продавцов приходят сюда карточками с кликабельными контактами.
   Без фреймворков: DOM-рендер + опрос API раз в 3 секунды.
   =================================================================== */
{
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const desktop = matchMedia("(min-width: 900px)");

/** Создаёт элемент. Текст всегда идёт как текст (никакого innerHTML для данных). */
function el(tag, attrs, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "svg") node.innerHTML = v; // только наши статичные картинки
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "style") Object.assign(node.style, v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat(Infinity)) if (c != null && c !== false) node.append(c.nodeType ? c : String(c));
  return node;
}
const ic = (name) => el("i", { class: `i i-${name}`, "aria-hidden": "true" });

const EXAMPLES = [
  "Бананы 1 кг",
  "iPhone 15 128 ГБ",
  "Мороженое пломбир, коробка",
  "Кроссовки Nike 42",
  "AirPods Pro 2",
  "Клубника 2 кг",
  "PS5 с дисководом",
];

const state = {
  cfg: { brand: "Круиз", admin_tg: "", reg_cooldown_days: 7 },
  user: null,
  items: [],
  loaded: false,
  currentId: null,
  current: null,
  baseline: 0,     // id последнего просмотренного ответа на момент открытия: всё новее — «Новый»
  homeScroll: 0,
  totalReplies: -1,
};

/* =================================================================== API */
class ApiError extends Error { constructor(msg, status) { super(msg); this.status = status; } }

async function api(path, body) {
  const opts = { headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let res;
  try { res = await fetch(path, opts); }
  catch { throw new ApiError("Нет связи с сервером. Проверьте интернет.", 0); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && state.user && !/\/api\/(login|reset)/.test(path)) { state.user = null; showAuth(); }
    throw new ApiError(data.error || "Что-то пошло не так. Попробуйте ещё раз.", res.status);
  }
  return data;
}

/* =================================================================== мелочи */
function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.add("on");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove("on"), 1800);
}

async function copy(text, done = "Скопировано") {
  try { await navigator.clipboard.writeText(text); }
  catch {
    const ta = el("textarea", { style: { position: "fixed", top: "0", opacity: "0" }, readonly: true });
    ta.value = text; document.body.append(ta); ta.select();
    try { document.execCommand("copy"); } catch {}
    ta.remove();
  }
  toast(done);
}

function buzz() { try { navigator.vibrate && navigator.vibrate(25); } catch {} }

function parseDate(s) { return new Date(s && !/[zZ]|[+-]\d\d:\d\d$/.test(s) ? s + "Z" : s); }
function ago(s) {
  if (!s) return "";
  const d = parseDate(s), sec = (Date.now() - d) / 1000;
  if (sec < 45) return "только что";
  if (sec < 3600) return `${Math.round(sec / 60)} мин назад`;
  if (sec < 86400) return `${Math.round(sec / 3600)} ч назад`;
  if (sec < 86400 * 6) return d.toLocaleDateString("ru-RU", { weekday: "short" }) + ", " + d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  return d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
}
function plural(n, one, few, many) {
  const a = n % 10, b = n % 100;
  if (a === 1 && b !== 11) return one;
  if (a >= 2 && a <= 4 && (b < 12 || b > 14)) return few;
  return many;
}
const answers = (n) => `${n} ${plural(n, "ответ", "ответа", "ответов")}`;

function hue(str) { let h = 7; for (const ch of str || "?") h = (h * 31 + ch.codePointAt(0)) % 360; return h; }
function initials(name) {
  const parts = String(name || "?").replace(/^@/, "").replace(/[_.\-|]+/g, " ").trim().split(/\s+/).filter(Boolean);
  const a = [...(parts[0] || "?")], b = parts[1] ? [...parts[1]] : a.slice(1);
  return ((a[0] || "?") + (b[0] || "")).toUpperCase();
}
function porthole(name, cls = "") {
  const p = el("span", { class: `porthole ${cls}`, "aria-hidden": "true" }, initials(name));
  p.style.setProperty("--h", hue(name));
  return p;
}

/* =================================================================== сцена: море и лайнер */
function wave(y, amp, len, cls) {
  let d = `M0 ${y} q ${len / 4} ${-amp} ${len / 2} 0`;
  for (let x = len / 2; x < 1600; x += len / 2) d += ` t ${len / 2} 0`;
  return `<path class="${cls}" d="${d} V600 H0 Z"/>`;
}
function foam(y, len) {
  let d = "";
  for (let x = 30; x < 1600; x += len) d += `M${x} ${y} q 14 -5 28 0 `;
  return `<path class="sc-foam" d="${d}"/>`;
}
function shipSVG() {
  let wins = "";
  for (let x = 26; x <= 194; x += 12) wins += `<circle class="win" cx="${x}" cy="67" r="2.4"/>`;
  for (let x = 34; x <= 184; x += 11) wins += `<rect class="win" x="${x}" y="48" width="6" height="4" rx="1"/>`;
  for (let x = 52; x <= 160; x += 11) wins += `<rect class="win" x="${x}" y="35" width="6" height="4" rx="1"/>`;
  return `<g class="ship-bob">
    <path class="funnel" d="M150 21 L155 3 H176 L172 21 Z"/><rect class="hull-2" x="155" y="3" width="21" height="5"/>
    <rect class="deck" x="68" y="20" width="80" height="13" rx="3"/>
    <rect class="hull" x="44" y="31" width="128" height="14" rx="3"/>
    <rect class="deck" x="26" y="44" width="170" height="15" rx="3"/>
    <path class="hull" d="M4 58 H218 L206 78 H18 Z"/><path class="hull-2" d="M18 78 H206 L196 92 H28 Z"/>
    ${wins}</g>`;
}
function sceneSVG({ sail = true, sunX = 610, shipX = 300 } = {}) {
  let stars = "";
  const pts = [[60, 40], [140, 90], [230, 30], [320, 70], [420, 24], [500, 96], [560, 50], [680, 36], [740, 100], [90, 150], [380, 140], [700, 160], [270, 180], [470, 190]];
  for (const [x, y] of pts) stars += `<circle cx="${x}" cy="${y}" r="${(x * y) % 3 ? 1.2 : 1.8}"/>`;
  const ship = sail
    ? `<g class="ship"><g transform="translate(0 243) scale(.72)">${shipSVG()}</g></g>`
    : `<g class="ship parked"><g transform="translate(${shipX} 236) scale(.8)">${shipSVG()}</g></g>`;
  return `<svg viewBox="0 0 800 500" preserveAspectRatio="xMidYMax slice" aria-hidden="true">
    <g class="sc-stars">${stars}</g>
    <circle class="sc-sun" cx="${sunX}" cy="246" r="46"/>
    <g class="sc-drift slow">${wave(306, 6, 200, "sc-w3")}</g>
    ${ship}
    <g class="sc-drift rev">${wave(338, 10, 160, "sc-w2")}${foam(352, 150)}</g>
    <g class="sc-drift">${wave(390, 14, 200, "sc-w1")}${foam(420, 190)}</g>
  </svg>`;
}
const voyage = (opts) => el("div", { class: "voyage" }, el("div", { class: "scene", svg: sceneSVG(opts) }));

/* =================================================================== разбор ответа продавца
   Только контакты: ссылки, @username, телефоны, почта. Цены и валюты не трогаем —
   покупатели и продавцы чата друг друга понимают сами. */
const TOKEN_RE = new RegExp([
  String.raw`(?<url>(?:https?:\/\/|www\.)[^\s<>"'«»]+|(?<![\w@.\/-])(?:t\.me|telegram\.me|wa\.me|vk\.com|vk\.cc|instagram\.com|avito\.ru|ozon\.ru|wildberries\.ru|wb\.ru)\/[^\s<>"'«»]+)`,
  String.raw`(?<email>[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,})`,
  String.raw`(?<phone>(?:\+\d|(?<![\d\w])8)[\d \u00a0\-()]{8,16}\d)`,
  String.raw`(?<user>(?<![\w@.\/])@[A-Za-z][A-Za-z0-9_]{3,31})`,
].join("|"), "giu");

const trimTail = (u) => u.replace(/[),.!?;:]+$/, "");
function safeHref(u) {
  const href = /^https?:\/\//i.test(u) ? u : "https://" + u;
  try { const x = new URL(href); return /^https?:$/.test(x.protocol) ? x.href : null; } catch { return null; }
}
const TG_RE = /^https:\/\/(?:t|telegram)\.me\/([A-Za-z][A-Za-z0-9_]{3,31})\/?$/i;
const WA_RE = /^https:\/\/wa\.me\/(\d{7,15})/i;

/** Телефон как написал продавец. Ничего не переводим в «+7»: для звонка берём цифры как есть. */
function parsePhone(raw) {
  const shown = raw.trim();
  const digits = shown.replace(/\D/g, "");
  if (digits.length < 10 || digits.length > 15) return null;
  const plus = shown.startsWith("+");
  const tel = (plus ? "+" : "") + digits;
  // WhatsApp нужен международный формат: +… или 8XXXXXXXXXX (код +7)
  const wa = plus ? digits : digits.length === 11 && digits[0] === "8" ? "7" + digits.slice(1) : null;
  return { shown, tel, wa, key: digits };
}

function parseReply(text, extraLinks) {
  const nodes = [];
  const found = { tg: new Map(), phone: new Map(), wa: new Map(), url: new Map(), email: new Map() };
  let last = 0;
  for (const m of text.matchAll(TOKEN_RE)) {
    const g = m.groups;
    let raw = m[0], node = null;
    if (g.url) {
      raw = trimTail(raw);
      const href = safeHref(raw);
      if (href) {
        const tg = href.match(TG_RE), wa = href.match(WA_RE);
        if (tg) found.tg.set(tg[1].toLowerCase(), tg[1]);
        else if (wa) found.wa.set(wa[1], { href, shown: "+" + wa[1] });
        else found.url.set(href, null);
        node = el("a", { href, target: "_blank", rel: "noopener nofollow ugc" }, raw);
      }
    } else if (g.email) {
      found.email.set(raw.toLowerCase(), raw);
      node = el("a", { href: "mailto:" + raw }, raw);
    } else if (g.phone) {
      const p = parsePhone(raw);
      if (p) { found.phone.set(p.key, p); node = el("a", { href: "tel:" + p.tel }, p.shown); raw = m[0]; }
    } else if (g.user) {
      const u = raw.slice(1);
      found.tg.set(u.toLowerCase(), u);
      node = el("a", { href: "https://t.me/" + u, target: "_blank", rel: "noopener" }, raw);
    }
    if (!node) continue;
    if (m.index > last) nodes.push(text.slice(last, m.index));
    nodes.push(node);
    if (raw.length < m[0].length) nodes.push(m[0].slice(raw.length));
    last = m.index + m[0].length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  for (const l of extraLinks || []) {
    const href = safeHref(l.url || "");
    if (!href || !l.text) continue;
    const i = nodes.findIndex((n) => typeof n === "string" && n.includes(l.text));
    if (i < 0) continue;
    const str = nodes[i], at = str.indexOf(l.text);
    nodes.splice(i, 1, str.slice(0, at), el("a", { href, target: "_blank", rel: "noopener nofollow ugc" }, l.text), str.slice(at + l.text.length));
  }
  for (const l of extraLinks || []) {
    const href = safeHref(l.url || "");
    if (!href) continue;
    const tg = href.match(TG_RE), wa = href.match(WA_RE);
    if (tg) found.tg.set(tg[1].toLowerCase(), tg[1]);
    else if (wa) found.wa.set(wa[1], { href, shown: "+" + wa[1] });
    else found.url.set(href, l.text || null);
  }
  return { nodes, found };
}

/** Все способы связи с продавцом — по порядку важности. */
function contactsOf(reply, found) {
  const list = [];
  const seenTg = new Set();
  if (reply.operator_username) {
    const u = reply.operator_username;
    seenTg.add(u.toLowerCase());
    list.push({ kind: "tg", title: "@" + u, sub: "Telegram продавца", href: `https://t.me/${u}`, copy: "@" + u, label: "Написать", ext: true });
  }
  for (const [k, u] of found.tg) if (!seenTg.has(k)) list.push({ kind: "tg", title: "@" + u, sub: "Telegram", href: `https://t.me/${u}`, copy: "@" + u, label: "Написать", ext: true });
  const waSeen = new Set();
  for (const p of found.phone.values()) {
    list.push({ kind: "ph", title: p.shown, sub: "Позвонить", href: "tel:" + p.tel, copy: p.tel, label: "Позвонить" });
    if (p.wa && !waSeen.has(p.wa)) { waSeen.add(p.wa); list.push({ kind: "wa", title: "WhatsApp", sub: p.shown, href: `https://wa.me/${p.wa}`, copy: p.tel, label: "WhatsApp", ext: true }); }
  }
  for (const [d, w] of found.wa) if (!waSeen.has(d)) list.push({ kind: "wa", title: "WhatsApp", sub: w.shown, href: w.href, copy: w.shown, label: "WhatsApp", ext: true });
  for (const [href, text] of found.url) {
    let host = href;
    try { host = new URL(href).hostname.replace(/^www\./, ""); } catch {}
    list.push({ kind: "link", title: text || host, sub: text ? host : "Ссылка", href, copy: href, label: "Открыть", ext: true });
  }
  for (const m of found.email.values()) list.push({ kind: "mail", title: m, sub: "Почта", href: "mailto:" + m, copy: m, label: "Почта" });
  return list;
}

/* =================================================================== шторка */
let openSheetClose = null;
function openSheet(build, onClose) {
  if (openSheetClose) openSheetClose(true);
  const sheet = el("div", { class: "sheet", role: "dialog", "aria-modal": "true" }, el("div", { class: "sheet-handle" }));
  const wrap = el("div", { class: "sheet-wrap" }, sheet);
  let closed = false;
  const close = (instant) => {
    if (closed) return;
    closed = true;
    document.removeEventListener("keydown", onKey);
    if (openSheetClose === close) openSheetClose = null;
    if (onClose) onClose();
    if (instant) { wrap.remove(); return; }
    wrap.classList.add("closing");
    setTimeout(() => wrap.remove(), 200);
  };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  wrap.addEventListener("click", (e) => { if (e.target === wrap) close(); });
  document.addEventListener("keydown", onKey);
  build(sheet, close);
  document.body.append(wrap);
  openSheetClose = close;
  const first = sheet.querySelector("a, button");
  if (first && desktop.matches) first.focus();
  return close;
}

function sheetTop(lead, title, sub) {
  return el("div", { class: "sheet-top" }, lead, el("div", {}, el("h3", {}, title), sub ? el("p", { class: "sheet-sub" }, sub) : null));
}

function askConfirm(title, text, okText) {
  return new Promise((resolve) => {
    let answered = false;
    openSheet((s, close) => {
      const done = (v) => { answered = true; resolve(v); close(); };
      s.append(
        sheetTop(null, title, text),
        el("div", { class: "sheet-btns" },
          el("button", { class: "btn", type: "button", onclick: () => done(false) }, "Отмена"),
          el("button", { class: "btn primary", type: "button", style: { background: "var(--danger)" }, onclick: () => done(true) }, okText)),
      );
    }, () => { if (!answered) resolve(false); });
  });
}

function contactRow(c, close) {
  const iconName = { tg: "tg", ph: "phone", wa: "wa", link: "link", mail: "mail" }[c.kind];
  return el("div", { class: "crow" },
    el("a", { class: "row", href: c.href, target: c.ext ? "_blank" : null, rel: c.ext ? "noopener nofollow" : null, onclick: () => setTimeout(() => close(), 150) },
      el("span", { class: `ri ${c.kind}` }, ic(iconName)),
      el("span", { class: "rt" }, el("b", {}, c.title), el("small", {}, c.sub))),
    el("button", { class: "cp", type: "button", "aria-label": "Скопировать", onclick: () => copy(c.copy) }, ic("copy")),
  );
}

/* =================================================================== ВХОД */
let authMode = "login";
function setAuthMode(mode) {
  authMode = mode;
  const reg = mode === "register";
  $(".seg").classList.toggle("reg", reg);
  $$(".seg button").forEach((b) => { b.classList.toggle("on", b.dataset.mode === mode); b.setAttribute("aria-selected", b.dataset.mode === mode); });
  $("#auth-title").textContent = reg ? "Добро пожаловать на борт" : "С возвращением на борт";
  $("#auth-sub").textContent = reg ? "Логин и пароль — и всё. Почта и подтверждения не нужны." : "Войдите, чтобы увидеть ответы продавцов.";
  $("#auth-btn").textContent = reg ? "Создать аккаунт" : "Войти";
  $("#reg-hint").hidden = !reg || !state.cfg.reg_cooldown_days;
  $("#auth-form [name=password]").autocomplete = reg ? "new-password" : "current-password";
  $("#auth-err").textContent = "";
  $$("#auth-form .field").forEach((f) => f.classList.remove("bad"));
}

function initAuth() {
  $("[data-scene]").innerHTML = sceneSVG({ sail: true });
  $$(".seg button").forEach((b) => b.addEventListener("click", () => setAuthMode(b.dataset.mode)));
  $$("[data-eye]").forEach((b) => b.addEventListener("click", () => {
    const inp = b.parentElement.querySelector("input");
    inp.type = inp.type === "password" ? "text" : "password";
    b.classList.toggle("on", inp.type === "text");
  }));

  $("#auth-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.currentTarget, err = $("#auth-err"), btn = f.querySelector("[type=submit]");
    const body = { login: f.login.value.trim(), password: f.password.value, website: f.website.value };
    $$(".field", f).forEach((x) => x.classList.remove("bad"));
    const bad = (input, msg) => { input.parentElement.classList.add("bad"); err.textContent = msg; input.focus(); };
    if (body.login.length < 3) return bad(f.login, "Введите логин — от 3 символов");
    if (authMode === "register" && !/^[A-Za-z0-9_.\-]{3,32}$/.test(body.login)) return bad(f.login, "Логин: латиница, цифры, точка, _ или -");
    if (body.password.length < 6) return bad(f.password, "Пароль — минимум 6 символов");
    btn.disabled = true; err.textContent = "";
    try {
      const r = await api(authMode === "register" ? "/api/register" : "/api/login", body);
      state.user = r.user;
      if (authMode === "register") toast("Аккаунт создан — добро пожаловать!");
      f.reset();
      $$("[data-eye]").forEach((b) => b.classList.remove("on"));
      showApp();
    } catch (ex) { err.textContent = ex.message; }
    finally { btn.disabled = false; }
  });

  $("#forgot-open").addEventListener("click", () => {
    $("#auth-main").hidden = true; $("#auth-reset").hidden = false;
    const login = $("#auth-form [name=login]").value.trim();
    if (login) $("#reset-form [name=login]").value = login;
    updateAdminLink();
  });
  $("#forgot-close").addEventListener("click", () => { $("#auth-main").hidden = false; $("#auth-reset").hidden = true; });
  $("#reset-form [name=login]").addEventListener("input", updateAdminLink);

  $("#reset-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = e.currentTarget, err = $("#reset-err"), btn = f.querySelector("[type=submit]");
    if (!f.login.value.trim() || !f.code.value.trim()) { err.textContent = "Введите логин и код от админа"; return; }
    if (f.password.value.length < 6) { err.textContent = "Новый пароль — минимум 6 символов"; return; }
    btn.disabled = true; err.textContent = "";
    try {
      const r = await api("/api/reset", { login: f.login.value.trim(), code: f.code.value.trim(), password: f.password.value });
      state.user = r.user; f.reset(); toast("Пароль изменён");
      $("#auth-main").hidden = false; $("#auth-reset").hidden = true;
      showApp();
    } catch (ex) { err.textContent = ex.message; }
    finally { btn.disabled = false; }
  });
}

function updateAdminLink() {
  const a = $("#admin-tg"), admin = state.cfg.admin_tg;
  if (!admin) { a.hidden = true; return; }
  const login = $("#reset-form [name=login]").value.trim();
  const text = `Здравствуйте! Забыл пароль на сайте ${state.cfg.brand}. Мой логин: ${login || "…"}`;
  a.href = `https://t.me/${encodeURIComponent(admin)}?text=${encodeURIComponent(text)}`;
  a.querySelector("span").textContent = `Написать @${admin}`;
  a.hidden = false;
}

function showAuth() {
  stopPolling();
  if (openSheetClose) openSheetClose(true);
  $("#app").hidden = true;
  $("#auth").hidden = false;
  setAuthMode(authMode);
  document.title = `${state.cfg.brand} — продавцы ответят сами`;
  scrollTo(0, 0);
}

/* =================================================================== ПРИЛОЖЕНИЕ */
function showApp() {
  $("#auth").hidden = true;
  $("#app").hidden = false;
  $("#me-login").textContent = state.user.login;
  const ava = $("#me-ava");
  ava.textContent = initials(state.user.login);
  ava.style.setProperty("--h", hue(state.user.login));
  state.loaded = false; state.items = []; state.totalReplies = -1;
  route();
  refreshList();
  startPolling();
}

function initApp() {
  const ask = $("#ask"), count = $("#ask-count"), send = $("#ask-btn");
  const autosize = () => { ask.style.height = "auto"; ask.style.height = Math.min(ask.scrollHeight, innerHeight * 0.4) + "px"; };
  const sync = () => {
    autosize();
    const n = ask.value.length;
    count.hidden = n < 400;
    count.textContent = `${n} / 500`;
    count.classList.toggle("warn", n > 470);
    send.disabled = ask.value.trim().length < 2;
    $("#ask-err").textContent = "";
  };
  ask.addEventListener("input", sync);
  ask.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!send.disabled) $("#ask-form").requestSubmit(); }
  });

  const chips = $("#examples");
  for (const x of EXAMPLES) chips.append(el("button", {
    type: "button", class: "chip",
    onclick: () => { ask.value = x; sync(); ask.focus(); ask.setSelectionRange(x.length, x.length); },
  }, x));

  let pi = 0;
  setInterval(() => {
    if (document.activeElement === ask || ask.value) return;
    pi = (pi + 1) % EXAMPLES.length;
    ask.placeholder = "Например: " + EXAMPLES[pi].toLowerCase();
  }, 3200);

  $("#ask-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = ask.value.trim();
    if (text.length < 2 || send.classList.contains("busy")) return;
    send.classList.add("busy"); send.disabled = true;
    try {
      const r = await api("/api/requests", { text });
      ask.value = ""; sync(); ask.blur();
      toast("Запрос отправлен продавцам");
      await refreshList();
      location.hash = `#r-${r.id}`;
    } catch (ex) { $("#ask-err").textContent = ex.message; send.disabled = false; }
    finally { send.classList.remove("busy"); }
  });

  $("#me-btn").addEventListener("click", () => openSheet((s, close) => {
    const cur = getTheme();
    const pick = el("div", { class: "theme-pick", role: "radiogroup", "aria-label": "Оформление" },
      ...[["auto", "Авто", "auto"], ["light", "Светлая", "sun"], ["dark", "Тёмная", "moon"]].map(([v, t, icon]) =>
        el("button", { type: "button", role: "radio", "data-v": v, class: v === cur ? "on" : "", "aria-checked": String(v === cur),
          onclick: () => {
            setTheme(v, true);
            for (const b of pick.children) { const on = b.dataset.v === v; b.classList.toggle("on", on); b.setAttribute("aria-checked", String(on)); }
          } }, ic(icon), t)));
    s.append(
      sheetTop(porthole(state.user.login), state.user.login, `На борту с ${parseDate(state.user.created_at).toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" })}`),
      el("p", { class: "pick-label" }, "Оформление"),
      pick,
      el("div", { class: "rows" },
        el("button", { class: "row danger", type: "button", onclick: async () => {
          close();
          await api("/api/logout", {}).catch(() => {});
          state.user = null; state.items = []; state.current = null; state.currentId = null;
          history.replaceState(null, "", location.pathname + location.search);
          showAuth();
        } }, el("span", { class: "ri dn" }, ic("logout")), el("span", { class: "rt" }, el("b", {}, "Выйти из аккаунта"))),
      ),
    );
  }));

  addEventListener("hashchange", route);
  addEventListener("scroll", () => $("#app").classList.toggle("scrolled", scrollY > 6), { passive: true });
  desktop.addEventListener("change", () => { renderList(); renderPane(); });

  const lb = $("#lightbox");
  lb.addEventListener("click", () => { lb.hidden = true; });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") lb.hidden = true; });
}

function route() {
  const m = location.hash.match(/^#r-(\d+)$/);
  const id = m ? Number(m[1]) : null;
  const app = $("#app");
  if (openSheetClose) openSheetClose(true);
  if (id !== state.currentId) {
    const wasHome = !state.currentId;
    if (wasHome && id) state.homeScroll = scrollY;
    state.currentId = id;
    state.current = null;
    state.baseline = 0;
    app.dataset.view = id ? "thread" : "home";
    renderList();
    renderPane();
    if (!desktop.matches) {
      if (id) scrollTo(0, 0);
      else requestAnimationFrame(() => scrollTo(0, state.homeScroll));
    }
  } else {
    app.dataset.view = id ? "thread" : "home";
    renderList();
    renderPane();
  }
  if (id) loadThread(true);
}

async function refreshList() {
  try {
    const r = await api("/api/requests");
    state.items = r.items;
    state.loaded = true;
    const total = r.items.reduce((s, x) => s + (x.replies || 0), 0);
    if (state.totalReplies >= 0 && total > state.totalReplies) { buzz(); if (!state.currentId || desktop.matches) toast("Пришёл новый ответ продавца"); }
    state.totalReplies = total;
  } catch (ex) { if (ex.status === 401) return; if (!state.loaded) { state.loaded = true; } }
  renderList();
  updateTitle();
}

async function loadThread(first = false) {
  const id = state.currentId;
  if (!id) return;
  try {
    const r = await api(`/api/requests/${id}?seen=1`);
    if (id !== state.currentId) return;
    if (first || !state.current) state.baseline = r.seen_reply_id;
    const changed = JSON.stringify(r) !== JSON.stringify(state.current);
    state.current = r;
    if (changed) renderPane();
    const it = state.items.find((x) => x.id === id);
    if (it && it.unread) { it.unread = 0; renderList(); updateTitle(); }
  } catch (ex) {
    if (ex.status === 404) { toast("Запрос не найден"); location.hash = ""; }
  }
}

function updateTitle() {
  const n = state.items.reduce((s, x) => s + (x.unread || 0), 0);
  document.title = (n ? `(${n}) ` : "") + state.cfg.brand;
}

/* ------------------------------------------------------------- список */
function statusOf(r) {
  if (r.status === "closed") return { cls: "closed", text: "Закрыт" };
  if (r.replies > 0) return { cls: "has", text: answers(r.replies) };
  if (r.status === "pending") return { cls: "pending", text: "Отправляем" };
  if (r.status === "failed") return { cls: "failed", text: "Не доставлен" };
  return { cls: "sent", text: "Ждём ответы" };
}

function renderList() {
  const box = $("#list");
  box.replaceChildren();
  $("#list-count").textContent = state.items.length || "";
  if (!state.loaded) { box.append(el("div", { class: "sk" }), el("div", { class: "sk" })); return; }
  if (!state.items.length) {
    box.append(el("div", { class: "list-empty" },
      voyage({ sail: false, shipX: 290, sunX: 560 }),
      el("b", {}, "Пока ни одного запроса"),
      "Напишите выше, что нужно найти — продавцы чата ответят сюда."));
    return;
  }
  for (const r of state.items) {
    const st = statusOf(r);
    box.append(el("button", {
      type: "button",
      class: "req" + (r.id === state.currentId ? " on" : "") + (r.status === "closed" ? " closed" : ""),
      onclick: () => { location.hash = `#r-${r.id}`; },
    },
      el("span", { class: "req-main" },
        el("span", { class: "req-text" }, r.text),
        el("span", { class: "req-meta" }, el("span", { class: `status ${st.cls}` }, st.text), "·", ago(r.last_reply_at || r.created_at))),
      el("span", { class: "req-side" }, r.unread ? el("span", { class: "badge", "aria-label": "новых ответов" }, `+${r.unread}`) : null, ic("chev")),
    ));
  }
}

/* ------------------------------------------------------------- экран запроса */
function renderPane() {
  const pane = $("#pane");
  pane.replaceChildren();
  if (!state.currentId) { pane.append(welcome()); return; }
  const r = state.current;
  const item = state.items.find((x) => x.id === state.currentId);
  const text = r ? r.text : item ? item.text : "";

  const menu = () => requestMenu(r);
  pane.append(el("div", { class: "pbar" },
    el("button", { class: "icon-btn ghost back", type: "button", "aria-label": "Назад к запросам", onclick: () => { location.hash = ""; } }, ic("back")),
    el("div", { class: "pbar-title" }, text),
    el("button", { class: "icon-btn ghost", type: "button", "aria-label": "Действия с запросом", onclick: menu, disabled: !r }, ic("more")),
  ));

  if (!r) {
    pane.append(el("div", { class: "sk", style: { height: "170px", margin: "6px 0 18px", borderRadius: "24px" } }), el("div", { class: "sk", style: { height: "190px" } }));
    return;
  }

  const tk = r.status === "closed" ? { cls: "closed", text: "Закрыт" }
    : r.status === "pending" ? { cls: "pending", text: "Отправляем" }
      : r.status === "failed" ? { cls: "failed", text: "Не доставлен" }
        : { cls: "sent", text: "Принимает ответы" };
  pane.append(el("div", { class: "ticket-wrap" }, el("div", { class: "ticket" },
    el("div", { class: "tk-head" },
      el("span", { class: "tk-no" }, `ЗАПРОС № ${r.id}`),
      el("span", { class: `status ${tk.cls}` }, tk.text),
      el("button", { class: "icon-btn ghost tk-more", type: "button", "aria-label": "Действия с запросом", onclick: menu }, ic("more"))),
    el("p", { class: "tk-text" }, r.text),
    el("div", { class: "tk-foot" },
      el("span", {}, r.status === "pending" ? "Отправляем продавцам…" : `Отправлен ${ago(r.created_at)}`),
      r.replies.length ? el("span", {}, el("b", {}, r.replies.length), " ", plural(r.replies.length, "ответ", "ответа", "ответов")) : el("span", {}, "ответов пока нет")),
  )));

  if (!r.replies.length) { pane.append(waiting(r)); return; }

  const offers = el("div", { class: "offers" },
    el("div", { class: "offers-head" }, el("h3", {}, "Ответы продавцов"), el("span", {}, "новые сверху")));
  [...r.replies].sort((a, b) => b.id - a.id).forEach((x, i) => offers.append(offerCard(x, x.id > state.baseline, i)));
  if (r.status !== "closed") offers.append(el("p", { class: "muted", style: { textAlign: "center", fontSize: "14px", fontWeight: "600", padding: "6px 0 4px" } }, "Новые ответы появятся здесь автоматически"));
  pane.append(offers);
}

function requestMenu(r) {
  if (!r) return;
  openSheet((s, close) => {
    const rows = el("div", { class: "rows" },
      el("button", { class: "row", type: "button", onclick: () => { close(); repeatRequest(r.text); } },
        el("span", { class: "ri" }, ic("repeat")), el("span", { class: "rt" }, el("b", {}, "Отправить ещё раз"), el("small", {}, "Текст подставится в поле запроса"))),
      el("button", { class: "row", type: "button", onclick: () => { close(); copy(r.text, "Текст запроса скопирован"); } },
        el("span", { class: "ri" }, ic("copy")), el("span", { class: "rt" }, el("b", {}, "Скопировать текст"))),
    );
    if (r.status !== "closed") rows.append(el("div", { class: "sep" }), el("button", { class: "row danger", type: "button", onclick: () => { close(); closeRequest(r.id); } },
      el("span", { class: "ri dn" }, ic("close")), el("span", { class: "rt" }, el("b", {}, "Закрыть запрос"), el("small", {}, "Новые ответы больше не придут"))));
    s.append(sheetTop(null, r.text, `Запрос № ${r.id} · ${ago(r.created_at)}`), rows);
  });
}

function welcome() {
  const has = state.items.length > 0;
  return el("div", { class: "welcome" },
    voyage({ sail: true, sunX: 620 }),
    el("h3", {}, has ? "Выберите запрос слева" : "Напишите, что ищете"),
    el("p", {}, has
      ? "Ответы продавцов приходят в карточку запроса. Контакты кликабельны: Telegram, звонок, WhatsApp, ссылки."
      : "Запрос сразу уходит в чат продавцов «" + state.cfg.brand + "». Каждый ответ придёт отдельной карточкой — в один тап пишете продавцу."),
  );
}

function waiting(r) {
  const closed = r.status === "closed", failed = r.status === "failed";
  return el("div", { class: "wait" },
    voyage({ sail: false, shipX: 300, sunX: 560 }),
    el("h4", {}, closed ? "Запрос закрыт" : failed ? "Не удалось отправить" : r.status === "pending" ? "Отправляем продавцам…" : "Запрос у продавцов"),
    el("p", {}, closed ? "Ответов не пришло. Можно переформулировать и отправить снова — через меню «⋯»."
      : failed ? "Сервис продавцов временно недоступен. Попробуйте отправить ещё раз чуть позже."
        : "Ответы появятся здесь сами — обновлять страницу не нужно."),
  );
}

function offerCard(x, fresh, i) {
  const name = x.operator_name || (x.operator_username ? "@" + x.operator_username : "Продавец");
  const sub = [x.operator_name && x.operator_username ? "@" + x.operator_username : null, ago(x.created_at), x.edited_at ? "изменено" : null].filter(Boolean).join(" · ");
  let links = [];
  try { links = JSON.parse(x.links || "[]"); } catch {}
  const { nodes, found } = parseReply(x.text || "", links);
  const contacts = contactsOf(x, found);

  const openAll = () => openSheet((s, close) => {
    s.append(sheetTop(porthole(x.operator_username || name), name, contacts.length ? "Как связаться с продавцом" : "Контактов в ответе нет"));
    const rows = el("div", { class: "rows" }, contacts.map((c) => contactRow(c, close)));
    if (x.text) rows.append(contacts.length ? el("div", { class: "sep" }) : null,
      el("button", { class: "row", type: "button", onclick: () => { copy(x.text, "Ответ скопирован"); close(); } },
        el("span", { class: "ri" }, ic("text")), el("span", { class: "rt" }, el("b", {}, "Скопировать весь ответ"))));
    s.append(rows);
  });

  const actions = el("div", { class: "of-actions" });
  const primary = contacts[0];
  if (primary) {
    const iconName = { tg: "tg", ph: "phone", wa: "wa", link: "link", mail: "mail" }[primary.kind];
    actions.append(el("a", {
      class: "btn main " + (primary.kind === "tg" ? "tg" : "primary"),
      href: primary.href, target: primary.ext ? "_blank" : null, rel: primary.ext ? "noopener nofollow" : null,
    }, ic(iconName), el("span", {}, primary.kind === "tg" && primary.sub !== "Telegram продавца" ? `Написать ${primary.title}` : primary.label)));
    const phone = contacts.find((c) => c.kind === "ph");
    const wa = contacts.find((c) => c.kind === "wa");
    if (phone && phone !== primary) actions.append(el("a", { class: "icon-btn call", href: phone.href, "aria-label": "Позвонить " + phone.title }, ic("phone")));
    if (wa && wa !== primary) actions.append(el("a", { class: "icon-btn wa", href: wa.href, target: "_blank", rel: "noopener nofollow", "aria-label": "WhatsApp" }, ic("wa")));
    actions.append(el("button", { class: "icon-btn", type: "button", "aria-label": "Все контакты и копирование", onclick: openAll }, ic("more")));
    if (actions.querySelectorAll(".icon-btn").length > 1) actions.classList.add("many");
  } else if (x.text) {
    actions.append(el("button", { class: "btn main", type: "button", onclick: () => copy(x.text, "Ответ скопирован") }, ic("copy"), el("span", {}, "Скопировать ответ")));
  }

  const photo = x.media ? el("img", {
    class: "of-photo", src: `/media/${x.media}`, alt: "Фото от продавца", loading: "lazy",
    onclick: () => { const lb = $("#lightbox"); lb.querySelector("img").src = `/media/${x.media}`; lb.hidden = false; },
  }) : null;

  const card = el("article", { class: "offer" + (fresh ? " new" : "") },
    el("div", { class: "of-head" },
      porthole(x.operator_username || name),
      el("div", { class: "of-who" }, el("div", { class: "of-name" }, name), el("div", { class: "of-sub" }, sub))),
    x.text ? el("div", { class: "of-body" }, nodes) : null,
    photo,
    actions.childNodes.length ? actions : null,
  );
  card.style.animationDelay = `${Math.min(i, 6) * 45}ms`;
  return card;
}

function repeatRequest(text) {
  location.hash = "";
  const ask = $("#ask");
  ask.value = text;
  ask.dispatchEvent(new Event("input"));
  setTimeout(() => { scrollTo({ top: 0, behavior: "smooth" }); ask.focus(); }, 60);
}

async function closeRequest(id) {
  if (!(await askConfirm("Закрыть запрос?", "Продавцы больше не смогут прислать по нему ответы. Уже пришедшие останутся.", "Закрыть"))) return;
  try {
    await api(`/api/requests/${id}/close`, {});
    toast("Запрос закрыт");
    await Promise.all([refreshList(), loadThread()]);
  } catch (ex) { toast(ex.message); }
}

/* ------------------------------------------------------------- тема */
const THEME_KEY = "kruiz-theme";
function getTheme() { try { const t = localStorage.getItem(THEME_KEY); return t === "light" || t === "dark" ? t : "auto"; } catch { return "auto"; } }
let themeTimer = null;
function setTheme(t, animate) {
  const root = document.documentElement;
  if (animate) { root.classList.add("theme-anim"); clearTimeout(themeTimer); themeTimer = setTimeout(() => root.classList.remove("theme-anim"), 700); }
  if (t === "light" || t === "dark") root.dataset.theme = t; else delete root.dataset.theme;
  try { if (t === "auto") localStorage.removeItem(THEME_KEY); else localStorage.setItem(THEME_KEY, t); } catch {}
  for (const m of document.querySelectorAll('meta[name="theme-color"]')) {
    if (!m.dataset.orig) m.dataset.orig = m.content;
    m.content = t === "dark" ? "#061325" : t === "light" ? "#eaf4ff" : m.dataset.orig;
  }
}

/* ------------------------------------------------------------- опрос */
let pollTimer = null, tick = 0;
function startPolling() {
  stopPolling();
  pollTimer = setInterval(() => {
    tick++;
    if (document.hidden) { if (tick % 5 === 0) refreshList(); return; }
    if (state.currentId) loadThread();
    if (tick % 2 === 0) refreshList();
  }, 3000);
}
function stopPolling() { clearInterval(pollTimer); pollTimer = null; }
document.addEventListener("visibilitychange", () => { if (!document.hidden && state.user) { refreshList(); loadThread(); } });

/* ------------------------------------------------------------- старт */
(async function boot() {
  setTheme(getTheme(), false);
  initAuth();
  initApp();
  try { state.cfg = { ...state.cfg, ...(await api("/api/config")) }; } catch {}
  $$("[data-brand]").forEach((x) => { x.textContent = state.cfg.brand; });
  $$("[data-cooldown]").forEach((x) => { x.textContent = state.cfg.reg_cooldown_days; });
  try { state.user = (await api("/api/me")).user; } catch { state.user = null; }
  if (state.user) showApp(); else showAuth();
  $("#boot").classList.add("off");
  setTimeout(() => $("#boot")?.remove(), 400);
})();
}
