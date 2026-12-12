from alembic import context

from app.core.config import get_settings
from app.db.base import Base
from app.db.session import engine
from app.module_Approval import models as approval_models  # noqa: F401
from app.module_Gap_Check import models as gap_check_models  # noqa: F401
from app.module_planning import models as planning_models  # noqa: F401
from app.module_Reading import models as reading_models  # noqa: F401
from app.module_report import models as report_models  # noqa: F401
from app.module_runs import models as runs_models  # noqa: F401
from app.module_screening import models as screening_models  # noqa: F401
from app.module_search import models as search_models  # noqa: F401
from app.module_synthesis import models as synthesis_models  # noqa: F401


def run_migrations_offline() -> None:
    context.configure(
        url=str(get_settings().database_url),
        target_metadata=Base.metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
