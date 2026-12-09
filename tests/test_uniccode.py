"""@uniccodebot testlari: sqlite (aiosqlite) ustida, Postgres shart emas.

Ishga tushirish: pip install aiosqlite pytest && pytest tests/test_uniccode.py
"""
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

import openpyxl
import pytest

pytest.importorskip("aiosqlite")

from uniccode import generator, importer, parsers  # noqa: E402
from uniccode.db import init_db, make_engine, make_sessionmaker  # noqa: E402
from uniccode.excel_out import build_excel  # noqa: E402
from uniccode.generator import Item  # noqa: E402

TZ = ZoneInfo("Asia/Tashkent")
NOW = datetime(2026, 10, 3, 12, 0, tzinfo=TZ)


def run(coro):
    return asyncio.run(coro)


async def _sm(tmp_path):
    engine = make_engine(f"sqlite+aiosqlite:///{tmp_path / 'uc.db'}")
    await init_db(engine)
    return engine, make_sessionmaker(engine)


def test_format_and_normalize():
    assert generator.normalize_article("x-844088") == "844088"
    assert generator.normalize_article(844088.0) == "844088"
    assert generator.date_part(datetime(2026, 9, 25)) == "2509"
    assert generator.format_code("844088", "CA", "2509", 10002897) == "844088CA250910002897"


def test_generate_sequential_and_new_article(tmp_path):
    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            r1 = await generator.generate(s, [Item("844088", 3), Item("844088", 2, address="TM_6B1")], now=NOW)
        async with sm() as s:
            r2 = await generator.generate(s, [Item("844088", 1)], now=NOW)
        await engine.dispose()
        return r1, r2
    r1, r2 = run(go())
    assert r1.items[0].codes == ["844088CA031010000000", "844088CA031010000001", "844088CA031010000002"]
    assert r1.items[1].codes == ["844088CA031010000003", "844088CA031010000004"]
    assert r2.items[0].codes == ["844088CA031010000005"]


def test_load_batch_rebuilds_files(tmp_path):
    from uniccode import excel_out

    def cells(data):
        return [[c.value for c in r] for r in openpyxl.load_workbook(__import__("io").BytesIO(data)).active.iter_rows()]

    async def go():
        engine, sm = await _sm(tmp_path)
        items = [Item("899385", 3, name="C-BYD Champion", series="T549", machine="BYD", note="T549"),
                 Item("844088", 2, name="Cardinar", series="T535", machine="COB", note="T535")]
        async with sm() as s:
            res = await generator.generate(s, items, source="seriya", now=NOW)
        async with sm() as s:
            batch, again = await generator.load_batch(s, res.batch_id, "Asia/Tashkent")
            missing = await generator.load_batch(s, res.batch_id + 1)
        await engine.dispose()
        return res, batch, again, missing
    res, batch, again, missing = run(go())
    assert missing is None and batch.source == "seriya" and again.total == 5
    assert [ir.codes for ir in again.items] == [ir.codes for ir in res.items]
    assert cells(excel_out.build_seria(again, 2)) == cells(excel_out.build_seria(res, 2))
    assert excel_out.build_rfid_xls(again) == excel_out.build_rfid_xls(res)


def test_rejects_bad_article(tmp_path):
    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            with pytest.raises(ValueError):
                await generator.generate(s, [Item("84408", 1)], now=NOW)
        await engine.dispose()
    run(go())


def test_concurrent_requests_never_collide(tmp_path):
    async def go():
        engine, sm = await _sm(tmp_path)

        async def one():
            async with sm() as s:
                return await generator.generate(s, [Item("814086", 7), Item("825250", 3)], now=NOW)
        results = await asyncio.gather(*[one() for _ in range(10)])
        await engine.dispose()
        return [c for r in results for ir in r.items for c in ir.codes]
    codes = run(go())
    assert len(codes) == 100 and len(set(codes)) == 100


def _legacy_xlsx(path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Датабаза"
    ws.append(["Дата"])
    ws.append(["Дата", "Артикул", "Уникальный код", "Уникальный код"])
    ws.append([datetime(2025, 8, 7, 14, 40), 853205, 10000000, "853205CA082510000000"])
    ws.append([datetime(2025, 8, 7, 14, 40), 853205, 10000001, "853205CA082510000001"])
    ws.append([datetime(2025, 8, 7, 14, 40), 853205, 10000001, "853205CA082510000001"])  # takror
    ws.append([datetime(2026, 1, 3, 9, 55), 899209, 10000004, "899209CA03012610000004"])  # 6 xonali sana
    ws.append([datetime(2026, 9, 18, 22, 19), 844088, 10002896, "844088CA180910002896", "TM_7B1"])
    ws.append([datetime(2025, 8, 9, 12, 15), "x-899071", 10000000, "buzuq"])
    uk = wb.create_sheet("Уник код", 0)  # yasalgan, lekin hali saqlanmagan kod
    uk.append(["CA", "0310", None, 844088, 10002976, "844088CA031010002976", None, 20])
    wb.save(path)


def test_import_then_continue(tmp_path):
    src = tmp_path / "baza.xlsx"
    _legacy_xlsx(src)

    async def go():
        engine, sm = await _sm(tmp_path)
        rows, mx, st = importer.read_legacy(str(src))
        async with sm() as s:
            st = await importer.import_rows(s, rows, mx, st)
        rows2, mx2, st2 = importer.read_legacy(str(src))  # qayta import xavfsiz
        async with sm() as s:
            st2 = await importer.import_rows(s, rows2, mx2, st2)
        async with sm() as s:
            res = await generator.generate(s, [Item("844088", 2), Item("899209", 1), Item("899071", 1)], now=NOW)
        await engine.dispose()
        return st, st2, res
    st, st2, res = run(go())
    assert st.inserted == 5 and st.duplicates_in_file == 1 and st.irregular == 1 and st.invalid == 0
    assert st2.inserted == 0
    assert st.pending_reserved == 1
    assert res.items[0].codes == ["844088CA031010002977", "844088CA031010002978"]
    assert res.items[1].codes == ["899209CA031010000005"]
    assert res.items[2].codes == ["899071CA031010000001"]  # buzuq kod qatoridagi raqam ham hisobga olindi


def _stock_rows():
    hdr = ["Артикул", None, "Номенклатура", None, None, None, "Адрес", "Начальный остаток", "Приход",
           "Расход", "Конечный остаток", "К отбору", "К размещению"]
    def line(art, name, addr, end):
        return [art, None, name, None, None, None, addr, end, None, None, end, None, None]
    return [
        [None] * 13,
        ["Движения товаров на адресных складах"] + [None] * 12,
        ["Параметры:", None, None, "Период: 01/10/2026 - 01/10/2026"] + [None] * 9,
        ["Адрес"] + [None] * 6 + ["Количество упаковок"] + [None] * 5,
        hdr,
        ["TM_9A1"] + [None] * 12,
        line(804066, "X-Co/244/Rich-Ultra/Qaymoq/AL-01/KJ-01/#00", "TM_9A1", 2),
        line(899093, "C-Universal Nakidka Palma/ToqChoko", "TM_9A1", 3),
        line(390181, "FocusEva Cobalt 5D Vanna", "TM_1A1", None),
        line(814220, "C-Co-220/Myunxen/IB8877-01/KJ-01/032", "S_TM-Transit", 5),
        line(450000, "C-Nezamerzayka-20-3L", "S_TM-Transit", 7),
        ["Итого"] + [None] * 12,
    ]


def test_stock_report_selection():
    rep = parsers.parse_stock_report(_stock_rows())
    assert rep and len(rep.lines) == 5 and "01/10/2026" in rep.period
    chosen, skipped = parsers.select_lines(rep, "9,1", only_chexol=False)
    assert [(l.article, l.qty) for l in chosen] == [("804066", 2), ("899093", 3)]
    assert [l.article for l in skipped] == ["390181"]
    chosen, _ = parsers.select_lines(rep, "TM_9A1 S_TM-Transit", only_chexol=True)
    assert [l.article for l in chosen] == ["804066", "814220"]  # nakidka va nezamerzayka chiqmaydi
    assert rep.rows_summary() == {"9": 5, "S_TM-Transit": 12}


def test_list_file_with_series_and_errors():
    rows = [["Артикул", "Кол-во", "Seria", "Наименование"],
            [844088, 3, "T535", "CY-Co-152"],
            ["x-814086", "2", "K1807", None],
            [12345, 1, None, None],
            [844205, 0, None, None],
            ["Итого", 5, None, None]]
    lst = parsers.parse_list(rows)
    assert [(i.article, i.qty, i.series) for i in lst.items] == [("844088", 3, "T535"), ("814086", 2, "K1807")]
    assert lst.items[0].note == "T535"
    assert len(lst.errors) == 2
    headerless = parsers.parse_list([[844088, 2, "P1"], [814086, 1, None]])
    assert [(i.article, i.qty) for i in headerless.items] == [("844088", 2), ("814086", 1)]


def test_excel_output(tmp_path):
    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            r = await generator.generate(s, [Item("844088", 2, address="TM_6B1", series="T1")], now=NOW)
        await engine.dispose()
        return r
    res = run(go())
    p = tmp_path / "o.xlsx"
    p.write_bytes(build_excel(res, title="test"))
    wb = openpyxl.load_workbook(p)
    ws = wb["Kodlar"]
    assert [c.value for c in ws[2]][1:5] == [844088, 10000000, "844088CA031010000000", "TM_6B1"]
    assert wb["Xulosa"].cell(3, 5).value == 2


def test_sheet_sync_uploads_once_and_retries(tmp_path):
    from uniccode.config import UnicSettings
    from uniccode.sheets_sync import SheetSync

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            await generator.generate(s, [Item("844088", 3, address="TM_6B1")], now=NOW)
        sync = SheetSync(sm, UnicSettings(GSHEET_BATCH=2, GSHEET_WORKSHEET="Hammasi"))
        uploaded, fail = [], {"on": True}

        def fake_append(title, values):
            if fail["on"]:
                raise ConnectionError("google ishlamayapti")
            if title == "Hammasi":
                uploaded.extend(values)
        sync._append = fake_append
        with pytest.raises(ConnectionError):
            await sync.sync_once()            # xato bo'lsa kodlar kutib turadi
        assert await sync.pending() == 3
        fail["on"] = False
        assert await sync.sync_once() == 2    # GSHEET_BATCH=2
        assert await sync.sync_once() == 1
        assert await sync.sync_once() == 0    # takror yuklanmaydi
        await engine.dispose()
        return uploaded
    up = run(go())
    assert [v[3] for v in up] == ["844088CA031010000000", "844088CA031010000001", "844088CA031010000002"]
    assert up[0][0] == "03/10/2026 12:00:00" and up[0][4] == "TM_6B1"


def test_catalog_and_series_files(tmp_path):
    import xlrd
    from uniccode import catalog
    from uniccode.excel_out import build_rfid_xls, build_seria

    src = tmp_path / "kat.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Артикул ", "Номенклатура", "Номенклатура.Avto Marka"])
    ws.append([814292, "C-Cobalt-229/Matrix", "COB"])
    ws.append(["x-844088", "CY-Co-152/Alfa", None])
    ws.append([12345, "buzuq", None])
    ws.append([899000, 0, None])  # nomi yo'q - o'tkaziladi
    ws2 = wb.create_sheet("DATABASE")  # sarlavhasiz varaq
    ws2.append([846088, "CY-L3-152/Alfa"])
    ws2.append([814292, "boshqa nom"])   # birinchi varaq ustun turadi
    wb.save(src)
    found = catalog.parse_catalog(str(src))
    assert found == {"814292": ("C-Cobalt-229/Matrix", "COB", None), "844088": ("CY-Co-152/Alfa", None, None),
                     "846088": ("CY-L3-152/Alfa", None, None)}

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            assert await catalog.save_catalog(s, found) == 3
        async with sm() as s:
            prods = await catalog.get_products(s, ["814292", "999999"])
        async with sm() as s:
            res = await generator.generate(s, [
                Item("814292", 2, name=prods["814292"].name, series="F-1795", machine="COB", note="F-1795"),
                Item("844088", 1, name="CY-Co-152/Alfa", series="F-1795", machine="NEX", note="F-1795"),
            ], now=NOW)
        await engine.dispose()
        return prods, res
    prods, res = run(go())
    assert set(prods) == {"814292"} and prods["814292"].marka == "COB"

    p = tmp_path / "s.xlsx"
    p.write_bytes(build_seria(res))
    ws = openpyxl.load_workbook(p).active
    assert [c.value for c in ws[1]][:3] == ["artikul", "nomeklatura ", "konveyr"]
    assert [c.value for c in ws[2]][:7] == [814292, "C-Cobalt-229/Matrix", "F-1795", "COB", "F-1795-COB",
                                            10000000, "814292CA031010000000"]
    assert ws.cell(4, 5).value == "F-1795-NEX" and ws.max_row == 4
    assert ws.cell(1, 9).value is None and [ws.cell(r, 9).value for r in (2, 3, 4)] == [2, 2, 2]

    x = tmp_path / "r.xls"
    x.write_bytes(build_rfid_xls(res))
    sh = xlrd.open_workbook(str(x)).sheet_by_name("STA")
    assert sh.row_values(0)[:4] == ["Artikul", "EPC", "Nomi", "ummumiy  nomi "]
    assert sh.row_values(1)[:4] == [814292.0, "814292CA031010000000", "C-Cobalt-229/Matrix", "F-1795-COB"]
    assert sh.nrows == 4


def test_onec_fetch_paging_retry_and_auth():
    import base64
    from aiohttp import web
    from uniccode import onec

    rows = [{"Ref_Key": f"k{i:04d}", "Артикул": str(810000 + i), "Description": f"qisqa {i}",
             "НаименованиеПолное": f"To'liq nom {i}" if i % 2 else ""} for i in range(25)]
    rows += [{"Ref_Key": "z1", "Артикул": "13072015", "Description": "x", "НаименованиеПолное": "x"},
             {"Ref_Key": "z2", "Артикул": "x-899071", "Description": "Alkantaro", "НаименованиеПолное": ""}]
    seen = {"fail_once": True, "params": []}

    async def handler(request):
        auth = request.headers.get("Authorization", "")
        if auth != "Basic " + base64.b64encode(b"user:pass").decode():
            return web.Response(status=401)
        q = request.rel_url.query
        raw = request.rel_url.raw_query_string
        assert "+" not in raw and "IsFolder%20eq%20false" in raw and "$top=" in raw, raw  # 1C '+' ni tushunmaydi
        seen["params"].append(dict(q))
        if seen["fail_once"]:
            seen["fail_once"] = False
            return web.Response(status=500, text="Информационная база не обнаружена")
        top, skip = int(q["$top"]), int(q["$skip"])
        return web.json_response({"value": rows[skip:skip + top]})

    async def go():
        app = web.Application()
        app.router.add_get("/ERP25/odata/standard.odata/Catalog_Номенклатура", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        base = f"http://127.0.0.1:{port}/ERP25/odata/standard.odata/"
        try:
            got = await onec.fetch_catalog(base, "user", "pass", page=10, delay=0.01)
            with pytest.raises(onec.OneCError):
                await onec.fetch_catalog(base, "user", "xato", page=10, delay=0.01)
        finally:
            await runner.cleanup()
        return got
    got = run(go())
    assert len(got) == 26                       # 25 + x-899071, 8 xonali artikul tashlandi
    assert got["810001"] == ("To'liq nom 1", None, None) and got["810002"] == ("qisqa 2", None, None)
    assert got["899071"] == ("Alkantaro", None, None)
    p = seen["params"][-1]
    assert p["$orderby"] == "Ref_Key" and p["$filter"] == "IsFolder eq false and DeletionMark eq false"
    assert [x["$skip"] for x in seen["params"][1:4]] == ["0", "10", "20"]   # 500 dan keyin qayta urinish


def test_seriya_report_from_1c():
    from aiohttp import web
    from uniccode import seriya

    S_TM, S_TIKUV, S_VOZ = "sk-tm", "sk-tikuv", "sk-voz"
    P1, FEFO, NONE = "p-1", "p-fefo", "p-none"
    vids = [
        {"Ref_Key": "g1", "Description": "Chexol", "IsFolder": True, "DeletionMark": False},
        {"Ref_Key": "v1", "Description": "Cardinar Chexol", "IsFolder": False, "DeletionMark": False,
         "Parent_Key": "g1", "ИспользоватьСерии": True, "ПолитикаУчетаСерий_Key": NONE,
         "ПолитикиУчетаСерий": [{"LineNumber": "1", "Склад_Key": S_TM, "Политика_Key": P1},
                                {"LineNumber": "2", "Склад_Key": S_VOZ, "Политика_Key": FEFO}]},
        {"Ref_Key": "v2", "Description": "Torpedka", "IsFolder": False, "DeletionMark": False,
         "Parent_Key": "g1", "ИспользоватьСерии": False, "ПолитикаУчетаСерий_Key": seriya.EMPTY_KEY,
         "ПолитикиУчетаСерий": []},
        {"Ref_Key": "v3", "Description": "Focus EVA", "IsFolder": False, "DeletionMark": False,
         "ИспользоватьСерии": True, "ПолитикаУчетаСерий_Key": P1, "ПолитикиУчетаСерий": []},
    ]
    data = {
        "Catalog_ВидыНоменклатуры": vids,
        "Catalog_ПолитикиУчетаСерий": [{"Ref_Key": P1, "Description": "Управление остатками серий 1"},
                                       {"Ref_Key": FEFO, "Description": "_Управление по FEFO остатками серий"},
                                       {"Ref_Key": NONE, "Description": "Серии не используются"}],
        "Catalog_Склады": [{"Ref_Key": S_TM, "Description": "Sergeli Chexol TM Sklad"},
                           {"Ref_Key": S_TIKUV, "Description": "Tikuv (chexol sehh)"},
                           {"Ref_Key": S_VOZ, "Description": "Vazvrat Sklad"}],
        "Catalog_Номенклатура": [
            {"Ref_Key": "n1", "Артикул": "814292", "Description": "C-Cobalt", "ВидНоменклатуры_Key": "v1"},
            {"Ref_Key": "n2", "Артикул": "761134", "Description": "Torpedka Cobalt", "ВидНоменклатуры_Key": "v2"},
            {"Ref_Key": "n3", "Артикул": "390398", "Description": "FocusEva Cobalt", "ВидНоменклатуры_Key": "v3"},
        ],
    }

    hidden = set()

    async def handler(request):
        if request.match_info["entity"] in hidden:
            return web.json_response({"odata.error": {"code": "8", "message": {
                "lang": "ru", "value": f"Сущность '{request.match_info['entity']}' не найдена"}}}, status=404)
        rows = data[request.match_info["entity"]]
        q = request.rel_url.query
        top, skip = int(q["$top"]), int(q["$skip"])
        assert q["$orderby"] == "Ref_Key"
        return web.json_response({"value": rows[skip:skip + top]})

    async def go():
        app = web.Application()
        app.router.add_get("/odata/{entity}", handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        try:
            return await seriya.fetch_series_data(f"http://127.0.0.1:{port}/odata/", "", "", page=2, delay=0.01)
        finally:
            await runner.cleanup()

    got = run(go())
    assert len(got["vids"]) == 4 and len(got["noms"]) == 3
    assert seriya.summary(got) == "Vidlar: 3. Seriya 1 yoqilgan: 2, yoqilmagan: 1."
    from io import BytesIO
    wb = openpyxl.load_workbook(BytesIO(seriya.build_report(got)))
    rows = {r[1]: r for r in wb["Vidlar"].iter_rows(min_row=2, values_only=True)}
    head = next(wb["Vidlar"].iter_rows(max_row=1, values_only=True))
    assert head[8:] == ("Sergeli Chexol TM Sklad", "Vazvrat Sklad")
    cc = rows["Cardinar Chexol"]
    assert cc[:6] == ("Chexol", "Cardinar Chexol", "Ha", "Серии не используются", 1, "Ha")
    assert cc[6] == "Sergeli Chexol TM Sklad" and cc[7] == "Vazvrat Sklad"
    assert rows["Torpedka"][5] == "Yo'q" and rows["Torpedka"][2] == "Yo'q"
    assert rows["Focus EVA"][5] == "Ha" and "umumiy" in rows["Focus EVA"][6]
    arts = {r[2]: r for r in wb["Artikullar"].iter_rows(min_row=2, values_only=True)}
    assert arts[814292][4] == "Ha" and arts[761134][4] == "Yo'q"

    # Politikalar OData'ga ochilmagan: 404 qayta urinilmaydi, nomlar Cardinar Chexol namunasidan olinadi
    hidden.add("Catalog_ПолитикиУчетаСерий")
    got = run(go())
    assert got["pols"] is None and got["missing"] == ["Catalog_ПолитикиУчетаСерий"]
    assert seriya.summary(got).startswith("Vidlar: 3. Seriya 1 yoqilgan: 2, yoqilmagan: 1.")
    wb = openpyxl.load_workbook(BytesIO(seriya.build_report(got)))
    rows = {r[1]: r for r in wb["Vidlar"].iter_rows(min_row=2, values_only=True)}
    assert rows["Cardinar Chexol"][3] == "Серии не используются" and rows["Cardinar Chexol"][8] == "Управление остатками серий 1"
    assert rows["Cardinar Chexol"][9].startswith("Nomi noma'lum politika")   # FEFO: namunada Vazvrat yo'q
    assert rows["Focus EVA"][5] == "Ha"


def test_sheets_split_chexol_polik_and_rebuild(tmp_path):
    from uniccode import catalog
    from uniccode.config import UnicSettings
    from uniccode.sheets_sync import SheetSync, category

    cfg = UnicSettings(GSHEET_WORKSHEET="Hammasi")
    assert category("Focus EVA", None, cfg) == "polik" and category("Polik 3D", "x", cfg) == "polik"
    assert category("Cardinar Chexol", "Kia (EVA)", cfg) == "chexol"       # vid nomdan ustun
    assert category("Skidka tovarlar (vozvrat yo'q)", "C-Co-255", cfg) == "chexol"
    assert category(None, "Co (Tpe polik) Qora Gilam", cfg) == "polik"
    assert category(None, "FocusEva Cobalt 5D Vanna", cfg) == "polik"
    assert category(None, "C-Cobalt-229/Matrix", cfg) == "chexol" and category(None, None, cfg) == "chexol"

    src = tmp_path / "res.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["Вид номенклатура", "Артикул", "Наименование"])
    wb.active.append(["Focus EVA", "x-390398", "FocusEva Cobalt 5D Vanna"])
    wb.active.append(["Cardinar Chexol", "x-814292", "C-Cobalt-229/Matrix"])
    wb.save(src)
    found = catalog.parse_catalog(str(src))
    assert found["390398"] == ("FocusEva Cobalt 5D Vanna", None, "Focus EVA")

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            await catalog.save_catalog(s, found)
            await catalog.save_catalog(s, {"390398": ("FocusEva Cobalt 5D Vanna", None, None)})  # vid saqlanadi
            await generator.generate(s, [Item("814292", 2), Item("390398", 1), Item("736031", 1, name="L3 (Tpe polik)")],
                                     now=NOW)
        sync = SheetSync(sm, cfg)
        sheets = {}
        sync._append = lambda title, values: sheets.setdefault(title, []).extend(values)
        sync._clear = lambda title: sheets.__setitem__(title, [])
        assert await sync.sync_once() == 4
        first = {k: sorted(v[3] for v in vs) for k, vs in sheets.items()}
        c = await sync.rebuild(page=3)
        assert await sync.pending() == 0
        await engine.dispose()
        return first, sheets, c
    first, sheets, c = run(go())
    assert first["Hammasi"] == ["390398CA031010000000", "736031CA031010000000",
                                "814292CA031010000000", "814292CA031010000001"]
    assert first["Polik"] == ["390398CA031010000000", "736031CA031010000000"]
    assert first["Chexol"] == ["814292CA031010000000", "814292CA031010000001"]
    assert c == {"all": 4, "chexol": 2, "polik": 2}
    assert {k: len(v) for k, v in sheets.items()} == {"Hammasi": 4, "Chexol": 2, "Polik": 2}
    row = next(v for v in sheets["Polik"] if v[1] == 390398)
    assert row[6] == "FocusEva Cobalt 5D Vanna" and row[9] == "Focus EVA"


def test_admin_panel_roles_events_ai_and_dashboard(tmp_path):
    """Panel: bir martalik kirish, rollar (superadmin / bo'lim admini), CSRF, dashboard, xatolar jurnali, AI."""
    import logging
    import re as _re
    from types import SimpleNamespace

    from aiohttp.test_utils import TestClient, TestServer

    from uniccode import catalog, dept, stats
    from uniccode.access import Access
    from uniccode.ai import AI
    from uniccode.config import UnicSettings
    from uniccode.events import DBLogHandler
    from uniccode.models import UCEvent
    from uniccode.notify import Notifier
    from uniccode.panel import Panel

    cfg = UnicSettings(UNIC_ADMIN_IDS="1", UNIC_BOT_TOKEN="t", PANEL_URL="http://test", UNIC_TZ="Asia/Tashkent")

    calls = []

    class FakeMessages:
        async def create(self, **kw):
            calls.append(kw)
            return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="AI: tarmoq uzildi")])

    ai = AI(cfg, client=SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages())))
    sent = []

    async def send(chat_id, text):
        sent.append((chat_id, text))

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            await catalog.save_catalog(s, {"390398": ("FocusEva Cobalt", None, "Focus EVA"),
                                           "814292": ("C-Cobalt-229", None, "Cardinar Chexol")})
            await generator.generate(s, [Item("390398", 3), Item("814292", 2)], user_id=7, username="ali")
            assert await dept.assign(s, cfg) == 2
            d_all = await stats.dashboard(s, cfg.UNIC_TZ)
            d_pol = await stats.dashboard(s, cfg.UNIC_TZ, "polik")

        access = Access(sm, cfg)
        await access.refresh()
        assert access.who(1).is_super and access.who(5) is None    # ro'yxatda yo'q - ruxsat yo'q

        handler = DBLogHandler(sm)
        task = handler.start()
        lg = logging.getLogger("uniccode.sheets")
        lg.addHandler(handler)
        for _ in range(3):
            lg.warning("Google Sheets sinxronlash xatosi: timeout")
        await asyncio.sleep(0.2)
        lg.removeHandler(handler)
        task.cancel()

        notifier = Notifier(sm, cfg, access, ai, send)
        panel = Panel(sm, cfg, access, ai, notifier)
        client = TestClient(TestServer(panel.app()))
        await client.start_server()
        out = {}
        try:
            out["anon"] = (await client.get("/")).status
            out["bad_token"] = (await client.get("/login?t=xyz")).status
            link = panel.issue_login(1)
            r = await client.get(link.replace("http://test", ""), allow_redirects=False)
            out["login"] = r.status
            client.session.cookie_jar.update_cookies(r.cookies)
            out["reuse"] = (await client.get(link.replace("http://test", ""))).status   # bir martalik
            html = await (await client.get("/")).text()
            out["dash"] = "Kunlik kodlar" in html and "Chexol" in html
            html = await (await client.get("/users")).text()
            csrf = _re.search(r"name='csrf' value='([0-9a-f]+)'", html).group(1)
            out["no_csrf"] = (await client.post("/users", data={"tg_id": "55", "full_name": "X", "role": "admin",
                                                               "dept": "polik"})).status
            await client.post("/users", data={"csrf": csrf, "tg_id": "55", "full_name": "Polik Admin",
                                              "role": "admin", "dept": "polik"})
            # bo'lim admini sifatida kirish
            client.session.cookie_jar.clear()
            r = await client.get(panel.issue_login(55).replace("http://test", ""), allow_redirects=False)
            client.session.cookie_jar.update_cookies(r.cookies)
            html = await (await client.get("/users")).text()
            csrf = _re.search(r"name='csrf' value='([0-9a-f]+)'", html).group(1)
            html = await (await client.post("/users", data={"csrf": csrf, "tg_id": "66", "full_name": "Chexolchi",
                                                            "role": "user", "dept": "chexol"})).text()
            out["cross_dept"] = "ruxsatingiz" in html
            html = await (await client.post("/users", data={"csrf": csrf, "tg_id": "77", "full_name": "Polikchi",
                                                            "role": "user", "dept": "polik"})).text()
            out["own_dept"] = "Saqlandi" in html
            html = await (await client.get("/?dept=chexol")).text()   # bo'lim admini faqat o'z bo'limini ko'radi
            out["scoped"] = "<b>3</b>" in html and "class='tabs'" not in html
            out["errors_page"] = "Google Sheets sinxronlash xatosi" in await (await client.get("/errors")).text()
        finally:
            await client.close()

        out["alerted"] = await notifier.alert_once()
        out["alert_again"] = await notifier.alert_once()     # 5 daqiqa ichida qayta yuborilmaydi
        out["reports"] = await notifier.daily_report()
        async with sm() as s:
            evs = (await s.execute(select(UCEvent).order_by(UCEvent.id))).scalars().all()
        await engine.dispose()
        return d_all, d_pol, access, out, evs

    from sqlalchemy import select
    d_all, d_pol, access, out, evs = run(go())
    assert d_all["jami"]["jami"] == 5 and d_all["bolimlar_30_kun"] == {"polik": 3, "chexol": 2}
    assert d_pol["jami"]["bugun"] == 3 and d_pol["top_foydalanuvchilar"][0]["kodlar"] == 3
    assert sum(d_all["kunlik"]["polik"]) == 3 and sum(d_all["kunlik"]["chexol"]) == 2
    assert out["anon"] == 401 and out["bad_token"] == 401 and out["login"] == 302 and out["reuse"] == 401
    assert out["dash"] and out["no_csrf"] == 403
    assert (out["cross_dept"], out["own_dept"], out["scoped"], out["errors_page"]) == (True, True, True, True)
    assert access.who(55).role == "admin" and access.who(55).dept == "polik" and access.who(77).dept == "polik"
    assert access.who(66) is None
    warn = [e for e in evs if e.source == "sheets"]
    assert len(warn) == 1 and warn[0].count == 3 and warn[0].notified and warn[0].ai_text == "AI: tarmoq uzildi"
    assert out["alerted"] >= 1 and out["alert_again"] == 0
    assert out["reports"] == 2                                       # hammasi (superadmin) + polik (bo'lim admini)
    assert {c for c, _ in sent} == {1, 55} and any("Kunlik hisobot — Polik" in t for c, t in sent if c == 55)
    assert calls[0]["model"] == "claude-opus-5-5" and calls[0]["fallbacks"] == "default"
    assert calls[0]["betas"] == ["server-side-fallback-2026-07-01"] and calls[0]["output_config"] == {"effort": "low"}


def test_gemini_provider_and_model_pick():
    from types import SimpleNamespace

    from uniccode.ai import AI, pick_gemini_model
    from uniccode.config import UnicSettings

    names = ["models/gemini-2.0-flash", "models/gemini-2.5-flash", "models/gemini-2.5-flash-lite",
             "models/gemini-3.0-flash-preview", "models/gemini-2.5-pro", "models/gemini-2.5-flash-image"]
    assert pick_gemini_model(names) == "gemini-2.5-flash"
    assert pick_gemini_model(["models/gemini-pro"]) is None

    cfg = UnicSettings(GEMINI_API_KEY="k")
    assert cfg.ai_provider == "gemini" and cfg.ai_enabled
    assert UnicSettings(ANTHROPIC_API_KEY="a").ai_provider == "claude"
    assert not UnicSettings().ai_enabled

    calls = []

    class Models:
        async def list(self):
            async def gen():
                for n in names:
                    yield SimpleNamespace(name=n, supported_actions=["generateContent"])
            return gen()

        async def generate_content(self, model, contents, config):
            calls.append((model, contents, config.system_instruction[:20]))
            return SimpleNamespace(text="Gemini: tarmoq uzilgan")

    ai = AI(cfg, client=SimpleNamespace(aio=SimpleNamespace(models=Models())))
    assert ai.provider == "gemini"
    assert run(ai.explain_errors([{"xabar": "timeout"}])) == "Gemini: tarmoq uzilgan"
    assert calls[0][0] == "gemini-2.5-flash" and "timeout" in calls[0][1]


def test_transient_network_errors_do_not_alert(tmp_path):
    from datetime import timedelta, timezone
    from types import SimpleNamespace
    from sqlalchemy import select
    from uniccode.models import UCEvent
    from uniccode.notify import Notifier

    sent = []

    async def send(uid, text):
        sent.append(text)

    async def explain(items):
        return None

    cfg = SimpleNamespace(admin_ids={1}, PANEL_URL="")
    ai = SimpleNamespace(explain_errors=explain)

    async def go():
        engine, sm = await _sm(tmp_path)
        now = datetime.now(timezone.utc)
        n = Notifier(sm, cfg, None, ai, send)
        async with sm() as s:
            s.add_all([
                UCEvent(level="error", source="telegram", message="Failed to fetch updates - reset", count=2,
                        created_at=now, last_at=now),
                UCEvent(level="warning", source="ai", message="AI (Gemini) server xatosi 503", count=1,
                        created_at=now - timedelta(hours=2), last_at=now - timedelta(hours=2)),
            ])
            await s.commit()
        first = await n.alert_once()                      # faqat qisqa uzilishlar: xabar yo'q
        async with sm() as s:
            s.add(UCEvent(level="error", source="bot", message="Kutilmagan xato: KeyError", created_at=now, last_at=now))
            await s.commit()
        second = await n.alert_once()                     # haqiqiy xato: yuboriladi, uzilish qo'shilmaydi
        n._last_alert = None
        async with sm() as s:
            s.add(UCEvent(level="error", source="telegram", message="Sleep for 5 seconds and try again", count=9,
                          created_at=now, last_at=now))
            await s.commit()
        third = await n.alert_once()                      # bir soatda 11 marta: doimiy muammo
        async with sm() as s:
            evs = {e.message[:12]: e.notified for e in (await s.execute(select(UCEvent))).scalars()}
        await engine.dispose()
        return first, second, third, evs
    first, second, third, evs = run(go())
    assert (first, second, third) == (0, 1, 2)
    assert len(sent) == 2 and "KeyError" in sent[0] and "reset" not in sent[0] and "Sleep for" in sent[1]
    assert all(evs.values())


# ---------------------------------------------------------------- umumiy hisoblagich, holatlar, Mini App

def _init_data(token, user, auth_date=None, **extra):
    """Telegram WebApp initData ni imzolab yasaydi (test uchun)."""
    import hashlib
    import hmac
    import json
    import time
    from urllib.parse import urlencode
    data = {"auth_date": str(int(auth_date or time.time())), "query_id": "AAH", "user": json.dumps(user), **extra}
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    data["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(data)


def test_migration_adds_status_columns_to_existing_db(tmp_path):
    """Eski sxemadagi baza: yangi ustunlar qo'shiladi, eski ma'lumot saqlanadi, gseq noyob."""
    import sqlite3
    from sqlalchemy.exc import IntegrityError
    db = tmp_path / "old.db"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE uc_codes (id INTEGER PRIMARY KEY AUTOINCREMENT, code VARCHAR(32) UNIQUE NOT NULL,
            article VARCHAR(16) NOT NULL, seq BIGINT NOT NULL, created_at DATETIME NOT NULL, note VARCHAR(255),
            address VARCHAR(64), name VARCHAR(255), series VARCHAR(128), batch_id INTEGER, source VARCHAR(16),
            synced BOOLEAN NOT NULL DEFAULT 0);
        CREATE TABLE uc_users (tg_id BIGINT PRIMARY KEY, full_name VARCHAR(128), role VARCHAR(16), dept VARCHAR(16),
            active BOOLEAN NOT NULL DEFAULT 1, added_by BIGINT, created_at DATETIME);
        INSERT INTO uc_codes (code, article, seq, created_at, source, synced)
            VALUES ('844088CA031010000005', '844088', 10000005, '2026-10-03 12:00:00', 'bot', 1);
        INSERT INTO uc_users (tg_id, full_name, role, active) VALUES (9, 'Eski', 'user', 1);
    """)
    con.commit()
    con.close()

    async def go():
        engine = make_engine(f"sqlite+aiosqlite:///{db}")
        await init_db(engine)
        await init_db(engine)                      # ikkinchi marta ham xatosiz
        sm = make_sessionmaker(engine)
        from uniccode.models import UCCode, UCUser
        async with sm() as s:
            c = (await s.execute(__import__("sqlalchemy").select(UCCode))).scalar_one()
            u = await s.get(UCUser, 9)
            row = (c.code, c.status, c.gseq, u.roles)
            s.add_all([UCCode(code="A", article="1", seq=1, created_at=NOW, gseq=777),
                       UCCode(code="B", article="1", seq=2, created_at=NOW, gseq=777)])
            try:
                await s.commit()
                dup_blocked = False
            except IntegrityError:
                dup_blocked = True
        await engine.dispose()
        return row, dup_blocked
    row, dup_blocked = run(go())
    assert row == ("844088CA031010000005", "yasaldi", None, "")
    assert dup_blocked


def test_global_sequence_is_unique_across_articles(tmp_path):
    from sqlalchemy import func, select
    from uniccode.models import UCCode, UCCounter, UCSeq

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:   # eski (har artikul alohida) kodlar
            await generator.generate(s, [Item("761018", 3), Item("844088", 2)], now=NOW)
            await s.execute(__import__("sqlalchemy").update(UCCounter).where(UCCounter.article == "761018")
                            .values(last_seq=10037697))
            await s.commit()
        async with sm() as s:
            r1 = await generator.generate(s, [Item("899385", 2), Item("844088", 1)], now=NOW, global_seq=True)

        async def one(art):
            async with sm() as s:
                return await generator.generate(s, [Item(art, 3)], now=NOW, global_seq=True)
        rs = await asyncio.gather(*(one(a) for a in ("812087", "812087", "390181", "761018", "844088")))
        async with sm() as s:
            g = [r[0] for r in (await s.execute(select(UCCode.gseq).where(UCCode.gseq.is_not(None)))).all()]
            counter_844 = (await s.get(UCCounter, "844088")).last_seq
            last_global = (await s.get(UCSeq, "global")).last_seq
            n_codes = (await s.execute(select(func.count()).select_from(UCCode))).scalar_one()
        # import umumiy hisoblagichni orqada qoldirmaydi
        rows = [dict(code="812087CA0310" + "10099999", article="812087", seq=10099999, created_at=NOW,
                     note=None, source="import", synced=True)]
        async with sm() as s:
            await importer.import_rows(s, rows, {"812087": 10099999}, importer.ImportStats())
            after_import = (await s.get(UCSeq, "global")).last_seq
        await engine.dispose()
        return r1, rs, g, counter_844, last_global, n_codes, after_import
    r1, rs, g, counter_844, last_global, n_codes, after_import = run(go())
    assert r1.items[1].codes == ["844088CA031010037698"]          # eng katta raqamdan keyin, artikul tartibida
    assert r1.items[0].codes == ["899385CA031010037699", "899385CA031010037700"]
    assert len(g) == len(set(g)) == 3 + 15 and max(g) == last_global == 10037715
    assert counter_844 >= 10037700 and n_codes == 5 + 18
    assert after_import == 10099999


def test_init_data_signature():
    from uniccode.miniapp import verify_init_data
    ok = _init_data("123:ABC", {"id": 42, "first_name": "Aziz"})
    assert verify_init_data(ok, "123:ABC", 3600)["id"] == 42
    assert verify_init_data(ok, "999:XYZ", 3600) is None                       # boshqa bot tokeni
    assert verify_init_data(ok.replace("Aziz", "Bobur"), "123:ABC", 3600) is None   # o'zgartirilgan
    old = _init_data("123:ABC", {"id": 42}, auth_date=1)
    assert verify_init_data(old, "123:ABC", 3600) is None                      # eskirgan
    assert verify_init_data("", "123:ABC", 3600) is None


def test_scan_flow_duplicates_order_article_and_offline_resend(tmp_path):
    from sqlalchemy import func, select
    from uniccode import scan
    from uniccode.models import UCCode, UCCodeEvent

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            old = await generator.generate(s, [Item("844088", 2), Item("812087", 2)], now=NOW)
            new = await generator.generate(s, [Item("899385", 3, series="T549", name="C-BYD")], now=NOW,
                                           global_seq=True)
        a, b, c = new.items[0].codes
        hexed = a.encode().hex().upper()
        out = {}
        async with sm() as s:
            out["first"] = await scan.apply(s, 10, "tayyor", [
                {"id": "x1", "text": a, "ts": 1765000000000, "article": "899385"},
                {"id": "x2", "text": " " + b.lower() + " "},            # bo'sh joy, kichik harf
                {"id": "x3", "text": c[-8:]},                            # faqat 8 xona (umumiy - noyob)
                {"id": "x4", "text": "899385CA0310" + "99999999"},       # bazada yo'q
                {"id": "x5", "text": "salom"},
                {"id": "x6", "text": old.items[0].codes[0][-8:]},        # eski raqam 2 ta artikulda bor
                {"id": "x7", "text": old.items[0].codes[1], "article": "899385"},   # boshqa artikul
            ])
        async with sm() as s:
            out["again"] = await scan.apply(s, 11, "tayyor", [{"id": "y1", "text": hexed}])     # boshqa odam, EPC hex
        async with sm() as s:
            out["resend"] = await scan.apply(s, 10, "tayyor", [{"id": "x1", "text": a}])       # oflayn qayta yuborish
        async with sm() as s:
            out["order"] = await scan.apply(s, 12, "skladda", [{"id": "z1", "text": a}])       # vipusksiz skladga
        async with sm() as s:   # ikki kishi bir kodni bir vaqtda
            pass

        async def both(uid, cid):
            async with sm() as s:
                return (await scan.apply(s, uid, "tayyor", [{"id": cid, "text": old.items[1].codes[0]}]))[0]["result"]
        out["race"] = sorted(await asyncio.gather(both(20, "r1"), both(21, "r2")))
        async with sm() as s:
            out["events"] = (await s.execute(select(func.count()).select_from(UCCodeEvent))).scalar_one()
            out["statuses"] = dict((await s.execute(select(UCCode.code, UCCode.status))).all())
            out["today"] = await scan.counts(s, 10, "tayyor", NOW.replace(year=2000))
        await engine.dispose()
        return out, (a, b, c)
    out, (a, b, c) = run(go())
    res = {r["id"]: r for r in out["first"]}
    assert [res[i]["result"] for i in ("x1", "x2", "x3", "x4", "x5", "x6", "x7")] == \
        ["ok", "ok", "ok", "notfound", "invalid", "ambiguous", "article"]
    assert res["x1"]["konveyr"] == "T549" and res["x3"]["code"] == c
    again = out["again"][0]
    assert again["result"] == "dup" and again["by"] == 10 and again["code"] == a and again["at"]
    assert out["resend"][0]["result"] == "ok" and out["resend"][0]["message"].startswith("Qabul qilingan")
    assert out["order"][0]["result"] == "order"
    assert out["race"] == ["dup", "ok"]
    assert out["events"] == 4 and out["today"] == 3                 # x1, x2, x3 + poyga g'olibi
    assert out["statuses"][a] == "tayyor" and list(out["statuses"].values()).count("tayyor") == 4


def test_miniapp_http_auth_roles_and_scan(tmp_path):
    from aiohttp.test_utils import TestClient, TestServer
    from uniccode.access import Access, SKANER
    from uniccode.config import UnicSettings
    from uniccode.miniapp import MiniApp
    from uniccode.panel import Panel

    cfg = UnicSettings(UNIC_ADMIN_IDS="1", UNIC_BOT_TOKEN="123:ABC", PANEL_URL="http://test")

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            res = await generator.generate(s, [Item("899385", 2)], now=NOW, global_seq=True)
        access = Access(sm, cfg)
        await access.refresh()
        su = access.who(1)
        assert await access.save_user(su, 50, "Aziz", "user", "chexol", [SKANER, "noma'lum"]) == ""
        assert await access.save_user(su, 51, "Kodchi", "user", "chexol") == ""
        panel = Panel(sm, cfg, access, None, None, MiniApp(sm, cfg, access))
        client = TestClient(TestServer(panel.app()))
        await client.start_server()
        h = lambda uid: {"X-Init-Data": _init_data("123:ABC", {"id": uid, "first_name": "T"})}
        out = {}
        try:
            r = await client.get("/app")
            out["page"] = (r.status, "showScanQrPopup" in await r.text())
            out["dashboard_locked"] = (await client.get("/")).status                  # panel o'zi yopiq qoladi
            out["no_sig"] = (await client.post("/api/me")).status
            out["stranger"] = (await client.post("/api/me", headers=h(999))).status
            out["me"] = await (await client.post("/api/me", headers=h(50))).json()
            out["me_norole"] = await (await client.post("/api/me", headers=h(51))).json()
            body = {"action": "tayyor", "items": [{"id": "a1", "text": res.items[0].codes[0], "ts": 1}]}
            out["norole_scan"] = (await client.post("/api/scan", json=body, headers=h(51))).status
            out["vipusk"] = (await client.post("/api/scan", json={"action": "vipusk", "items": []},
                                               headers=h(50))).status
            out["scan"] = await (await client.post("/api/scan", json=body, headers=h(50))).json()
            body["items"][0]["id"] = "a2"
            out["dup"] = await (await client.post("/api/scan", json=body, headers=h(1))).json()   # superadmin
        finally:
            await client.close()
            await engine.dispose()
        return out
    out = run(go())
    assert out["page"] == (200, True) and out["dashboard_locked"] == 401
    assert out["no_sig"] == 401 and out["stranger"] == 403
    assert out["me"]["roles"] == ["Skaner (oxirgi etap)"] and [a["key"] for a in out["me"]["actions"]] == ["tayyor"]
    assert out["me_norole"]["actions"] == [] and out["norole_scan"] == 403 and out["vipusk"] == 400
    assert out["scan"]["results"][0]["result"] == "ok"
    d = out["dup"]["results"][0]
    assert d["result"] == "dup" and d["by_name"] == "Aziz"


def test_release_group_missing_finish_and_return(tmp_path):
    from sqlalchemy import func, select
    from uniccode import release, scan
    from uniccode.models import UCCode, UCCodeEvent

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            b1 = await generator.generate(s, [Item("899385", 5, series="T549", name="C-BYD"),
                                              Item("812087", 2, series="F-1795")], now=NOW, global_seq=True)
        t549, f1795 = b1.items[0].codes, b1.items[1].codes
        out = {}
        async with sm() as s:
            await scan.apply(s, 10, "tayyor", [{"id": f"a{i}", "text": c} for i, c in enumerate(t549[:4] + f1795)])
            await scan.apply(s, 11, "tayyor", [{"id": "b0", "text": t549[4]}])    # boshqa skaner
            out["unsent"] = await release.unsent(s, 10)
        async with sm() as s:
            rels = await release.create(s, 10)
            out["rels"] = [(r.article, r.konveyr, r.count, r.seq_min, r.seq_max) for r in rels]
        async with sm() as s:
            out["again"] = len(await release.create(s, 10))                         # ikkinchi marta - bo'sh
            out["unsent_after"] = await release.unsent(s, 10)
        rid = rels[0].id if rels[0].article == "899385" else rels[1].id
        other = rels[1].id if rid == rels[0].id else rels[0].id
        async with sm() as s:
            d = await release.detail(s, rid)
            out["codes"] = [c["code"] for c in d["codes"]]
        async with sm() as s:   # 2 vipuskchi bir vaqtda
            pass

        async def fin(uid):
            async with sm() as s:
                return await release.finish(s, rid, uid)
        out["finish"] = sorted(await asyncio.gather(fin(20), fin(21)))
        async with sm() as s:
            out["statuses"] = dict((await s.execute(select(UCCode.code, UCCode.status))).all())
            out["vip_events"] = (await s.execute(select(func.count()).select_from(UCCodeEvent)
                                                 .where(UCCodeEvent.action == "vipusk"))).scalar_one()
            out["ret_done"] = await release.give_back(s, rid, 20, "x")              # vipusk qilingan - qaytmaydi
        async with sm() as s:
            out["ret"] = await release.give_back(s, other, 20, "Qutisi yirtilgan")
        async with sm() as s:
            out["unsent_ret"] = await release.unsent(s, 10)
            v = await release.visible(s, None)
            out["visible"] = (len(v["pending"]), sorted(r.status for r in v["recent"]))
        await engine.dispose()
        return out, t549, f1795
    out, t549, f1795 = run(go())
    s = lambda c: int(c[-8:])
    assert out["unsent"] == 6 and out["again"] == 0 and out["unsent_after"] == 0
    assert sorted(out["rels"]) == sorted([("899385", "T549", 4, s(t549[0]), s(t549[3])),
                                          ("812087", "F-1795", 2, s(f1795[0]), s(f1795[1]))])
    assert out["codes"] == t549[:4]          # boshqa skanerning kodi bu partiyaga kirmaydi
    assert out["finish"] == [("done", 0), ("ok", 4)]
    assert [out["statuses"][c] for c in t549] == ["vipusk"] * 4 + ["tayyor"] and out["vip_events"] == 4
    assert out["ret_done"] == ("done", 0) and out["ret"] == ("ok", 2) and out["unsent_ret"] == 2
    assert out["visible"] == (0, ["qaytarildi", "vipusk"])


def test_release_missing_codes_and_miniapp_vipusk_flow(tmp_path):
    from aiohttp.test_utils import TestClient, TestServer
    from uniccode.access import SKANER, VIPUSK, Access
    from uniccode.config import UnicSettings
    from uniccode.miniapp import MiniApp
    from uniccode.panel import Panel

    cfg = UnicSettings(UNIC_ADMIN_IDS="1", UNIC_BOT_TOKEN="123:ABC", PANEL_URL="http://test",
                       MINIAPP_URL="https://kod.test/app")
    sent = []

    async def send(chat_id, text, url=None):
        sent.append((chat_id, text, url))

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            res = await generator.generate(s, [Item("899385", 4, series="T549", name="C-BYD Champion")], now=NOW,
                                           global_seq=True)
        codes = res.items[0].codes
        async with sm() as s:   # bo'lim (odatda 1C vidi bo'yicha dept.assign qo'yadi)
            await s.execute(__import__("sqlalchemy").text("UPDATE uc_codes SET dept = 'chexol'"))
            await s.commit()
        access = Access(sm, cfg)
        await access.refresh()
        su = access.who(1)
        await access.save_user(su, 50, "Aziz", "user", "chexol", [SKANER])
        await access.save_user(su, 60, "Vali", "user", "chexol", [VIPUSK])
        await access.save_user(su, 61, "Polik vipuskchi", "user", "polik", [VIPUSK])
        await access.save_user(su, 62, "Chexol vipuskchi (o'chiq)", "user", "chexol", [VIPUSK])
        await access.set_active(su, 62, False)
        client = TestClient(TestServer(Panel(sm, cfg, access, None, None, MiniApp(sm, cfg, access, send)).app()))
        await client.start_server()
        h = lambda uid: {"X-Init-Data": _init_data("123:ABC", {"id": uid, "first_name": "T"})}
        out = {}
        try:
            body = {"action": "tayyor", "items": [{"id": f"s{i}", "text": c} for i, c in enumerate(codes[:3])]}
            out["scan_unsent"] = (await (await client.post("/api/scan", json=body, headers=h(50))).json())["unsent"]
            out["me50"] = await (await client.post("/api/me", headers=h(50))).json()
            out["scanner_list"] = (await client.post("/api/releases", headers=h(50))).status
            created = await (await client.post("/api/release/create", headers=h(50))).json()
            rid = created["releases"][0]["id"]
            out["me60"] = await (await client.post("/api/me", headers=h(60))).json()
            out["list"] = await (await client.post("/api/releases", headers=h(60))).json()
            out["detail"] = await (await client.post("/api/release", json={"id": rid}, headers=h(60))).json()
            out["polik_detail"] = (await client.post("/api/release", json={"id": rid}, headers=h(61))).status
            out["no_reason"] = (await client.post("/api/release/return", json={"id": rid}, headers=h(60))).status
            out["finish"] = await (await client.post("/api/release/finish", json={"id": rid}, headers=h(60))).json()
            out["again"] = await (await client.post("/api/release/finish", json={"id": rid}, headers=h(60))).json()
        finally:
            await client.close()
            await engine.dispose()
        return out, codes, rid
    out, codes, rid = run(go())
    assert out["scan_unsent"] == 3 and out["me50"]["unsent"] == 3 and out["scanner_list"] == 403
    assert [a["key"] for a in out["me50"]["actions"]] == ["tayyor"]
    assert [a["key"] for a in out["me60"]["actions"]] == ["vipusk"] and out["me60"]["pending"] == 1
    assert [r["id"] for r in out["list"]["pending"]] == [rid]
    d = out["detail"]
    assert [c["code"] for c in d["codes"]] == codes[:3] and [c["code"] for c in d["missing"]] == codes[3:]
    assert d["release"]["by"] == "Aziz" and d["release"]["konveyr"] == "T549"
    assert out["polik_detail"] == 404 and out["no_reason"] == 400
    assert out["finish"]["result"] == "ok" and out["finish"]["count"] == 3 and out["again"]["result"] == "done"
    # xabarlar: faqat shu bo'limning faol vipuskchisiga (tugma shu partiyani ochadi), keyin skanerga natija
    assert [(c, u) for c, _, u in sent] == [(60, f"https://kod.test/app?r={rid}"), (50, None)]
    assert "Konveyr T549: 899385 × 3 dona" in sent[0][1] and "skaner qildi: Aziz" in sent[0][1]
    assert sent[1][1].startswith(f"✅ Vipusk #{rid} qabul qilindi")


def test_sklad_check_and_transfer_with_place(tmp_path):
    from aiohttp.test_utils import TestClient, TestServer
    from sqlalchemy import select
    from uniccode import release, scan
    from uniccode.access import SKLAD, Access
    from uniccode.config import UnicSettings
    from uniccode.miniapp import MiniApp
    from uniccode.models import UCCode, UCCodeEvent
    from uniccode.panel import Panel

    cfg = UnicSettings(UNIC_ADMIN_IDS="1", UNIC_BOT_TOKEN="123:ABC", PANEL_URL="http://test",
                       UNIC_SKLADLAR="TM sklad, Chilonzor")

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            res = await generator.generate(s, [Item("899385", 4, series="T549")], now=NOW, global_seq=True)
        c = res.items[0].codes
        async with sm() as s:                      # 3 tasi oxirgi etap, 2 tasi vipusk
            await scan.apply(s, 10, "tayyor", [{"id": f"t{i}", "text": x} for i, x in enumerate(c[:3])])
            rel = (await release.create(s, 10))[0]
        async with sm() as s:                      # partiyadan bittasini chiqarib, qolganini vipusk qilamiz
            await s.execute(__import__("sqlalchemy").update(UCCode).where(UCCode.code == c[2]).values(release_id=None))
            await s.commit()
            await release.finish(s, rel.id, 20)
        access = Access(sm, cfg)
        await access.refresh()
        await access.save_user(access.who(1), 70, "Skladchi", "user", "chexol", [SKLAD])
        client = TestClient(TestServer(Panel(sm, cfg, access, None, None, MiniApp(sm, cfg, access)).app()))
        await client.start_server()
        h = {"X-Init-Data": _init_data("123:ABC", {"id": 70, "first_name": "S"})}
        out = {}
        try:
            out["me"] = await (await client.post("/api/me", headers=h)).json()
            items = [{"id": f"k{i}", "text": x} for i, x in enumerate(c)] + [{"id": "kx", "text": "TM_2B4"}]
            out["check"] = (await (await client.post("/api/check", json={"action": "skladda", "items": items},
                                                     headers=h)).json())["results"]
            body = {"action": "skladda", "items": items[:3]}
            out["no_place"] = (await client.post("/api/scan", json=body, headers=h)).status
            out["bad_sklad"] = (await client.post("/api/scan", json={**body, "place": {"sklad": "Boshqa"}},
                                                  headers=h)).status
            out["bad_cell"] = (await client.post("/api/scan", json={**body, "place": {"sklad": "TM sklad",
                                                                                      "cell": "2B4 ;"}},
                                                 headers=h)).status
            ok = {**body, "place": {"sklad": "TM sklad", "cell": "TM_2B4"}}
            out["scan"] = (await (await client.post("/api/scan", json=ok, headers=h)).json())["results"]
            again = {"action": "skladda", "place": {"sklad": "Chilonzor"}, "items": [{"id": "z", "text": c[0]}]}
            out["again"] = (await (await client.post("/api/scan", json=again, headers=h)).json())["results"][0]
            out["tayyor_forbidden"] = (await client.post("/api/scan", json={"action": "tayyor", "items": []},
                                                         headers=h)).status
            async with sm() as s:
                out["events"] = (await s.execute(select(UCCodeEvent.place).where(UCCodeEvent.action == "skladda"))
                                 ).scalars().all()
                out["statuses"] = [(await s.execute(select(UCCode.status).where(UCCode.code == x))).scalar_one()
                                   for x in c]
        finally:
            await client.close()
            await engine.dispose()
        return out
    out = run(go())
    assert [a["key"] for a in out["me"]["actions"]] == ["skladda"]
    assert out["me"]["sklads"] == ["TM sklad", "Chilonzor"] and out["me"]["cell_re"]
    assert [r["result"] for r in out["check"]] == ["ready", "ready", "order", "order", "invalid"]
    assert "vipusk qilingan emas" in out["check"][2]["message"]
    assert out["no_place"] == 400 and out["bad_sklad"] == 400 and out["bad_cell"] == 400
    assert [r["result"] for r in out["scan"]] == ["ok", "ok", "order"]
    a = out["again"]
    assert a["result"] == "dup" and a["place"] == "TM sklad / TM_2B4" and a["by_name"] == "Skladchi"
    assert out["tayyor_forbidden"] == 403
    assert out["events"] == ["TM sklad / TM_2B4"] * 2
    assert out["statuses"] == ["skladda", "skladda", "tayyor", "yasaldi"]


def test_flow_report_stale_search_history_and_series(tmp_path):
    import io as _io
    from datetime import date as _date, timedelta, timezone
    from sqlalchemy import update
    from uniccode import catalog, flowstats, release, scan
    from uniccode.models import UCCode

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            await catalog.save_catalog(s, {"899385": ("C-BYD Champion", None, "Nakidka Individual"),
                                           "812087": ("C-N3-150/Palma", None, "Cardinar Chexol")})
            r = await generator.generate(s, [Item("899385", 4, series="T549"), Item("812087", 3, series="F-1795")],
                                         global_seq=True, user_id=5, username="kodchi")
            old = await generator.generate(s, [Item("899385", 1)], now=NOW)            # eski (har artikul) kod
        a, b = r.items[0].codes, r.items[1].codes
        async with sm() as s:
            await scan.apply(s, 10, "tayyor", [{"id": x, "text": x} for x in a + b[:2]])
            rel = [x for x in await release.create(s, 10) if x.article == "899385"][0]
            await release.finish(s, rel.id, 20)
            await scan.apply(s, 30, "skladda", [{"id": "s" + x, "text": x} for x in a[:3]], place="TM sklad / TM_2B4")
            # 812087 tayyor kodlari 2 kun oldin tayyor bo'lgan - qotib qolgan
            await s.execute(update(UCCode).where(UCCode.code.in_(b[:2])).values(
                status_at=(datetime.now(timezone.utc) - timedelta(days=2)).replace(tzinfo=None)))
            await s.commit()
        today = datetime.now(TZ).date()
        async with sm() as s:
            rep = await flowstats.day_report(s, "Asia/Tashkent", today)
            other_day = await flowstats.day_report(s, "Asia/Tashkent", today - timedelta(days=5))
            found_code = await flowstats.search(s, a[0])
            found_seq = await flowstats.search(s, a[0][-8:])
            found_art = await flowstats.search(s, "899385")
            hist = await flowstats.history(s, found_code[0].id)
            places = await flowstats.where(s, [c.id for c in found_art])
            series = await flowstats.series_rows(s, "Asia/Tashkent", today, today, shelf_days=365)
            series_all = await flowstats.series_rows(s, "Asia/Tashkent", _date(2026, 1, 1), today, only_global=False)
        await engine.dispose()
        return rep, other_day, found_code, found_seq, found_art, hist, places, series, series_all, a, b, rel
    rep, other_day, found_code, found_seq, found_art, hist, places, series, series_all, a, b, rel = run(go())
    assert rep["jami"] == {"yasaldi": 7, "tayyor": 6, "vipusk": 4, "skladda": 3}
    assert other_day["jami"] == {"yasaldi": 0, "tayyor": 0, "vipusk": 0, "skladda": 0}
    k = {r["konveyr"]: r for r in rep["konveyr"]}
    assert (k["T549"]["tayyor"], k["T549"]["vipusk"], k["T549"]["skladda"], k["F-1795"]["tayyor"]) == (4, 4, 3, 2)
    assert {r["user_id"]: (r["tayyor"], r["vipusk"], r["skladda"]) for r in rep["ishchi"]} == \
        {10: (6, 0, 0), 20: (0, 4, 0), 30: (0, 0, 3)}
    assert [(r["holat"], r["artikul"], r["soni"]) for r in rep["qotib_qolgan"]] == [("tayyor", "812087", 2)]
    assert rep["artikul"][0]["nomi"] == "C-BYD Champion"
    assert len(found_code) == 1 and len(found_seq) == 1 and len(found_art) == 5
    assert [e.action for e in hist["events"]] == ["tayyor", "vipusk", "skladda"]
    assert hist["place"] == "TM sklad / TM_2B4" and hist["release"].id == rel.id and hist["batch"].username == "kodchi"
    assert sorted(places.values()) == ["TM sklad / TM_2B4"] * 3
    assert [x[0] for x in series] == [c[-8:] for c in sorted(a + b, key=lambda c: c[-8:])]
    assert series[0][1] in ("Nakidka Individual", "Cardinar Chexol") and series[0][5] == series[0][4] + timedelta(days=365)
    assert len(series_all) == 8                                    # eski kod ham (only_global=False)
    xlsx = flowstats.series_xlsx(series)
    ws = openpyxl.load_workbook(_io.BytesIO(xlsx)).active
    assert [c.value for c in ws[1]] == ["Номер", "Вид номенклатуры", "Артикул", "Наименование", "Дата производства",
                                         "Годен до"]
    assert ws["A2"].value == series[0][0] and isinstance(ws["A2"].value, str)


def test_panel_flow_codes_and_excel_pages(tmp_path):
    import io as _io
    import re as _re
    from aiohttp.test_utils import TestClient, TestServer
    from uniccode import scan
    from uniccode.access import Access
    from uniccode.config import UnicSettings
    from uniccode.panel import Panel

    cfg = UnicSettings(UNIC_ADMIN_IDS="1", UNIC_BOT_TOKEN="t", PANEL_URL="http://test")

    async def go():
        engine, sm = await _sm(tmp_path)
        async with sm() as s:
            r = await generator.generate(s, [Item("899385", 3, series="T549")], global_seq=True)
            await scan.apply(s, 1, "tayyor", [{"id": "x", "text": r.items[0].codes[0]}])
        access = Access(sm, cfg)
        await access.refresh()
        panel = Panel(sm, cfg, access, None, None)
        client = TestClient(TestServer(panel.app()))
        await client.start_server()
        out = {}
        try:
            out["anon"] = (await client.get("/flow")).status
            rr = await client.get(panel.issue_login(1).replace("http://test", ""), allow_redirects=False)
            client.session.cookie_jar.update_cookies(rr.cookies)
            out["flow"] = await (await client.get("/flow")).text()
            out["codes_one"] = await (await client.get(f"/codes?q={r.items[0].codes[0]}")).text()
            out["codes_art"] = await (await client.get("/codes?q=899385")).text()
            out["codes_none"] = await (await client.get("/codes?q=salom")).text()
            x = await client.get("/flow.xlsx")
            out["xlsx"] = (x.status, x.headers.get("Content-Disposition", ""), await x.read())
            today = datetime.now(TZ).date().isoformat()
            y = await client.get(f"/series.xlsx?from={today}&to={today}")
            out["series"] = (y.status, await y.read())
            out["series_bad"] = (await client.get("/series.xlsx?from=2026-02-01&to=2026-01-01")).status
        finally:
            await client.close()
            await engine.dispose()
        return out, r.items[0].codes
    out, codes = run(go())
    assert out["anon"] == 401
    assert "Ishlab chiqarish" in out["flow"] and "Konveyr bo" in out["flow"] and "T549" in out["flow"]
    assert "Tarix" in out["codes_one"] and "tayyor (oxirgi etap)" in out["codes_one"] and "umumiy hisoblagich" in out["codes_one"]
    assert len(_re.findall(r"/codes\?q=899385CA", out["codes_art"])) == 3 and "Topilmadi" in out["codes_none"]
    status, disp, data = out["xlsx"]
    wb = openpyxl.load_workbook(_io.BytesIO(data))
    assert status == 200 and "Ishlab_chiqarish_" in disp
    assert wb.sheetnames == ["Xulosa", "Konveyr", "Artikul", "Ishchilar", "Qotib qolgan"]
    assert [c.value for c in wb["Konveyr"][2]] == ["T549", 3, 1, 0, 0]
    ws = openpyxl.load_workbook(_io.BytesIO(out["series"][1])).active
    assert out["series"][0] == 200 and ws.max_row == 4 and out["series_bad"] == 400
