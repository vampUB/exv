"use strict";
/* ===================================================================
   ДЕМО-РЕЖИМ. Подменяет серверное API прямо в браузере:
   регистрация / вход / сброс / запросы работают, а «продавцы»
   отвечают сами через несколько секунд. Telegram не используется.
   Подключается перед app.js (см. python -m app.web.build_demo).
   =================================================================== */
(() => {
  const DEMO_LOGIN = "demo", DEMO_PASS = "demo123", RESET_CODE = "DEMO2026", COOLDOWN_DAYS = 7;
  const KEY = "express-demo-v1";
  const now = () => Date.now();
  const iso = (t) => new Date(t).toISOString();
  const MIN = 60e3;

  /* --------------------------- хранилище (память + localStorage, если доступен) */
  let db = null;
  function save() { try { localStorage.setItem(KEY, JSON.stringify(db)); } catch {} }
  function load() { try { const raw = localStorage.getItem(KEY); return raw ? JSON.parse(raw) : null; } catch { return null; } }

  /* --------------------------- генератор «продавцов» */
  const SELLERS = [
    { u: "kles_shop", n: "Магазин «Клёш»" },
    { u: "denim_avenue", n: null },
    { u: "olya_vtg", n: "Оля Винтаж" },
    { u: null, n: "Артём" },
    { u: "street_drop", n: "Street Drop" },
    { u: "resale_msk", n: "Resale MSK" },
    { u: "sneakerhead77", n: "Дима | Sneakerhead" },
    { u: "apple_msk", n: "Apple MSK" },
  ];
  const rnd = (a, b) => a + Math.floor(Math.random() * (b - a + 1));
  const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];
  const money = (v) => String(Math.round(v / 100) * 100).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  const phone = () => `+7 (9${rnd(10, 99)}) ${rnd(100, 999)}-${rnd(10, 99)}-${rnd(10, 99)}`;
  const phone8 = () => `8 9${rnd(10, 99)} ${rnd(100, 999)} ${rnd(10, 99)} ${rnd(10, 99)}`;
  function basePrice(q) {
    let h = 0; for (const c of q.toLowerCase()) h = (h * 33 + c.charCodeAt(0)) % 100000;
    const m = q.match(/до\s?(\d+)\s?(к|k|тыс)/i);
    if (m) return Number(m[1]) * 1000 * 0.85;
    return 2500 + (h % 22) * 900;
  }
  const TEMPLATES = [
    (q, s, p) => `Есть в наличии ✅ ${money(p)} ₽, доставка СДЭК 1–2 дня.\nПишите ${s.u ? "@" + s.u : "в личку"} или звоните ${phone()}`,
    (q, s, p) => `Под заказ 5–7 дней, ${money(p * 0.9)}р. Пришлю фото перед отправкой.\nФото и замеры: https://${(s.u || "shop").replace(/_/g, "-")}.ru/item/${rnd(100, 999)}`,
    (q, s, p) => `Привет! Есть 2 варианта: ${money(p * 0.8)} ₽ (б/у, отличное) и ${money(p * 1.15)} ₽ (новое).\nWhatsApp: ${phone8()}`,
    (q, s, p) => `Могу отдать сегодня, Москва м. Курская 🔥 ${money(p * 0.95)} руб.\nВесь каталог: t.me/${(s.u || "vtg")}_catalog`,
    (q, s, p) => `Есть похожее, скину фото. Цена ${Math.round(p / 1000)}к, торг уместен.\nПочта: ${(s.u || "artem.shop")}@mail.ru`,
  ];
  function scheduleReplies(req) {
    const sellers = [...SELLERS].sort(() => Math.random() - 0.5).slice(0, rnd(3, 4));
    const tpls = [...TEMPLATES].sort(() => Math.random() - 0.5);
    const p = basePrice(req.text);
    let t = req.created + 1500;
    req.scheduled = sellers.map((s, i) => {
      t += rnd(2000, 5000);
      return { at: t, operator_username: s.u, operator_name: s.n, text: tpls[i % tpls.length](req.text, s, p * (0.8 + Math.random() * 0.5)) };
    });
  }
  /** Переносит «пришедшие» ответы из расписания в список ответов. */
  function materialize(req) {
    if (req.status === "pending" && now() - req.created > 1200) { req.status = "sent"; req.sent = req.created + 1200; }
    if (req.status !== "sent" || !req.scheduled) return;
    while (req.scheduled.length && req.scheduled[0].at <= now()) {
      const r = req.scheduled.shift();
      req.replies.push({ id: ++db.seq, operator_id: db.seq, operator_username: r.operator_username, operator_name: r.operator_name,
        text: r.text, links: "[]", media: null, created_at: iso(r.at), edited_at: null });
    }
  }

  function seed() {
    db = { seq: 0, reqSeq: 0, session: null, lastReg: null, users: { [DEMO_LOGIN]: { password: DEMO_PASS, created: now() - 9 * 86400e3 } }, requests: [] };
    const add = (text, agoMin, status, replies, seen) => {
      const id = ++db.reqSeq, created = now() - agoMin * MIN;
      const req = { id, login: DEMO_LOGIN, text, status, created, sent: created + 1200, closed: status === "closed" ? created + 60 * MIN : null, replies: [], seen: 0, scheduled: [] };
      for (const [u, n, txt, minAgo, links] of replies)
        req.replies.push({ id: ++db.seq, operator_id: db.seq, operator_username: u, operator_name: n, text: txt, links: JSON.stringify(links || []), media: null, created_at: iso(now() - minAgo * MIN), edited_at: null });
      req.seen = seen === "all" ? db.seq : seen;
      db.requests.push(req);
    };
    add("Пуховик TNF 700 · M", 2 * 1440, "closed", []);
    add("AirPods Pro 2 оригинал, с чеком", 190, "sent", [["apple_msk", "Apple MSK", "Оригинал, запечатанные, чек + гарантия 1 год — 17 990 ₽. Каталог: t.me/apple_msk", 150]]);
    const before = db.seq;
    add("Клеш под рост 188", 16, "sent", [
      ["kles_shop", "Магазин «Клёш»", "Есть клеш 34/36, длина по внутреннему шву 112 см — как раз под 188.\nЦена 4 900 ₽, доставка СДЭК 1–2 дня.\nПишите @kles_shop или звоните +7 (999) 123-45-67", 13],
      ["denim_avenue", null, "Levi's 517 bootcut, W33 L36 — 6 200 ₽\nФото и замеры: https://denim-avenue.ru/517\nWhatsApp: 8 912 555 44 33", 10],
      ["olya_vtg", "Оля Винтаж", "Винтажный клеш 90-х, высокая посадка, на рост 186–190 сидит идеально 🔥 3 500 руб. Отдам сегодня, Москва м. Курская", 7, [{ text: "каталог", url: "https://t.me/olya_vintage_shop" }]],
      [null, "Артём", "Под 188 есть только под заказ, 7–10 дней, 5 400р. Почта для связи: artem.jeans@mail.ru", 4],
    ], 0);
    db.requests[db.requests.length - 1].seen = before + 2; // два последних ответа — «новые»
    db.requests[1].seen = 0;
    save();
  }

  db = load();
  if (!db || !db.users) seed();

  /* --------------------------- API */
  const LOGIN_RE = /^[A-Za-z0-9_.\-]{3,32}$/;
  class E { constructor(status, error) { this.status = status; this.error = error; } }
  const me = () => (db.session && db.users[db.session] ? db.session : null);
  const pub = (login) => ({ id: 1, login, created_at: iso(db.users[login].created) });
  const own = (id) => db.requests.find((r) => r.id === id && r.login === me());
  function need() { if (!me()) throw new E(401, "Нужно войти"); return me(); }
  const findUser = (login) => Object.keys(db.users).find((k) => k.toLowerCase() === String(login).trim().toLowerCase());

  function summary(r) {
    materialize(r);
    const last = r.replies.length ? r.replies[r.replies.length - 1].created_at : null;
    return { id: r.id, text: r.text, status: r.status, created_at: iso(r.created), sent_at: r.status !== "pending" ? iso(r.sent) : null,
      closed_at: r.closed ? iso(r.closed) : null, replies: r.replies.length, unread: r.replies.filter((x) => x.id > r.seen).length, last_reply_at: last };
  }

  function handle(method, path, body, query) {
    if (path === "/api/config") return { brand: "Express", admin_tg: "express_admin", reg_cooldown_days: COOLDOWN_DAYS, max_len: 500 };
    if (path === "/api/me") return { user: pub(need()) };
    if (path === "/api/register") {
      const login = (body.login || "").trim();
      if (!LOGIN_RE.test(login)) throw new E(400, "Логин: 3–32 символа, латиница, цифры, точка, _ или -");
      if ((body.password || "").length < 6) throw new E(400, "Пароль должен быть не короче 6 символов");
      if (db.lastReg && now() - db.lastReg < COOLDOWN_DAYS * 86400e3) {
        const days = Math.ceil((db.lastReg + COOLDOWN_DAYS * 86400e3 - now()) / 86400e3);
        throw new E(429, `С этого IP уже создавали аккаунт. Новая регистрация будет доступна через ${days} ${days === 1 ? "день" : days < 5 ? "дня" : "дней"}. Если это ваш аккаунт — просто войдите.`);
      }
      if (findUser(login)) throw new E(409, "Такой логин уже занят");
      db.users[login] = { password: body.password, created: now() };
      db.lastReg = now(); db.session = login;
      return { user: pub(login) };
    }
    if (path === "/api/login") {
      const login = findUser(body.login || "");
      if (!login || db.users[login].password !== body.password) throw new E(401, "Неверный логин или пароль");
      db.session = login;
      return { user: pub(login) };
    }
    if (path === "/api/logout") { db.session = null; return { ok: true }; }
    if (path === "/api/reset") {
      const login = findUser(body.login || "");
      if ((body.password || "").length < 6) throw new E(400, "Новый пароль должен быть не короче 6 символов");
      if (!login || String(body.code || "").trim().toUpperCase() !== RESET_CODE) throw new E(400, "Код неверный или устарел. Попросите админа выдать новый.");
      db.users[login].password = body.password; db.session = login;
      return { user: pub(login) };
    }
    if (path === "/api/requests" && method === "GET") {
      const login = need();
      const items = db.requests.filter((r) => r.login === login).map(summary);
      items.sort((a, b) => String(b.last_reply_at || b.created_at).localeCompare(String(a.last_reply_at || a.created_at)));
      return { items };
    }
    if (path === "/api/requests" && method === "POST") {
      const login = need();
      const text = String(body.text || "").replace(/[ \t]+/g, " ").trim();
      if (text.length < 2) throw new E(400, "Напишите, что ищете");
      if (text.length > 500) throw new E(400, "Слишком длинно — максимум 500 символов");
      const last = db.requests.filter((r) => r.login === login).reduce((m, r) => Math.max(m, r.created), 0);
      if (now() - last < 5000) throw new E(429, "Не так быстро — новый запрос можно через пару секунд.");
      const req = { id: ++db.reqSeq, login, text, status: "pending", created: now(), sent: null, closed: null, replies: [], seen: 0, scheduled: [] };
      scheduleReplies(req);
      db.requests.push(req);
      return { id: req.id };
    }
    let m = path.match(/^\/api\/requests\/(\d+)$/);
    if (m) {
      need();
      const r = own(Number(m[1]));
      if (!r) throw new E(404, "Запрос не найден");
      materialize(r);
      const out = { id: r.id, text: r.text, status: r.status, created_at: iso(r.created), sent_at: r.sent ? iso(r.sent) : null,
        closed_at: r.closed ? iso(r.closed) : null, seen_reply_id: r.seen, replies: r.replies.map((x) => ({ ...x })) };
      if (query.get("seen") === "1") r.seen = r.replies.length ? r.replies[r.replies.length - 1].id : 0;
      return out;
    }
    m = path.match(/^\/api\/requests\/(\d+)\/close$/);
    if (m) {
      need();
      const r = own(Number(m[1]));
      if (!r) throw new E(404, "Запрос не найден");
      if (r.status === "closed") return { ok: false };
      materialize(r);
      r.status = "closed"; r.closed = now(); r.scheduled = [];
      return { ok: true };
    }
    throw new E(404, "Not found");
  }

  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, init = {}) => {
    const raw = typeof input === "string" ? input : input.url;
    const m = String(raw).match(/(\/api\/[^?#]*)(?:\?([^#]*))?/);
    if (!m) return realFetch(input, init);
    const url = { pathname: m[1], searchParams: new URLSearchParams(m[2] || "") };
    const method = (init.method || "GET").toUpperCase();
    let body = {};
    try { body = init.body ? JSON.parse(init.body) : {}; } catch {}
    await new Promise((r) => setTimeout(r, 120 + Math.random() * 160)); // как будто сеть
    let status = 200, data;
    try { data = handle(method, url.pathname, body, url.searchParams); }
    catch (e) { if (!(e instanceof E)) throw e; status = e.status; data = { error: e.error }; }
    save();
    return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
  };

  /* --------------------------- плашка демо-режима */
  const css = `
  .demo-pill{position:fixed;left:16px;bottom:16px;z-index:55;max-width:min(360px,calc(100vw - 32px));font:13.5px/1.45 var(--font);
    background:rgba(17,19,25,.92);backdrop-filter:blur(10px);border:1px solid rgba(200,245,96,.35);border-radius:16px;box-shadow:0 20px 50px -15px rgba(0,0,0,.7);color:var(--text)}
  .demo-pill summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:8px;padding:10px 14px;font-weight:700}
  .demo-pill summary::-webkit-details-marker{display:none}
  .demo-pill summary b{background:var(--accent);color:var(--accent-ink);border-radius:6px;padding:1px 7px;font-size:12px}
  .demo-pill summary i{margin-left:auto;color:var(--muted);font-style:normal;font-weight:500}
  .demo-pill[open] summary i::after{content:" ▾"} .demo-pill:not([open]) summary i::after{content:" ▸"}
  .demo-pill .db{padding:0 14px 14px;color:#c9cede}
  .demo-pill .db p{margin:0 0 8px}
  .demo-pill code{font-family:var(--mono);background:var(--panel-3);border:1px solid var(--line-2);border-radius:6px;padding:1px 6px;color:var(--accent)}
  .demo-pill .db button{margin-top:4px}
  .demo-quick{display:flex;gap:10px;align-items:center;justify-content:space-between;padding:12px 14px;margin:0 0 16px;border-radius:14px;
    background:rgba(139,123,255,.09);border:1px dashed rgba(139,123,255,.4);font-size:14px;color:#d4cfff}
  .demo-quick .btn{padding:8px 12px;font-size:13px;flex:none}
  @media (max-width:520px){.demo-pill{left:10px;bottom:10px}}`;
  document.addEventListener("DOMContentLoaded", () => {
    document.head.append(Object.assign(document.createElement("style"), { textContent: css }));
    document.title = "Express — демо";

    const pill = document.createElement("details");
    pill.className = "demo-pill";
    pill.innerHTML = `<summary><b>ДЕМО</b> Telegram не подключён<i>как это</i></summary>
      <div class="db">
        <p>Продавцов имитирует сам браузер: после отправки запроса 3–4 ответа приходят по одному за 10–30 секунд.</p>
        <p>Готовый аккаунт: <code>${DEMO_LOGIN}</code> / <code>${DEMO_PASS}</code>. Можно зарегистрироваться — вторая регистрация «с этого IP» упрётся в лимит ${COOLDOWN_DAYS} дней.</p>
        <p>Код сброса пароля «от админа»: <code>${RESET_CODE}</code></p>
        <button type="button" class="btn sm" id="demo-reset">Сбросить демо-данные</button>
      </div>`;
    document.body.append(pill);
    pill.querySelector("#demo-reset").addEventListener("click", () => {
      try { localStorage.removeItem(KEY); } catch {}
      seed(); location.hash = ""; location.reload();
    });

    const quick = document.createElement("div");
    quick.className = "demo-quick";
    quick.innerHTML = `<span>Демо: войти как <b>${DEMO_LOGIN}</b> с готовыми ответами продавцов</span><button type="button" class="btn sm">Войти в демо</button>`;
    const form = document.getElementById("auth-form");
    form.parentElement.insertBefore(quick, form);
    quick.querySelector("button").addEventListener("click", () => {
      document.querySelector('.seg button[data-mode="login"]').click();
      form.login.value = DEMO_LOGIN; form.password.value = DEMO_PASS;
      form.requestSubmit();
    });
  });
})();
