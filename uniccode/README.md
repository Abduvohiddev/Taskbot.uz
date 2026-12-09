# @uniccodebot — unikal kodlarni SQL bazada yasash

Google Sheets'dagi "Уник код" generatorining o'rnini bosadi. Kodlar PostgreSQL'da yasaladi:
bitta kod millisekundlarda, 50 000 kod taxminan 1 soniyada. Har bir yangi kod alohida
Google Sheet'ga avtomatik yuklanadi.

Kod formati o'zgarmaydi: `844088` + `CA` + `0310` (kun, oy) + `10002897` = `844088CA031010002897`.

## Nima uchun takror kod chiqmaydi

- Har bir artikulning oxirgi raqami `uc_counters` jadvalida turadi. Raqamlar bitta atomar
  so'rov bilan band qilinadi, shuning uchun bir vaqtda o'n kishi so'rasa ham bir xil raqam chiqmaydi.
- `uc_codes.code` noyob ustun: bazaga bir xil kod ikki marta yozilmaydi.

## Buyruqlar

| Buyruq | Nima qiladi |
|---|---|
| `/kod` | Seriya: artikul, soni, konveyr, mashina so'raladi; ➕ Qo'shish / ✅ Tayyor. Natija: seriya Excel + RFID `.xls` |
| `/kod 814292 50` | Seriya, artikul va soni oldindan: keyin konveyr va mashina so'raladi. `/kod 814292 50 F-1795 COB` darhol savatga qo'shadi |
| `844088 5` (slesh'siz) | Tez: savolsiz 5 ta kod. Izoh bilan: `844088 5 T535` |
| `/oxirgi 844088` | Oxirgi band raqam va oxirgi 5 ta kod |
| `/holat` | Bazadagi kodlar soni, Google Sheets'ga yuklanishi kutilayotganlar |
| `/jadval` | (admin) Google Sheets'ning Hammasi/Chexol/Polik varaqlarini bazadan qayta to'ldirish |
| `/import` | (admin) Eski bazani xlsx fayldan ko'chirish |
| `/katalog` | (admin) Mahsulot katalogini yuklash: `Артикул`, `Номенклатура` (ixtiyoriy `Марка`) |
| `/katalog_1c` | (admin) Katalogni 1C dan hozir yangilash |
| `/seriya_1c` | (admin) Vidlar bo'yicha seriya sozlamasi: qaysi skladda "Управление остатками серий 1" yoqilgan, qaysida yo'q (Excel) |
| `/panel` | (adminlar) Admin panelga bir martalik kirish havolasi |
| `/bekor` | Joriy so'rovni bekor qilish |

## Seriya (`/kod`)

1. Artikul yoziladi, bot katalogdan nomini ko'rsatadi.
2. Soni: tugma (10, 20, 30, 50, 100, 200) yoki son yoziladi.
3. Konveyr (masalan `F-1795`): oxirgi ishlatilganlar tugma bo'lib chiqadi yoki yoziladi.
4. Mashinasi (masalan `COB`): katalogdagi marka va oxirgi ishlatilganlar tugma bo'lib chiqadi yoki yoziladi.
5. **➕ Qo'shish** — keyingi artikul, **✅ Tayyor** — kodlar yasaladi va ikkita fayl keladi:
   - `seria_....xlsx`: artikul, nomeklatura, konveyr, mashinasi, ummumiy nomi (konveyr-mashina),
     unic code, unic code full, sana;
   - `rfid_....xls`: `STA` varag'i — Artikul, EPC (to'liq kod), Nomi, ummumiy nomi.

Konveyr Датабаза'ning izoh ustuniga yoziladi, mashina Google Sheet'dagi "Mashina" ustuniga tushadi.

## Excel fayl yuborish

1. **1C sklad hisoboti** ("Движения товаров на адресных складах", .xls yoki .xlsx).
   Bot qatorlar bo'yicha qoldiqni ko'rsatadi va so'raydi: `9,1`, `TM_6D3, S_TM-Transit` yoki `hammasi`.
   Keyin "Hammasiga" yoki "Faqat chexol" tugmasini bosasiz. Kod soni = "Конечный остаток".
   "Faqat chexol" — nomi `C-`, `CY-`, `X-`, `D-`, `MG-`, `Prime-` bilan boshlanadigan, nakidka,
   torpedka, nezamerzayka va antifriz bo'lmagan mahsulotlar.
2. **Ro'yxat (seriya bilan)**. Birinchi qatorda sarlavha: `Артикул`, `Кол-во` majburiy;
   `Seria` (yoki `Серия`, `Партия`), `Адрес`, `Наименование`, `Izoh` ixtiyoriy.
   Sarlavhasiz fayl ham bo'ladi: A ustun artikul, B soni, C seriya.
   Seriya Датабаза'ning izoh ustuniga (E) yoziladi.

Bot har safar Excel qaytaradi: "Kodlar" varag'ining A:E ustunlari eski Датабаза formatida.

## Ishga tushirish

1. `.env` ga `uniccode/.env.example` dagi qatorlarni qo'shing va `UNIC_BOT_TOKEN` ni yozing.
   `UNIC_ADMIN_IDS` ga o'z Telegram ID'ingizni yozing (bot `/start` da ko'rsatadi).
   `UNIC_ALLOWED_IDS` ga kod yasashi mumkin bo'lgan xodimlar ID'sini yozing.
   Ikkalasi bo'sh bo'lsa bot hammaga ochiq bo'ladi.
2. Docker bilan: `docker compose up -d --build uniccode`.
   Docker'siz: `pip install -r requirements.txt` va `python -m uniccode`.
3. Jadvallar (`uc_counters`, `uc_codes`, `uc_batches`) birinchi ishga tushishda o'zi yaratiladi.
   Asosiy Taskbot jadvallariga tegmaydi.

## Serverga o'rnatish (Ubuntu/Debian, bitta buyruq)

Serverga root bilan kirib, shu buyruqni bering:

```bash
curl -fsSL https://raw.githubusercontent.com/Abduvohiddev/Taskbot.uz/claude/gifted-knuth-095ih4/uniccode/deploy/install.sh | bash
```

Skript Docker'ni o'rnatadi, kodni `/opt/uniccode/src` ga yuklaydi, bot tokeni va admin ID'ni so'raydi,
`/opt/uniccode/.env` ni yaratadi (PostgreSQL paroli tasodifiy) va botni o'z bazasi bilan ishga tushiradi.
Bot va baza server qayta yonganda o'zi ko'tariladi. Shu buyruqni qayta bersangiz kod yangilanadi,
`.env` va baza saqlanadi.

- Loglar: `docker logs -f --tail 50 uniccode-bot-1`
- Sozlamani o'zgartirish: `/opt/uniccode/.env` ni tahrirlab, skriptni qayta ishga tushiring.
- Google kaliti: `/opt/uniccode/secrets/google.json` ga qo'yib, skriptni qayta ishga tushiring.

## Eski bazadan o'tish (bir marta)

1. Google Sheets'da hamma "Уник код" orqali kod yasashni to'xtatadi.
2. Jadvalni **Файл → Скачать → Microsoft Excel (.xlsx)** qilib yuklab oling.
3. Botga `/import` yozib, faylni yuboring. 263 ming qatorli baza 1-2 daqiqada ko'chadi.
   Bor kodlar takror yozilmaydi, hisoblagich har bir artikulning eng katta raqamiga ko'tariladi.
   Faylni qayta yuborish xavfsiz.
4. Shundan keyin kodlar **faqat bot orqali** yasaladi. Google Sheets'dagi generatorda ham kod
   yasashda davom etilsa, ikkala tizim bir xil raqamlarni beradi.

Telegram botlar 20 MB dan katta faylni yuklab ololmaydi. Baza shundan oshsa, eski yillarni
alohida faylga ajratib, bir necha marta import qiling.

## 1C dan katalog (avtomatik)

`.env` ga yozilsa, bot ishga tushgandan 1 daqiqa o'tib va keyin har 24 soatda nomenklaturani 1C OData dan oladi
(`Catalog_Номенклатура`: papka va o'chirilganlarsiz, `Артикул` + `НаименованиеПолное`, `$orderby=Ref_Key` bilan
1000 tadan). 1C vaqtincha javob bermasa, 5 marta qayta urinadi. Nomlar 1C dagidek yangilanadi, marka saqlanib qoladi.

```
ONEC_BASE_URL=http://185.203.239.37/ERP25/odata/standard.odata/
ONEC_USER=...
ONEC_PASSWORD=...
ONEC_SYNC_INTERVAL_HOURS=24
```

## Google Sheets'ga real vaqtda yuklash

1. [Google Cloud Console](https://console.cloud.google.com/) da loyiha oching va
   **Google Sheets API** ni yoqing.
2. **IAM → Service accounts** da service account yarating, unga **JSON kalit** yarating va yuklab oling.
3. Faylni serverda `secrets/google.json` ga qo'ying (`secrets/` git'ga tushmaydi).
4. Yangi Google Sheet oching va uni service account email'iga (`...@...iam.gserviceaccount.com`)
   **Редактор** huquqi bilan ulashing.
5. `.env` ga yozing: `GSHEET_ID` (havoladagi `/d/` va `/edit` orasidagi qism) va
   `GOOGLE_CREDENTIALS_FILE=/app/secrets/google.json`.

Bot har 15 soniyada yangi kodlarni uchta varaqqa qo'shadi (bitta so'rovda 5000 tagacha):
`GSHEET_WORKSHEET` (hammasi, odatda `Hammasi`), `GSHEET_CHEXOL_TAB` (`Chexol`) va `GSHEET_POLIK_TAB` (`Polik`).
Polik yoki chexol 1C dagi vid nomenklatura bo'yicha aniqlanadi (`UNIC_POLIK_VID_RE`, odatda `polik|eva`);
vidi noma'lum artikul nomidan (`UNIC_POLIK_NAME_RE`). Qolgan hammasi (torpedka, nakidka...) chexol varag'iga tushadi.
Vidlar `/katalog_1c` (yoki "Вид номенклатура" ustunli katalog fayli) bilan bazaga yoziladi.
Google ishlamay qolsa, kodlar bazada kutib turadi va keyingi urinishda yuklanadi; kod yasash to'xtamaydi.
Import qilingan eski kodlar avtomatik yuklanmaydi: `/jadval` (admin) uchala varaqni tozalab,
bazadagi barcha kodlarni sana bo'yicha qaytadan yozadi.

## Admin panel va AI

Bot bilan bir jarayonda veb-panel ishlaydi (serverda `PANEL_HOST_PORT` - `install.sh` bo'sh portni o'zi tanlaydi, odatda 8090). Kirish: botda `/panel` -> bir martalik
havola (10 daqiqa) -> 12 soatlik sessiya. Bo'limlar:

- **Dashboard** - bugun / 7 / 30 kunlik kodlar, kunlik grafik (chexol va polik), top artikullar va foydalanuvchilar,
  oxirgi so'rovlar, holat (xatolar, Sheets navbati, vidi noma'lum artikullar).
- **Foydalanuvchilar** - Telegram ID bo'yicha qo'shish, o'chirish, vaqtincha bloklash.
- **Xatolar** - botdagi barcha WARNING/ERROR (bir xil xabar 30 daqiqa ichida bitta qatorga yig'iladi).
- **AI hisobotlar** - kunlik hisobotlar tarixi.

Rollar:

| Rol | Qayerda beriladi | Nimani ko'radi / qila oladi |
|---|---|---|
| Superadmin | `.env` dagi `UNIC_ADMIN_IDS` | Hamma bo'limlar, istalgan foydalanuvchi va bo'lim admini qo'shish, `/import`, `/jadval`, `/katalog_1c` |
| Bo'lim admini (chexol / polik) | Panel | O'z bo'limi dashboardi, o'z bo'limiga foydalanuvchi qo'shish |
| Foydalanuvchi | Panel (yoki `UNIC_ALLOWED_IDS`) | Botda kod yasash |
| Skaner / Vipuskchi / Skladchi | Panel ("Mini App" belgilari, istalgan rolga qo'shimcha) | Mini Appda o'sha bosqichni skanerlash |

AI ixtiyoriy. Odatda Google Gemini: `bash uniccode/deploy/setup_ai.sh` kalitni (aistudio.google.com/apikey) so'raydi,
tekshiradi va `.env` ga `GEMINI_API_KEY` qilib yozadi; model `GEMINI_MODEL` bo'sh bo'lsa eng yangi barqaror
"flash" modeli avtomatik tanlanadi. Claude kerak bo'lsa: `setup_ai.sh claude` (`ANTHROPIC_API_KEY`, `UNIC_AI_MODEL`). Yoqilganda yangi xatolar 1 daqiqa ichida tushuntirish bilan superadminlarga Telegram'da yuboriladi
(5 daqiqada ko'pi bilan bir xabar) va har kuni `UNIC_REPORT_HOUR` da kunlik hisobot keladi: superadminga hammasi,
bo'lim adminiga o'z bo'limi. Claude ishlatilganda xavfsizlik filtri so'rovni rad etsa, server boshqa modelda
qayta urinadi (`fallbacks: "default"`). Kalit bo'lmasa, xabarnomalar va hisobot AI'siz (faqat raqamlar bilan) ishlaydi.

## Umumiy hisoblagich

`UNIC_GLOBAL_SEQ=true` (sukut bo'yicha) - yangi kodlarning 8 xonali raqami butun korxona bo'yicha bitta
hisoblagichdan olinadi (`uc_seq` jadvali): bitta raqam - bitta mahsulot. Birinchi kod bazadagi eng katta raqamdan
(va `UNIC_GLOBAL_START` dan) keyin boshlanadi, eski kodlar o'zgarmaydi. Raqam `uc_codes.gseq` ga ham yoziladi va
unga UNIQUE indeks qo'yilgan - takror raqam bazaga tushmaydi. Kod formati o'zgarmaydi: `ARTIKUL + CA + KUNOY + SERIYA`.

## Skanerlash Mini App

Har bir kodning hayot yo'li: `yasaldi` (`/kod`) -> `tayyor` (oxirgi etap) -> `vipusk` -> `skladda`. Holat
`uc_codes.status` da, har bir o'zgarish (kim, qachon, qayerda) `uc_code_events` da. Mini Appda uchala bosqich bor:
oxirgi etap (skaner), vipusk (vipuskchi), sklad (skladchi).

**Vipusk.** Skaner ishini tugatib "📤 Vipuskka yuborish" ni bosadi: yuborilmagan tayyor kodlari konveyr + artikul
bo'yicha partiyalarga (`uc_releases`) bo'linadi va shu bo'limning vipuskchilariga bot xabari ketadi
(`Konveyr T549: 899385 × 7 dona, seriya … – …, skaner qildi: …` + "📱 Mini Appda ochish"). Vipuskchi tayinlanmagan
bo'lsa - superadminlarga. Vipuskchi Mini Appda partiyani ko'radi: kodlari, yetishmayotganlar (shu partiya kodlari
yasalgan so'rovdagi, hali oxirgi etapdan o'tmagan kodlar), xohlasa mahsulotlarni skanerlab tekshiradi (tekshirilmagan
va ortiqcha kodlar). "✅ Vipusk" - kodlar `vipusk` holatiga o'tadi va skanerga xabar ketadi; "↩️ Qaytarish" (sabab
bilan) - partiya yopiladi, kodlar tayyor holicha skanerga qaytadi. Ikki vipuskchi bir vaqtda bossa - bir marta yoziladi.

**Sklad.** Skladchi skladni tanlaydi (`UNIC_SKLADLAR`, vergul bilan) va yacheyka QR ini skanerlaydi (matni
`UNIC_CELL_RE` ga mos: `TM_2B4`, `S_TM-Transit`); keyingi mahsulotlar shu yacheykaga yoziladi, yangi yacheyka QR i
uni almashtiradi. Har bir mahsulot darhol tekshiriladi (o'zgartirmasdan): vipusk qilinmagan, allaqachon skladda
(qaysi yacheykada, kim), bazada yo'q - ogohlantirish. "📦 Skladga o'tkazish" faqat tayyorlarini o'tkazadi
(`vipusk` -> `skladda`, joyi `TM sklad / TM_2B4` ko'rinishida voqeaga yoziladi). Ro'yxat telefonda saqlanadi -
internet uzilsa keyin o'tkaziladi.

- Botda `/skaner` -> "📱 Skanerni ochish". Telefon kamerasi (Telegram'ning o'z QR skaneri, ketma-ket) yoki kodni
  qo'lda / qo'l skaneri bilan kiritish (Enter). To'liq kod, faqat 8 xonali seriya yoki RFID EPC (hex) taniladi.
- Ruxsat: panelda foydalanuvchiga "Mini App" rollari belgilanadi - Skaner, Vipuskchi, Skladchi (bir nechtasi bo'lishi
  mumkin). Superadmin hammasini qila oladi. Kirish Telegram `initData` imzosi bilan (parolsiz).
- Ogohlantirishlar (ovoz + vibratsiya): allaqachon skanerlangan (kim, qachon), bazada yo'q, boshqa artikul
  (partiyani birinchi skan belgilaydi), tartib buzilgan. Ikki kishi bitta kodni bir vaqtda skanerlasa - bittasi yoziladi.
- Internet uzilsa skanlar telefonda navbatda turadi va keyin yuboriladi (qayta yuborilgani ikki marta yozilmaydi).

Telegram Mini App faqat **https** manzilni ochadi. Domen (masalan `kod.taskbot.uz`) A-yozuvini server IP siga
yo'naltiring, keyin serverda:

```bash
curl -fsSL https://raw.githubusercontent.com/Abduvohiddev/Taskbot.uz/claude/gifted-knuth-095ih4/uniccode/deploy/setup_https.sh | bash -s kod.taskbot.uz
```

Skript nginx + Let's Encrypt sertifikatini sozlaydi, `.env` ga `PANEL_URL=https://...` va `MINIAPP_URL=https://.../app`
yozadi va botni qayta ko'taradi. 80/443 portlarni Docker konteyner (boshqa saytning proksisi) egallagan bo'lsa,
skript hech narsani o'zgartirmay to'xtaydi va qaysi konteyner ekanini ko'rsatadi.

Domen hali bo'lmasa, DNS yozuvisiz ishlaydigan `sslip.io` nomidan foydalaning (IP nuqtalari tire bilan):
`... | bash -s 170-168-6-217.sslip.io`. Keyin haqiqiy domenga o'tish uchun skriptni yangi domen bilan qayta ishga tushiring.

`install.sh` har yangilashdan oldin bazaning zaxira nusxasini oladi: `/opt/uniccode/backups/` (oxirgi 10 tasi).

## Ishlab chiqarish hisoboti va kod qidirish (panel)

- **Ishlab chiqarish** (`/flow`): tanlangan kun bo'yicha yasaldi / oxirgi etap / vipusk / skladga - jami, konveyr,
  artikul va ishchi kesimida; vipuskni kutayotgan partiyalar; **qotib qolganlar** - `UNIC_STALE_HOURS` (24) soatdan
  ko'p vipusk yoki skladni kutayotgan kodlar. **⬇ Excel** - shu hisobot.
- **1C uchun seriyalar** (`/series.xlsx`): sanalar oralig'idagi kodlar - Номер (8 xona), Вид номенклатуры, Артикул,
  Наименование, Дата производства, Годен до (`UNIC_SHELF_DAYS` > 0 bo'lsa). 1C ga hozircha faqat fayl - yozish yo'q.
- **Kod qidirish** (`/codes`): to'liq kod, 8 xonali seriya yoki artikul - holati, joyi, vipusk partiyasi va to'liq tarixi.
- Kunlik hisobotga oqim raqamlari qo'shildi; `MINIAPP_URL` https bo'lsa botda "Skaner" menyu tugmasi chiqadi.

Xodimlar uchun qo'llanma: [QOLLANMA.md](QOLLANMA.md).

## Testlar

```bash
pip install aiosqlite pytest
pytest tests/test_uniccode.py
```
