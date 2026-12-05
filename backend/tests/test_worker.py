from app.worker import ping


def test_ping_task_returns_pong():
    assert ping.apply().get() == "pong"


def test_visibility_timeout_exceeds_longest_expected_job():
    from app.worker import celery_app

    # Zadanie dłuższe niż visibility_timeout zostałoby wykonane drugi raz.
    assert celery_app.conf.broker_transport_options["visibility_timeout"] == 6 * 60 * 60
