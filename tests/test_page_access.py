"""Opens each file in app/pages directly, the way Streamlit can when someone
goes straight to a page's address, and checks who gets past the login check."""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parent.parent / "app"
sys.path.insert(0, str(APP))

PAGES = sorted(p.name for p in (APP / "pages").glob("*.py"))
PLAYER_PAGES = {"player-page.py", "data-glossary.py"}
PLAYERS = [{"id": 7, "first_name": "Test", "last_name": "Player", "grad_year": 2027}]


class FakeUser(dict):
    is_logged_in = property(lambda self: "email" in self)
    email = property(lambda self: self["email"])
    name = "Someone"


class FakeQuery:
    """Any chain of Supabase calls, answered with the rows for that table."""
    def __init__(self, rows): self.rows = rows
    def __getattr__(self, _): return lambda *a, **k: self
    def eq(self, column, value): return FakeQuery([r for r in self.rows if r.get(column) == value])
    def execute(self): return SimpleNamespace(data=self.rows, count=len(self.rows))


@pytest.fixture
def open_as(monkeypatch):
    """Run a script as a user type (None: logged out, "stranger": not in the users table)."""
    def run(script, user_type):
        loaded = []
        listed = [] if user_type in (None, "stranger") else [{"email": "me@example.com", "type": user_type, "player_id": 7}]
        tables = {"users": listed, "players": PLAYERS}

        def table(name):
            loaded.append(name)
            return FakeQuery(tables.get(name, []))

        db = SimpleNamespace(client=SimpleNamespace(table=table, rpc=table))
        monkeypatch.setattr(st, "connection", lambda *a, **k: db)
        monkeypatch.setattr(st, "user", FakeUser({"email": "me@example.com"} if user_type else {}))
        page = AppTest.from_file(str(APP / script), default_timeout=30).run()
        return page, set(loaded) - {"users"}
    return run


def text(page):
    return " ".join(m.value for m in page.markdown)


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("user_type, message", [
    (None, "Please log in"),
    ("stranger", "do not have access to this app"),
    ("Something else", "do not have access to this app"),
    ("Player", "do not have access to this page"),
])
def test_blocked(open_as, page, user_type, message):
    if user_type == "Player" and page in PLAYER_PAGES:
        pytest.skip("players may see this page")
    result, loaded = open_as(f"pages/{page}", user_type)
    assert message in text(result)
    assert not result.exception
    assert not loaded       # nothing was read before the check


@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("user_type", ["Administrator", "Coach", "Player"])
def test_allowed(open_as, page, user_type):
    if user_type == "Player" and page not in PLAYER_PAGES:
        pytest.skip("staff only")
    result, loaded = open_as(f"pages/{page}", user_type)
    assert loaded           # got past the check and on to its data
    assert "do not have access" not in text(result)


def test_player_sees_only_themselves(open_as):
    result, _ = open_as("pages/player-page.py", "Player")
    assert "Showing player data for ***Test Player***" in text(result)
    assert not result.selectbox


@pytest.mark.parametrize("user_type, shown, page_count", [
    (None, "Please log in", 1),
    ("stranger", "do not have access to this app", 1),
    ("Something else", "do not have access to this app", 1),
    ("Player", "Showing player data for", 2),
    ("Coach", "", 11),
    ("Administrator", "", 11),
])
def test_main_app_menu(open_as, monkeypatch, user_type, shown, page_count):
    menus = []
    navigation = st.navigation
    monkeypatch.setattr(st, "navigation", lambda pages, **k: menus.append(pages) or navigation(pages, **k))
    monkeypatch.setattr(st, "logo", lambda *a, **k: None)
    monkeypatch.chdir(APP / "documents")    # the main app clears __pycache__ under the current folder
    result, _ = open_as("devon-prep-coaches-app.py", user_type)
    assert len(menus[0]) == page_count
    assert shown in text(result)
