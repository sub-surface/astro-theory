"""Celestrium deck: the terminal instrument.

Every view is a pure data model (`model.py`) rendered three ways: the Textual app (`app.py`), `--json`, and a
line protocol for agents (`agent.py`). Nothing the screen shows is unavailable to an agent, and nothing an agent
sees is hidden from the screen.

    celestrium deck                 the instrument (splash, menu, console, object)
    celestrium deck --json console  one view as JSON
    celestrium deck --agent         line protocol: one command in, one JSON object out
"""
