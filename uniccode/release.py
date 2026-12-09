"""
Vipusk partiyalari (3-bosqich).

Skaner oxirgi etapda kodlarni "tayyor" qiladi va "Vipuskka yuborish" ni bosadi: hali hech qaysi partiyaga
kirmagan tayyor kodlari (konveyr + artikul bo'yicha) partiyalarga bo'linadi va vipuskchilarga xabar ketadi.
Vipuskchi partiyani tekshiradi (yetishmayotgan kodlar - shu partiyaning hali skanerlanmagan kodlari) va
"Vipusk" qiladi (kodlar tayyor -> vipusk) yoki sababini yozib qaytaradi (kodlar tayyor holicha skanerga qaytadi).
Hamma o'zgarishlar shartli UPDATE bilan: ikki kishi bir partiyani bir vaqtda vipusk qilsa ham bir marta yoziladi.
"""
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from uniccode.models import UCCode, UCCodeEvent, UCRelease

PENDING, DONE, RETURNED = "kutilmoqda", "vipusk", "qaytarildi"
STATUS_NAMES = {PENDING: "Kutilmoqda", DONE: "Vipusk qilindi", RETURNED: "Qaytarildi"}
MAX_LIST = 500


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def unsent(session: AsyncSession, user_id: int) -> int:
    """Foydalanuvchi oxirgi etapda skanerlagan, lekin hali vipuskka yubormagan kodlar soni."""
    return (await session.execute(select(func.count()).select_from(UCCode).where(
        UCCode.status == "tayyor", UCCode.release_id.is_(None),
        UCCode.id.in_(select(UCCodeEvent.code_id).where(UCCodeEvent.user_id == user_id,
                                                        UCCodeEvent.action == "tayyor"))))).scalar_one()


async def create(session: AsyncSession, user_id: int) -> List[UCRelease]:
    """Foydalanuvchining yuborilmagan tayyor kodlaridan (konveyr, artikul) bo'yicha partiyalar yasaydi."""
    rows = (await session.execute(
        select(UCCode.id, UCCode.article, UCCode.series, UCCode.name, UCCode.dept, UCCode.seq).where(
            UCCode.status == "tayyor", UCCode.release_id.is_(None),
            UCCode.id.in_(select(UCCodeEvent.code_id).where(UCCodeEvent.user_id == user_id,
                                                            UCCodeEvent.action == "tayyor")))
        .order_by(UCCode.article, UCCode.series, UCCode.seq))).all()
    groups: "OrderedDict[Tuple[str, str], list]" = OrderedDict()
    for r in rows:
        groups.setdefault((r.article, r.series or ""), []).append(r)
    out, now = [], _now()
    for (article, konveyr), items in groups.items():
        rel = UCRelease(created_at=now, created_by=user_id, article=article, konveyr=konveyr or None,
                        name=next((i.name for i in items if i.name), None),
                        dept=next((i.dept for i in items if i.dept), None), count=0,
                        seq_min=min(i.seq for i in items), seq_max=max(i.seq for i in items), status=PENDING)
        session.add(rel)
        await session.flush()
        # Shartli: shu orada boshqa so'rov biriktirib olgan kod qayta olinmaydi.
        got = (await session.execute(
            update(UCCode).where(UCCode.id.in_([i.id for i in items]), UCCode.release_id.is_(None),
                                 UCCode.status == "tayyor")
            .values(release_id=rel.id).execution_options(synchronize_session=False))).rowcount
        if not got:
            await session.delete(rel)
            continue
        rel.count = got
        out.append(rel)
    await session.commit()
    return out


async def visible(session: AsyncSession, dept: Optional[str], limit: int = 30) -> Dict[str, List[UCRelease]]:
    """Vipuskchi ro'yxati: kutilayotganlar (hammasi) va oxirgi bajarilganlar. dept=None - hamma bo'limlar."""
    q = select(UCRelease)
    if dept:
        q = q.where(or_(UCRelease.dept == dept, UCRelease.dept.is_(None)))
    pending = (await session.execute(q.where(UCRelease.status == PENDING).order_by(UCRelease.id))).scalars().all()
    recent = (await session.execute(q.where(UCRelease.status != PENDING).order_by(UCRelease.id.desc())
                                    .limit(limit))).scalars().all()
    return {"pending": list(pending), "recent": list(recent)}


async def detail(session: AsyncSession, release_id: int) -> Optional[dict]:
    """Partiya: kodlari va yetishmayotganlar (shu partiya kodlari yasalgan /kod so'rovidagi, shu konveyr va artikuldagi,
    hali oxirgi etapdan o'tmagan kodlar)."""
    rel = await session.get(UCRelease, release_id)
    if rel is None:
        return None
    codes = (await session.execute(select(UCCode.code, UCCode.seq, UCCode.status, UCCode.batch_id).where(
        UCCode.release_id == rel.id).order_by(UCCode.seq))).all()
    batches = sorted({c.batch_id for c in codes if c.batch_id is not None})
    missing = []
    if batches:
        konv = UCCode.series == rel.konveyr if rel.konveyr else or_(UCCode.series.is_(None), UCCode.series == "")
        missing = (await session.execute(select(UCCode.code, UCCode.seq).where(and_(
            UCCode.batch_id.in_(batches), UCCode.article == rel.article, konv, UCCode.status == "yasaldi"))
            .order_by(UCCode.seq).limit(MAX_LIST))).all()
    return {"release": rel, "codes": [dict(code=c.code, seq=c.seq, status=c.status) for c in codes],
            "missing": [dict(code=c.code, seq=c.seq) for c in missing]}


async def finish(session: AsyncSession, release_id: int, user_id: int) -> Tuple[str, int]:
    """Vipusk: partiya kodlari tayyor -> vipusk. Qaytaradi (natija, o'tgan kodlar soni);
    natija: ok | done | returned | notfound."""
    now = _now()
    got = (await session.execute(update(UCRelease).where(UCRelease.id == release_id, UCRelease.status == PENDING)
                                 .values(status=DONE, done_by=user_id, done_at=now)
                                 .execution_options(synchronize_session=False))).rowcount
    if not got:
        await session.rollback()
        rel = await session.get(UCRelease, release_id)
        return ("notfound" if rel is None else ("done" if rel.status == DONE else "returned")), 0
    ids = [r[0] for r in (await session.execute(select(UCCode.id).where(
        UCCode.release_id == release_id, UCCode.status == "tayyor"))).all()]
    if ids:
        await session.execute(update(UCCode).where(UCCode.id.in_(ids), UCCode.status == "tayyor")
                              .values(status="vipusk", status_at=now).execution_options(synchronize_session=False))
        session.add_all([UCCodeEvent(code_id=i, action="vipusk", status_from="tayyor", user_id=user_id, at=now,
                                     batch=f"V-{release_id}") for i in ids])
    await session.commit()
    return "ok", len(ids)


async def give_back(session: AsyncSession, release_id: int, user_id: int, reason: str) -> Tuple[str, int]:
    """Qaytarish: partiya yopiladi, kodlar tayyor holicha partiyasiz qoladi (skaner qayta yuborishi mumkin)."""
    got = (await session.execute(update(UCRelease).where(UCRelease.id == release_id, UCRelease.status == PENDING)
                                 .values(status=RETURNED, done_by=user_id, done_at=_now(), note=reason[:255] or None)
                                 .execution_options(synchronize_session=False))).rowcount
    if not got:
        await session.rollback()
        rel = await session.get(UCRelease, release_id)
        return ("notfound" if rel is None else ("done" if rel.status == DONE else "returned")), 0
    n = (await session.execute(update(UCCode).where(UCCode.release_id == release_id, UCCode.status == "tayyor")
                               .values(release_id=None).execution_options(synchronize_session=False))).rowcount
    await session.commit()
    return "ok", n


def summary(rel: UCRelease, by_name: str, tz) -> str:
    """Vipuskchiga xabar: 'Konveyr T549: 899385 × 7 dona, seriya 10000130 – 10000136, skaner qildi: Aziz, 15:40'."""
    at = rel.created_at if rel.created_at.tzinfo else rel.created_at.replace(tzinfo=timezone.utc)
    when = at.astimezone(tz).strftime("%H:%M")
    seria = f"{rel.seq_min}" if rel.seq_min == rel.seq_max else f"{rel.seq_min} – {rel.seq_max}"
    return (f"📦 Vipusk #{rel.id}\nKonveyr {rel.konveyr or '—'}: {rel.article} × {rel.count} dona, "
            f"seriya {seria}, skaner qildi: {by_name}, {when}" + (f"\n{rel.name}" if rel.name else ""))
