# docs/ — map

| Where | What | Kind |
|---|---|---|
| [`ledger.md`](./ledger.md) | Every experiment (EXP-2026-A…Y, 01–05) with data, artifacts, findings and the 2026-10-14 audit status | **source of truth** |
| [`programmes/`](./programmes/) | One page per research programme: question, what stands, rerun queue | living |
| ↳ [`dipole.md`](./programmes/dipole.md) | P1 cosmic dipole / Euclid DR1 | |
| ↳ [`novae.md`](./programmes/novae.md) | P2 accreting white dwarfs & recurrent novae (T CrB) | |
| ↳ [`transients.md`](./programmes/transients.md) | P3 calibrated triage engines on real data | |
| ↳ [`theory.md`](./programmes/theory.md) | P4 theory threads / idea ledger | |
| ↳ [`particles.md`](./programmes/particles.md) | P5 particles and the dark sector (CERN open data, Fermi, direct detection) | |
| [`results/`](./results/) | Machine-readable results JSON written by the scripts | generated |
| [`figures/`](./figures/) | All figures (`figures/tcrb/` for P2) | generated |
| [`reference/`](./reference/) | Stable reference: data atlas, imaging guide, literature reviews, local papers (`papers/`, git-ignored) | reference |
| [`engineering/roadmap.md`](./engineering/roadmap.md) | Instrument (CLI/kernel/site) architecture and phase log | living |
| [`manuscripts/`](./manuscripts/) | Paper prospectus and drafts (claims predate the audit; check the ledger) | drafts |
| [`history/`](./history/) | Devlogs, superseded plans and overview docs, kept for the record (not maintained; may overclaim) | archive |

Dated observables and data releases: `python -m celestrium calendar` (source: `celestrium/watchlist.py`).

## Programme board

The one place to see every programme side by side. Update it whenever a programme's state or next step changes;
the programme page holds the detail, the ledger holds the results.

| Programme | State | What stands | Next step | Next date |
|---|---|---|---|---|
| **P1** [Cosmic dipole](./programmes/dipole.md) | active | CatWISE and Quaia with clustering-aware errors (EXP-2026-07); Euclid DR1-Foundation forecast on the real footprint: 1.6σ with mocks, a dress rehearsal | Zone of Avoidance test (EXP-2026-05); joint CatWISE–Quaia fit | ZoA data 7 Dec, result 14 Dec 2026; full Euclid DR1 mid-2027 |
| **P2** [Recurrent novae](./programmes/novae.md) | active | T CrB light-curve and ephemeris work (EXP-2026-Y); V347 Nor 1943 nova candidate (EXP-2026-Z, gated) | Score the pre-registered Gaia DR4 tests (P1–P3 blind, P4 astrometric wobble); symbiotic census | DR4 2 Dec 2026; T CrB ellipsoidal minimum 28 Dec; 1946-analogue window from May 2027 |
| **P3** [Triage engines](./programmes/transients.md) | rebuild | Ten live archive pipelines (EXP-G); reusable calibration machinery. All earlier engine results synthetic or withdrawn | A real labelled benchmark (Gaia DR3 + SDSS/DESI classes) | none set |
| **P4** [Theory threads](./programmes/theory.md) | exploring | Idea ledger T1–T6; nothing graduated yet | T3 (SBI for the Euclid dipole) is the thread closest to P1 | none set |
| **P5** [Particles & dark sector](./programmes/particles.md) | opened 2026-11-27 | CMS 2012 dimuon spectrum and narrow-resonance scan on 61.5M events (EXP-2026-06, 27 Nov) | Look-elsewhere toys on Modal; extend the scan range | LZ230616 review March 2027 |
