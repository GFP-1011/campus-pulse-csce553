from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


database_url = get_settings().sqlalchemy_database_url
connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
if database_url.startswith("postgresql+psycopg"):
    # Supabase transaction pooling does not support session prepared statements.
    connect_args.update(prepare_threshold=None, connect_timeout=10)
engine_options = {}
if database_url.startswith("postgresql+psycopg"):
    settings = get_settings()
    engine_options.update(pool_size=settings.database_pool_size, max_overflow=settings.database_max_overflow)
    if settings.database_schema:
        engine_options["execution_options"] = {"schema_translate_map": {None: settings.database_schema}}
engine = create_engine(database_url, pool_pre_ping=True, connect_args=connect_args, **engine_options)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
