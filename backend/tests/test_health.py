import pytest
from sqlalchemy.exc import OperationalError

from backend import main
from backend.tests.rows import everything_recorded


def test_health(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_the_database_check_runs_a_query_and_changes_nothing(client):
    before = everything_recorded()
    response = client.get("/api/health/database", headers={"X-API-Key": ""})
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
    assert everything_recorded() == before


def test_the_database_check_says_when_the_database_is_out_of_reach(client, monkeypatch):
    class Unreachable:
        def connect(self):
            raise OperationalError("connect", {}, Exception("no route to host"))

    monkeypatch.setattr(main, "engine", Unreachable)
    response = client.get("/api/health/database")
    assert (response.status_code, response.json()["detail"]) == (
        503,
        main.DATABASE_OUT_OF_REACH,
    )


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_the_database_check_only_reads(client, method):
    assert client.request(method, "/api/health/database").status_code == 405
