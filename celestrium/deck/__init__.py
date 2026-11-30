"""Celestrium deck: the terminal instrument.

Every view is a pure data model (`model.py`) rendered three ways: the Textual app (`app.py`), `--json`, and a
line protocol for agents (`agent.py`). Nothing the screen shows is unavailable to an agent, and nothing an agent
sees is hidden from the screen.

    celestrium deck                 the instrument (splash, menu, console, object)
    celestrium deck --json console  one view as JSON
    celestrium deck --agent         line protocol: one command in, one JSON object out

Layout:
    model.py      data for every view (archives, cache, health log); no Textual
    agent.py      the JSON-lines protocol over model.py
    app.py        the App: splash, menu, ^p commands, themes; re-exports the screens
    ui.py         settings, semantic colours, the Braille canvas widget, the menu table
    console.py    Console (alerts with search / filters / load more, streams, T CrB, calendar)
    objects.py    Object screen        skyview.py  Sky screen (planisphere)
    images.py     image widget, viewer, gallery     prefs.py  Settings
    braille.py wire.py sky.py fmt.py export.py imageview.py chime.py splash.py: pure helpers
"""

__version__ = "0.1.0.dev0"
