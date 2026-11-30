"""Smoke tests for every deck screen, driven headless and offline (CLAUDE.md 3F).

Network calls (SIMBAD, Gaia, ZTF) are stubbed, settings and exports go to tmp, sound is off, astropy may not
download IERS tables. Each test opens a screen, presses its keys and checks that the screen is still up and that the
widgets it promises exist. These guard refactors of celestrium/deck/app.py, not the science.
"""
import asyncio

import pytest

pytest.importorskip("textual")


@pytest.fixture
def deck(tmp_path, monkeypatch):
    from astropy.utils import iers
    monkeypatch.setattr(iers.conf, "auto_download", False)
    from PIL import Image
    from celestrium.deck import app as A, chime, imageview, model, ui
    monkeypatch.setattr(ui, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(chime, "play", lambda *a, **k: False)
    exp = tmp_path / "exports"; exp.mkdir()
    Image.new("RGB", (64, 36), (10, 10, 20)).save(exp / "wallpaper-ink-20261130-120000.png")
    monkeypatch.setattr(imageview, "EXPORTS", exp)
    monkeypatch.setattr(imageview, "THUMBS", tmp_path / "thumbs")
    stub = {"name": "T CrB", "ra": 239.875, "dec": 25.92, "sexa": "15 59 30.2 +25 55 13", "l": 42.37, "b": 48.16,
            "otype": "Symbiotic*", "class": "symbiotic", "constellation": "CrB", "match": "stub"}
    monkeypatch.setattr(model, "resolve", lambda name: dict(stub))
    monkeypatch.setattr(model, "gaia", lambda ra, dec: {"error": "offline (stub)"})
    monkeypatch.setattr(model, "ztf", lambda ra, dec: {"error": "offline (stub)"})
    monkeypatch.setattr(model, "cached", lambda kind, key, fn, refresh=False: fn())
    return A


def drive(A, start, keys, obj="", size=(140, 44), probe=None):
    async def go():
        app = A.Deck(start=start, obj=obj)
        app.settings["splash"] = False
        async with app.run_test(size=size) as pilot:
            await pilot.pause(1.0)
            for k in keys:
                await pilot.press(k)
                await pilot.pause(0.15)
            await pilot.pause(0.5)
            return type(app.screen).__name__, (probe(app) if probe else None)
    return asyncio.run(go())


def test_menu_opens_each_screen_and_comes_back(deck):
    for key, screen in (("c", "Console"), ("k", "SkyScreen"), ("g", "Gallery"), ("s", "Settings")):
        name, _ = drive(deck, "", ["escape", key])     # escape skips a splash if one is shown
        assert name == screen, (key, name)


def test_console_search_filter_and_more(deck):
    name, app = drive(deck, "console", ["slash", "n", "o", "v", "a", "enter", "f", "f", "m", "escape"])
    assert name in ("Console", "Menu")


def test_gallery_preview_and_viewer(deck):
    name, app = drive(deck, "gallery", ["d", "d", "enter", "c"])
    assert name == "ImageScreen"


def test_sky_time_steps(deck):
    name, _ = drive(deck, "sky", ["right", "right", "up", "n", "f"])
    assert name == "SkyScreen"


def test_object_screen_offline(deck):
    name, ident = drive(deck, "object", [], obj="T CrB",
                        probe=lambda app: str(app.screen.query_one("#o-id").render()))
    assert name == "ObjectScreen"
    assert "T CrB" in ident


def test_theme_change_repaints_every_open_screen(deck):
    async def go():
        app = deck.Deck(start="console")
        async with app.run_test(size=(140, 44)) as pilot:
            await pilot.pause(1.0)
            app.apply_theme("paper"); await pilot.pause(0.3)
            assert app.theme == "cel-paper" and app.settings["theme"] == "paper"
            app.apply_theme("aurora"); await pilot.pause(0.3)
            assert app.theme == "cel-aurora"
    asyncio.run(go())


def test_palette_offers_deck_themes_not_textuals(deck):
    async def go():
        app = deck.Deck(start="")
        async with app.run_test(size=(140, 44)) as pilot:
            await pilot.pause(0.5)
            titles = [c.title for c in app.get_system_commands(app.screen)]
            assert "Theme" not in titles
            provider = deck.DeckCommands(app.screen)
            mine = [t for t, _, _ in provider._commands()]
            assert sum(t.startswith("theme:") for t in mine) == 5
    asyncio.run(go())


def test_settings_site_field_rounds_and_saves(deck):
    from celestrium.deck.prefs import Settings
    i = [k for k, _ in Settings.ITEMS].index("site")
    typed = list("51.47793N, 0.00147W")
    name, site = drive(deck, "", ["escape", "s"] + ["down"] * i + ["enter"] + typed + ["enter"],
                       probe=lambda app: app.settings.get("site"))
    assert name == "Settings"
    assert site == {"lat": 51.48, "lon": -0.0, "height": 0.0, "name": "here"}


def test_settings_escape_closes_site_field_first(deck):
    from celestrium.deck.prefs import Settings
    i = [k for k, _ in Settings.ITEMS].index("site")
    name, shown = drive(deck, "", ["escape", "s"] + ["down"] * i + ["enter", "escape"],
                        probe=lambda app: app.screen.query_one("#s-site").display)
    assert name == "Settings" and shown is False
