"""
Mini App skanlari: kodni topish va holatini o'zgartirish (yasaldi -> tayyor -> vipusk -> skladda).

Holat bitta shartli UPDATE bilan o'zgaradi (WHERE status = oldingi holat): ikki kishi bir kodni bir vaqtda
skanerlasa ham faqat bittasi yoziladi, ikkinchisi "allaqachon skanerlangan" oladi. Har skanning telefondagi
ID si (client_id) saqlanadi - internet uzilib, skan qayta yuborilsa ikkinchi marta yozilmaydi.
"""
import binascii
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import List, Optional

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from uniccode.models import UCCode, UCCodeEvent

FLOW = ("yasaldi", "tayyor", "vipusk", "skladda")
STATUS_NAMES = {"yasaldi": "yasaldi", "tayyor": "tayyor (oxirgi etap)", "vipusk": "vipusk qilingan",
                "skladda": "skladda"}
PREV = {"tayyor": "yasaldi", "vipusk": "tayyor", "skladda": "vipusk"}
# Skan bilan bajariladigan amallar (vipusk - partiya bo'yicha, release.py da).
ENABLED_ACTIONS = ("tayyor", "skladda")
CODE_RE = re.compile(r"^(\d{6})([A-Z]{2})(\d{4})(\d{8})$")
SEQ_RE = re.compile(r"^\d{8}$")
MAX_ITEMS = 200


@dataclass
class Result:
    id: str                      # telefondagi skan ID si
    text: str                    # skanerlangan matn
    result: str                  # ok | ready | dup | notfound | ambiguous | order | article | invalid
    message: str
    code: str = ""
    article: str = ""
    name: str = ""
    konveyr: str = ""
    status: str = ""
    by: Optional[int] = None     # dup: kim skanerlagan
    at: str = ""                 # dup: qachon (ISO)
    place: str = ""              # dup: qayerda (sklad / yacheyka)


ERRORS = {"notfound": "Bunday kod bazada yo'q", "invalid": "Bu unikal kod emas",
          "ambiguous": "Bu raqam bir nechta mahsulotda bor - QR dagi to'liq kodni skanerlang"}


def normalize(raw: str) -> str:
    """QR/skaner matnini tozalaydi. RFID EPC hex ko'rinishida kelsa (kodning ASCII baytlari) - kodga aylantiradi."""
    text = re.sub(r"\s+", "", str(raw or "")).upper()
    if len(text) == 40 and re.fullmatch(r"[0-9A-F]+", text):
        try:
            decoded = binascii.unhexlify(text).decode("ascii")
            if CODE_RE.match(decoded):
                return decoded
        except (binascii.Error, UnicodeDecodeError):
            pass
    return text


async def find(session: AsyncSession, text: str):
    """(UCCode | None, xato turi). To'liq kod, yoki faqat 8 xonali seriya (yangi kodlarda noyob)."""
    if CODE_RE.match(text):
        code = (await session.execute(select(UCCode).where(UCCode.code == text))).scalar_one_or_none()
        return code, (None if code else "notfound")
    if SEQ_RE.match(text):
        seq = int(text)
        code = (await session.execute(select(UCCode).where(UCCode.gseq == seq))).scalar_one_or_none()
        if code:
            return code, None
        rows = (await session.execute(select(UCCode).where(UCCode.seq == seq).limit(2))).scalars().all()
        if len(rows) == 1:
            return rows[0], None
        return None, ("ambiguous" if rows else "notfound")
    return None, "invalid"


async def _last_event(session: AsyncSession, code_id: int, action: str) -> Optional[UCCodeEvent]:
    return (await session.execute(
        select(UCCodeEvent).where(UCCodeEvent.code_id == code_id, UCCodeEvent.action == action)
        .order_by(UCCodeEvent.id.desc()).limit(1))).scalar_one_or_none()


def _scan_time(value) -> Optional[datetime]:
    try:
        return datetime.fromtimestamp(float(value) / 1000, tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


async def _explain(session: AsyncSession, r: Result, code_id: int, status: str, action: str) -> None:
    """Kod shu amalga o'tolmaydi: allaqachon o'tgan (kim, qachon, qayerda) yoki oldingi bosqich bajarilmagan."""
    r.status = status
    if FLOW.index(status) >= FLOW.index(action):
        ev = await _last_event(session, code_id, action)
        r.result = "dup"
        r.by = ev.user_id if ev else None
        r.at = ev.at.isoformat() if ev and ev.at else ""
        r.place = (ev.place or "") if ev else ""
        r.message = "Allaqachon skanerlangan" if status == action else f"Bu kod allaqachon {STATUS_NAMES[status]}"
    else:
        r.result = "order"
        r.message = f"Hali {STATUS_NAMES[PREV[action]]} emas (hozir: {STATUS_NAMES[status]}) - o'tkazib bo'lmaydi"


def _fill(r: Result, code: UCCode) -> int:
    r.code, r.article, r.name, r.konveyr = code.code, code.article, code.name or "", code.series or ""
    r.status = code.status
    return code.id


async def check(session: AsyncSession, action: str, items: List[dict]) -> List[dict]:
    """Holatni o'zgartirmasdan tekshiradi (sklad: ro'yxatga qo'shishdan oldin "vipusk qilinganmi?").
    result: ready - o'tkazish mumkin, yoki apply dagi kabi dup / order / notfound / invalid / ambiguous."""
    if action not in PREV:
        raise ValueError(f"Noma'lum amal: {action}")
    out = []
    for it in items[:MAX_ITEMS]:
        raw = str(it.get("text") or "")[:200]
        r = Result(id=str(it.get("id") or "")[:64], text=raw, result="", message="")
        code, err = await find(session, normalize(raw))
        if err:
            r.result, r.message = err, ERRORS[err]
        else:
            code_id = _fill(r, code)
            if r.status == PREV[action]:
                r.result, r.message = "ready", "O'tkazishga tayyor"
            else:
                await _explain(session, r, code_id, r.status, action)
        out.append(asdict(r))
    return out


async def apply(session: AsyncSession, user_id: int, action: str, items: List[dict],
                place: Optional[str] = None, batch: Optional[str] = None) -> List[dict]:
    """items: [{id, text, ts, article}] - article berilsa, kod shu artikulniki bo'lishi shart (partiya nazorati)."""
    if action not in PREV:
        raise ValueError(f"Noma'lum amal: {action}")
    prev, out = PREV[action], []
    for it in items[:MAX_ITEMS]:
        cid = str(it.get("id") or "")[:64] or None
        raw = str(it.get("text") or "")[:200]
        text = normalize(raw)
        r = Result(id=cid or "", text=raw, result="", message="")
        if cid and (await session.execute(select(UCCodeEvent.id).where(UCCodeEvent.client_id == cid))).first():
            r.result, r.message = "ok", "Qabul qilingan (qayta yuborildi)"
            out.append(asdict(r))
            continue
        code, err = await find(session, text)
        if err:
            r.result, r.message = err, ERRORS[err]
            out.append(asdict(r))
            continue
        code_id = _fill(r, code)    # keyingi rollback ORM obyektini eskirtiradi - qiymatlar hozir olinadi
        want = str(it.get("article") or "").strip()
        if want and want != r.article:
            r.result, r.message = "article", f"Boshqa artikul: {r.article} (partiya {want})"
            out.append(asdict(r))
            continue
        now = datetime.now(timezone.utc)
        done = (await session.execute(
            update(UCCode).where(UCCode.id == code_id, UCCode.status == prev)
            .values(status=action, status_at=now).execution_options(synchronize_session=False))).rowcount
        if done == 1:
            session.add(UCCodeEvent(code_id=code_id, action=action, status_from=prev, user_id=user_id, at=now,
                                    scanned_at=_scan_time(it.get("ts")), place=place, batch=batch, client_id=cid))
            try:
                await session.commit()
            except IntegrityError:          # o'sha client_id parallel so'rovda yozilib bo'lgan
                await session.rollback()
                r.result, r.message = "ok", "Qabul qilingan (qayta yuborildi)"
                out.append(asdict(r))
                continue
            r.result, r.status, r.message = "ok", action, "Qabul qilindi"
            out.append(asdict(r))
            continue
        await session.rollback()
        status = (await session.execute(select(UCCode.status).where(UCCode.id == code_id))).scalar_one()
        await _explain(session, r, code_id, status, action)
        out.append(asdict(r))
    return out


async def counts(session: AsyncSession, user_id: int, action: str, since: datetime) -> int:
    """Foydalanuvchi shu vaqtdan beri nechta kodni shu amal bilan o'tkazgan (Mini App sarlavhasi uchun)."""
    return (await session.execute(select(func.count()).select_from(UCCodeEvent).where(
        UCCodeEvent.user_id == user_id, UCCodeEvent.action == action, UCCodeEvent.at >= since))).scalar_one()
