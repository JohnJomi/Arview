"""Database engine and sessions."""
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from . import config

# pool_pre_ping replaces connections the server has dropped (restarts, failovers).
engine = create_engine(config.DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=5,
                       connect_args={"options": "-c timezone=utc"})
Session = sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_session():
    """One session per request. Handlers commit; anything uncommitted is rolled back."""
    with Session() as session:
        yield session
