"""
Telegram Mini App: mahsulotlarni skanerlash (oxirgi etap), vipusk va skladga o'tkazish.

Sahifa /app, API /api/*. Kirish Telegram initData imzosi bilan (bot tokenidan hosil qilingan kalit) - parol yo'q,
foydalanuvchi kimligini Telegram kafolatlaydi; ruxsat esa paneldagi ish rollaridan (skaner, vipuskchi, skladchi).
Skanlar avval telefonda saqlanadi va fonda yuboriladi: internet uzilsa ham ish to'xtamaydi.
Skaner "Vipuskka yuborish" ni bossa, vipuskchilarga bot xabari ketadi (Mini Appda shu partiyani ochadigan tugma bilan).
"""
import hashlib
import hmac
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Awaitable, Callable, Iterable, Optional
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo

from aiohttp import web
from sqlalchemy.ext.asyncio import async_sessionmaker

from uniccode import release, scan
from uniccode.access import ROLE_NAMES, VIPUSK, WORK_ROLES, Access
from uniccode.config import UnicSettings

log = logging.getLogger("uniccode.miniapp")
ACTION_NAMES = {"tayyor": "Oxirgi etap", "vipusk": "Vipusk", "skladda": "Skladga o'tkazish"}
TABS = ("tayyor", "vipusk", "skladda")          # Mini Appdagi bo'limlar
Send = Callable[[int, str, Optional[str]], Awaitable[None]]


def verify_init_data(init_data: str, bot_token: str, ttl: int, now: Optional[float] = None) -> Optional[dict]:
    """Telegram WebApp initData imzosini tekshiradi; to'g'ri bo'lsa user lug'atini qaytaradi.
    https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app"""
    try:
        data = dict(parse_qsl(init_data or "", keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    got = data.pop("hash", "")
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    if not got or not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), got):
        return None
    try:
        if (now or time.time()) - int(data.get("auth_date", "0")) > ttl:
            return None
        user = json.loads(data.get("user", "{}"))
    except ValueError:
        return None
    return user if isinstance(user, dict) and isinstance(user.get("id"), int) else None


def _json_error(cls, message: str):
    return cls(text=json.dumps({"error": message}, ensure_ascii=False), content_type="application/json")


class MiniApp:
    def __init__(self, sm: async_sessionmaker, cfg: UnicSettings, access: Access, send: Optional[Send] = None):
        """send(chat_id, matn, mini_app_url) - Telegram'ga xabar (testlarda almashtiriladi)."""
        self.sm, self.cfg, self.access, self.send = sm, cfg, access, send
        self.tz = ZoneInfo(cfg.UNIC_TZ)

    def routes(self):
        return [web.get("/app", self.page), web.post("/api/me", self.me), web.post("/api/scan", self.scan),
                web.post("/api/check", self.check),
                web.post("/api/release/create", self.release_create), web.post("/api/releases", self.releases),
                web.post("/api/release", self.release_get), web.post("/api/release/finish", self.release_finish),
                web.post("/api/release/return", self.release_return)]

    # ------------------------------------------------------------------ yordamchilar
    def _user(self, request: web.Request):
        user = verify_init_data(request.headers.get("X-Init-Data", ""), self.cfg.UNIC_BOT_TOKEN,
                                self.cfg.MINIAPP_AUTH_TTL)
        if not user:
            raise _json_error(web.HTTPUnauthorized, "Telegram orqali oching (imzo noto'g'ri yoki eskirgan)")
        who = self.access.who(user["id"])
        if not who:
            raise _json_error(web.HTTPForbidden, f"Ruxsat yo'q. Adminga ID'ingizni yuboring: {user['id']}")
        return user, who

    def _need(self, who, action: str) -> None:
        if not who.can(action):
            raise _json_error(web.HTTPForbidden, f"'{ACTION_NAMES[action]}' uchun rolingiz yo'q")

    @staticmethod
    async def _body(request) -> dict:
        try:
            body = await request.json()
        except ValueError:
            raise _json_error(web.HTTPBadRequest, "JSON kutilgan")
        return body if isinstance(body, dict) else {}

    def _name(self, uid: Optional[int]) -> str:
        u = self.access.get(uid) if uid else None
        return u.full_name if u and u.full_name else str(uid or "—")

    def _time(self, d: Optional[datetime]) -> str:
        if not d:
            return ""
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(self.tz).strftime("%d.%m %H:%M")

    def _rel(self, r) -> dict:
        return {"id": r.id, "article": r.article, "name": r.name or "", "konveyr": r.konveyr or "", "count": r.count,
                "seq_min": r.seq_min, "seq_max": r.seq_max, "status": r.status,
                "status_name": release.STATUS_NAMES.get(r.status, r.status), "by": self._name(r.created_by),
                "at": self._time(r.created_at), "done_by": self._name(r.done_by) if r.done_by else "",
                "done_at": self._time(r.done_at), "note": r.note or ""}

    def _vipuskchilar(self, dept: Optional[str]) -> Iterable[int]:
        ids = [u.tg_id for u in self.access.with_role(VIPUSK) if not u.dept or not dept or u.dept == dept]
        return ids or sorted(self.cfg.admin_ids)      # hech kim tayinlanmagan bo'lsa - superadminlarga

    async def _notify(self, ids: Iterable[int], text: str, url: Optional[str] = None) -> None:
        if not self.send:
            return
        for uid in dict.fromkeys(ids):
            try:
                await self.send(uid, text, url)
            except Exception as e:      # bloklagan foydalanuvchi va h.k. - boshqalarga yuborilaveradi
                log.warning("Vipusk xabari yuborilmadi (%s): %s", uid, e)

    def _app_url(self, release_id: int) -> Optional[str]:
        url = self.cfg.MINIAPP_URL
        return f"{url}{'&' if '?' in url else '?'}r={release_id}" if url.startswith("https://") else None

    # ------------------------------------------------------------------ sahifa va umumiy
    async def page(self, request):
        return web.Response(text=PAGE, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def me(self, request):
        user, who = self._user(request)
        actions = [a for a in TABS if who.can(a)]
        today = datetime.now(self.tz).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        async with self.sm() as s:
            done = {a: await scan.counts(s, who.tg_id, a, today) for a in actions}
            unsent = await release.unsent(s, who.tg_id) if who.can("tayyor") else 0
            pending = len((await release.visible(s, who.scope, 0))["pending"]) if who.can("vipusk") else 0
        return web.json_response({
            "id": who.tg_id, "name": who.name or user.get("first_name", ""), "role": ROLE_NAMES.get(who.role, who.role),
            "roles": [WORK_ROLES[r] for r in WORK_ROLES if r in who.roles] or (["Hammasi"] if who.is_super else []),
            "actions": [{"key": a, "name": ACTION_NAMES[a], "today": done[a]} for a in actions],
            "unsent": unsent, "pending": pending, "sklads": self.cfg.sklads, "cell_re": self.cfg.UNIC_CELL_RE,
        })

    def _place(self, body: dict) -> str:
        """Sklad bosqichi: qayerga - 'TM sklad / TM_2B4'. Sklad ro'yxatdan, yacheyka (ixtiyoriy) QR formatida."""
        p = body.get("place") if isinstance(body.get("place"), dict) else {}
        sklad, cell = str(p.get("sklad") or "").strip(), str(p.get("cell") or "").strip()
        if not sklad or (self.cfg.sklads and sklad not in self.cfg.sklads):
            raise _json_error(web.HTTPBadRequest, "Skladni tanlang")
        if cell and not re.fullmatch(self.cfg.UNIC_CELL_RE, cell):
            raise _json_error(web.HTTPBadRequest, f"Yacheyka nomi noto'g'ri: {cell}")
        return f"{sklad} / {cell}" if cell else sklad

    async def check(self, request):
        """O'zgartirmasdan tekshirish (sklad ro'yxatiga qo'shishdan oldin)."""
        user, who = self._user(request)
        body = await self._body(request)
        action = body.get("action")
        if action not in scan.ENABLED_ACTIONS:
            raise _json_error(web.HTTPBadRequest, "Bu amal hozircha yoqilmagan")
        self._need(who, action)
        async with self.sm() as s:
            res = await scan.check(s, action, [i for i in body.get("items") or [] if isinstance(i, dict)])
        for r in res:
            if r["by"]:
                r["by_name"] = self._name(r["by"])
        return web.json_response({"results": res})

    async def scan(self, request):
        user, who = self._user(request)
        body = await self._body(request)
        action = body.get("action")
        if action not in scan.ENABLED_ACTIONS:
            raise _json_error(web.HTTPBadRequest, "Bu amal hozircha yoqilmagan")
        self._need(who, action)
        place = self._place(body) if action == "skladda" else None
        items = [i for i in body.get("items") or [] if isinstance(i, dict)]
        if action == "skladda":
            items = [{**i, "article": ""} for i in items]          # skladga turli artikul keladi
        async with self.sm() as s:
            res = await scan.apply(s, who.tg_id, action, items, place=place)
            unsent = await release.unsent(s, who.tg_id) if who.can("tayyor") else 0
        for r in res:
            if r["by"]:
                r["by_name"] = self._name(r["by"])
        ok = sum(r["result"] == "ok" for r in res)
        if len(res) - ok:
            log.info("Skan (%s, %s): %s ta qabul, %s ta ogohlantirish", action, who.tg_id, ok, len(res) - ok)
        return web.json_response({"results": res, "unsent": unsent})

    # ------------------------------------------------------------------ vipusk
    async def release_create(self, request):
        user, who = self._user(request)
        self._need(who, "tayyor")
        async with self.sm() as s:
            rels = await release.create(s, who.tg_id)
        by = who.name or user.get("first_name", "") or str(who.tg_id)
        for r in rels:
            await self._notify(self._vipuskchilar(r.dept), release.summary(r, by, self.tz), self._app_url(r.id))
        if rels:
            log.info("Vipuskka yuborildi (%s): %s", who.tg_id,
                     ", ".join(f"#{r.id} {r.article}x{r.count}" for r in rels))
        return web.json_response({"releases": [self._rel(r) for r in rels]})

    async def releases(self, request):
        user, who = self._user(request)
        self._need(who, "vipusk")
        async with self.sm() as s:
            v = await release.visible(s, who.scope)
        return web.json_response({k: [self._rel(r) for r in rows] for k, rows in v.items()})

    async def _release_id(self, request) -> int:
        try:
            return int((await self._body(request)).get("id"))
        except (TypeError, ValueError):
            raise _json_error(web.HTTPBadRequest, "Partiya raqami kerak")

    async def release_get(self, request):
        user, who = self._user(request)
        self._need(who, "vipusk")
        rid = await self._release_id(request)
        async with self.sm() as s:
            d = await release.detail(s, rid)
        if d is None or (who.scope and d["release"].dept not in (None, who.scope)):
            raise _json_error(web.HTTPNotFound, f"#{rid} partiya topilmadi")
        return web.json_response({"release": self._rel(d["release"]), "codes": d["codes"], "missing": d["missing"]})

    async def release_finish(self, request):
        user, who = self._user(request)
        self._need(who, "vipusk")
        rid = await self._release_id(request)
        async with self.sm() as s:
            res, n = await release.finish(s, rid, who.tg_id)
            rel = await s.get(release.UCRelease, rid)
        if res == "ok":
            log.info("Vipusk #%s: %s ta kod (%s)", rid, n, who.tg_id)
            await self._notify([rel.created_by], f"✅ Vipusk #{rid} qabul qilindi: {rel.article} × {n} dona "
                                                 f"(vipuskchi: {self._name(who.tg_id)})")
        return web.json_response({"result": res, "count": n, "release": self._rel(rel) if rel else None})

    async def release_return(self, request):
        user, who = self._user(request)
        self._need(who, "vipusk")
        body = await self._body(request)
        try:
            rid = int(body.get("id"))
        except (TypeError, ValueError):
            raise _json_error(web.HTTPBadRequest, "Partiya raqami kerak")
        reason = str(body.get("reason") or "").strip()
        if not reason:
            raise _json_error(web.HTTPBadRequest, "Qaytarish sababini yozing")
        async with self.sm() as s:
            res, n = await release.give_back(s, rid, who.tg_id, reason)
            rel = await s.get(release.UCRelease, rid)
        if res == "ok":
            log.info("Vipusk #%s qaytarildi (%s): %s", rid, who.tg_id, reason)
            await self._notify([rel.created_by], f"↩️ Vipusk #{rid} qaytarildi ({rel.article} × {n} dona).\n"
                                                 f"Sabab: {reason}\nVipuskchi: {self._name(who.tg_id)}")
        return web.json_response({"result": res, "count": n, "release": self._rel(rel) if rel else None})


PAGE = r"""<!doctype html><html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>Skaner</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{--bg:var(--tg-theme-bg-color,#fff);--fg:var(--tg-theme-text-color,#1d2330);--muted:var(--tg-theme-hint-color,#7a8190);
--card:var(--tg-theme-secondary-bg-color,#f2f3f6);--acc:var(--tg-theme-button-color,#2f6fed);--acc-fg:var(--tg-theme-button-text-color,#fff);
--ok:#14a37f;--warn:#d08a10;--bad:#d64545}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.4 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
main{padding:12px 14px 40px;max-width:640px;margin:0 auto}.muted{color:var(--muted);font-size:13px}
.top{display:flex;justify-content:space-between;align-items:flex-start;gap:8px}.top b{font-size:16px}
.net{font-size:12px;padding:2px 8px;border-radius:999px;border:1px solid currentColor;white-space:nowrap}.net.on{color:var(--ok)}.net.off{color:var(--bad)}
.tabs{display:flex;gap:6px;margin:10px 0}.tabs button{flex:1;padding:8px;border-radius:10px;border:1px solid var(--card);background:var(--card);color:var(--fg);font:inherit}
.tabs button.on{background:var(--acc);color:var(--acc-fg)}.tabs .dot{display:inline-block;min-width:18px;padding:0 5px;margin-left:4px;border-radius:9px;background:var(--bad);color:#fff;font-size:12px}
.party{background:var(--card);border-radius:12px;padding:10px 12px;display:flex;justify-content:space-between;align-items:center;gap:8px}
.party button,.link{font:inherit;font-size:13px;border:0;background:none;color:var(--acc);padding:4px}
.big{width:100%;padding:16px;margin:12px 0 8px;border:0;border-radius:14px;background:var(--acc);color:var(--acc-fg);font:600 17px system-ui}
.big.alt{background:var(--card);color:var(--fg);font-weight:500;padding:13px}.big.ok{background:var(--ok);color:#fff}.big:disabled{opacity:.45}
.row{display:flex;gap:8px}input,textarea{flex:1;font:inherit;padding:12px;border-radius:12px;border:1px solid var(--card);background:var(--card);color:var(--fg)}
.row button{font:inherit;padding:0 16px;border-radius:12px;border:0;background:var(--card);color:var(--fg);white-space:nowrap}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin:12px 0}.kpi{background:var(--card);border-radius:12px;padding:8px;text-align:center}
.kpi b{display:block;font-size:20px}.kpi span{font-size:11px;color:var(--muted)}.kpi.ok b{color:var(--ok)}.kpi.warn b{color:var(--warn)}.kpi.bad b{color:var(--bad)}
.list{display:flex;flex-direction:column;gap:6px}.it{border-radius:12px;padding:8px 10px;background:var(--card);border-left:4px solid var(--muted)}
.it.ok{border-color:var(--ok)}.it.dup,.it.order,.it.article,.it.warn{border-color:var(--warn)}.it.notfound,.it.invalid,.it.ambiguous,.it.err{border-color:var(--bad)}
.it.wait{border-color:var(--muted);opacity:.75}.it .c{font-family:ui-monospace,Menlo,monospace;font-size:13px;word-break:break-all}
.it .m{font-size:13px}.it .n{font-size:12px;color:var(--muted)}.it.tap{cursor:pointer}.flash{position:fixed;inset:0;pointer-events:none;opacity:0;transition:opacity .25s}
h4{margin:16px 0 6px;font-size:14px}.chip{font-size:11px;padding:1px 7px;border-radius:999px;border:1px solid currentColor;margin-left:6px}
.chip.kutilmoqda{color:var(--warn)}.chip.vipusk{color:var(--ok)}.chip.qaytarildi{color:var(--bad)}
.codes{display:flex;flex-wrap:wrap;gap:4px}.codes span{font:12px ui-monospace,Menlo,monospace;padding:2px 6px;border-radius:6px;background:var(--card)}
.codes span.v{background:var(--ok);color:#fff}.codes span.x{background:var(--bad);color:#fff}
select{font:inherit;padding:8px;border-radius:10px;border:1px solid var(--card);background:var(--bg);color:var(--fg);max-width:170px}
.place{display:grid;grid-template-columns:1fr 1fr;gap:8px;background:var(--card);border-radius:12px;padding:10px 12px}.place b{font-size:17px}
.it.done{border-color:var(--ok);opacity:.8}.it.ready{border-color:var(--acc)}.it.checking,.it.offline{border-color:var(--muted)}
.err{background:var(--bad);color:#fff;padding:10px;border-radius:12px;margin:10px 0}.note{background:var(--card);padding:10px;border-radius:12px;margin:10px 0}.hide{display:none}
</style></head><body><div id="flash" class="flash"></div><main>
<div class="top"><div><b id="who">…</b><div class="muted" id="roles"></div></div><span id="net" class="net on">onlayn</span></div>
<div id="fatal" class="err hide"></div>
<div id="app" class="hide">
  <div class="tabs" id="tabs"></div>
  <div id="note" class="note hide"></div>
  <div id="scanView">
    <div class="party"><div><div class="muted">Partiya (artikul)</div><b id="party">— birinchi skan belgilaydi</b></div>
      <button id="newparty">Yangi partiya</button></div>
    <button class="big" id="cam">📷 Kamera bilan skanerlash</button>
    <form class="row" id="form"><input id="inp" autocomplete="off" autocapitalize="characters" placeholder="Kod: skaner yoki qo'lda + Enter"><button>OK</button></form>
    <div class="kpis"><div class="kpi ok"><b id="k_ok">0</b><span>qabul</span></div><div class="kpi warn"><b id="k_warn">0</b><span>takror/tartib</span></div>
      <div class="kpi bad"><b id="k_bad">0</b><span>xato</span></div><div class="kpi"><b id="k_q">0</b><span>navbatda</span></div></div>
    <button class="big ok" id="send">📤 Vipuskka yuborish</button>
    <div class="muted" id="today"></div>
    <div class="list" id="list"></div>
  </div>
  <div id="relList" class="hide"><h4>Vipusk kutayotgan partiyalar</h4><div class="list" id="pending"></div>
    <h4>Oxirgilari</h4><div class="list" id="recent"></div></div>
  <div id="relView" class="hide">
    <button class="link" id="back">← Ro'yxat</button>
    <div class="party"><div><div class="muted" id="r_head"></div><b id="r_title"></b><div class="muted" id="r_sub"></div></div><span id="r_chip"></span></div>
    <div class="kpis"><div class="kpi"><b id="v_all">0</b><span>partiyada</span></div><div class="kpi ok"><b id="v_ok">0</b><span>tekshirildi</span></div>
      <div class="kpi warn"><b id="v_left">0</b><span>tekshirilmagan</span></div><div class="kpi bad"><b id="v_extra">0</b><span>ortiqcha</span></div></div>
    <div id="r_actions">
      <button class="big alt" id="vcam">📷 Mahsulotlarni skanerlab tekshirish (ixtiyoriy)</button>
      <form class="row" id="vform"><input id="vinp" autocomplete="off" autocapitalize="characters" placeholder="Tekshirish: kod + Enter"><button>OK</button></form>
      <button class="big ok" id="finish">✅ Vipusk</button>
      <form class="row" id="rform"><input id="reason" maxlength="200" placeholder="Qaytarish sababi"><button>↩️ Qaytarish</button></form>
    </div>
    <div id="r_extra_box" class="hide"><h4>Ortiqcha (partiyada yo'q)</h4><div class="codes" id="r_extra"></div></div>
    <div id="r_left_box" class="hide"><h4>Tekshirilmagan</h4><div class="codes" id="r_left"></div></div>
    <div id="r_missing_box" class="hide"><h4>Yetishmayotgan — partiyaning oxirgi etapdan o'tmagan kodlari</h4><div class="codes" id="r_missing"></div></div>
    <h4>Partiya kodlari</h4><div class="codes" id="r_codes"></div>
  </div>
  <div id="skladView" class="hide">
    <div class="place"><div><div class="muted">Sklad</div><select id="sklad"></select></div>
      <div><div class="muted">Yacheyka</div><b id="cell">—</b><div class="muted">yacheyka QR ini skanerlang</div></div></div>
    <button class="big" id="scam">📷 Skanerlash (yacheyka va mahsulot)</button>
    <form class="row" id="sform"><input id="sinp" autocomplete="off" placeholder="Kod yoki yacheyka (TM_2B4) + Enter"><button>OK</button></form>
    <div class="kpis"><div class="kpi"><b id="s_ready">0</b><span>o'tkazishga</span></div><div class="kpi warn"><b id="s_warn">0</b><span>vipusksiz/takror</span></div>
      <div class="kpi bad"><b id="s_bad">0</b><span>xato</span></div><div class="kpi ok"><b id="s_done">0</b><span>o'tkazildi</span></div></div>
    <button class="big ok" id="transfer">📦 Skladga o'tkazish</button>
    <button class="link" id="sclear">Ro'yxatni tozalash</button>
    <div class="list" id="slist"></div>
  </div>
</div></main>
<script>
const tg = window.Telegram && Telegram.WebApp; if (tg) { tg.ready(); tg.expand(); }
const $ = id => document.getElementById(id);
const Q = "uc_queue_v1", LOG = "uc_log_v1", PARTY = "uc_party_v1";
const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d } catch (e) { return d } };
const save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)) } catch (e) {} };
let queue = load(Q, []), log = load(LOG, []), party = load(PARTY, {}), me = null, tab = null, sending = false, last = {};
let rel = null, verified = new Set(), extra = [];
const initData = tg ? tg.initData : "";
const startRel = new URLSearchParams(location.search).get("r");
const uid = () => Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const norm = t => String(t || "").replace(/\s+/g, "").toUpperCase();

function beep(ok) {
  try { const a = new (window.AudioContext || window.webkitAudioContext)(), o = a.createOscillator(), g = a.createGain();
    o.frequency.value = ok ? 1200 : 300; o.connect(g); g.connect(a.destination); g.gain.value = .15; o.start();
    setTimeout(() => { o.stop(); a.close() }, ok ? 90 : 450); } catch (e) {}
}
function feedback(kind) {
  const ok = kind === "ok", warn = ["dup", "order", "article"].includes(kind);
  beep(ok);
  if (tg && tg.HapticFeedback) tg.HapticFeedback.notificationOccurred(ok ? "success" : warn ? "warning" : "error");
  const f = $("flash"); f.style.background = ok ? "var(--ok)" : warn ? "var(--warn)" : "var(--bad)";
  f.style.opacity = .25; setTimeout(() => f.style.opacity = 0, 180);
}
async function api(path, body) {
  const r = await fetch(path, {method: "POST", headers: {"Content-Type": "application/json", "X-Init-Data": initData},
                               body: JSON.stringify(body || {})});
  let j = {}; try { j = await r.json() } catch (e) {}
  if (!r.ok) { const e = new Error(j.error || ("Server xatosi " + r.status)); e.status = r.status; throw e; }
  return j;
}
function note(msg, bad) { const n = $("note"); n.textContent = msg; n.className = "note" + (bad ? " err" : ""); clearTimeout(note.t);
  note.t = setTimeout(() => n.className = "note hide", 6000); }
function confirmBox(msg) { return new Promise(res => tg && tg.showConfirm ? tg.showConfirm(msg, res) : res(confirm(msg))); }

// ---------------------------------------------------------------- oxirgi etap (skan)
function render() {
  const mine = log.filter(x => x.action === "tayyor");
  $("k_ok").textContent = mine.filter(x => x.result === "ok").length;
  $("k_warn").textContent = mine.filter(x => ["dup", "order", "article"].includes(x.result)).length;
  $("k_bad").textContent = mine.filter(x => ["notfound", "invalid", "ambiguous", "err"].includes(x.result)).length;
  $("k_q").textContent = queue.length;
  const p = party.tayyor; $("party").textContent = p ? p : "— birinchi skan belgilaydi";
  const s = $("send"); s.disabled = !me.unsent || queue.length > 0;
  s.textContent = "📤 Vipuskka yuborish" + (me.unsent ? ` (${me.unsent} ta)` : "");
  const waiting = queue.map(x => ({...x, result: "wait", message: "Navbatda (yuborilmoqda…)"}));
  $("list").innerHTML = waiting.concat(mine.slice().reverse()).slice(0, 60).map(x => {
    let when = ""; if (x.by_name) when = ` · ${esc(x.by_name)}${x.at ? ", " + new Date(x.at).toLocaleString("uz") : ""}`;
    return `<div class="it ${esc(x.result)}"><div class="c">${esc(x.code || x.text)}</div>
      <div class="m">${esc(x.message)}${when}</div>${x.name ? `<div class="n">${esc(x.article)} · ${esc(x.name)}${x.konveyr ? " · " + esc(x.konveyr) : ""}</div>` : ""}</div>`;
  }).join("");
}
function add(text) {
  text = String(text || "").trim(); if (!text) return;
  if (tab === "vipusk") return verify(text);
  if (tab === "skladda") return skAdd(text);
  const now = Date.now();
  if (last[text] && now - last[text] < 3000) return;          // kamera bir QR ni ketma-ket o'qiydi
  last[text] = now;
  queue.push({id: uid(), text, ts: now, action: "tayyor", article: party.tayyor || ""});
  save(Q, queue); render(); flush();
}
async function flush() {
  if (sending || !queue.length || !me) return; sending = true;
  try {
    while (queue.length) {
      const batch = queue.slice(0, 50);
      const j = await api("/api/scan", {action: "tayyor", items: batch});
      setNet(true);
      for (const r of j.results) {
        r.action = "tayyor";
        if (r.result === "ok" && !party.tayyor && r.article) { party.tayyor = r.article; save(PARTY, party); }
        log.push(r);
      }
      const okN = j.results.filter(r => r.result === "ok" && !r.message.startsWith("Qabul qilingan")).length;
      const ma = me.actions.find(x => x.key === "tayyor"); if (ma && okN) ma.today += okN;
      me.unsent = j.unsent;
      if (j.results.length) feedback(j.results.length <= 3 ? j.results[j.results.length - 1].result
                                     : (j.results.every(r => r.result === "ok") ? "ok" : "dup"));
      const done = new Set(j.results.map(r => r.id)); queue = queue.filter(x => !done.has(x.id));
      log = log.slice(-500); save(Q, queue); save(LOG, log); tabs(); render();
    }
  } catch (e) {
    if (e.status === 401 || e.status === 403) fatal(e.message); else setNet(false);
  } finally { sending = false; }
}
$("send").onclick = async () => {
  if (!(await confirmBox(`${me.unsent} ta kod vipuskchiga yuborilsinmi?`))) return;
  try {
    const j = await api("/api/release/create");
    me.unsent = 0; delete party.tayyor; save(PARTY, party); render();
    note(j.releases.length ? "Vipuskchiga yuborildi: " + j.releases.map(r => `#${r.id} ${r.konveyr || "—"} · ${r.article} × ${r.count}`).join("; ")
                           : "Yuboriladigan kod yo'q");
    feedback("ok");
  } catch (e) { note(e.message, true); feedback("err"); }
};

// ---------------------------------------------------------------- vipusk
function relItem(r, tap) {
  return `<div class="it ${r.status === "kutilmoqda" ? "warn" : r.status === "vipusk" ? "ok" : "err"}${tap ? " tap" : ""}" data-id="${r.id}">
    <div><b>#${r.id}</b> · Konveyr ${esc(r.konveyr || "—")} · ${esc(r.article)} × ${r.count}<span class="chip ${esc(r.status)}">${esc(r.status_name)}</span></div>
    <div class="n">${esc(r.name)}</div><div class="n">Seriya ${r.seq_min === r.seq_max ? r.seq_min : r.seq_min + " – " + r.seq_max} · ${esc(r.by)}, ${esc(r.at)}
    ${r.done_by ? " · " + esc(r.done_by) + ", " + esc(r.done_at) : ""}${r.note ? " · Sabab: " + esc(r.note) : ""}</div></div>`;
}
async function loadList() {
  try {
    const j = await api("/api/releases"); setNet(true);
    me.pending = j.pending.length; tabs();
    $("pending").innerHTML = j.pending.map(r => relItem(r, true)).join("") || `<div class="muted">Hozircha yo'q</div>`;
    $("recent").innerHTML = j.recent.map(r => relItem(r, true)).join("") || `<div class="muted">—</div>`;
    document.querySelectorAll("#relList .it.tap").forEach(el => el.onclick = () => openRel(+el.dataset.id));
  } catch (e) { if (e.status === 401 || e.status === 403) fatal(e.message); else setNet(false); }
}
async function openRel(id) {
  try { rel = await api("/api/release", {id}); } catch (e) { note(e.message, true); return; }
  verified = new Set(); extra = []; show("relView"); renderRel();
}
function renderRel() {
  const r = rel.release, codes = rel.codes;
  $("r_head").textContent = `Vipusk #${r.id} · ${r.by}, ${r.at}`;
  $("r_title").textContent = `Konveyr ${r.konveyr || "—"} · ${r.article} × ${r.count}`;
  $("r_sub").textContent = r.name + (r.note ? " · Sabab: " + r.note : "") + (r.done_by ? ` · ${r.status_name}: ${r.done_by}, ${r.done_at}` : "");
  $("r_chip").innerHTML = `<span class="chip ${esc(r.status)}">${esc(r.status_name)}</span>`;
  const started = verified.size > 0 || extra.length > 0;
  $("v_all").textContent = codes.length; $("v_ok").textContent = verified.size;
  $("v_left").textContent = started ? codes.length - verified.size : "—"; $("v_extra").textContent = extra.length;
  $("r_actions").classList.toggle("hide", r.status !== "kutilmoqda");
  const left = codes.filter(c => !verified.has(c.code));
  $("r_left_box").classList.toggle("hide", !started || !left.length);
  $("r_left").innerHTML = left.map(c => `<span>${c.seq}</span>`).join("");
  $("r_extra_box").classList.toggle("hide", !extra.length);
  $("r_extra").innerHTML = extra.map(t => `<span class="x">${esc(t)}</span>`).join("");
  $("r_missing_box").classList.toggle("hide", !rel.missing.length);
  $("r_missing").innerHTML = rel.missing.map(c => `<span title="${esc(c.code)}">${c.seq}</span>`).join("");
  $("r_codes").innerHTML = codes.map(c => `<span class="${verified.has(c.code) ? "v" : ""}" title="${esc(c.code)}">${c.seq}</span>`).join("");
}
function verify(text) {
  const t = norm(text), now = Date.now();
  if (last[t] && now - last[t] < 3000) return; last[t] = now;
  const c = rel && rel.codes.find(c => c.code === t || String(c.seq) === t);
  if (c) { feedback(verified.has(c.code) ? "dup" : "ok"); verified.add(c.code); }
  else { if (!extra.includes(t)) extra.push(t); feedback("err"); }
  renderRel();
}
$("finish").onclick = async () => {
  const left = rel.codes.length - verified.size, started = verified.size > 0 || extra.length > 0;
  let msg = `#${rel.release.id}: ${rel.codes.length} ta kod vipusk qilinsinmi?`;
  if (started && left) msg += `\n${left} ta kod tekshirilmagan.`;
  if (extra.length) msg += `\n${extra.length} ta ortiqcha kod skanerlangan (ular vipuskka kirmaydi).`;
  if (!(await confirmBox(msg))) return;
  try {
    const j = await api("/api/release/finish", {id: rel.release.id});
    const txt = {ok: `✅ Vipusk #${rel.release.id}: ${j.count} ta kod`, done: "Bu partiya allaqachon vipusk qilingan",
                 returned: "Bu partiya qaytarilgan", notfound: "Partiya topilmadi"}[j.result];
    note(txt, j.result !== "ok"); feedback(j.result === "ok" ? "ok" : "dup"); show("relList"); loadList();
  } catch (e) { note(e.message, true); }
};
$("rform").onsubmit = async e => {
  e.preventDefault(); const reason = $("reason").value.trim();
  if (!reason) { note("Qaytarish sababini yozing", true); return; }
  try {
    const j = await api("/api/release/return", {id: rel.release.id, reason});
    note(j.result === "ok" ? `↩️ #${rel.release.id} skanerga qaytarildi` : "Partiya allaqachon yopilgan", j.result !== "ok");
    $("reason").value = ""; show("relList"); loadList();
  } catch (e) { note(e.message, true); }
};
$("back").onclick = () => { show("relList"); loadList(); };

// ---------------------------------------------------------------- sklad
const SK = "uc_sklad_v1";
let sk = load(SK, {sklad: "", cell: "", items: []});
const isProduct = t => /^\d{6}[A-Z]{2}\d{12}$/i.test(t) || /^\d{8}$/.test(t) || /^[0-9A-F]{40}$/i.test(t);
const skSave = () => save(SK, sk);
function skRender() {
  $("cell").textContent = sk.cell || "—";
  const it = sk.items, cnt = st => it.filter(x => st.includes(x.result)).length;
  $("s_ready").textContent = cnt(["ready", "offline", "checking"]); $("s_warn").textContent = cnt(["dup", "order"]);
  $("s_bad").textContent = cnt(["notfound", "invalid", "ambiguous"]); $("s_done").textContent = cnt(["done"]);
  const n = cnt(["ready", "offline"]); const b = $("transfer"); b.disabled = !n;
  b.textContent = "📦 Skladga o'tkazish" + (n ? ` (${n} ta)` : "");
  $("slist").innerHTML = it.slice().reverse().slice(0, 100).map(x => {
    let when = x.by_name ? ` · ${esc(x.by_name)}${x.at ? ", " + new Date(x.at).toLocaleString("uz") : ""}${x.place ? " · " + esc(x.place) : ""}` : "";
    return `<div class="it ${esc(x.result)}"><div class="c">${esc(x.code || x.text)}</div>
      <div class="m">${esc(x.message)}${when}</div><div class="n">${esc(x.sklad)}${x.cell ? " / " + esc(x.cell) : ""}${x.name ? " · " + esc(x.article) + " · " + esc(x.name) : ""}</div></div>`;
  }).join("");
}
async function skCheck(list) {
  try {
    const j = await api("/api/check", {action: "skladda", items: list.map(x => ({id: x.id, text: x.text}))}); setNet(true);
    for (const r of j.results) { const x = sk.items.find(i => i.id === r.id); if (x) Object.assign(x, r, {id: x.id, text: x.text}); }
    const last = j.results[j.results.length - 1]; if (last) feedback(last.result === "ready" ? "ok" : last.result);
  } catch (e) {
    if (e.status === 401 || e.status === 403) fatal(e.message);
    else { setNet(false); list.forEach(x => { x.result = "offline"; x.message = "Tekshirilmadi (oflayn) — o'tkazishda tekshiriladi"; }); }
  }
  skSave(); skRender();
}
function skAdd(text) {
  if (!isProduct(text.replace(/\s+/g, "")) && new RegExp(me.cell_re).test(text)) {      // yacheyka QR
    sk.cell = text; skSave(); skRender(); note("Yacheyka: " + text); beep(true); return;
  }
  const t = norm(text);
  if (sk.items.some(x => norm(x.text) === t && x.result !== "done")) { feedback("dup"); return; }
  if (!sk.sklad) { note("Avval skladni tanlang", true); return; }
  const x = {id: uid(), text: t, sklad: sk.sklad, cell: sk.cell, result: "checking", message: "Tekshirilmoqda…"};
  sk.items.push(x); skSave(); skRender(); skCheck([x]);
}
$("transfer").onclick = async () => {
  const go = sk.items.filter(x => ["ready", "offline"].includes(x.result));
  const noCell = go.filter(x => !x.cell).length;
  if (!(await confirmBox(`${go.length} ta mahsulot skladga o'tkazilsinmi?` + (noCell ? `\n${noCell} tasida yacheyka ko'rsatilmagan.` : "")))) return;
  const groups = {};
  go.forEach(x => (groups[x.sklad + "\u0001" + x.cell] = groups[x.sklad + "\u0001" + x.cell] || []).push(x));
  let ok = 0, bad = 0;
  try {
    for (const k in groups) {
      const [sklad, cell] = k.split("\u0001"), part = groups[k];
      const j = await api("/api/scan", {action: "skladda", place: {sklad, cell}, items: part.map(x => ({id: x.id, text: x.text, ts: Date.now()}))});
      setNet(true);
      for (const r of j.results) {
        const x = sk.items.find(i => i.id === r.id); if (!x) continue;
        Object.assign(x, r, {id: x.id, text: x.text});
        if (r.result === "ok") { x.result = "done"; x.message = "Skladga o'tkazildi"; ok++; } else bad++;
      }
    }
    const a = me.actions.find(x => x.key === "skladda"); if (a) a.today += ok;
    note(`📦 ${ok} ta skladga o'tkazildi` + (bad ? `, ${bad} tasi o'tmadi (ro'yxatda sababi)` : ""), bad > 0);
    feedback(bad ? "dup" : "ok");
  } catch (e) { if (e.status === 401 || e.status === 403) fatal(e.message); else { setNet(false); note(e.message + " — internet qaytganda qayta bosing", true); } }
  skSave(); tabs(); skRender();
};
$("sclear").onclick = async () => {
  if (!sk.items.length || !(await confirmBox("Ro'yxat tozalansinmi? (o'tkazilmaganlari ham o'chadi)"))) return;
  sk.items = []; skSave(); skRender();
};
$("sklad").onchange = () => { sk.sklad = $("sklad").value; skSave(); };
$("sform").onsubmit = e => { e.preventDefault(); const v = $("sinp").value.trim(); if (v) skAdd(v); $("sinp").value = ""; $("sinp").focus(); };
$("scam").onclick = () => camera();

// ---------------------------------------------------------------- umumiy
function show(id) { ["scanView", "relList", "relView", "skladView"].forEach(v => $(v).classList.toggle("hide", v !== id)); }
function setNet(on) { const n = $("net"); n.className = "net " + (on ? "on" : "off"); n.textContent = on ? "onlayn" : "oflayn — saqlanmoqda"; }
function fatal(msg) { const f = $("fatal"); f.textContent = msg; f.classList.remove("hide"); }
function tabs() {
  $("tabs").innerHTML = me.actions.map(a => `<button data-k="${a.key}" class="${a.key === tab ? "on" : ""}">${esc(a.name)}${
    a.key === "vipusk" && me.pending ? `<span class="dot">${me.pending}</span>` : ""}</button>`).join("");
  $("tabs").querySelectorAll("button").forEach(b => b.onclick = () => select(b.dataset.k));
  const a = me.actions.find(x => x.key === "tayyor"); $("today").textContent = a ? `Bugun siz: ${a.today} ta (serverda)` : "";
  const b = me.actions.find(x => x.key === "skladda");
  if (b) $("sclear").textContent = `Ro'yxatni tozalash · bugun skladga: ${b.today} ta`;
}
function select(k) {
  tab = k; tabs();
  if (k === "vipusk") { show("relList"); loadList(); }
  else if (k === "skladda") {
    $("sklad").innerHTML = me.sklads.map(x => `<option ${x === sk.sklad ? "selected" : ""}>${esc(x)}</option>`).join("");
    if (!me.sklads.includes(sk.sklad)) { sk.sklad = me.sklads[0] || ""; skSave(); }
    show("skladView"); skRender();
  } else { show("scanView"); render(); }
}
$("form").onsubmit = e => { e.preventDefault(); add($("inp").value); $("inp").value = ""; $("inp").focus(); };
$("vform").onsubmit = e => { e.preventDefault(); verify($("vinp").value); $("vinp").value = ""; $("vinp").focus(); };
$("newparty").onclick = () => { delete party.tayyor; save(PARTY, party); render(); };
function camera() {
  if (!tg || !tg.showScanQrPopup || !tg.isVersionAtLeast || !tg.isVersionAtLeast("6.4")) {
    alert("Kamera faqat Telegram ilovasida (telefonda) ishlaydi. Kodni qo'lda kiriting."); return; }
  tg.showScanQrPopup({text: "QR kodni ramkaga to'g'rilang — ketma-ket skanerlang"}, t => { add(t); return false; });
}
$("cam").onclick = camera; $("vcam").onclick = camera;
window.addEventListener("online", flush); setInterval(flush, 5000);
(async () => {
  if (!initData) { fatal("Bu sahifani Telegram botdagi \"📱 Skaner\" tugmasi orqali oching."); return; }
  try { me = await api("/api/me"); } catch (e) { fatal(e.message); return; }
  $("who").textContent = me.name; $("roles").textContent = me.role + (me.roles.length ? " · " + me.roles.join(", ") : "");
  if (!me.actions.length) { fatal("Sizga Mini App roli berilmagan. Admin panelda \"Skaner\", \"Vipuskchi\" yoki \"Skladchi\" rolini so'rang."); return; }
  $("app").classList.remove("hide");
  const canV = me.actions.some(a => a.key === "vipusk");
  select(startRel && canV ? "vipusk" : me.actions[0].key);
  if (startRel && canV) openRel(+startRel);
  flush(); if (tab === "tayyor") $("inp").focus();
})();
</script></body></html>"""
