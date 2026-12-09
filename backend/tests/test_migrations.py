"""Łańcuch migracji: jedna głowa (gałęzie M5 i M6 scalane równolegle) i odwracalność 0006."""

from pathlib import Path

import sqlalchemy
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def _config(url: str | None = None) -> Config:
    config = Config(str(ALEMBIC_INI))
    config.attributes["configure_logger"] = False
    if url:
        config.set_main_option("sqlalchemy.url", url)
    return config


def test_migrations_single_head():
    heads = ScriptDirectory.from_config(_config()).get_heads()
    assert len(heads) == 1, f"Kilka głów migracji: {heads}; popraw down_revision po scaleniu"


def test_upgrade_downgrade_0006(postgres_url):
    config = _config(postgres_url)
    command.downgrade(config, "0005")
    engine = sqlalchemy.create_engine(postgres_url)
    try:
        columns = {c["name"] for c in sqlalchemy.inspect(engine).get_columns("tracks")}
        assert "first_frame" not in columns
        command.upgrade(config, "head")
        columns = {c["name"] for c in sqlalchemy.inspect(engine).get_columns("tracks")}
        assert {
            "first_frame",
            "last_frame",
            "tracking",
            "tracking_first",
            "tracking_last",
        } <= columns
        job_columns = {c["name"] for c in sqlalchemy.inspect(engine).get_columns("jobs")}
        assert {"corrections", "preview_version", "preview_result_version"} <= job_columns
    finally:
        engine.dispose()
