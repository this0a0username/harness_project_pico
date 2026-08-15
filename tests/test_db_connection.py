import os
from unittest.mock import MagicMock, Mock, patch

import pytest

from pico.config import DatabaseConfig
from pico.db.connection import PostgresConnection


def postgres_config(url="postgresql://pico_app:secret@localhost:5432/pico"):
    return DatabaseConfig(memory_backend="postgres", database_url=url)


def test_connection_requires_explicit_connect_before_use():
    db = PostgresConnection(postgres_config())

    with pytest.raises(RuntimeError, match="connection is not open"):
        db.ping()


def test_close_is_safe_before_and_after_connection():
    db = PostgresConnection(postgres_config())
    db.close()

    connection = Mock()
    connection.closed = False
    db._connection = connection

    db.close()
    db.close()

    connection.close.assert_called_once()


def test_connect_rejects_local_backend():
    db = PostgresConnection(DatabaseConfig(memory_backend="local", database_url=None))

    with pytest.raises(RuntimeError, match="PICO_MEMORY_BACKEND=postgres"):
        db.connect()


def test_connect_reports_missing_optional_dependency():
    db = PostgresConnection(postgres_config())

    with patch("importlib.import_module", side_effect=ImportError("missing psycopg")):
        with pytest.raises(RuntimeError, match="postgres optional dependencies") as excinfo:
            db.connect()

    assert isinstance(excinfo.value.__cause__, ImportError)


def test_connect_uses_psycopg_lazily_and_does_not_leak_url():
    fake_psycopg = Mock()
    fake_connection = Mock()
    fake_connection.closed = False
    fake_psycopg.connect.return_value = fake_connection
    db = PostgresConnection(postgres_config(), connect_timeout=2)

    with patch("importlib.import_module", return_value=fake_psycopg) as import_module:
        db.connect()

    import_module.assert_called_once_with("psycopg")
    fake_psycopg.connect.assert_called_once_with(db.config.database_url, connect_timeout=2, autocommit=True)
    assert db.is_connected


def test_connect_wraps_database_errors_without_database_url():
    fake_psycopg = Mock()
    fake_psycopg.connect.side_effect = Exception("authentication failed")
    db = PostgresConnection(postgres_config())

    with patch("importlib.import_module", return_value=fake_psycopg):
        with pytest.raises(RuntimeError) as excinfo:
            db.connect()

    assert str(excinfo.value) == "Failed to connect to PostgreSQL"
    assert "secret" not in str(excinfo.value)


def test_health_checks_use_read_only_queries():
    connection = Mock()
    connection.closed = False
    connection.cursor.return_value = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.side_effect = [
        (1,),
        ("pico", "pico_app"),
        ("0.8.1",),
        (1, "initial-postgres-memory-schema", None),
    ]
    db = PostgresConnection(postgres_config())
    db._connection = connection

    assert db.ping() is True
    info = db.get_database_info()
    assert info.database == "pico"
    assert info.user == "pico_app"
    assert db.get_pgvector_version() == "0.8.1"
    assert db.get_schema_version().version == 1

    queries = [call.args[0] for call in cursor.execute.call_args_list]
    assert any(query == "SELECT 1" for query in queries)
    assert any("current_database()" in query for query in queries)
    assert any("pg_extension" in query for query in queries)
    assert any("schema_version" in query for query in queries)
    assert not any("memory_items" in query for query in queries)


def test_missing_pgvector_extension_reports_clear_error():
    connection = Mock()
    connection.closed = False
    connection.cursor.return_value = MagicMock()
    cursor = connection.cursor.return_value.__enter__.return_value
    cursor.fetchone.return_value = None
    db = PostgresConnection(postgres_config())
    db._connection = connection

    with pytest.raises(RuntimeError, match="pgvector extension is not enabled"):
        db.get_pgvector_version()


def test_transaction_delegates_to_psycopg_connection():
    connection = Mock()
    connection.closed = False
    db = PostgresConnection(postgres_config())
    db._connection = connection

    assert db.transaction() == connection.transaction.return_value


def test_real_postgres_connection_when_test_database_url_is_set():
    database_url = os.environ.get("PICO_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("PICO_TEST_DATABASE_URL is not set")

    config = DatabaseConfig(memory_backend="postgres", database_url=database_url)
    with PostgresConnection(config) as db:
        assert db.ping() is True
        info = db.get_database_info()
        assert info.database == "pico"
        assert db.get_pgvector_version()
        assert db.get_schema_version().version >= 1
