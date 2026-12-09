"""@uniccodebot sozlamalari (.env dan o'qiladi)."""
import base64
import os
from typing import List, Set

from pydantic_settings import BaseSettings, SettingsConfigDict


def _ids(value: str) -> List[int]:
    return [int(x) for x in value.replace(" ", "").split(",") if x]


class UnicSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=True, extra="ignore"
    )

    UNIC_BOT_TOKEN: str = ""
    # Bo'sh bo'lsa asosiy DATABASE_URL ishlatiladi (jadvallar uc_ prefiksi bilan alohida).
    UNIC_DATABASE_URL: str = ""
    DATABASE_URL: str = "postgresql+asyncpg://taskbot:taskbot@localhost:5432/taskbot"

    # Vergul bilan Telegram ID lar. Ikkalasi ham bo'sh bo'lsa bot hammaga ochiq.
    UNIC_ALLOWED_IDS: str = ""
    UNIC_ADMIN_IDS: str = ""

    UNIC_TYPE_CODE: str = "CA"
    UNIC_START_SEQ: int = 10000000
    # Umumiy hisoblagich: yangi kodlar raqami butun korxona bo'yicha takrorlanmaydi (bitta 8 xonali seriya -
    # bitta mahsulot). Birinchi kod bazadagi eng katta raqamdan va UNIC_GLOBAL_START dan keyin boshlanadi.
    UNIC_GLOBAL_SEQ: bool = True
    UNIC_GLOBAL_START: int = 0
    UNIC_TZ: str = "Asia/Tashkent"
    # Bitta so'rovda ruxsat etilgan eng ko'p kod soni (xato bilan million kod yasab yubormaslik uchun).
    UNIC_MAX_PER_REQUEST: int = 100000
    # Seriya faylidagi I ustuniga yoziladigan son (shablonda har qatorda 2).
    UNIC_SERIA_I: int = 2

    # 1C OData dan katalogni avtomatik yangilash (ixtiyoriy). Parol faqat serverdagi .env da.
    ONEC_BASE_URL: str = ""
    ONEC_USER: str = ""
    ONEC_PASSWORD: str = ""
    # setup_1c.sh login/parolni base64 da yozadi: apostrof, bo'sh joy, $ kabi belgilar .env da buzilmasligi uchun.
    ONEC_USER_B64: str = ""
    ONEC_PASSWORD_B64: str = ""
    ONEC_SYNC_INTERVAL_HOURS: float = 24

    # Google Sheets sinxronlash (ixtiyoriy). Service account JSON fayl yo'li yoki JSON matnning o'zi.
    GSHEET_ID: str = ""
    GSHEET_WORKSHEET: str = "Kodlar"
    GOOGLE_CREDENTIALS_FILE: str = ""
    GOOGLE_CREDENTIALS_JSON: str = ""
    GSHEET_SYNC_INTERVAL: int = 15
    GSHEET_BATCH: int = 5000
    # Kodlar GSHEET_WORKSHEET (hammasi) ga va turiga qarab shu ikki varaqqa ham yoziladi. Bo'sh = ajratilmaydi.
    GSHEET_CHEXOL_TAB: str = "Chexol"
    GSHEET_POLIK_TAB: str = "Polik"
    # Polik/chexol ajratish: avval 1C dagi vid nomenklatura, vid noma'lum bo'lsa mahsulot nomi bo'yicha.
    UNIC_POLIK_VID_RE: str = r"polik|\beva\b"
    UNIC_POLIK_NAME_RE: str = r"focus\s*eva|\beva\b|polik|gilam|vanna|bortik|rezin"

    # Admin panel (veb). Kirish havolasini bot /panel buyrug'i bilan beradi.
    PANEL_ENABLED: bool = True
    PANEL_PORT: int = 8090
    PANEL_URL: str = ""          # tashqaridan ochiladigan manzil, masalan http://170.168.6.217:8090
    PANEL_SECRET: str = ""       # sessiya imzosi; bo'sh bo'lsa bot tokenidan hosil qilinadi
    # Skanerlash Mini App: Telegram faqat https manzilni ochadi, masalan https://kod.taskbot.uz/app
    MINIAPP_URL: str = ""
    MINIAPP_AUTH_TTL: int = 86400   # Telegram initData necha soniya amal qiladi
    # Sklad bosqichi: skladlar ro'yxati (vergul bilan) va yacheyka QR matni (masalan TM_2B4, S_TM-Transit)
    UNIC_SKLADLAR: str = "TM sklad"
    UNIC_CELL_RE: str = r"^[A-Za-z]{1,5}_[A-Za-z0-9][A-Za-z0-9_-]{0,24}$"
    # Hisobot: tayyor/vipusk holatida shuncha soatdan ko'p turgan kodlar "qotib qolgan" hisoblanadi
    UNIC_STALE_HOURS: int = 24
    # 1C seriya faylidagi "Годен до" = ishlab chiqarilgan sana + shuncha kun (0 = bo'sh qoldiriladi)
    UNIC_SHELF_DAYS: int = 0

    # AI yordamchi (ixtiyoriy): xatolarni tushuntirib Telegram'ga yozadi va kunlik hisobot beradi.
    # Provayder: GEMINI_API_KEY bo'lsa Google Gemini, aks holda ANTHROPIC_API_KEY bo'lsa Claude.
    UNIC_AI_PROVIDER: str = ""   # "" = avtomatik | gemini | claude
    GEMINI_API_KEY: str = ""
    GEMINI_MODEL: str = ""       # bo'sh = eng yangi barqaror "flash" modeli avtomatik tanlanadi
    ANTHROPIC_API_KEY: str = ""
    UNIC_AI_MODEL: str = "claude-opus-5-5"
    UNIC_REPORT_HOUR: int = 19   # kunlik hisobot soati (UNIC_TZ bo'yicha); -1 = o'chiq

    @property
    def database_url(self) -> str:
        return self.UNIC_DATABASE_URL or self.DATABASE_URL

    @property
    def admin_ids(self) -> Set[int]:
        return set(_ids(self.UNIC_ADMIN_IDS))

    @property
    def allowed_ids(self) -> Set[int]:
        return set(_ids(self.UNIC_ALLOWED_IDS)) | self.admin_ids

    @property
    def sklads(self) -> List[str]:
        return [x.strip() for x in self.UNIC_SKLADLAR.split(",") if x.strip()]

    @property
    def onec_user(self) -> str:
        return base64.b64decode(self.ONEC_USER_B64).decode("utf-8") if self.ONEC_USER_B64 else self.ONEC_USER

    @property
    def onec_password(self) -> str:
        return base64.b64decode(self.ONEC_PASSWORD_B64).decode("utf-8") if self.ONEC_PASSWORD_B64 else self.ONEC_PASSWORD

    @property
    def onec_enabled(self) -> bool:
        return bool(self.ONEC_BASE_URL)

    @property
    def panel_secret(self) -> bytes:
        import hashlib
        return (self.PANEL_SECRET or hashlib.sha256(("uc-panel:" + self.UNIC_BOT_TOKEN).encode()).hexdigest()).encode()

    @property
    def ai_provider(self) -> str:
        if self.UNIC_AI_PROVIDER in ("gemini", "claude"):
            return self.UNIC_AI_PROVIDER
        return "gemini" if self.GEMINI_API_KEY else ("claude" if self.ANTHROPIC_API_KEY else "")

    @property
    def ai_enabled(self) -> bool:
        return bool({"gemini": self.GEMINI_API_KEY, "claude": self.ANTHROPIC_API_KEY}.get(self.ai_provider))

    @property
    def gsheet_enabled(self) -> bool:
        """Jadval ID va kalit bo'lsa yoqiladi. Kalit fayli hali qo'yilmagan bo'lsa o'chiq turadi."""
        if not self.GSHEET_ID:
            return False
        if self.GOOGLE_CREDENTIALS_JSON:
            return True
        return bool(self.GOOGLE_CREDENTIALS_FILE) and os.path.isfile(self.GOOGLE_CREDENTIALS_FILE)


unic_settings = UnicSettings()
