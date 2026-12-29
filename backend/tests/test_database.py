import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import Column, MetaData, Table, Text, inspect, select, update
from sqlalchemy.pool import QueuePool

from backend import dependencies
from backend import seed as seed_command
from backend.database import (
    LIVE_DATABASE,
    LIVE_PROJECT,
    NO_DATABASE_URL,
    RETIRED,
    claims,
    engine,
    location,
    seed,
)
from backend.main import app
from backend.tests.dashboard_reads import read

SUPABASE = "postgresql://postgres.ref:secret@pooler.example.com:5432/db"
LIVE = {
    "session pooler": f"postgresql://postgres.{LIVE_PROJECT}:x@pooler.example.com:5432/db",
    "transaction pooler": (
        f"postgresql://postgres.{LIVE_PROJECT}:x@pooler.example.com:6543/db"
    ),
    "direct": f"postgresql://postgres:x@db.{LIVE_PROJECT}.supabase.co:5432/db",
    "upper case": f"postgresql://postgres:x@DB.{LIVE_PROJECT.upper()}.SUPABASE.CO/db",
    "percent-encoded": (
        f"postgresql://postgres%2E%{ord(LIVE_PROJECT[0]):X}{LIVE_PROJECT[1:]}"
        ":x@pooler.example.com/db"
    ),
}


def test_postgres_is_used_when_database_url_is_set(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", SUPABASE)
    db = engine()
    assert db.url.drivername == "postgresql+psycopg"
    assert db.url.query["options"] == "-c search_path=undercover"
    assert isinstance(db.pool, QueuePool)
    assert (db.pool.size(), db.pool._max_overflow, db.pool._pre_ping) == (4, 0, True)
    assert db.pool._timeout == 120
    assert location(db) == "the undercover schema on Postgres"


def test_the_settings_in_database_url_are_kept(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"{SUPABASE}?sslmode=require")
    query = engine().url.query
    assert (query["sslmode"], query["options"]) == (
        "require",
        "-c search_path=undercover",
    )


def test_sqlite_is_used_otherwise(database):
    db = engine()
    assert db.url.drivername == "sqlite"
    assert db.url.database == str(database)
    assert location(db) == "undercover.db"


@pytest.mark.parametrize("platform", ["K_SERVICE", "AWS_LAMBDA_FUNCTION_NAME"])
def test_deployed_the_app_wont_fall_back_to_sqlite(database, monkeypatch, platform):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv(platform, "undercover-backend")
    with pytest.raises(RuntimeError, match=NO_DATABASE_URL):
        engine()
    with pytest.raises(RuntimeError, match=NO_DATABASE_URL), TestClient(app):
        pass


def test_deployed_with_database_url_the_app_uses_postgres(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "undercover-backend")
    monkeypatch.setenv("DATABASE_URL", SUPABASE)
    assert engine().url.drivername == "postgresql+psycopg"


@pytest.mark.parametrize("url", LIVE.values(), ids=LIVE.keys())
def test_off_cloud_run_the_live_database_is_refused_for_a_seed_too(monkeypatch, url):
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.setenv("DATABASE_URL", url)
    for open_it in (engine, seed_command.main):
        with pytest.raises(RuntimeError) as refused:
            open_it()
        assert str(refused.value) == LIVE_DATABASE


def test_on_cloud_run_the_live_database_is_opened(monkeypatch):
    monkeypatch.setenv("K_SERVICE", "undercover-backend")
    monkeypatch.setenv("DATABASE_URL", LIVE["session pooler"])
    assert engine().url.username == f"postgres.{LIVE_PROJECT}"


@pytest.mark.parametrize("empty", [False, True])
def test_startup_seeds_a_missing_or_empty_database(database, empty):
    database.unlink()
    if empty:
        database.touch()
    with TestClient(app) as client:
        assert len(read(client, "/api/claims").json()) == 26


def test_seeding_drops_the_tables_of_earlier_versions():
    old = MetaData()
    for name in RETIRED:
        Table(name, old, Column("run_id", Text))
    old.create_all(engine())
    seed(engine())
    tables = set(inspect(engine()).get_table_names())
    assert not tables & set(RETIRED)
    assert {"runs", "run_claims", "model_calls", "work_times"} <= tables


def status_of(claim_id):
    with engine().connect() as db:
        query = select(claims.c.status).where(claims.c.claim_id == claim_id)
        return db.execute(query).scalar_one()


def decide_in(db, claim_id):
    db.execute(
        update(claims).where(claims.c.claim_id == claim_id).values(status="decided")
    )


def test_a_request_commits_at_its_end(database):
    request = dependencies.database()
    decide_in(next(request), "CLM-1001")
    assert status_of("CLM-1001") == "waiting"
    with pytest.raises(StopIteration):
        next(request)
    assert status_of("CLM-1001") == "decided"


def test_a_route_can_commit_sooner_and_a_failure_keeps_only_that(database):
    request = dependencies.database()
    db = next(request)
    decide_in(db, "CLM-1001")
    db.commit()
    assert status_of("CLM-1001") == "decided"
    decide_in(db, "CLM-1003")
    with pytest.raises(HTTPException):
        request.throw(HTTPException(409, "Refused"))
    assert (status_of("CLM-1001"), status_of("CLM-1003")) == ("decided", "waiting")
