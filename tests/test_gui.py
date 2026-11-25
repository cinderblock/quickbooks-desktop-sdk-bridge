"""Web GUI: pages render, and the login → create-key flow works end to end."""

from __future__ import annotations

import re

import pytest

from qb_bridge.auth.api_keys import validate_key
from qb_bridge.database import init_db


@pytest.fixture()
async def gui_db(app, tmp_path):
    db = await init_db(tmp_path / "gui.db")
    app.state.db = db
    yield db
    await db.close()


async def test_login_page_renders(client):
    r = await client.get("/gui/login")
    assert r.status_code == 200
    assert 'name="password"' in r.text


async def test_pages_redirect_to_login_without_a_session(client, gui_db):
    for path in ("/gui/", "/gui/api-keys"):
        r = await client.get(path)
        assert r.status_code == 303
        assert r.headers["location"] == "/gui/login"


async def test_login_then_create_a_read_only_key(client, gui_db):
    # First login sets the password; the second checks it.
    r = await client.post("/gui/login", data={"password": "pw"})
    assert r.status_code == 303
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
