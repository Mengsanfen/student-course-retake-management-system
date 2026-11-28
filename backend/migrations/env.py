from alembic import context

from app.config import Settings
from app.database import make_engine
from app.models import metadata

config = context.config
target_metadata = metadata


def migrate_online(connection):
    sqlite = connection.dialect.name == "sqlite"
    if sqlite:
        # Alembic batch rebuilds referenced tables; restore enforcement after validation.
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
    try:
        with connection.begin():
            if sqlite:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            context.configure(connection=connection, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
            if sqlite and connection.exec_driver_sql("PRAGMA foreign_key_check").first():
                raise RuntimeError("Foreign key validation failed after migration")
    finally:
        if sqlite:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()


def run_migrations():
    if context.is_offline_mode():
        context.configure(
            url=Settings.from_env().database_url,
            target_metadata=target_metadata,
            literal_binds=True,
            dialect_opts={"paramstyle": "named"},
        )
        with context.begin_transaction():
            context.run_migrations()
        return
    supplied = config.attributes.get("connection")
    if supplied is not None:
        migrate_online(supplied)
    else:
        engine = make_engine(Settings.from_env().database_url)
        try:
            with engine.connect() as connection:
                migrate_online(connection)
        finally:
            engine.dispose()


run_migrations()
