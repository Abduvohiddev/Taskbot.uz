"""@uniccodebot jadvallari. Asosiy Taskbot jadvallaridan alohida metadata (uc_ prefiksi)."""
from datetime import datetime

from sqlalchemy import (
    BigInteger, Boolean, DateTime, ForeignKey, Index, Integer, String, Text, func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class UCBase(DeclarativeBase):
    pass


class UCCounter(UCBase):
    """Har bir artikul uchun oxirgi berilgan tartib raqam."""
    __tablename__ = "uc_counters"

    article: Mapped[str] = mapped_column(String(16), primary_key=True)
    last_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UCSeq(UCBase):
    """Umumiy (butun korxona bo'yicha) hisoblagich: UNIC_GLOBAL_SEQ yoqilganda yangi kodlar shu yerdan raqam oladi."""
    __tablename__ = "uc_seq"

    name: Mapped[str] = mapped_column(String(16), primary_key=True)
    last_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UCBatch(UCBase):
    """Bitta so'rov (buyruq yoki fayl) natijasida yasalgan kodlar to'plami."""
    __tablename__ = "uc_batches"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    username: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(32))  # kod | sklad | royxat | import
    filename: Mapped[str | None] = mapped_column(String(255))
    note: Mapped[str | None] = mapped_column(Text)
    count: Mapped[int] = mapped_column(Integer, default=0)


class UCCode(UCBase):
    """Har bir unikal kod. code ustuni noyob: bir xil kod ikki marta yozilmaydi."""
    __tablename__ = "uc_codes"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    article: Mapped[str] = mapped_column(String(16), nullable=False)
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[str | None] = mapped_column(String(255))       # Датабаза E ustuni (adres, partiya...)
    address: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(String(255))
    series: Mapped[str | None] = mapped_column(String(128))     # konveyr / partiya
    machine: Mapped[str | None] = mapped_column(String(64))     # mashina (seriya fayli uchun)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("uc_batches.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(16), default="bot")  # bot | import
    synced: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    dept: Mapped[str | None] = mapped_column(String(16))        # chexol | polik (mahsulot vidiga qarab)
    # Umumiy hisoblagichdan olingan raqam (= seq). Eski kodlarda bo'sh; yangilarida butun korxona bo'yicha noyob.
    gseq: Mapped[int | None] = mapped_column(BigInteger)
    # Hayot yo'li: yasaldi -> tayyor -> vipusk -> skladda (uc_code_events da kim, qachon, qayerda).
    status: Mapped[str] = mapped_column(String(16), default="yasaldi", server_default="yasaldi", nullable=False)
    status_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Vipusk partiyasi: skaner "Vipuskka yuborish" ni bosganda tayyor kodlar shu partiyaga biriktiriladi.
    release_id: Mapped[int | None] = mapped_column(ForeignKey("uc_releases.id", ondelete="SET NULL"))

    __table_args__ = (
        Index("ix_uc_codes_article_seq", "article", "seq"),
        Index("ix_uc_codes_unsynced", "synced", "id"),
        Index("ix_uc_codes_status", "status", "status_at"),
        Index("ux_uc_codes_gseq", "gseq", unique=True),
        Index("ix_uc_codes_release", "release_id"),
    )


class UCRelease(UCBase):
    """Vipusk partiyasi: bitta konveyr va artikul bo'yicha oxirgi etapdan o'tgan kodlar. Holat: kutilmoqda ->
    vipusk (vipuskchi tasdiqladi) yoki qaytarildi (kodlar yana skanerga, sababi bilan)."""
    __tablename__ = "uc_releases"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    article: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str | None] = mapped_column(String(255))
    konveyr: Mapped[str | None] = mapped_column(String(128))
    dept: Mapped[str | None] = mapped_column(String(16))
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    seq_min: Mapped[int] = mapped_column(BigInteger, nullable=False)
    seq_max: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="kutilmoqda", nullable=False)
    done_by: Mapped[int | None] = mapped_column(BigInteger)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(255))                 # qaytarish sababi

    __table_args__ = (Index("ix_uc_releases_status", "status", "id"),)


class UCCodeEvent(UCBase):
    """Kodning har bir holat o'zgarishi (Mini App skanlari). client_id - telefondagi skan ID si: internet uzilib,
    skan qayta yuborilsa ikkinchi marta yozilmaydi."""
    __tablename__ = "uc_code_events"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    code_id: Mapped[int] = mapped_column(ForeignKey("uc_codes.id", ondelete="CASCADE"), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)       # tayyor | vipusk | skladda
    status_from: Mapped[str] = mapped_column(String(16), nullable=False)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)          # server vaqti
    scanned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))           # telefondagi skan vaqti
    place: Mapped[str | None] = mapped_column(String(64))                 # sklad / yacheyka
    batch: Mapped[str | None] = mapped_column(String(64))                 # vipusk partiyasi
    client_id: Mapped[str | None] = mapped_column(String(64), unique=True)

    __table_args__ = (Index("ix_uc_code_events_code", "code_id", "id"), Index("ix_uc_code_events_at", "at"))


class UCProduct(UCBase):
    """Mahsulot katalogi: artikul -> nomenklatura (seriya va RFID fayllari uchun)."""
    __tablename__ = "uc_products"

    article: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    marka: Mapped[str | None] = mapped_column(String(64))
    vid: Mapped[str | None] = mapped_column(String(128))  # 1C dagi "Вид номенклатуры"
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UCUser(UCBase):
    """Botdan foydalanuvchilar. Superadminlar .env dagi UNIC_ADMIN_IDS, qolganlari panel orqali qo'shiladi."""
    __tablename__ = "uc_users"

    tg_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    full_name: Mapped[str] = mapped_column(String(128), default="")
    role: Mapped[str] = mapped_column(String(16), default="user")   # admin | user
    roles: Mapped[str] = mapped_column(String(64), default="", server_default="")  # skaner,vipuskchi,skladchi
    dept: Mapped[str | None] = mapped_column(String(16))             # chexol | polik | None (hammasi)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    added_by: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UCEvent(UCBase):
    """Xatolar, ogohlantirishlar va AI hisobotlari (panel va Telegram xabarnomalari uchun)."""
    __tablename__ = "uc_events"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    level: Mapped[str] = mapped_column(String(16))        # error | warning | info
    source: Mapped[str] = mapped_column(String(32))       # bot | sheets | 1c | telegram | ai | hisobot
    message: Mapped[str] = mapped_column(Text)
    details: Mapped[str | None] = mapped_column(Text)
    count: Mapped[int] = mapped_column(Integer, default=1)
    user_id: Mapped[int | None] = mapped_column(BigInteger)
    ai_text: Mapped[str | None] = mapped_column(Text)
    notified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (Index("ix_uc_events_created", "created_at"),)
