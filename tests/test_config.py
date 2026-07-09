import pytest

from config import load_dart_api_key, ConfigError


def test_load_dart_api_key_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DART_API_KEY", "test-key-123")
    result = load_dart_api_key(env_path=str(tmp_path / "nonexistent.env"))
    assert result == "test-key-123"


def test_load_dart_api_key_from_dotenv_file(monkeypatch, tmp_path):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("DART_API_KEY=from-dotenv-456\n", encoding="utf-8")
    result = load_dart_api_key(env_path=str(env_file))
    assert result == "from-dotenv-456"


def test_load_dart_api_key_missing_raises(monkeypatch, tmp_path):
    monkeypatch.delenv("DART_API_KEY", raising=False)
    with pytest.raises(ConfigError):
        load_dart_api_key(env_path=str(tmp_path / "nonexistent.env"))
