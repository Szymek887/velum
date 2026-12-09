import os
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _models_dir() -> Path:
    return Path(os.environ.get("VELUM_MODELS_DIR", REPO / ".models"))


@pytest.fixture(scope="session")
def models_dir() -> Path:
    return _models_dir()


def pytest_collection_modifyitems(config, items):
    from velum_engine.models import missing

    absent = missing(_models_dir())
    if not absent:
        return
    skip = pytest.mark.skip(
        reason="brak modeli: uruchom python -m velum_engine.models fetch .models"
    )
    for item in items:
        if "models" in item.keywords:
            item.add_marker(skip)
