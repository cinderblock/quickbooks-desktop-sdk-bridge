"""Web GUI: pages render, and the login → create-key flow works end to end."""

from __future__ import annotations

import re
import sqlite3
import sys

import bcrypt
import pytest

from qb_bridge import cli
from qb_bridge.auth.api_keys import validate_key
from qb_bridge.database import get_setting, init_db, set_setting


@pytest.fixture()
async def gui_db(app, tmp_path):
    db = await init_db(tmp_path / "gui.db")
    app.state.db = db
    yield db
    await db.close()


async def _set_password(db, password: str) -> None:
    await set_setting(
        db, "gui_password_hash", bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    )


async def test_login_page_renders(client, gui_db):
    await _set_password(gui_db, "pw")
    r = await client.get("/gui/login")
    assert r.status_code == 200
    assert 'name="password"' in r.text
    assert "set-gui-password" not in r.text


async def test_no_password_means_no_login(client, gui_db):
    # An unconfigured bridge must not let the first visitor pick the admin password.
    r = await client.get("/gui/login")
    assert "set-gui-password" in r.text
    r = await client.post("/gui/login", data={"password": "attacker"})
    assert r.status_code == 403
    assert "qbb_session" not in r.headers.get("set-cookie", "")
    assert not await get_setting(gui_db, "gui_password_hash")


async def test_pages_redirect_to_login_without_a_session(client, gui_db):
    for path in ("/gui/", "/gui/api-keys"):
        r = await client.get(path)
        assert r.status_code == 303
        assert r.headers["location"] == "/gui/login"


async def test_login_then_create_a_read_only_key(client, gui_db):
    await _set_password(gui_db, "pw")
    r = await client.post("/gui/login", data={"password": "wrong"})
    assert r.status_code != 303
    assert "Invalid password" in r.text
    r = await client.post("/gui/login", data={"password": "pw"})
    assert r.status_code == 303

    r = await client.get("/gui/api-keys")
    assert r.status_code == 200

    r = await client.post("/gui/api-keys/create", data={"name": "test machine"})
    assert r.status_code == 200
    m = re.search(r"qbb_[0-9a-f]{64}", r.text)
    assert m, "new key not shown"

    key = await validate_key(gui_db, m.group(0))
    assert key is not None
    assert key["name"] == "test machine"
    assert key["permissions"] == {"*": ["read"]}


def test_cli_set_gui_password_from_stdin(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "DATA_DIR", tmp_path)
    monkeypatch.setattr(cli, "DB_PATH", tmp_path / "qbbridge.db")
    db = cli._get_db()
    db.execute("INSERT INTO settings (key, value) VALUES ('gui_session_secret', 'old')")
    db.commit()
    db.close()

    monkeypatch.setattr(sys, "stdin", _FakeStdin("s3cret-pw\r\n"))
    assert cli._read_new_password() == "s3cret-pw"
    cli.set_gui_password("s3cret-pw")

    db = sqlite3.connect(tmp_path / "qbbridge.db")
    settings = dict(db.execute("SELECT key, value FROM settings").fetchall())
    db.close()
    assert bcrypt.checkpw(b"s3cret-pw", settings["gui_password_hash"].encode())
    assert settings["gui_session_secret"] == ""  # regenerated at next start


def test_cli_rejects_short_password(monkeypatch):
    monkeypatch.setattr(sys, "stdin", _FakeStdin("abc\n"))
    assert cli._read_new_password() is None


class _FakeStdin:
    def __init__(self, text: str):
        self._text = text

    def isatty(self) -> bool:
        return False

    def readline(self) -> str:
        return self._text
