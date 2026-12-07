"use strict";

/* ===================================================================
   Express web — покупатель пишет запрос, продавцы отвечают из чата.
   Без фреймворков: маленький рендер на DOM + опрос API раз в 3 сек.
   =================================================================== */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "html") node.innerHTML = v; // только для статичных иконок
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "style" && typeof v === "object") Object.assign(node.style, v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) if (c != null && c !== false) node.append(c.nodeType ? c : String(c));
  return node;
}

const ICON = {
  phone: '<svg viewBox="0 0 24 24"><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z"/></svg>',
  copy: '<svg viewBox="0 0 24 24"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>',
  link: '<svg viewBox="0 0 24 24"><path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/></svg>',
  mail: '<svg viewBox="0 0 24 24"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="m22 7-10 6L2 7"/></svg>',
  wa: '<svg viewBox="0 0 24 24"><path d="M3 21l1.7-5A8.5 8.5 0 1 1 8 19.3z"/><path d="M9 9.5c0 3 2.5 5.5 5.5 5.5l1-1.6-2-1-1 .8a4 4 0 0 1-2.2-2.2l.8-1-1-2z"/></svg>',
  back: '<svg viewBox="0 0 24 24"><path d="M15 18l-6-6 6-6"/></svg>',
  search: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/></svg>',
  close: '<svg viewBox="0 0 24 24"><path d="M18 6 6 18M6 6l12 12"/></svg>',
  copyAll: '<svg viewBox="0 0 24 24"><path d="M8 4H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2h-2"/><rect x="8" y="2" width="8" height="4" rx="1"/></svg>',
};
const tgIcon = () => el("i", { class: "ic-tg" });
const icon = (name) => el("span", { html: ICON[name], style: { display: "contents" } });

const EXAMPLES = [
  "Клеш под рост 188",
  "AirPods Pro 2 оригинал",
  "Кроссовки NB 990 · 44 размер",
  "PS5 slim с дисководом",
  "Пуховик TNF 700 · M",
];

const state = {
  cfg: { brand: "Express", admin_tg: "", reg_cooldown_days: 7 },
  user: null,
  items: [],
  currentId: null,
  current: null,
  baseline: 0, // id последнего просмотренного ответа на момент открытия — новее подсвечиваем
  sort: "new",
  loadingList: true,
};

/* ------------------------------------------------------------- API */
class ApiError extends Error { constructor(msg, status) { super(msg); this.status = status; } }

async function api(path, body) {
  const opts = { headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" };
  if (body !== undefined) {
    opts.method = "POST";
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let res;
  try { res = await fetch(path, opts); } catch { throw new ApiError("Нет соединения с сервером", 0); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && state.user && !path.startsWith("/api/login")) { state.user = null; showAuth(); }
    throw new ApiError(data.error || "Что-то пошло не так", res.status);
  }
  return data;
}

/* ------------------------------------------------------- utilities */
function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.add("on");
  clearTimeout(toast.t);
  toast.t = setTimeout(() => t.classList.remove("on"), 1600);
}

async function copy(text, label = "Скопировано") {
  try { await navigator.clipboard.writeText(text); }
  catch {
    const ta = el("textarea", { style: { position: "fixed", opacity: 0 } }, text);
    document.body.append(ta); ta.select(); document.execCommand("copy"); ta.remove();
  }
  toast(label);
}

function parseDate(iso) { return new Date(iso && !/[zZ]|[+-]\d\d:\d\d$/.test(iso) ? iso + "Z" : iso); }

function ago(iso) {
  if (!iso) return "";
  const d = parseDate(iso), s = (Date.now() - d) / 1000;
  if (s < 45) return "только что";
  if (s < 3600) return `${Math.round(s / 60)} мин назад`;
  if (s < 86400) return `${Math.round(s / 3600)} ч назад`;
  if (s < 86400 * 6) return d.toLocaleDateString("ru-RU", { weekday: "short" }) + ", " + d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  return d.toLocaleDateString("ru-RU", { day: "numeric", month: "short" });
}

function plural(n, one, few, many) {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
  return many;
}

function hue(str) { let h = 0; for (const ch of str || "?") h = (h * 31 + ch.charCodeAt(0)) % 360; return h; }
function initials(name) {
  const parts = String(name || "?").replace(/^@/, "").replace(/[_.-]+/g, " ").trim().split(/\s+/);
  return ((parts[0] || "?")[0] + (parts[1] ? parts[1][0] : (parts[0] || "").slice(1, 2))).toUpperCase();
}
function avatar(name, cls = "") { const a = el("div", { class: `ava ${cls}` }, initials(name)); a.style.setProperty("--h", hue(name)); return a; }

/* ===================================================================
   Разбор ответа продавца: телефоны, @username, ссылки, почта, цены
   =================================================================== */
const TOKEN_RE = new RegExp(
  [
    String.raw`(?<url>(?:https?:\/\/|www\.)[^\s<>"'«»]+|\b(?:t\.me|telegram\.me|wa\.me|vk\.com|instagram\.com|avito\.ru)\/[^\s<>"'«»]+)`,
    String.raw`(?<email>[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[a-z]{2,})`,
    String.raw`(?<phone>(?:\+\d|(?<![\d\w])8)[\d \u00a0\-()]{8,16}\d)`,
    String.raw`(?<user>(?<![\w@.\/])@[A-Za-z][A-Za-z0-9_]{3,31})`,
    String.raw`(?<price>(?:от\s)?(?:\d{1,3}(?:[ \u00a0.]\d{3})+|\d+)(?:[.,]\d{1,2})?\s?(?:₽|руб(?:лей|ля|\.)?|р\.?(?![a-zа-яё])|rub|т\.?\s?р\.?|тыс\.?|к(?![a-zа-яё])|k(?![a-z])|\$|usd|€|eur|byn|грн|₸|тг(?![a-zа-яё]))|\$\s?\d[\d ,.]*\d|\$\s?\d)`,
  ].join("|"),
  "giu",
);

function trimUrl(u) { return u.replace(/[),.!?;:]+$/, ""); }

function normPhone(raw) {
  let d = raw.replace(/\D/g, "");
  if (d.length < 10 || d.length > 15) return null;
  if (raw.trim().startsWith("8")) { if (d.length !== 11) return null; d = "7" + d.slice(1); }
  const pretty = d.length === 11 && d[0] === "7"
    ? `+7 ${d.slice(1, 4)} ${d.slice(4, 7)}-${d.slice(7, 9)}-${d.slice(9)}`
    : "+" + d;
  return { digits: d, tel: "+" + d, pretty };
}

function priceValue(raw) {
  const s = raw.toLowerCase();
  const m = s.match(/\d[\d \u00a0.,]*/);
  if (!m) return null;
  let num = m[0].trim().replace(/[ \u00a0]/g, "");
  num = /[.,]\d{1,2}$/.test(num) ? num.replace(/[.,](?=\d{3})/g, "").replace(",", ".") : num.replace(/[.,]/g, "");
  let v = parseFloat(num);
  if (!isFinite(v)) return null;
  if (/(к|k|тыс|т\.?\s?р)/.test(s.slice(m.index + m[0].length))) v *= 1000;
  return v;
}

function safeHref(u) {
  let href = /^https?:\/\//i.test(u) ? u : "https://" + u;
  try { const x = new URL(href); return /^https?:$/.test(x.protocol) ? x.href : null; } catch { return null; }
}

/** Разбирает текст ответа -> { nodes: [...] для тела, contacts, price } */
function parseReply(text, extraLinks = []) {
  const nodes = [];
  const contacts = { tg: new Map(), phone: new Map(), url: new Map(), email: new Set() };
  let price = null, last = 0;

  for (const m of text.matchAll(TOKEN_RE)) {
    const g = m.groups;
    let raw = m[0], node = null;
    if (g.url) {
      raw = trimUrl(raw);
      const href = safeHref(raw);
      if (href) {
        const tgm = href.match(/^https:\/\/(?:t|telegram)\.me\/([A-Za-z][A-Za-z0-9_]{3,31})\/?$/i);
        if (tgm) contacts.tg.set(tgm[1].toLowerCase(), tgm[1]);
        else contacts.url.set(href, href);
        node = el("a", { href, target: "_blank", rel: "noopener nofollow ugc" }, raw);
      }
    } else if (g.email) {
      contacts.email.add(raw);
      node = el("a", { href: "mailto:" + raw }, raw);
    } else if (g.phone) {
      const p = normPhone(raw);
      if (p) { contacts.phone.set(p.digits, p); node = el("a", { href: "tel:" + p.tel }, raw.trim()); }
    } else if (g.user) {
      const u = raw.slice(1);
      contacts.tg.set(u.toLowerCase(), u);
      node = el("a", { href: "https://t.me/" + u, target: "_blank", rel: "noopener" }, raw);
    } else if (g.price) {
      const v = priceValue(raw);
      if (v != null && price == null) price = { value: v, label: raw.replace(/^от\s/, "").trim() };
      node = el("span", { class: "price" }, raw);
    }
    if (!node) continue;
    if (m.index > last) nodes.push(text.slice(last, m.index));
    nodes.push(node);
    if (raw.length < m[0].length) nodes.push(m[0].slice(raw.length)); // хвостовая пунктуация у ссылки
    last = m.index + m[0].length;
  }
  if (last < text.length) nodes.push(text.slice(last));

  for (const l of extraLinks) {
    const href = safeHref(l.url || "");
    if (!href) continue;
    const tgm = href.match(/^https:\/\/(?:t|telegram)\.me\/([A-Za-z][A-Za-z0-9_]{3,31})\/?$/i);
    if (tgm) contacts.tg.set(tgm[1].toLowerCase(), tgm[1]);
    else contacts.url.set(href, l.text || href);
  }
  return { nodes, contacts, price };
}

/* ===================================================================
   AUTH
   =================================================================== */
let authMode = "login";

function setAuthMode(mode) {
  authMode = mode;
  const reg = mode === "register";
  $(".seg").classList.toggle("reg", reg);
  $$(".seg button").forEach((b) => b.classList.toggle("on", b.dataset.mode === mode));
  $("#auth-title").textContent = reg ? "Создать аккаунт" : "С возвращением";
  $("#auth-sub").textContent = reg ? "Логин и пароль — и всё. Займёт 10 секунд." : "Войдите, чтобы увидеть ответы продавцов.";
  $("#auth-btn").textContent = reg ? "Зарегистрироваться" : "Войти";
  $("#reg-hint").hidden = !reg || !state.cfg.reg_cooldown_days;
  $("#auth-form [name=password]").autocomplete = reg ? "new-password" : "current-password";
  $("#auth-err").textContent = "";
  $$("#auth-form .field").forEach((f) => f.classList.remove("bad"));
}

function initAuth() {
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
    if (body.login.length < 3) { f.login.parentElement.classList.add("bad"); err.textContent = "Введите логин"; return; }
    if (authMode === "register" && !/^[A-Za-z0-9_.\-]{3,32}$/.test(body.login)) {
      f.login.parentElement.classList.add("bad"); err.textContent = "Логин: латиница, цифры, точка, _ или - (3–32 символа)"; return;
    }
    if (body.password.length < 6) { f.password.parentElement.classList.add("bad"); err.textContent = "Пароль — минимум 6 символов"; return; }
    btn.disabled = true; err.textContent = "";
    try {
      const r = await api(authMode === "register" ? "/api/register" : "/api/login", body);
      state.user = r.user;
      if (authMode === "register") toast("Аккаунт создан 🎉");
      f.reset();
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
  $("#app").hidden = true;
  $("#auth").hidden = false;
  setAuthMode(authMode);
  document.title = `${state.cfg.brand} — продавцы ответят сами`;
}

/* ===================================================================
   APP
   =================================================================== */
function showApp() {
  $("#auth").hidden = true;
  $("#app").hidden = false;
  $("#me-login").textContent = state.user.login;
  const ava = $("#me-ava"); ava.textContent = initials(state.user.login); ava.style.setProperty("--h", hue(state.user.login));
  state.loadingList = true;
  renderList();
  route();
  refreshList();
  startPolling();
  if (!state.currentId && innerWidth > 960) setTimeout(() => $("#ask").focus(), 50);
}

function initApp() {
  const ask = $("#ask"), count = $("#ask-count");
  const autosize = () => { ask.style.height = "auto"; ask.style.height = Math.min(ask.scrollHeight, 220) + "px"; };
  ask.addEventListener("input", () => {
    autosize();
    count.textContent = `${ask.value.length} / 500`;
    count.classList.toggle("warn", ask.value.length > 450);
    $("#ask-err").textContent = "";
  });
  ask.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#ask-form").requestSubmit(); }
  });

  const chips = $("#examples");
  EXAMPLES.slice(0, 4).forEach((x) => chips.append(el("button", {
    type: "button", class: "chip",
    onclick: () => { ask.value = x; ask.dispatchEvent(new Event("input")); ask.focus(); },
  }, x)));

  // плейсхолдер сам перебирает примеры
  let pi = 0;
  setInterval(() => {
    if (document.activeElement === ask || ask.value) return;
    pi = (pi + 1) % EXAMPLES.length;
    ask.placeholder = "Например: " + EXAMPLES[pi].toLowerCase();
  }, 3200);

  $("#ask-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = ask.value.trim(), btn = $("#ask-btn");
    if (text.length < 2) { $("#ask-err").textContent = "Напишите, что ищете"; ask.focus(); return; }
    btn.disabled = true;
    try {
      const r = await api("/api/requests", { text });
      ask.value = ""; ask.dispatchEvent(new Event("input"));
      toast("Запрос отправлен продавцам ⚡");
      await refreshList();
      location.hash = `#r-${r.id}`;
    } catch (ex) { $("#ask-err").textContent = ex.message; }
    finally { btn.disabled = false; }
  });

  $("#logout").addEventListener("click", async () => {
    await api("/api/logout", {}).catch(() => {});
    state.user = null; state.items = []; state.current = null; state.currentId = null;
    history.replaceState(null, "", "/");
    showAuth();
  });

  window.addEventListener("hashchange", route);

  const lb = $("#lightbox");
  lb.addEventListener("click", () => { lb.hidden = true; });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") lb.hidden = true; });
}

function route() {
  const m = location.hash.match(/^#r-(\d+)$/);
  const id = m ? Number(m[1]) : null;
  if (id !== state.currentId) {
    state.currentId = id;
    state.current = null;
    state.baseline = 0;
    state.sort = "new";
  }
  $("#app").classList.toggle("in-thread", !!id);
  renderList();
  renderThread();
  if (id) loadThread(true);
}

async function refreshList() {
  try {
    const r = await api("/api/requests");
    state.items = r.items;
  } catch (ex) { if (ex.status === 401) return; }
  state.loadingList = false;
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
    if (changed) renderThread();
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

/* ------------------------------------------------------- list pane */
function statusOf(r) {
  if (r.status === "closed") return { cls: "closed", text: "Закрыт" };
  if (r.replies > 0) return { cls: "has", text: `${r.replies} ${plural(r.replies, "ответ", "ответа", "ответов")}` };
  if (r.status === "pending") return { cls: "pending", text: "В очереди" };
  if (r.status === "failed") return { cls: "failed", text: "Не доставлен" };
  return { cls: "sent", text: "Ищем продавцов" };
}

function renderList() {
  const box = $("#list");
  box.replaceChildren();
  $("#list-count").textContent = state.items.length ? state.items.length : "";
  if (state.loadingList && !state.items.length) {
    box.append(el("div", { class: "sk" }), el("div", { class: "sk" }), el("div", { class: "sk" }));
    return;
  }
  if (!state.items.length) {
    box.append(el("div", { class: "list-empty" }, "Пока пусто.", el("br"), "Напишите первый запрос выше ↑"));
    return;
  }
  for (const r of state.items) {
    const st = statusOf(r);
    box.append(el("button", {
      class: "req" + (r.id === state.currentId ? " on" : ""),
      onclick: () => { location.hash = `#r-${r.id}`; },
    },
      el("div", { class: "req-text" }, r.text),
      el("div", { class: "req-meta" },
        el("span", { class: `status ${st.cls}` }, st.text),
        el("span", {}, "·"),
        el("span", {}, ago(r.last_reply_at || r.created_at)),
        r.unread ? el("span", { class: "badge" }, `+${r.unread}`) : null,
      ),
    ));
  }
}

/* ----------------------------------------------------- thread pane */
function renderThread() {
  const box = $("#thread");
  box.replaceChildren();
  if (!state.currentId) { box.append(welcome()); return; }
  const r = state.current;
  if (!r) {
    box.append(el("div", { class: "th-head" }, el("div", { class: "sk", style: { height: "34px", width: "60%" } })),
      el("div", { class: "offers" }, el("div", { class: "sk", style: { height: "150px" } }), el("div", { class: "sk", style: { height: "150px" } })));
    return;
  }

  const parsed = r.replies.map((x) => ({ ...x, p: parseReply(x.text || "", JSON.parse(x.links || "[]")) }));
  const priced = parsed.filter((x) => x.p.price);
  const bestId = priced.length >= 2 ? priced.reduce((a, b) => (b.p.price.value < a.p.price.value ? b : a)).id : null;

  let list = [...parsed];
  if (state.sort === "cheap") list.sort((a, b) => (a.p.price?.value ?? Infinity) - (b.p.price?.value ?? Infinity) || b.id - a.id);
  else list.sort((a, b) => b.id - a.id);

  const st = statusOf({ ...r, replies: r.replies.length });
  const head = el("div", { class: "th-head" },
    el("div", { class: "th-top" },
      el("button", { class: "icon-btn th-back", html: ICON.back, "aria-label": "Назад", onclick: () => { location.hash = ""; } }),
      el("span", { class: `status ${st.cls}` }, st.text),
      el("span", { class: "muted", style: { fontSize: "12.5px" } }, "· " + ago(r.created_at)),
    ),
    el("h2", { class: "th-q" }, r.text),
    el("div", { class: "th-bar" },
      r.replies.length > 1
        ? el("div", { class: "sort" },
          el("button", { class: state.sort === "new" ? "on" : "", onclick: () => { state.sort = "new"; renderThread(); } }, "Новые"),
          el("button", { class: state.sort === "cheap" ? "on" : "", onclick: () => { state.sort = "cheap"; renderThread(); } }, "Дешевле"))
        : el("span"),
      el("div", { class: "th-actions" },
        el("button", { class: "btn sm ghost", onclick: () => repeatRequest(r.text) }, "Повторить"),
        r.status !== "closed"
          ? el("button", { class: "btn sm ghost danger", onclick: () => closeRequest(r.id) }, "Закрыть запрос")
          : null),
    ),
  );

  const offers = el("div", { class: "offers" });
  if (!list.length) offers.append(waiting(r));
  list.forEach((x, i) => offers.append(offerCard(x, x.id === bestId, x.id > state.baseline, i)));
  box.append(head, offers);
}

function welcome() {
  return el("div", { class: "empty", style: { minHeight: "540px" } },
    el("div", { class: "empty-ill", html: ICON.search }),
    el("h4", {}, state.items.length ? "Выберите запрос слева" : "Здесь появятся ответы продавцов"),
    el("p", {}, "Опишите вещь как можно точнее: модель, размер, рост, бюджет. Запрос сразу уходит всем продавцам — каждый ответ придёт отдельной карточкой с кликабельными контактами."),
  );
}

function waiting(r) {
  if (r.status === "closed") return el("div", { class: "empty" }, el("h4", {}, "Запрос закрыт"), el("p", {}, "Ответов так и не пришло. Попробуйте переформулировать и отправить снова."));
  if (r.status === "failed") return el("div", { class: "empty" }, el("h4", {}, "Не удалось доставить"), el("p", {}, "Сервис продавцов временно недоступен. Нажмите «Повторить» чуть позже."));
  return el("div", { class: "empty" },
    el("div", { class: "radar" }, el("i"), el("i"), el("i")),
    el("h4", {}, r.status === "pending" ? "Отправляем продавцам…" : "Запрос у продавцов"),
    el("p", {}, "Ответы появятся здесь сами — страницу обновлять не нужно. Обычно первые приходят за несколько минут."),
  );
}

function contactChip(kind, { href, label, copyText, main }) {
  const ic = kind === "tg" ? tgIcon() : kind === "wa" ? icon("wa") : kind === "ph" ? icon("phone") : kind === "mail" ? icon("mail") : icon("link");
  return el("span", { class: `ct ${kind}${main ? " main" : ""}` },
    el("a", { href, target: kind === "ph" || kind === "mail" ? null : "_blank", rel: "noopener nofollow" }, ic, label),
    copyText ? el("button", { class: "cp", title: "Скопировать", "aria-label": "Скопировать", html: ICON.copy, onclick: () => copy(copyText) }) : null,
  );
}

function offerCard(x, best, fresh, i) {
  const name = x.operator_name || (x.operator_username ? "@" + x.operator_username : "Продавец");
  const sub = [x.operator_username && x.operator_name ? "@" + x.operator_username : null, ago(x.created_at)].filter(Boolean).join(" · ");
  const c = x.p.contacts;

  // Telegram продавца (кто ответил в чате) — главная кнопка
  const actions = [];
  const seenTg = new Set();
  if (x.operator_username) {
    seenTg.add(x.operator_username.toLowerCase());
    actions.push(contactChip("tg", { href: `https://t.me/${x.operator_username}`, label: `Написать @${x.operator_username}`, copyText: "@" + x.operator_username, main: true }));
  }
  for (const [k, u] of c.tg) if (!seenTg.has(k)) actions.push(contactChip("tg", { href: `https://t.me/${u}`, label: "@" + u, copyText: "@" + u }));
  let wa = false;
  for (const p of c.phone.values()) {
    actions.push(contactChip("ph", { href: "tel:" + p.tel, label: p.pretty, copyText: p.tel }));
    if (!wa) { actions.push(contactChip("wa", { href: `https://wa.me/${p.digits}`, label: "WhatsApp" })); wa = true; }
  }
  for (const [href, label] of c.url) {
    let host = label;
    try { host = label === href ? new URL(href).hostname.replace(/^www\./, "") : label; } catch {}
    if (/^wa\.me$/.test(host)) actions.push(contactChip("wa", { href, label: "WhatsApp" }));
    else actions.push(contactChip("link", { href, label: host }));
  }
  for (const m of c.email) actions.push(contactChip("mail", { href: "mailto:" + m, label: m, copyText: m }));
  if (x.text) actions.push(el("button", { class: "btn sm ghost", onclick: () => copy(x.text, "Текст ответа скопирован") }, icon("copyAll"), "Скопировать"));

  const photo = x.media ? el("img", {
    class: "of-photo", src: `/media/${x.media}`, alt: "Фото от продавца", loading: "lazy",
    onclick: () => { const lb = $("#lightbox"); lb.querySelector("img").src = `/media/${x.media}`; lb.hidden = false; },
  }) : null;

  const card = el("article", { class: "offer" + (fresh ? " new" : "") },
    el("div", { class: "of-head" },
      avatar(x.operator_username || name),
      el("div", { class: "of-who" },
        el("div", { class: "of-name" }, name, best ? el("span", { class: "best" }, "Лучшая цена") : null),
        el("div", { class: "of-sub" }, sub, x.edited_at ? el("span", { class: "edited" }, " · изменено") : null),
      ),
      x.p.price ? el("div", { class: "price-big" }, x.p.price.label) : null,
    ),
    x.text ? el("div", { class: "of-body" }, x.p.nodes) : null,
    photo,
    actions.length ? el("div", { class: "of-actions" }, actions) : null,
  );
  card.style.animationDelay = `${Math.min(i, 6) * 40}ms`;
  return card;
}

/** Своё окно подтверждения: confirm() блокируют встроенные браузеры и iframe. */
function askConfirm(title, text, okText = "Да") {
  return new Promise((resolve) => {
    const done = (v) => { box.remove(); document.removeEventListener("keydown", onKey); resolve(v); };
    const onKey = (e) => { if (e.key === "Escape") done(false); };
    const box = el("div", { class: "modal", onclick: (e) => { if (e.target === box) done(false); } },
      el("div", { class: "modal-card card", role: "dialog", "aria-modal": "true" },
        el("h3", {}, title), el("p", { class: "muted" }, text),
        el("div", { class: "modal-btns" },
          el("button", { class: "btn sm", onclick: () => done(false) }, "Отмена"),
          el("button", { class: "btn sm primary", onclick: () => done(true) }, okText))));
    document.addEventListener("keydown", onKey);
    document.body.append(box);
    box.querySelector(".primary").focus();
  });
}

function repeatRequest(text) {
  location.hash = "";
  const ask = $("#ask");
  ask.value = text; ask.dispatchEvent(new Event("input"));
  setTimeout(() => { ask.focus(); ask.scrollIntoView({ behavior: "smooth", block: "center" }); }, 30);
}

async function closeRequest(id) {
  if (!(await askConfirm("Закрыть запрос?", "Новые ответы продавцов по нему больше не придут.", "Закрыть"))) return;
  try {
    await api(`/api/requests/${id}/close`, {});
    toast("Запрос закрыт");
    await Promise.all([refreshList(), loadThread()]);
  } catch (ex) { toast(ex.message); }
}

/* --------------------------------------------------------- polling */
let pollTimer = null, tick = 0;
function startPolling() {
  stopPolling();
  pollTimer = setInterval(() => {
    tick++;
    if (document.hidden) { if (tick % 5 === 0) refreshList(); return; } // в фоне — реже, только счётчик в заголовке
    if (state.currentId) loadThread();
    if (tick % 2 === 0) refreshList();
  }, 3000);
}
function stopPolling() { clearInterval(pollTimer); pollTimer = null; }
document.addEventListener("visibilitychange", () => { if (!document.hidden && state.user) { refreshList(); loadThread(); } });

/* ------------------------------------------------------------ boot */
(async function boot() {
  initAuth();
  initApp();
  try { state.cfg = { ...state.cfg, ...(await api("/api/config")) }; } catch {}
  $$("[data-brand]").forEach((x) => { x.textContent = state.cfg.brand; });
  $$("[data-cooldown]").forEach((x) => { x.textContent = state.cfg.reg_cooldown_days; });
  try { state.user = (await api("/api/me")).user; } catch { state.user = null; }
  if (state.user) showApp(); else showAuth();
  $("#boot").classList.add("off");
  setTimeout(() => $("#boot").remove(), 400);
})();
