"""
Ishlab chiqarish oqimi bo'yicha hisobot va kod qidiruvi (admin panel, Excel, kunlik hisobot).

Bir kunda: nechta kod yasaldi, nechtasi oxirgi etapdan o'tdi, vipusk qilindi, skladga o'tkazildi - konveyr, artikul
va ishchi kesimida. "Qotib qolgan": tayyor bo'lib UNIC_STALE_HOURS dan ko'p vipusk qilinmagan yoki vipusk qilinib
shuncha vaqt skladga o'tmagan kodlar. dept=None - hamma bo'limlar.
"""
import io
import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from uniccode.models import UCBatch, UCCode, UCCodeEvent, UCProduct, UCRelease
from uniccode.scan import CODE_RE, SEQ_RE, STATUS_NAMES, normalize

ACTIONS = ("tayyor", "vipusk", "skladda")
STAGES = ("yasaldi",) + ACTIONS


def _bounds(session: AsyncSession, start: datetime, end: datetime, local: bool):
    """Postgres - zonali vaqt. SQLite zonasiz saqlaydi: kodlar mahalliy vaqtda, voqealar UTC da yozilgan."""
    if session.bind.dialect.name == "postgresql":
        return start, end
    if local:
        return start.replace(tzinfo=None), end.replace(tzinfo=None)
    return start.astimezone(timezone.utc).replace(tzinfo=None), end.astimezone(timezone.utc).replace(tzinfo=None)


def _aware(d: Optional[datetime], tz: ZoneInfo, local: bool) -> Optional[datetime]:
    if d is None or d.tzinfo:
        return d
    return d.replace(tzinfo=tz) if local else d.replace(tzinfo=timezone.utc)


async def day_report(session: AsyncSession, tz: str, day: date, dept: Optional[str] = None,
                     stale_hours: int = 24) -> dict:
    zone = ZoneInfo(tz)
    start = datetime.combine(day, time(), zone)
    end = start + timedelta(days=1)
    cs, ce = _bounds(session, start, end, local=True)
    es, ee = _bounds(session, start, end, local=False)

    def scoped(q):
        return q.where(UCCode.dept == dept) if dept else q

    konv = func.coalesce(UCCode.series, "")
    blank = lambda: dict.fromkeys(STAGES, 0)        # noqa: E731
    by_konv: Dict[str, dict] = defaultdict(blank)
    by_art: Dict[str, dict] = defaultdict(blank)
    by_user: Dict[int, dict] = defaultdict(lambda: dict.fromkeys(ACTIONS, 0))
    total = blank()

    for k, a, n in (await session.execute(scoped(
            select(konv, UCCode.article, func.count()).where(UCCode.created_at >= cs, UCCode.created_at < ce)
            .group_by(konv, UCCode.article)))).all():
        by_konv[k]["yasaldi"] += n
        by_art[a]["yasaldi"] += n
        total["yasaldi"] += n
    for act, k, a, u, n in (await session.execute(scoped(
            select(UCCodeEvent.action, konv, UCCode.article, UCCodeEvent.user_id, func.count())
            .join(UCCode, UCCode.id == UCCodeEvent.code_id).where(UCCodeEvent.at >= es, UCCodeEvent.at < ee)
            .group_by(UCCodeEvent.action, konv, UCCode.article, UCCodeEvent.user_id)))).all():
        if act not in ACTIONS:
            continue
        by_konv[k][act] += n
        by_art[a][act] += n
        by_user[u][act] += n
        total[act] += n

    arts = list(by_art) or [""]
    names = dict((await session.execute(select(UCCode.article, func.max(UCCode.name)).where(
        UCCode.article.in_(arts)).group_by(UCCode.article))).all())
    names.update((a, n) for a, n in (await session.execute(select(UCProduct.article, UCProduct.name).where(
        UCProduct.article.in_(arts)))).all() if n)
    stale = await stale_codes(session, tz, dept, stale_hours)
    pend = select(func.count()).select_from(UCRelease).where(UCRelease.status == "kutilmoqda")
    if dept:
        pend = pend.where(or_(UCRelease.dept == dept, UCRelease.dept.is_(None)))
    return {
        "sana": day.isoformat(), "jami": total,
        "konveyr": sorted(({"konveyr": k or "—", **v} for k, v in by_konv.items()),
                          key=lambda r: -sum(r[s] for s in STAGES)),
        "artikul": sorted(({"artikul": a, "nomi": names.get(a) or "", **v} for a, v in by_art.items()),
                          key=lambda r: -sum(r[s] for s in STAGES)),
        "ishchi": sorted(({"user_id": u, **v} for u, v in by_user.items()),
                         key=lambda r: -sum(r[a] for a in ACTIONS)),
        "qotib_qolgan": stale,
        "vipusk_kutilmoqda": (await session.execute(pend)).scalar_one(),
    }


async def stale_codes(session: AsyncSession, tz: str, dept: Optional[str], hours: int) -> List[dict]:
    """tayyor > N soat vipusksiz va vipusk > N soat skladsiz - konveyr + artikul bo'yicha guruhlab."""
    zone = ZoneInfo(tz)
    limit = datetime.now(timezone.utc) - timedelta(hours=hours)
    lim = limit if session.bind.dialect.name == "postgresql" else limit.replace(tzinfo=None)
    konv = func.coalesce(UCCode.series, "")
    q = (select(UCCode.status, konv, UCCode.article, func.count(), func.min(UCCode.status_at),
                func.min(UCCode.seq), func.max(UCCode.seq))
         .where(UCCode.status.in_(("tayyor", "vipusk")), UCCode.status_at < lim)
         .group_by(UCCode.status, konv, UCCode.article))
    if dept:
        q = q.where(UCCode.dept == dept)
    out = []
    for st, k, a, n, oldest, smin, smax in (await session.execute(q)).all():
        oldest = _aware(oldest, zone, local=False)
        out.append({"holat": st, "nima_kutilmoqda": "vipusk" if st == "tayyor" else "sklad", "konveyr": k or "—",
                    "artikul": a, "soni": n, "eng_eski": oldest.astimezone(zone) if oldest else None,
                    "seriya": f"{smin}" if smin == smax else f"{smin} – {smax}"})
    return sorted(out, key=lambda r: (r["eng_eski"] is None, r["eng_eski"] or datetime.max.replace(tzinfo=zone)))


async def search(session: AsyncSession, query: str, dept: Optional[str] = None, limit: int = 200) -> List[UCCode]:
    """To'liq kod, 8 xonali seriya (yangi kodlarda noyob, eskilarida bir nechta) yoki 6 xonali artikul."""
    text = normalize(query)
    q = select(UCCode)
    if CODE_RE.match(text):
        q = q.where(UCCode.code == text)
    elif SEQ_RE.match(text):
        q = q.where(or_(UCCode.gseq == int(text), UCCode.seq == int(text)))
    elif re.fullmatch(r"\d{6}", text):
        q = q.where(UCCode.article == text)
    else:
        return []
    if dept:
        q = q.where(UCCode.dept == dept)
    return list((await session.execute(q.order_by(UCCode.id.desc()).limit(limit))).scalars().all())


async def history(session: AsyncSession, code_id: int) -> dict:
    code = await session.get(UCCode, code_id)
    events = (await session.execute(select(UCCodeEvent).where(UCCodeEvent.code_id == code_id)
                                    .order_by(UCCodeEvent.id))).scalars().all()
    batch = await session.get(UCBatch, code.batch_id) if code.batch_id else None
    rel = await session.get(UCRelease, code.release_id) if code.release_id else None
    product = await session.get(UCProduct, code.article)
    place = next((e.place for e in reversed(events) if e.action == "skladda" and e.place), None)
    return {"code": code, "events": list(events), "batch": batch, "release": rel, "product": product, "place": place}


async def where(session: AsyncSession, code_ids: List[int]) -> Dict[int, str]:
    """Skladdagi kodlar uchun joy (oxirgi skladda voqeasidan)."""
    if not code_ids:
        return {}
    rows = (await session.execute(select(UCCodeEvent.code_id, UCCodeEvent.place).where(
        UCCodeEvent.code_id.in_(code_ids), UCCodeEvent.action == "skladda").order_by(UCCodeEvent.id))).all()
    return {cid: p for cid, p in rows if p}


async def series_rows(session: AsyncSession, tz: str, start: date, end: date, dept: Optional[str] = None,
                      shelf_days: int = 0, only_global: bool = True) -> List[list]:
    """1C "Серии номенклатуры" ga yuklash uchun: Номер, Вид номенклатуры, Артикул, Наименование, Дата производства,
    Годен до. Vid ichida raqam bir marta."""
    zone = ZoneInfo(tz)
    cs, ce = _bounds(session, datetime.combine(start, time(), zone),
                     datetime.combine(end, time(), zone) + timedelta(days=1), local=True)
    name = func.coalesce(UCProduct.name, UCCode.name)
    q = (select(UCCode.seq, UCProduct.vid, UCCode.article, name, UCCode.created_at)
         .outerjoin(UCProduct, UCProduct.article == UCCode.article)
         .where(UCCode.created_at >= cs, UCCode.created_at < ce).order_by(UCCode.seq))
    if only_global:
        q = q.where(UCCode.gseq.is_not(None))
    if dept:
        q = q.where(UCCode.dept == dept)
    seen, out = set(), []
    for seq, vid, art, name, created in (await session.execute(q)).all():
        key = (vid or "", seq)
        if key in seen:
            continue
        seen.add(key)
        made = _aware(created, zone, local=True).astimezone(zone).date()
        out.append([str(seq), vid or "", int(art), name or "", made,
                    made + timedelta(days=shelf_days) if shelf_days > 0 else None])
    return out


# ------------------------------------------------------------------ Excel (faqat qiymatlar, formulasiz)
BOLD, FILL = Font(bold=True), PatternFill("solid", fgColor="FFD966")


def _num(v):
    return int(v) if str(v).isdigit() else v


def _sheet(wb: Workbook, title: str, head: list, rows: list, widths: list, first: bool = False):
    ws = wb.active if first else wb.create_sheet(title)
    ws.title = title[:31]
    ws.append(head)
    for c in ws[1]:
        c.font, c.fill = BOLD, FILL
    for r in rows:
        ws.append(r)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"
    return ws


def report_xlsx(rep: dict, user_name) -> bytes:
    wb = Workbook()
    t = rep["jami"]
    _sheet(wb, "Xulosa", ["Ko'rsatkich", "Soni"],
           [["Sana", rep["sana"]], ["Yasaldi", t["yasaldi"]], ["Oxirgi etap (tayyor)", t["tayyor"]],
            ["Vipusk", t["vipusk"]], ["Skladga o'tkazildi", t["skladda"]],
            ["Vipusk kutayotgan partiyalar", rep["vipusk_kutilmoqda"]],
            ["Qotib qolgan kodlar", sum(r["soni"] for r in rep["qotib_qolgan"])]], [32, 14], first=True)
    stages = ["Yasaldi", "Tayyor", "Vipusk", "Skladda"]
    _sheet(wb, "Konveyr", ["Konveyr"] + stages, [[r["konveyr"]] + [r[s] for s in STAGES] for r in rep["konveyr"]],
           [18, 10, 10, 10, 10])
    _sheet(wb, "Artikul", ["Artikul", "Nomi"] + stages,
           [[_num(r["artikul"]), r["nomi"]] + [r[s] for s in STAGES] for r in rep["artikul"]],
           [10, 55, 10, 10, 10, 10])
    _sheet(wb, "Ishchilar", ["Ishchi", "Telegram ID", "Tayyor", "Vipusk", "Skladda"],
           [[user_name(r["user_id"]), r["user_id"]] + [r[a] for a in ACTIONS] for r in rep["ishchi"]],
           [28, 14, 10, 10, 10])
    _sheet(wb, "Qotib qolgan", ["Holat", "Nima kutilmoqda", "Konveyr", "Artikul", "Soni", "Seriya", "Eng eski"],
           [[STATUS_NAMES.get(r["holat"], r["holat"]), r["nima_kutilmoqda"], r["konveyr"], _num(r["artikul"]),
             r["soni"], r["seriya"], r["eng_eski"].strftime("%d.%m.%Y %H:%M") if r["eng_eski"] else ""]
            for r in rep["qotib_qolgan"]],
           [20, 16, 16, 10, 8, 24, 18])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def series_xlsx(rows: List[list]) -> bytes:
    wb = Workbook()
    ws = _sheet(wb, "Seriyalar", ["Номер", "Вид номенклатуры", "Артикул", "Наименование", "Дата производства",
                                  "Годен до"], rows, [12, 30, 10, 55, 16, 12], first=True)
    for row in ws.iter_rows(min_row=2):
        row[0].number_format = "@"
        for c in row[4:6]:
            c.number_format = "DD.MM.YYYY"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
