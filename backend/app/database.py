from collections.abc import Generator
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _build_engine(database_url: str):
    connect_args = {}
    if database_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
    return create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args=connect_args,
    )


settings = get_settings()
engine = _build_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def init_db(target_engine=None) -> None:
    """Bring the schema up to date with Alembic (idempotent; also creates a fresh database)."""
    from alembic import command
    from alembic.config import Config

    from app import models  # noqa: F401

    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    with (target_engine or engine).begin() as connection:
        cfg.attributes["connection"] = connection
        command.upgrade(cfg, "head")


def get_session_factory() -> sessionmaker:
    """Session factory for work that outlives the request (background tasks). Overridable in tests."""
    return SessionLocal


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
