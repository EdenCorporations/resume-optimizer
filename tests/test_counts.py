from __future__ import annotations

import logging
from datetime import datetime, timezone

import pytest

from src.counts import DEPARTMENTS
from src.ratelimit import LIMITS


def services(client):
    return client.application.extensions["resume_optimizer"]


def at(client, monkeypatch, *when):
    monkeypatch.setattr(services(client).counts, "_clock", lambda: datetime(*when, tzinfo=timezone.utc).timestamp())


def counted(network):
    return {key: value for key, value in network.redis._data.items() if key.startswith("ro:count:")}


def suggest(client, body):
    return client.post("/api/stage/suggestions", json=body)


def pick(client, department):
    return client.post("/api/department", json={"id": department})


def test_a_finished_check_is_counted_by_the_day_in_india(client, network, body, monkeypatch):
    at(client, monkeypatch, 2026, 12, 31, 18, 29)
    assert suggest(client, body).status_code == 200
    at(client, monkeypatch, 2026, 12, 31, 18, 30)  # midnight in India
    assert suggest(client, body).status_code == 200
    assert suggest(client, body).status_code == 200
    assert counted(network) == {"ro:count:checks:2026-12-31": "1", "ro:count:checks:2027-01-01": "2"}
    assert not [key for key in network.redis._expires if key.startswith("ro:count:")]


def test_only_a_finished_suggestions_step_is_counted(client, network, body):
    assert client.post("/api/stage/ats", json=body).status_code == 200
    network.fail(500)
    assert suggest(client, body).status_code != 200
    assert counted(network) == {}


def test_a_department_is_counted_by_the_month_in_india(client, network, monkeypatch):
    at(client, monkeypatch, 2026, 12, 31, 19, 0)
    for department in DEPARTMENTS:
        assert pick(client, department).get_json() == {"counted": True}
    assert pick(client, "cse").status_code == 200
    assert counted(network) == {f"ro:count:dept:2027-01:{name}": "2" if name == "cse" else "1" for name in DEPARTMENTS}
    assert not [key for key in network.redis._expires if key.startswith("ro:count:")]


@pytest.mark.parametrize("department", ["physics", "CSE", "cse ", "", None, 3, ["cse"], {"cse": 1}])
def test_only_ids_from_the_list_are_counted(client, network, department):
    assert pick(client, department).status_code == 400
    assert counted(network) == {}


def test_a_store_that_is_down_does_not_stop_a_check(client, network, body, caplog):
    network.redis_down = True
    with caplog.at_level(logging.INFO, logger="resume_optimizer"):
        assert suggest(client, body).status_code == 200
        response = pick(client, "cse")
    assert response.status_code == 503 and response.get_json()["error"]["code"] == "store_unavailable"
    assert not [record for record in caplog.records if record.name in ("resume_optimizer", "src.counts")]
    assert counted(network) == {}


def test_the_department_line_has_its_own_limit(client, monkeypatch):
    assert LIMITS["department"] == (600, 600)
    monkeypatch.setattr(services(client).limiter, "_clock", lambda: 1_000_000.0)
    monkeypatch.setitem(LIMITS, "department", (3, 600))
    assert [pick(client, "it").status_code for _ in range(4)] == [200, 200, 200, 429]


def test_the_cover_says_what_is_counted(client):
    page = client.get("/").get_data(as_text=True)
    assert "We count the checks done each day, and your department if you tell us. Neither is tied to you or your resume." in page
