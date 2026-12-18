import pytest
from pydantic import ValidationError

from app.config import Settings, _is_loopback
from app.schemas.export import SCHEMA_PATH, render_schema


def test_auth_token_is_required_and_long_enough() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
    with pytest.raises(ValidationError):
        Settings(auth_token="short", _env_file=None)


def test_defaults_bind_to_loopback() -> None:
    s = Settings(auth_token="x" * 32, _env_file=None)
    assert s.host == "127.0.0.1"
    assert _is_loopback(s.host)
    assert not _is_loopback("0.0.0.0")
    assert _is_loopback("localhost")


def test_committed_schema_is_up_to_date() -> None:
    # Fails when messages.py changed without regenerating: npm run gen:schemas (apps/desktop).
    # read_text() already turns CRLF (a Windows git checkout) into "\n": content is compared.
    assert SCHEMA_PATH.read_text(encoding="utf-8") == render_schema()
