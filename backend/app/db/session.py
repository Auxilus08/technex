"""Database engine/session factory.

The default URL is intentionally local-development friendly. Production and
Docker deployments should provide DATABASE_URL through environment config.
"""

import os
from collections.abc import Generator

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker


def database_url() -> str:
    return os.getenv(
        "DATABASE_URL", "postgresql+psycopg://evfleet:evfleet_dev@localhost:5432/evfleet"
    )


def make_engine(url: str | None = None) -> Engine:
    return create_engine(url or database_url(), pool_pre_ping=True)


def make_session_factory(url: str | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=make_engine(url), autoflush=False, expire_on_commit=False)


def get_session(factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    session = factory()
    try:
        yield session
    finally:
        session.close()
