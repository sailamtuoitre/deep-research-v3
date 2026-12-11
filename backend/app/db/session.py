from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

# Engine quản lý pool kết nối PostgreSQL.
engine = create_engine(
    str(get_settings().database_url),
    pool_pre_ping=True,
)

# Mỗi lần gọi SessionLocal() sẽ tạo một session mới.
SessionLocal = sessionmaker(bind=engine)


def get_db() -> Iterator[Session]:
    """Cấp session cho request và đóng session khi xử lý xong."""
    with SessionLocal() as session:
        yield session