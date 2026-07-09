import os
from pathlib import Path


class ConfigError(Exception):
    pass


def load_dart_api_key(env_path: str | None = None) -> str:
    """Loads DART_API_KEY from a .env file (if present) and the environment.

    Raises ConfigError if the key is missing or empty.
    """
    _load_dotenv_if_present(env_path)
    api_key = os.environ.get("DART_API_KEY", "").strip()
    if not api_key:
        raise ConfigError(
            "DART_API_KEY is not set. Set it as an environment variable "
            "or in a .env file in the project root."
        )
    return api_key


def _load_dotenv_if_present(env_path: str | None) -> None:
    path = Path(env_path) if env_path else Path(".env")
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())
