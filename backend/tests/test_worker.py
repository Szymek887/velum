from app.worker import ping


def test_ping_task_returns_pong():
    assert ping.apply().get() == "pong"


def test_visibility_timeout_exceeds_longest_expected_job():
    from app.worker import celery_app

    # Zadanie dłuższe niż visibility_timeout zostałoby wykonane drugi raz.
    assert celery_app.conf.broker_transport_options["visibility_timeout"] == 6 * 60 * 60


def test_routes_and_beat_schedule():
    from app.worker import celery_app

    conf = celery_app.conf
    assert conf.task_routes == {
        "velum.jobs.*": {"queue": "processing"},
        "velum.retention.*": {"queue": "maintenance"},
        "velum.maintenance.*": {"queue": "maintenance"},
    }
    sweep = conf.beat_schedule["retention-sweep"]
    assert (sweep["task"], sweep["schedule"], sweep["options"]) == (
        "velum.retention.sweep",
        30.0,
        {"expires": 25},
    )
    watchdog = conf.beat_schedule["jobs-watchdog"]
    assert (watchdog["task"], watchdog["schedule"], watchdog["options"]) == (
        "velum.maintenance.watchdog",
        60.0,
        {"expires": 55},
    )


def test_processing_tasks_registered():
    import app.tasks  # noqa: F401
    from app.worker import celery_app

    assert {"velum.jobs.analyze", "velum.maintenance.watchdog"} <= set(celery_app.tasks)
