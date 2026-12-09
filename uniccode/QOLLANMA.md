# Unikal kod: Mini App qo'llanmasi

Mahsulotning yo'li: **yasaldi** (`/kod`) → **tayyor** (oxirgi etap) → **vipusk** → **skladda**.
Mini App @uniccodebot ichida ochiladi: chat pastidagi **"Skaner"** tugmasi yoki `/skaner` buyrug'i.
Kim nima qila olishini admin panelda belgilaydi (Foydalanuvchilar → "Mini App" belgilari).

## Skaner (oxirgi etap)

1. Botda **Skaner** tugmasini bosing — "Oxirgi etap" bo'limi ochiladi.
2. **📷 Kamera bilan skanerlash** ni bosing va mahsulot QR kodlarini ketma-ket o'qiting
   (oyna yopilmaydi, har biriga ovoz va titrash bilan javob beradi).
3. Yashil — qabul qilindi. Sariq — allaqachon skanerlangan (kim, qachon) yoki boshqa artikul.
   Qizil — bunday kod yo'q. Qo'l skaneri yoki qo'lda yozish: maydonga kod + Enter.
4. Birinchi skan partiyani (artikulni) belgilaydi; boshqa artikul kelsa ogohlantiradi.
   Boshqa artikulga o'tsangiz — **Yangi partiya**.
5. Internet uzilsa ham skanerlayvering: "navbatda" ko'rinadi, internet qaytganda o'zi yuboriladi.
6. Ish tugagach **📤 Vipuskka yuborish** — kodlar konveyr va artikul bo'yicha partiyalarga bo'linib
   vipuskchiga ketadi. Natija (qabul qilindi yoki sababi bilan qaytarildi) botga xabar bo'lib keladi.

## Vipuskchi

1. Botga xabar keladi: *"📦 Vipusk #12 · Konveyr T549: 899385 × 7 dona, seriya … – …, skaner qildi: …"*.
2. **📱 Mini Appda ochish** — partiya ochiladi (yoki Mini App → "Vipusk" bo'limi → ro'yxatdan tanlang).
3. Ko'ring: partiya kodlari va **yetishmayotganlar** (shu partiyaning hali oxirgi etapdan o'tmagan kodlari).
4. Xohlasangiz mahsulotlarni skanerlab tekshiring: yashil — partiyada bor, **ortiqcha** — partiyada yo'q,
   **tekshirilmagan** — hali skanerlanmagan kodlar.
5. Hammasi joyida bo'lsa **✅ Vipusk** — kodlar "vipusk" holatiga o'tadi.
6. Muammo bo'lsa sababini yozib **↩️ Qaytarish** — partiya skanerga qaytadi.

## Skladchi

1. Mini App → **Skladga o'tkazish** bo'limi. Yuqorida skladni tanlang.
2. **📷 Skanerlash** — avval **yacheyka QR** ini (masalan `TM_2B4`) o'qiting, keyin shu yacheykaga
   qo'yilayotgan mahsulotlarni. Yangi yacheyka QR i yacheykani almashtiradi.
3. Har bir mahsulot darhol tekshiriladi: ko'k — o'tkazishga tayyor; sariq — vipusk qilinmagan yoki
   allaqachon skladda (qaysi yacheykada, kim qo'ygan); qizil — bunday kod yo'q.
4. **📦 Skladga o'tkazish** — faqat tayyorlari o'tadi, qolganlari sababi bilan ro'yxatda qoladi.
5. Internet uzilsa ro'yxat telefonda saqlanadi — internet qaytganda "o'tkazish" ni qayta bosing.
6. **Ro'yxatni tozalash** — o'tkazilganlarni ekrandan olib tashlaydi.

## Admin

1. Botda `/panel` → bir martalik havola orqali panelga kiring.
2. **Foydalanuvchilar**: xodimning Telegram ID si (xodim botga yozsa bot ID sini ko'rsatadi), ism, bo'lim
   (chexol / polik) va Mini App belgilari — Skaner, Vipuskchi, Skladchi (bir nechtasi bo'lishi mumkin).
3. **Ishlab chiqarish**: kun bo'yicha yasaldi / oxirgi etap / vipusk / skladga — konveyr, artikul va ishchi
   kesimida; **qotib qolganlar** (24 soatdan ko'p vipusk yoki skladni kutayotganlar); **⬇ Excel**.
4. **1C uchun seriyalar**: sanalarni tanlab **⬇ Seriyalar Excel** — Номер, Вид номенклатуры, Артикул,
   Наименование, Дата производства, Годен до.
5. Har kuni kechqurun kunlik hisobotda oqim raqamlari ham keladi.

### "Kod qayerda?"

1. Panel → **Kod qidirish**.
2. QR dagi to'liq kodni (`899385CA091210037699`), faqat 8 xonali seriyani yoki artikulni kiriting.
3. Bitta kod bo'lsa: hozirgi holati, joyi (`TM sklad / TM_2B4`), vipusk partiyasi va to'liq tarixi —
   kim qachon yasadi, skanerladi, vipusk qildi, skladga qo'ydi.
4. Artikul bo'yicha: shu artikulning oxirgi 200 ta kodi holati va joyi bilan; kodni bossangiz — tarixi.
