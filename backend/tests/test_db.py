import sqlalchemy


def test_migrations_create_schema(postgres_url):
    engine = sqlalchemy.create_engine(postgres_url)
    try:
        assert sqlalchemy.inspect(engine).has_table("alembic_version")
    finally:
        engine.dispose()
