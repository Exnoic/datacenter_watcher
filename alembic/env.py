from sqlmodel import SQLModel

import models  # noqa: F401  (register tables)
from alembic import context
from db import DATABASE_URL, engine

target_metadata = SQLModel.metadata

if context.is_offline_mode():
    context.configure(url=DATABASE_URL, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
