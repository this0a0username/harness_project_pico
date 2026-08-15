import os
from unittest.mock import patch

from pico.config import DatabaseConfig, load_database_config, mask_database_url


def test_database_config_defaults_to_local_without_database_url():
    with patch.dict(os.environ, {}, clear=True):
        config = load_database_config()

    assert config == DatabaseConfig(memory_backend="local", database_url=None)


def test_database_config_loads_postgres_backend():
    url = "postgresql://pico_app:secret@localhost:5432/pico"

    with patch.dict(os.environ, {"PICO_MEMORY_BACKEND": "postgres", "PICO_DATABASE_URL": url}, clear=True):
        config = load_database_config()

    assert config.memory_backend == "postgres"
    assert config.database_url == url


def test_database_config_requires_url_for_postgres_backend():
    with patch.dict(os.environ, {"PICO_MEMORY_BACKEND": "postgres"}, clear=True):
        try:
            load_database_config()
        except ValueError as exc:
            assert "PICO_DATABASE_URL is required" in str(exc)
        else:
            raise AssertionError("postgres backend without URL did not fail")


def test_database_config_rejects_invalid_backend():
    with patch.dict(os.environ, {"PICO_MEMORY_BACKEND": "wrong"}, clear=True):
        try:
            load_database_config()
        except ValueError as exc:
            message = str(exc)
            assert "invalid value" in message
            assert "supported values: local, postgres" in message
        else:
            raise AssertionError("invalid memory backend did not fail")


def test_local_config_does_not_import_optional_postgres_dependency():
    with patch("importlib.import_module") as import_module, patch.dict(os.environ, {}, clear=True):
        config = load_database_config()

    assert config.memory_backend == "local"
    import_module.assert_not_called()


def test_database_config_repr_masks_password():
    config = DatabaseConfig(
        memory_backend="postgres",
        database_url="postgresql://pico_app:secret@localhost:5432/pico",
    )

    text = repr(config)

    assert "secret" not in text
    assert "postgresql://pico_app:***@localhost:5432/pico" in text


def test_mask_database_url_leaves_passwordless_url_unchanged():
    url = "postgresql://localhost:5432/pico"

    assert mask_database_url(url) == url
