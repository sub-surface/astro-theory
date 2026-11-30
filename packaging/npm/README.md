# celestrium-deck

A terminal instrument for the night sky. It shows what is up tonight from your site, finds any object by name in
the public archives (SIMBAD, Gaia DR3, ZTF), and draws everything in Braille dots in your terminal.

```
npx celestrium            # via npm (fetches uv, then runs the Python package)
uvx celestrium-deck       # via uv
pipx install celestrium-deck && celestrium-deck
```

Needs Python 3.10+ for the Python routes and a terminal with Unicode and colour; truecolor looks best (Windows
Terminal, iTerm2, kitty, GNOME Terminal).

## What it does

- **Sky**: a planisphere for your site with the Sun, the Moon and catalogued targets. Step through the night with
  ←/→.
- **Tonight**: which targets are up in the dark, and for how long.
- **Object**: type any name. You get identity, Gaia astrometry, the ZTF light curve, an altitude curve for
  tonight, and finding charts and wallpapers to export.
- **Gallery**: your exports, previewed in Braille dither, tone or true colour (`d` switches).
- **Celestrium feed**: the observing calendar, the T CrB orbital phase and the research ledger from
  [astro.subsurfaces.net](https://astro.subsurfaces.net), bundled as a snapshot.
- **For scripts and agents**: `celestrium-deck --json console`, or `--agent` for JSON lines. Anything the screen
  shows is available as data.

## Your location and your privacy

Set your site under **Settings → site** (`lat, lon[, height][, name]`, e.g. `51.48N, 0.01W`).

- The site is rounded to 0.01° (about 1 km) and stored only in your local settings file.
- Altitudes and dark windows are computed on your machine. Your location is never sent anywhere.
- The deck has no telemetry. Archive lookups send only the object name or coordinates you asked about.
- **Settings → clock** switches times between UTC and your computer's time zone.

Settings, caches and exports live in your user folders. `celestrium-deck --selftest` prints where they are.

## Licence

MIT. Data comes from SIMBAD (CDS), Gaia DR3 (ESA), ZTF (IRSA) and the AAVSO, and is used under their own terms.
The bundled target list is compiled from Schaefer (2022) and VSX.
