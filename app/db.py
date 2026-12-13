from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.models import Base


def make_engine(database_url: str) -> Engine:
    url = make_url(database_url)
    backend = url.get_backend_name()
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")

    if backend != "sqlite":
        return create_engine(url)

    in_memory = (
        url.database in {None, "", ":memory:"} or url.query.get("mode") == "memory"
    )
    options = {"poolclass": StaticPool} if in_memory else {}
    engine = create_engine(url, connect_args={"check_same_thread": False}, **options)

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection, _record):
        with connection:
            connection.execute("PRAGMA foreign_keys=ON")
            if not in_memory:
                connection.execute("PRAGMA journal_mode=WAL").close()

    return engine


@lru_cache
def get_engine() -> Engine:
    return make_engine(get_settings().database_url)


def init_db(engine: Engine | None = None) -> None:
    Base.metadata.create_all(engine if engine is not None else get_engine())


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session
