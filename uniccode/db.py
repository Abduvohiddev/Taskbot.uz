"""Ulanish va jadvallarni yaratish."""
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from uniccode.models import UCBase


def make_engine(url: str) -> AsyncEngine:
    kwargs = {"pool_pre_ping": True}
    if not url.startswith("sqlite"):
        kwargs.update(pool_size=5, max_overflow=10, pool_recycle=3600)
    return create_async_engine(url, **kwargs)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker:
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


async def init_db(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        await conn.run_sync(UCBase.metadata.create_all)
        # Keyin qo'shilgan ustunlar (mavjud bazada ham paydo bo'lishi uchun)
        ts = "TIMESTAMP WITH TIME ZONE" if conn.dialect.name == "postgresql" else "DATETIME"
        for table, col, typ in (("uc_codes", "machine", "VARCHAR(64)"), ("uc_products", "vid", "VARCHAR(128)"),
                                ("uc_codes", "dept", "VARCHAR(16)"), ("uc_codes", "gseq", "BIGINT"),
                                ("uc_codes", "status", "VARCHAR(16) NOT NULL DEFAULT 'yasaldi'"),
                                ("uc_codes", "status_at", ts),
                                ("uc_users", "roles", "VARCHAR(64) NOT NULL DEFAULT ''"),
                                ("uc_codes", "release_id", "BIGINT REFERENCES uc_releases(id) ON DELETE SET NULL")):
            if conn.dialect.name == "postgresql":
                await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {typ}"))
            else:
                cols = {r[1] for r in (await conn.execute(text(f"PRAGMA table_info({table})"))).fetchall()}
                if col not in cols:
                    await conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {typ}"))
        # Dashboard so'rovlari uchun (mavjud jadvalga create_all indeks qo'shmaydi)
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_uc_codes_created ON uc_codes (created_at)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_uc_codes_dept_created ON uc_codes (dept, created_at)"))
        # Holat va umumiy raqam (eski bazaga keyin qo'shilgan ustunlar uchun)
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_uc_codes_status ON uc_codes (status, status_at)"))
        await conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_uc_codes_gseq ON uc_codes (gseq)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_uc_codes_release ON uc_codes (release_id)"))
