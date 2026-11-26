"""Google Sheets (Kodlar varag'i) ga bot tashqarisida yozilgan kodlarni bazaga qo'shadi.

Serverda (sana-vaqt Kodlar varag'idagi A ustunidagidek, oxirgisi - kutilgan kodlar soni):
  curl -fsSL https://raw.githubusercontent.com/Abduvohiddev/Taskbot.uz/claude/gifted-knuth-095ih4/uniccode/deploy/import_from_sheet.py \
    | docker exec -i uniccode-bot-1 python - "26/11/2026 11:13:42" 243
Qayta ishga tushirsa zarari yo'q: bor kodlar yozilmaydi, hisoblagichlar eng katta raqamga ko'tariladi.
"""
import asyncio
import re
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from uniccode.config import unic_settings as c
from uniccode.db import make_engine, make_sessionmaker
from uniccode.importer import ImportStats, import_rows
from uniccode.sheets_sync import SheetSync


def read():
    return SheetSync(None, c)._spreadsheet().worksheet(c.GSHEET_WORKSHEET).get("A2:J")


async def main(stamp: str, expected: int):
    created = datetime.strptime(stamp, "%d/%m/%Y %H:%M:%S").replace(tzinfo=ZoneInfo(c.UNIC_TZ))
    code_re = re.compile(rf"^\d{{6}}{c.UNIC_TYPE_CODE}{created:%d%m}\d{{8}}$")
    rows, max_seq = [], {}
    for r in await asyncio.to_thread(read):
        r = (r + [""] * 10)[:10]
        code = r[3].strip()
        if r[0].strip() != stamp or not code_re.match(code):
            continue
        art, seq = code[:6], int(code[-8:])
        max_seq[art] = max(max_seq.get(art, 0), seq)
        rows.append(dict(code=code, article=art, seq=seq, created_at=created, note=r[4] or None,
                         address=r[5] or None, name=r[6] or None, series=r[7] or None,
                         machine=r[8] or None, source="import", synced=True))
    print(f"Jadvaldan topildi: {len(rows)} ta kod, {len(max_seq)} ta artikul ({stamp})")
    if expected and len(rows) != expected:
        print(f"Kutilgan {expected} ta emas - hech narsa yozilmadi.")
        return
    if not rows:
        return
    eng = make_engine(c.database_url)
    async with make_sessionmaker(eng)() as s:
        st = await import_rows(s, rows, max_seq, ImportStats(), filename=f"sheet {stamp}")
    await eng.dispose()
    print(f"Bazaga qo'shildi: {st.inserted} ta (oldin bor edi: {len(rows) - st.inserted}). Hisoblagichlar yangilandi.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit('Ishlatish: ... python - "26/11/2026 11:13:42" 243')
    asyncio.run(main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 0))
