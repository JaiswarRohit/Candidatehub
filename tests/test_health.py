"""Tests for database initialization, SQLite pragmas, and /health using an isolated test DB."""

from __future__ import annotations

from sqlalchemy import inspect, text


def test_health_endpoint_and_sqlite_schema(client):
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["storage"] == "ok"
    assert body["llm_provider"] == "gemini"
    assert isinstance(body["llm_configured"], bool)

    test_engine = client.test_engine
    inspector = inspect(test_engine)
    tables = set(inspector.get_table_names())
    assert {"users", "jobs", "candidates", "evaluations", "audit_logs"}.issubset(tables)

    with test_engine.connect() as conn:
        fk_enabled = conn.execute(text("PRAGMA foreign_keys;")).scalar_one()
        journal_mode = conn.execute(text("PRAGMA journal_mode;")).scalar_one()
    assert fk_enabled == 1
    assert str(journal_mode).lower() == "wal"
