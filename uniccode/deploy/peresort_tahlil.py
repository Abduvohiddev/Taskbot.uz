"""1C dagi bir kunlik peresort hujjatlari tahlili: Excel (Xulosa, Hujjatlar, Qatorlar, Muammolar) adminlarga Telegram'da.

Serverda (sana berilmasa - bugun):
  curl -fsSL https://raw.githubusercontent.com/Abduvohiddev/Taskbot.uz/claude/gifted-knuth-095ih4/uniccode/deploy/peresort_tahlil.py \
    | docker exec -i uniccode-bot-1 python - 2026-12-07
"""
import asyncio
import collections
import datetime as dt
import io
import os
import sys
from zoneinfo import ZoneInfo

import aiohttp
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from uniccode.config import unic_settings as c
from uniccode.onec import NotPublished, OneCError
from uniccode.seriya import EMPTY_KEY, fetch_all

DAY = (sys.argv[1] if len(sys.argv) > 1 else "") or os.environ.get("KUN") or \
    dt.datetime.now(ZoneInfo(c.UNIC_TZ)).strftime("%Y-%m-%d")
DOCS = ["Document_ПересортицаТоваров", "Document_ОрдерНаОтражениеПересортицыТоваров"]


def key(v):
    return v if isinstance(v, str) and len(v) == 36 and v != EMPTY_KEY else None


async def by_keys(s, entity, keys, select):
    out, keys = {}, sorted(k for k in keys if k)
    for i in range(0, len(keys), 15):
        flt = " or ".join(f"Ref_Key eq guid'{k}'" for k in keys[i:i + 15])
        try:
            for r in await fetch_all(s, c.ONEC_BASE_URL, entity, {"$filter": flt, "$select": select}):
                out[r["Ref_Key"]] = r
        except NotPublished:
            print(f"  ({entity} OData'ga ochilmagan - nomlar o'rniga kod chiqadi)")
            return out
    return out


async def main():
    d0 = f"{DAY}T00:00:00"
    d1 = (dt.date.fromisoformat(DAY) + dt.timedelta(days=1)).isoformat() + "T00:00:00"
    auth = aiohttp.BasicAuth(c.onec_user, c.onec_password, encoding="utf-8")
    async with aiohttp.ClientSession(auth=auth, timeout=aiohttp.ClientTimeout(total=600)) as s:
        docs = []
        for ent in DOCS:
            try:
                got = await fetch_all(s, c.ONEC_BASE_URL, ent, {
                    "$filter": f"Date ge datetime'{d0}' and Date lt datetime'{d1}' and DeletionMark eq false"})
                print(f"{ent}: {len(got)} ta hujjat")
                docs += [(ent, d) for d in got]
            except NotPublished:
                print(f"{ent}: OData'ga ochilmagan")
        if not docs:
            print(f"{DAY} kuni peresort hujjati topilmadi.")
            return
        lines, nkeys, skeys, wkeys, ukeys = [], set(), set(), set(), set()
        for ent, d in docs:
            wkeys.add(key(d.get("Склад_Key")))
            ukeys.add(key(d.get("Ответственный_Key")))
            tab = next((v for k, v in d.items() if isinstance(v, list) and k.startswith("Товары")), None)
            if tab is None:
                tab = next((v for v in d.values() if isinstance(v, list) and v and isinstance(v[0], dict)), [])
            for r in tab:
                lines.append((ent, d, r))
                for k, v in r.items():
                    if not key(v):
                        continue
                    if "Номенклатур" in k:
                        nkeys.add(v)
                    elif "Сери" in k:
                        skeys.add(v)
                    elif "Склад" in k:
                        wkeys.add(v)
        if lines:
            print("Qator maydonlari:", ", ".join(lines[0][2].keys()))
        nom = await by_keys(s, "Catalog_Номенклатура", nkeys, "Ref_Key,Артикул,Description,ВидНоменклатуры_Key")
        ser = await by_keys(s, "Catalog_СерииНоменклатуры", skeys, "Ref_Key,Номер")
        skl = await by_keys(s, "Catalog_Склады", wkeys, "Ref_Key,Description")
        usr = await by_keys(s, "Catalog_Пользователи", ukeys, "Ref_Key,Description")
        vids = await by_keys(s, "Catalog_ВидыНоменклатуры", {n.get("ВидНоменклатуры_Key") for n in nom.values()},
                             "Ref_Key,Description")

    def N(k):
        n = nom.get(k) or {}
        return (n.get("Артикул") or "").strip(), (n.get("Description") or "").strip(), \
            ((vids.get(n.get("ВидНоменклатуры_Key")) or {}).get("Description") or "").strip()

    def SER(k):
        return ((ser.get(k) or {}).get("Номер") or (k[:8] if k else "")).strip()

    def pick(r, *words, out=False):
        for k, v in r.items():
            kl = k.lower()
            if k.endswith("_Key") and all(w in kl for w in words) and (("оприход" in kl) == out):
                return key(v)
        return None

    rows, issues = [], []
    for ent, d, r in lines:
        n1, n2 = pick(r, "номенклатур"), pick(r, "номенклатур", out=True)
        s1, s2 = pick(r, "сери"), pick(r, "сери", out=True)
        a1, nm1, v1 = N(n1)
        a2, nm2, v2 = N(n2) if n2 else (a1, nm1, v1)
        qty = r.get("Количество") or r.get("КоличествоУпаковок") or 0
        if not s1 and s2:
            tur = "Seriyasiz → seriyali"
        elif s1 and not s2:
            tur = "Seriyali → seriyasiz"
        elif s1 and s2 and s1 != s2:
            tur = "Seriya almashgan"
        elif n2 and n1 != n2:
            tur = "Artikul almashgan"
        else:
            tur = "Boshqa"
        if n2 and n1 != n2 and tur != "Artikul almashgan":
            tur += " + artikul almashgan"
        rows.append([d.get("Number", "").strip(), d.get("Date", "")[:16].replace("T", " "),
                     "Ha" if d.get("Posted") else "Yo'q", (skl.get(key(d.get("Склад_Key"))) or {}).get("Description", ""),
                     (usr.get(key(d.get("Ответственный_Key"))) or {}).get("Description", ""),
                     a1, nm1, v1, SER(s1), a2, nm2, v2, SER(s2), qty, tur, ent.replace("Document_", "")])
    seen = collections.Counter((r[9], r[12]) for r in rows if r[12])
    for r in rows:
        if r[12] and seen[(r[9], r[12])] > 1:
            issues.append(["Bir xil seriya bir necha marta", r[0], r[9], r[12]])
        if r[2] == "Yo'q":
            issues.append(["Hujjat o'tkazilmagan (проведен emas)", r[0], r[5], r[8]])
        if r[14].startswith("Seriyali → seriyasiz"):
            issues.append(["Seriyali tovar seriyasizga o'tgan", r[0], r[5], r[8]])
        if r[7] and r[11] and r[7] != r[11]:
            issues.append(["Vid almashgan", r[0], f"{r[5]} ({r[7]})", f"{r[9]} ({r[11]})"])

    bold, fill = Font(bold=True), PatternFill("solid", fgColor="FFD966")
    wb = Workbook()

    def sheet(title, head, data, widths, first=False):
        ws = wb.active if first else wb.create_sheet(title)
        ws.title = title
        ws.append(head)
        for cl in ws[1]:
            cl.font, cl.fill = bold, fill
        for x in data:
            ws.append(x)
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A2"

    docs_s = collections.OrderedDict()
    for r in rows:
        g = docs_s.setdefault(r[0], [r[0], r[1], r[2], r[3], r[4], 0, 0])
        g[5] += 1
        g[6] += r[13] or 0
    tur_c = collections.Counter(r[14] for r in rows)
    vid_c = collections.Counter(r[11] or r[7] or "?" for r in rows)
    xul = [["Sana", DAY], ["Hujjatlar", len(docs_s)], ["Qatorlar", len(rows)], ["Jami miqdor", sum(r[13] or 0 for r in rows)],
           ["O'tkazilmagan hujjatlar", sum(1 for g in docs_s.values() if g[2] == "Yo'q")], ["Muammolar", len(issues)], [],
           ["Peresort turi", "Qatorlar"]] + [[k, v] for k, v in tur_c.most_common()] + [[], ["Vid (oprixod)", "Qatorlar"]] + \
          [[k, v] for k, v in vid_c.most_common()]
    sheet("Xulosa", ["Ko'rsatkich", "Qiymat"], xul, [34, 14], first=True)
    sheet("Hujjatlar", ["Номер", "Дата", "Проведен", "Склад", "Ответственный", "Qatorlar", "Miqdor"],
          list(docs_s.values()), [14, 17, 9, 28, 24, 9, 9])
    sheet("Qatorlar", ["Номер", "Дата", "Проведен", "Склад", "Ответственный", "Artikul (chiqim)", "Nomi (chiqim)",
                       "Vid (chiqim)", "Seriya (chiqim)", "Artikul (kirim)", "Nomi (kirim)", "Vid (kirim)",
                       "Seriya (kirim)", "Miqdor", "Turi", "Hujjat turi"],
          rows, [14, 17, 9, 24, 20, 10, 45, 20, 12, 10, 45, 20, 12, 8, 26, 30])
    sheet("Muammolar", ["Muammo", "Hujjat", "Chiqim", "Kirim / seriya"], issues or [["Muammo topilmadi"]], [36, 14, 40, 40])
    buf = io.BytesIO()
    wb.save(buf)
    fname = f"Peresort_tahlil_{DAY}.xlsx"
    print(f"\nHujjatlar: {len(docs_s)}, qatorlar: {len(rows)}, muammolar: {len(issues)}")
    for k, v in tur_c.most_common():
        print(f"  {k}: {v}")
    from aiogram import Bot
    from aiogram.types import BufferedInputFile
    bot = Bot(c.UNIC_BOT_TOKEN)
    try:
        for uid in sorted(c.admin_ids):
            await bot.send_document(uid, BufferedInputFile(buf.getvalue(), filename=fname),
                                    caption=f"Peresort tahlili {DAY}: {len(docs_s)} hujjat, {len(rows)} qator",
                                    request_timeout=120)
        print("Excel Telegram'ga yuborildi.")
    except Exception as e:
        path = f"/tmp/{fname}"
        open(path, "wb").write(buf.getvalue())
        print(f"Telegram'ga yuborilmadi ({type(e).__name__}). Fayl konteynerda: {path}\n"
              f"Olish: docker cp uniccode-bot-1:{path} .")
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except OneCError as e:
        print("XATO:", e)
