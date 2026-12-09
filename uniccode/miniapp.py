"""
Telegram Mini App: mahsulotlarni skanerlash (hozircha oxirgi etap - "tayyor").

Sahifa /app, API /api/*. Kirish Telegram initData imzosi bilan (bot tokenidan hosil qilingan kalit) - parol yo'q,
foydalanuvchi kimligini Telegram kafolatlaydi; ruxsat esa paneldagi ish rollaridan (skaner, vipuskchi, skladchi).
Skanlar avval telefonda saqlanadi va fonda yuboriladi: internet uzilsa ham ish to'xtamaydi.
"""
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo

from aiohttp import web
from sqlalchemy.ext.asyncio import async_sessionmaker

from uniccode import scan
from uniccode.access import ROLE_NAMES, WORK_ROLES, Access
from uniccode.config import UnicSettings

log = logging.getLogger("uniccode.miniapp")
ACTION_NAMES = {"tayyor": "Oxirgi etap", "vipusk": "Vipusk", "skladda": "Skladga o'tkazish"}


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
    def __init__(self, sm: async_sessionmaker, cfg: UnicSettings, access: Access):
        self.sm, self.cfg, self.access = sm, cfg, access

    def routes(self):
        return [web.get("/app", self.page), web.post("/api/me", self.me), web.post("/api/scan", self.scan)]

    def _user(self, request: web.Request):
        user = verify_init_data(request.headers.get("X-Init-Data", ""), self.cfg.UNIC_BOT_TOKEN,
                                self.cfg.MINIAPP_AUTH_TTL)
        if not user:
            raise _json_error(web.HTTPUnauthorized, "Telegram orqali oching (imzo noto'g'ri yoki eskirgan)")
        who = self.access.who(user["id"])
        if not who:
            raise _json_error(web.HTTPForbidden, f"Ruxsat yo'q. Adminga ID'ingizni yuboring: {user['id']}")
        return user, who

    async def page(self, request):
        return web.Response(text=PAGE, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def me(self, request):
        user, who = self._user(request)
        actions = [a for a in scan.ENABLED_ACTIONS if who.can(a)]
        today = datetime.now(ZoneInfo(self.cfg.UNIC_TZ)).replace(hour=0, minute=0, second=0, microsecond=0)
        async with self.sm() as s:
            done = {a: await scan.counts(s, who.tg_id, a, today.astimezone(timezone.utc)) for a in actions}
        return web.json_response({
            "id": who.tg_id, "name": who.name or user.get("first_name", ""), "role": ROLE_NAMES.get(who.role, who.role),
            "roles": [WORK_ROLES[r] for r in WORK_ROLES if r in who.roles] or (["Hammasi"] if who.is_super else []),
            "actions": [{"key": a, "name": ACTION_NAMES[a], "today": done[a]} for a in actions],
        })

    async def scan(self, request):
        user, who = self._user(request)
        try:
            body = await request.json()
        except ValueError:
            raise _json_error(web.HTTPBadRequest, "JSON kutilgan")
        action = body.get("action")
        if action not in scan.ENABLED_ACTIONS:
            raise _json_error(web.HTTPBadRequest, "Bu amal hozircha yoqilmagan")
        if not who.can(action):
            raise _json_error(web.HTTPForbidden, f"'{ACTION_NAMES[action]}' uchun rolingiz yo'q")
        items = [i for i in body.get("items") or [] if isinstance(i, dict)]
        async with self.sm() as s:
            res = await scan.apply(s, who.tg_id, action, items)
        for r in res:
            if r["by"]:
                u = self.access.get(r["by"])
                r["by_name"] = (u.full_name if u and u.full_name else str(r["by"]))
        ok = sum(r["result"] == "ok" for r in res)
        if len(res) - ok:
            log.info("Skan (%s, %s): %s ta qabul, %s ta ogohlantirish", action, who.tg_id, ok, len(res) - ok)
        return web.json_response({"results": res})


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
.tabs button.on{background:var(--acc);color:var(--acc-fg)}
.party{background:var(--card);border-radius:12px;padding:10px 12px;display:flex;justify-content:space-between;align-items:center;gap:8px}
.party button{font:inherit;font-size:13px;border:0;background:none;color:var(--acc);padding:4px}
.big{width:100%;padding:16px;margin:12px 0 8px;border:0;border-radius:14px;background:var(--acc);color:var(--acc-fg);font:600 17px system-ui}
.row{display:flex;gap:8px}input{flex:1;font:inherit;padding:12px;border-radius:12px;border:1px solid var(--card);background:var(--card);color:var(--fg)}
.row button{font:inherit;padding:0 16px;border-radius:12px;border:0;background:var(--card);color:var(--fg)}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin:12px 0}.kpi{background:var(--card);border-radius:12px;padding:8px;text-align:center}
.kpi b{display:block;font-size:20px}.kpi span{font-size:11px;color:var(--muted)}.kpi.ok b{color:var(--ok)}.kpi.warn b{color:var(--warn)}.kpi.bad b{color:var(--bad)}
.list{display:flex;flex-direction:column;gap:6px}.it{border-radius:12px;padding:8px 10px;background:var(--card);border-left:4px solid var(--muted)}
.it.ok{border-color:var(--ok)}.it.dup,.it.order,.it.article{border-color:var(--warn)}.it.notfound,.it.invalid,.it.ambiguous,.it.err{border-color:var(--bad)}
.it.wait{border-color:var(--muted);opacity:.75}.it .c{font-family:ui-monospace,Menlo,monospace;font-size:13px;word-break:break-all}
.it .m{font-size:13px}.it .n{font-size:12px;color:var(--muted)}.flash{position:fixed;inset:0;pointer-events:none;opacity:0;transition:opacity .25s}
.err{background:var(--bad);color:#fff;padding:10px;border-radius:12px;margin:10px 0}.hide{display:none}
</style></head><body><div id="flash" class="flash"></div><main>
<div class="top"><div><b id="who">…</b><div class="muted" id="roles"></div></div><span id="net" class="net on">onlayn</span></div>
<div id="fatal" class="err hide"></div>
<div id="app" class="hide">
  <div class="tabs" id="tabs"></div>
  <div class="party"><div><div class="muted">Partiya (artikul)</div><b id="party">— birinchi skan belgilaydi</b></div>
    <button id="newparty">Yangi partiya</button></div>
  <button class="big" id="cam">📷 Kamera bilan skanerlash</button>
  <form class="row" id="form"><input id="inp" autocomplete="off" autocapitalize="characters" placeholder="Kod: skaner yoki qo'lda + Enter"><button>OK</button></form>
  <div class="kpis"><div class="kpi ok"><b id="k_ok">0</b><span>qabul</span></div><div class="kpi warn"><b id="k_warn">0</b><span>takror/tartib</span></div>
    <div class="kpi bad"><b id="k_bad">0</b><span>xato</span></div><div class="kpi"><b id="k_q">0</b><span>navbatda</span></div></div>
  <div class="muted" id="today"></div>
  <div class="list" id="list"></div>
</div></main>
<script>
const tg = window.Telegram && Telegram.WebApp; if (tg) { tg.ready(); tg.expand(); }
const $ = id => document.getElementById(id);
const Q = "uc_queue_v1", LOG = "uc_log_v1", PARTY = "uc_party_v1";
const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d } catch (e) { return d } };
const save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)) } catch (e) {} };
let queue = load(Q, []), log = load(LOG, []), party = load(PARTY, {}), me = null, action = null, sending = false, last = {};
const initData = tg ? tg.initData : "";
const uid = () => Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);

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
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
function render() {
  const mine = log.filter(x => x.action === action);
  $("k_ok").textContent = mine.filter(x => x.result === "ok").length;
  $("k_warn").textContent = mine.filter(x => ["dup", "order", "article"].includes(x.result)).length;
  $("k_bad").textContent = mine.filter(x => ["notfound", "invalid", "ambiguous", "err"].includes(x.result)).length;
  $("k_q").textContent = queue.filter(x => x.action === action).length;
  const p = party[action]; $("party").textContent = p ? p : "— birinchi skan belgilaydi";
  const waiting = queue.filter(x => x.action === action).map(x => ({...x, result: "wait", message: "Navbatda (yuborilmoqda…)"}));
  $("list").innerHTML = waiting.concat(mine.slice().reverse()).slice(0, 60).map(x => {
    let when = ""; if (x.by_name) when = ` · ${esc(x.by_name)}${x.at ? ", " + new Date(x.at).toLocaleString("uz") : ""}`;
    return `<div class="it ${esc(x.result)}"><div class="c">${esc(x.code || x.text)}</div>
      <div class="m">${esc(x.message)}${when}</div>${x.name ? `<div class="n">${esc(x.article)} · ${esc(x.name)}${x.konveyr ? " · " + esc(x.konveyr) : ""}</div>` : ""}</div>`;
  }).join("");
}
function add(text) {
  text = String(text || "").trim(); if (!text || !action) return;
  const now = Date.now();
  if (last[text] && now - last[text] < 3000) return;          // kamera bir QR ni ketma-ket o'qiydi
  last[text] = now;
  queue.push({id: uid(), text, ts: now, action, article: party[action] || ""});
  save(Q, queue); render(); flush();
}
async function flush() {
  if (sending || !queue.length) return; sending = true;
  try {
    while (queue.length) {
      const act = queue[0].action, batch = queue.filter(x => x.action === act).slice(0, 50);
      const j = await api("/api/scan", {action: act, items: batch});
      setNet(true);
      for (const r of j.results) {
        r.action = act;
        if (r.result === "ok" && !party[act] && r.article) { party[act] = r.article; save(PARTY, party); }
        log.push(r);
      }
      const okN = j.results.filter(r => r.result === "ok" && !r.message.startsWith("Qabul qilingan")).length;
      const ma = me.actions.find(x => x.key === act); if (ma && okN) { ma.today += okN; tabs(); }
      const mine = j.results.filter(r => r.action === action);   // oflayn navbat bir yo'la ketganda bitta signal
      if (mine.length) feedback(mine.length <= 3 ? mine[mine.length - 1].result : (mine.every(r => r.result === "ok") ? "ok" : "dup"));
      const done = new Set(j.results.map(r => r.id)); queue = queue.filter(x => !done.has(x.id));
      log = log.slice(-500); save(Q, queue); save(LOG, log); render();
    }
  } catch (e) {
    if (e.status === 401 || e.status === 403) { fatal(e.message); }
    else setNet(false);
  } finally { sending = false; }
}
function setNet(on) { const n = $("net"); n.className = "net " + (on ? "on" : "off"); n.textContent = on ? "onlayn" : "oflayn — saqlanmoqda"; }
function fatal(msg) { const f = $("fatal"); f.textContent = msg; f.classList.remove("hide"); }
function tabs() {
  $("tabs").innerHTML = me.actions.map(a => `<button data-k="${a.key}" class="${a.key === action ? "on" : ""}">${esc(a.name)}</button>`).join("");
  $("tabs").querySelectorAll("button").forEach(b => b.onclick = () => { action = b.dataset.k; tabs(); render(); });
  const a = me.actions.find(x => x.key === action); $("today").textContent = a ? `Bugun siz: ${a.today} ta (serverda)` : "";
}
$("form").onsubmit = e => { e.preventDefault(); add($("inp").value); $("inp").value = ""; $("inp").focus(); };
$("newparty").onclick = () => { delete party[action]; save(PARTY, party); render(); };
$("cam").onclick = () => {
  if (!tg || !tg.showScanQrPopup || !tg.isVersionAtLeast || !tg.isVersionAtLeast("6.4")) {
    alert("Kamera faqat Telegram ilovasida (telefonda) ishlaydi. Kodni qo'lda kiriting."); return; }
  tg.showScanQrPopup({text: "QR kodni ramkaga to'g'rilang — ketma-ket skanerlang"}, t => { add(t); return false; });
};
window.addEventListener("online", flush); setInterval(flush, 5000);
(async () => {
  if (!initData) { fatal("Bu sahifani Telegram botdagi \"📱 Skaner\" tugmasi orqali oching."); return; }
  try { me = await api("/api/me"); } catch (e) { fatal(e.message); return; }
  $("who").textContent = me.name; $("roles").textContent = me.role + (me.roles.length ? " · " + me.roles.join(", ") : "");
  if (!me.actions.length) { fatal("Sizga skanerlash roli berilmagan. Admin panelda \"Skaner\" rolini so'rang."); return; }
  action = me.actions[0].key; $("app").classList.remove("hide"); tabs(); render(); flush(); $("inp").focus();
})();
</script></body></html>"""
