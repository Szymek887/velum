import pytest

from velum_engine.models import fetch, missing


def test_missing_lists_absent_models(tmp_path):
    assert missing(tmp_path)


@pytest.mark.models
def test_fetch_is_idempotent(models_dir):
    files = [p for p in models_dir.rglob("*") if p.is_file()]
    before = {p: p.stat().st_mtime_ns for p in files}

    fetch(models_dir)

    assert {p: p.stat().st_mtime_ns for p in files} == before
    assert missing(models_dir) == []
