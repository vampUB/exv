"use strict";
/* ===================================================================
   ДЕМО-РЕЖИМ. Подменяет серверное API прямо в браузере:
   регистрация / вход / сброс / запросы работают, а «продавцы»
   отвечают сами через несколько секунд. Telegram не используется.
   Подключается перед app.js (см. python -m app.web.build_demo).
   =================================================================== */
(() => {
  const DEMO_LOGIN = "demo", DEMO_PASS = "demo123", RESET_CODE = "DEMO2026", COOLDOWN_DAYS = 7;
  const KEY = "kruiz-demo-v2";
  const now = () => Date.now();
  const iso = (t) => new Date(t).toISOString();
  const MIN = 60e3;

  let db = null;
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(db)); } catch {} };
  const load = () => { try { const raw = localStorage.getItem(KEY); return raw ? JSON.parse(raw) : null; } catch { return null; } };

  /* --------------------------- «продавцы» */
  const SELLERS = [
    { u: "opt_roznica", n: "Опт & Розница" },
    { u: "sklad24_shop", n: "Склад 24" },
    { u: "market365_shop", n: "Маркет 365" },
    { u: null, n: "Ахмед" },
    { u: "elena_tovary", n: "Елена | Товары" },
    { u: "fresh_market", n: "Fresh Market" },
    { u: "gadget_store", n: "Gadget Store" },
    { u: "best_price_bot", n: null },
  ];
  const rnd = (a, b) => a + Math.floor(Math.random() * (b - a + 1));
  const spaced = (v) => String(v).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  const round = (v) => (v >= 1000 ? Math.round(v / 100) * 100 : v >= 100 ? Math.round(v / 10) * 10 : Math.round(v));
  const phone = () => `+7 (9${rnd(10, 99)}) ${rnd(100, 999)}-${rnd(10, 99)}-${rnd(10, 99)}`;
  const phone8 = () => `8 9${rnd(10, 99)} ${rnd(100, 999)} ${rnd(10, 99)} ${rnd(10, 99)}`;
  function base(q) {
    let h = 0; for (const c of q.toLowerCase()) h = (h * 33 + c.charCodeAt(0)) % 100003;
    return Math.round(100 * Math.pow(10, (h % 1000) / 400)); // 100 … ~30 000
  }
  const num = (v) => (Math.random() < 0.5 ? spaced(round(v)) : String(round(v)));
  const short = (v) => (v >= 1000 && Math.random() < 0.6 ? `${Math.round(v / 1000)}к` : num(v));
  const TEMPLATES = [
    (s, v) => `Есть в наличии ✅ ${num(v)}. Отправка сегодня.\nПишите ${s.u ? "@" + s.u : "в личку"} или звоните ${phone()}`,
    (s, v) => `Привет! Есть, ${num(v)}. Могу привезти завтра.\nWhatsApp: ${phone8()}`,
    (s, v) => `Есть, цена ${short(v)}. Фото и наличие: https://${(s.u || "sklad").replace(/_/g, "-")}.shop/catalog`,
    (s, v) => `Есть оптом и в розницу, от ${num(v * 0.85)}.\nКаталог: t.me/${(s.u || "opt")}_catalog`,
    (s, v) => `Под заказ 2–3 дня, ${num(v * 0.92)}.\nПочта для связи: ${(s.u || "sales.shop")}@mail.ru`,
  ];
  function scheduleReplies(req) {
    const sellers = [...SELLERS].sort(() => Math.random() - 0.5).slice(0, rnd(3, 4));
    const tpls = [...TEMPLATES].sort(() => Math.random() - 0.5);
    const v = base(req.text);
    let t = req.created + 1500;
    req.scheduled = sellers.map((s, i) => {
      t += rnd(2000, 5000);
      return { at: t, operator_username: s.u, operator_name: s.n, text: tpls[i % tpls.length](s, v * (0.8 + Math.random() * 0.45)) };
    });
  }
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
    db = { seq: 0, reqSeq: 0, session: null, lastReg: null, users: { [DEMO_LOGIN]: { password: DEMO_PASS, created: now() - 40 * 86400e3 } }, requests: [] };
    const add = (text, agoMin, status, replies) => {
      const id = ++db.reqSeq, created = now() - agoMin * MIN;
      const req = { id, login: DEMO_LOGIN, text, status, created, sent: created + 1200, closed: status === "closed" ? created + 90 * MIN : null, replies: [], seen: 0, scheduled: [] };
      for (const [u, n, txt, minAgo, links] of replies)
        req.replies.push({ id: ++db.seq, operator_id: db.seq, operator_username: u, operator_name: n, text: txt, links: JSON.stringify(links || []), media: null, created_at: iso(now() - minAgo * MIN), edited_at: null });
      db.requests.push(req);
      return req;
    };
    const ice = add("Мороженое пломбир, коробка", 2 * 1440, "closed", [
      ["icecream_opt", "Холод Опт", "Пломбир ГОСТ, коробка 24 шт — 1 650. Отгрузка с утра.\n+7 905 000-12-34", 2 * 1440 - 20],
    ]);
    ice.seen = db.seq;
    add("iPhone 15 128 ГБ", 190, "sent", [
      ["apple_store24", "Apple Store 24", "Новый, запечатанный, гарантия год. 69 900. Есть все цвета — пишите @apple_store24", 150],
    ]);
    const bananas = add("Бананы 1 кг", 16, "sent", [
      ["fruit_opt", "Фрукты Опт", "Есть эквадорские, спелые 🍌 140 за кг, от 5 кг — 120.\nДоставка сегодня. Пишите @fruit_opt или звоните +7 (999) 123-45-67", 13],
      [null, "Ахмед", "Бананы есть, 1 кг — 150. Могу привезти через час.\nWhatsApp: 8 912 555 44 33", 10],
      ["green_lavka", "Зелёная лавка", "Есть, отдаём коробками и поштучно. Цены на сегодня: Прайс-лист. Доставка от 2 кг.", 7, [{ text: "Прайс-лист", url: "https://green-lavka.shop/price" }]],
      ["market365_shop", "Маркет 365", "Привет! 1 кг — 130, бэби-бананы — 290. Самовывоз или доставка.\nВесь ассортимент: t.me/market365_catalog", 3],
    ]);
    bananas.seen = bananas.replies[1].id; // два последних ответа — «новые»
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
  const daysWord = (d) => (d % 10 === 1 && d % 100 !== 11 ? "день" : d % 10 >= 2 && d % 10 <= 4 && (d % 100 < 12 || d % 100 > 14) ? "дня" : "дней");

  function summary(r) {
    materialize(r);
    const last = r.replies.length ? r.replies[r.replies.length - 1].created_at : null;
    return { id: r.id, text: r.text, status: r.status, created_at: iso(r.created), sent_at: r.status !== "pending" ? iso(r.sent) : null,
      closed_at: r.closed ? iso(r.closed) : null, replies: r.replies.length, unread: r.replies.filter((x) => x.id > r.seen).length, last_reply_at: last };
  }

  function handle(method, path, body, query) {
    if (path === "/api/config") return { brand: "Круиз", admin_tg: "kruiz_admin", reg_cooldown_days: COOLDOWN_DAYS, max_len: 500 };
    if (path === "/api/me") return { user: pub(need()) };
    if (path === "/api/register") {
      const login = (body.login || "").trim();
      if (!LOGIN_RE.test(login)) throw new E(400, "Логин: 3–32 символа, латиница, цифры, точка, _ или -");
      if ((body.password || "").length < 6) throw new E(400, "Пароль должен быть не короче 6 символов");
      if (db.lastReg && now() - db.lastReg < COOLDOWN_DAYS * 86400e3) {
        const d = Math.ceil((db.lastReg + COOLDOWN_DAYS * 86400e3 - now()) / 86400e3);
        throw new E(429, `С этого IP уже создавали аккаунт. Новая регистрация будет доступна через ${d} ${daysWord(d)}. Если это ваш аккаунт — просто войдите.`);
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
      if (now() - last < 4000) throw new E(429, "Не так быстро — новый запрос можно через пару секунд.");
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
    const mm = String(raw).match(/(\/api\/[^?#]*)(?:\?([^#]*))?/);
    if (!mm) return realFetch(input, init);
    const method = (init.method || "GET").toUpperCase();
    let body = {};
    try { body = init.body ? JSON.parse(init.body) : {}; } catch {}
    await new Promise((r) => setTimeout(r, 120 + Math.random() * 160));
    let status = 200, data;
    try { data = handle(method, mm[1], body, new URLSearchParams(mm[2] || "")); }
    catch (e) { if (!(e instanceof E)) throw e; status = e.status; data = { error: e.error }; }
    save();
    return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
  };

  /* --------------------------- демо-подсказки (в потоке страницы, ничего не перекрывают) */
  const css = `
  .demo-bar{position:relative;z-index:25;background:var(--ink);color:var(--bg);font-size:13.5px;font-weight:700;padding:calc(8px + env(safe-area-inset-top,0px)) 14px 8px}
  .demo-bar summary{list-style:none;cursor:pointer;display:flex;align-items:center;gap:10px;max-width:1280px;margin:0 auto;min-height:28px}
  .demo-bar summary::-webkit-details-marker{display:none}
  .demo-bar summary b{background:var(--sun);color:#fff;border-radius:7px;padding:2px 8px;font-size:11.5px;letter-spacing:.04em}
  .demo-bar summary u{margin-left:auto;text-decoration:none;opacity:.7;white-space:nowrap}
  .demo-bar[open] summary u::after{content:" ▴"} .demo-bar:not([open]) summary u::after{content:" ▾"}
  .demo-bar .db{max-width:1280px;margin:8px auto 4px;display:grid;gap:6px;font-weight:600;opacity:.92}
  .demo-bar code{font-family:var(--mono);background:color-mix(in srgb,var(--bg) 18%,transparent);border-radius:6px;padding:1px 6px}
  .demo-bar button{justify-self:start;margin-top:4px;background:var(--bg);color:var(--ink);border:0;border-radius:10px;padding:8px 12px;font-weight:800}
  .demo-bar ~ .auth .scene-panel{padding-top:18px}
  .demo-quick{display:flex;gap:12px;align-items:center;justify-content:space-between;padding:12px 12px 12px 14px;margin:0 0 14px;border-radius:16px;background:color-mix(in srgb,var(--sun) 10%,transparent);border:1.5px dashed color-mix(in srgb,var(--sun) 55%,transparent);font-size:14.5px;font-weight:700;color:var(--ink)}
  .demo-quick .btn{min-height:42px;padding:0 14px;font-size:14px;flex:none;background:var(--sun);color:#fff;border:0}`;
  document.addEventListener("DOMContentLoaded", () => {
    document.head.append(Object.assign(document.createElement("style"), { textContent: css }));
    const bar = document.createElement("details");
    bar.className = "demo-bar";
    bar.innerHTML = `<summary><b>ДЕМО</b><span>Продавцы — имитация</span><u>подробнее</u></summary>
      <div class="db">
        <span>Telegram не подключён: после отправки запроса 3–4 «продавца» отвечают по одному за 5–20 секунд.</span>
        <span>Готовый аккаунт: <code>${DEMO_LOGIN}</code> / <code>${DEMO_PASS}</code> · код сброса пароля: <code>${RESET_CODE}</code></span>
        <span>Вторая регистрация в этом браузере упрётся в лимит «1 аккаунт с IP раз в ${COOLDOWN_DAYS} дней».</span>
        <button type="button" id="demo-reset">Начать демо заново</button>
      </div>`;
    document.body.prepend(bar);
    bar.querySelector("#demo-reset").addEventListener("click", () => {
      try { localStorage.removeItem(KEY); } catch {}
      seed(); location.hash = ""; location.reload();
    });

    const quick = document.createElement("div");
    quick.className = "demo-quick";
    quick.innerHTML = `<span>Войти в демо-аккаунт с готовыми ответами</span><button type="button" class="btn">Войти</button>`;
    document.getElementById("auth-extra").append(quick);
    quick.querySelector("button").addEventListener("click", () => {
      const form = document.getElementById("auth-form");
      document.querySelector('.seg button[data-mode="login"]').click();
      form.login.value = DEMO_LOGIN; form.password.value = DEMO_PASS;
      form.requestSubmit();
    });
  });
})();
