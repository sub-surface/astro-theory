# P1 · Cosmic dipole (Euclid DR1 line)

**Status**: active; Euclid DR1-Foundation released 12 Nov 2026 and forecast on its real footprint (a dress rehearsal: 1.6σ); complete DR1 mid-2027; Zone of Avoidance result due 14 Dec 2026 · **Code**: [`celestrium/dipole/`](../../celestrium/dipole/) · [`scripts/dipole/`](../../scripts/dipole/) · earlier pipeline in [`Archive/2026-06-G-dipole/`](../../Archive/2026-06-G-dipole/ARCHIVE.md)
**Ledger**: EXP-2026-B, E, I, J, K, L, O, P, W, 01, 05 (re-scoped), 07

## What stands after the 2026-10-14 audit

- **Machinery worth keeping**: pseudo-C_l mask deconvolution (B), injection–recovery linearity (K, sound as synthetic validation), affine-invariant MCMC with R̂ diagnostics (P), raw-sample selection-function deprojection and literature reconciliation (L), real-catalogue object mining (I).
- **Not supported as claimed**: the "4.9σ" tension (never computed), the >100σ cloud null (E), the ΔBIC = +180.7 multi-tracer result (W, nested-likelihood violation), all significances from independent-Poisson likelihoods (O, P, W), and anything using classifier weights trained with (l, b) features (B, J).

## Rerun item 1 done: CatWISE and Quaia with clustering-aware errors (2026-11-27, EXP-2026-07)

Same estimator on every sample: a Poisson fit of monopole + dipole (+ an ecliptic-latitude template for CatWISE) times the selection function, in ICRS at nside 64. Each variant gets 2,000 mocks with Gaussian clustering, plus the kinematic dipole along the CMB direction. The clustering amplitude is fitted to the data's own residual pseudo-C_ℓ over 8 ≤ ℓ ≤ 60, so the mocks carry as much large-scale power as the real sky. Code: `scripts/dipole/quasar_dipole_maps.py` → `scripts/dipole/modal_quasar_dipole.py`. Results: `docs/results/p1_quasar_dipole_rerun.json`.

| sample, cut | N | D | D / D_kin | (l, b) | excess over kinematic |
|---|---|---|---|---|---|
| Secrest+21 published, \|b\|>30 | 1.26M | 0.0158 | 2.2 | (240, 28) | **4.0σ** |
| Secrest+21, \|b\|>40 | 0.94M | 0.0128 | 1.8 | (235, 33) | 1.8σ |
| Secrest+21, \|b\|>50 | 0.62M | 0.0133 | 1.8 | (231, 30) | 1.2σ |
| Quaia G<20.0, \|b\|>30 | 0.53M | 0.0173 | 3.4 | (304, 30) | 4.0σ |
| Quaia G<20.0, \|b\|>40 | 0.40M | 0.0109 | 2.1 | (257, 50) | 1.7σ (p_amp 0.13) |
| Quaia G<20.0, \|b\|>50 | 0.27M | 0.0122 | 2.4 | (231, 34) | 0.9σ (p_amp 0.25) |
| Quaia G<20.5, \|b\|>30 / 40 / 50 | 0.91 / 0.68 / 0.46M | 0.020 / 0.0125 / 0.0116 | 4.3 / 2.7 / 2.5 | (334,34) / (324,63) / (256,66) | 7.8 / 4.9 / 3.4σ |

What this says:
- **Reproduction:** on Secrest's own sample (Zenodo 8303800, their 292 exclusion circles) the amplitude and direction come back to within 2% and 2°. With clustering-aware mocks the excess is 4.0σ, not their 4.9σ. That sits between Bashir+25 (3.3–3.6σ, arXiv:2511.00822) and the original.
- **CatWISE is self-consistent across cuts:** the amplitude stays at 1.8–2.2× kinematic and the direction stays within 10° of (235, 30). The significance falls only because the sky shrinks. Nothing here explains the excess away.
- **Quaia is not self-consistent across cuts:** the |b|>30 excess comes from the 30–40° band. At |b|>40° the G<20.0 dipole points 5° from the CMB and its amplitude is consistent with kinematic, in line with Mittal+24. G<20.5 drifts in direction too (334° → 256°), so its selection function is not good enough near the plane. Without the selection function the dipole is 0.041.
- **Clustering is not the story:** the fitted clustering amplitude raises σ_D by only 5–10% over shot noise. The quasar dipole error budget is shot noise plus systematics. Our own June CatWISE pull (no dereddening, no artefact masks) gave 0.026 with residual power 11–32× clustering. It is recorded as contaminated and must not be cited.
- **The open question this leaves:** at |b|>40°, CatWISE (235, 33) and Quaia G<20.0 (257, 50) differ by about 25°, and their amplitudes are 1.8× and 2.1× kinematic. Are they one consistent dipole, and is it kinematic? The two samples share WISE photometry and many objects, so they are not independent. A joint fit has to model the shared shot noise (cross-match) and the shared WISE scan systematics (ecliptic template). Proposed below as the next experiment.

Caveats: Gaussian rather than lognormal fields; CatWISE borrows the Quaia n(z) shape, with its amplitude rescaled to the data (r ≈ 2.5–2.9); no stellar-contamination model; the |b| variants are nested, not independent. p_amp = 0.0005 is the 1/2001 floor, so for those rows quote the χ² excess.

**Extension (2026-11-28):** redshift and magnitude slices plus a disjoint split of the two catalogues (in both, CatWISE-only, Quaia-only), with Gaia membership selection modelled. The excess sits only in subsets with excess residual large-scale power. The cleanest set, doubly confirmed quasars with r ≈ 1.3, gives about 2× kinematic at 1.5–2.6σ. Write-up: [`docs/notes/quasar-dipole-systematics.md`](../notes/quasar-dipole-systematics.md).

## Zone of Avoidance (EXP-2026-05, re-scoped 2026-11-30)

Every dipole measurement masks the Galactic plane, |b| < 20–30°, because optical and even mid-IR quasar selection fails there: dust reddens, stars crowd. X-rays above 2 keV and the WISE bands both go through most of the dust. The published eRASS1 counterpart work stops where the Legacy Survey coverage stops, short of the plane. So the plane is where nobody has looked with this pair.

**Question.** In the eRASS1 half of the sky (l > 180°), how far into the plane does an X-ray-selected AGN sample, confirmed by a CatWISE counterpart, keep the same surface density it has at high latitude?

**Why it is hard.** CatWISE holds about 8 × 10⁴ sources per deg² at b = 0 against about 28 eRASS1 sources per deg². With eRASS1 positional errors of a few arcsec, chance coincidences dominate a naive match. The false-match rate is therefore measured, not modelled: we re-run the match against the eRASS1 positions shifted by 1–3 arcmin, many times.

**Plan.**
1. Pull eRASS1 Main (DET_LIKE > 6, EXT = 0) and the CatWISE sources within 3σ of each X-ray position for |b| < 30° and a control strip at 40° < |b| < 60°.
2. Match by likelihood ratio, using positional error, W1 magnitude prior and W1 − W2 colour.
3. Veto stars by Gaia parallax over error > 5 (DR4 from 2 Dec, else DR3).
4. Count AGN, meaning reliable matches with W1 − W2 ≥ 0.5, per deg² in |b| bins and in E(B−V) bins. Normalise by the eRASS1 exposure so the scan pattern is not mistaken for structure.

**Gates, fixed now.**
- **Z1, match purity.** The shifted-position false-match fraction must be < 0.2 at |b| < 10° after the reliability cut. Otherwise the plane is unusable at eRASS1 depth, and that is the result.
- **Z2, uniformity.** The verdict is the lowest |b| at which the exposure-corrected AGN density agrees with the high-latitude control within 10 %, with errors from 200 bootstrap resamplings of sky patches.
- **Z3, no imprinted structure.** The density must not correlate with CatWISE source density at fixed |b|, |ρ| < 0.1. Crowding that leaks into the counts would otherwise imprint the Galaxy on the dipole.

**Milestones.** Data in hand by **7 December 2026**; result and ledger entry by **14 December 2026**. Both are on the observing calendar.

**First look (30 November, raw X-ray counts only).** eRASS1 Main v1.2 has 903,519 point sources with DET_LIKE_0 > 6 in the German half-sky; the median positional error is 4.3″. Their surface density falls from 49.5 ± 0.1 per deg² at 40° < |b| < 60° to 37.5 at 10–15° and 27.7 ± 0.1 at |b| < 5°, which is 0.56 of the high-latitude value. The median exposure barely changes with latitude (141–168 s), so this is absorption of the 0.2–2.3 keV band by Galactic gas, not scan depth. Stars add sources in the plane, so the AGN deficit there is larger still. The soft band alone will not fill the mask near b = 0; the counterpart step should add the eRASS1 Hard catalogue (2.3–5 keV) and test whether its density stays flat. Script: [`scripts/dipole/zoa_erass1_counts.py`](../../scripts/dipole/zoa_erass1_counts.py); numbers: `docs/results/p1_zoa_erass1_counts.json`.

## Rerun queue

1. ~~**Clustering-aware errors**~~ done for CatWISE (Secrest+21) and Quaia, 2026-11-27 (EXP-2026-07, above). Remaining: NVSS/RACS/LoTSS radio samples. Originally: for every dipole amplitude, lognormal/Gaussian mocks with the real mask and selection function (≥10³), or jackknife over sky patches. Requirement for any significance.
2. **Purification without spatial priors**: retrain without (l, b), assert checkpoint loads, model the post-cut selection mask (fixes B, J, L).
3. **Multi-tracer co-inference** with a working optimiser (verify max lnL(H2) ≥ max lnL(H1)) and overdispersed likelihood (fixes W).
4. **Euclid DR1**: ~~σ_D forecast on the real DR1-Foundation footprint~~ done 2026-11-27 (1.6σ with 2,000 mocks: a dress rehearsal, it cannot separate the claimed anomaly from clustering). The measurement waits for the complete DR1 (mid-2027). The headline is a measurement with honest errors, whatever its sign.

---

## Euclid DR1 prep notes (opened 2026-06-25)

Opened **2026-06-25**, the day after Euclid Q2. Successor line to project **G**
(now in [`Archive/2026-06-G-dipole/`](../../Archive/2026-06-G-dipole/ARCHIVE.md)).
Companion to [`directions.md`](../reference/directions.md).

## The thesis in one line

Every existing >5σ cosmic-dipole result (CatWISE, Quaia, NVSS/RACS/LoTSS) shares a
mid-IR / radio / Gaia-flavoured selection function. **Euclid wide is the first deep
optical+NIR sample with an *independent* selection function** — so a Euclid dipole is the
cleanest available test of whether the anomaly is real or a shared systematic. The
desk-tractable, uncrowded, high-stakes move is to be *ready to run on day one of DR1*.

## The calendar (the whole reason this is time-sensitive)

| Release | Date | Relevance |
|---|---|---|
| Q2 — Galactic Bulge Survey | 24 Jun 2026 | **off our axes** (stars, one crowded field) |
| **DR1-Foundation — ~1900 deg² wide** (images, catalogues, spectra) | **12 Nov 2026** (tentative; DR1 was 21 Oct, split by ESA's 15 Jun update) | **the target dataset** |
| DR1 complete (adds clustering / weak-lensing products) | mid-2027 | official selection products |
| DR2 / later wide | 2027+ | full-sky build-up → definitive dipole |

~4 months of prep window. DR1's ~1900 deg² is *not* full sky and *not* uniform — that is
itself the central systematics problem, and therefore exactly our kind of work.

## Why this is in the target quadrant (effort × tractability)

- **Foundational stakes** — isotropy / Copernican principle, not a parameter.
- **Desk-tractable** — source counting + Ellis–Baldwin dipole fit on a public catalogue;
  we already have the machinery (M1–M5).
- **The fight is systematics** — DR1's partial, non-uniform footprint, depth variations,
  star/galaxy separation, and photo-z selection *are* the contamination question. Our edge.
- **Uncrowded + first-mover** — the community explicitly names Euclid as the awaited test;
  nobody has run a published Euclid dipole because the wide data isn't out yet.

## Pre-DR1 desk tasks (what we can do in the 4-month window, no DR1 needed)

1. **Selection-function spec.** Pin down DR1's expected footprint, depth, bands
   (VIS I_E; NISP Y/J/H), star/galaxy classifier, and quasar/AGN selection. Build the
   mask + completeness model *parametrically* so it slots in when the real footprint lands.
2. **Ellis–Baldwin for Euclid bands.** Our M3 measured (x, α) for Quaia photometry; redo
   the derivation for Euclid's flux limit and spectral index in I_E / NISP. The dipole
   amplitude prediction `D = (2 + x(1+α)) β` depends entirely on these — get them right
   pre-registered, before seeing the data.
3. **Partial-sky dipole estimator.** Our current fit assumes near-full sky. DR1 is ~1900
   deg² in disjoint patches → mask-coupling between dipole and higher multipoles is severe.
   Port/validate a quadratic-estimator or pixel-likelihood fit that handles a small,
   irregular footprint (this is the genuinely new code vs. the archive).
4. **Mock + null suite.** Generate ΛCDM-kinematic-only mocks on the DR1 footprint to
   calibrate the significance of any measured excess *before* we see real numbers — the
   clustering-floor lesson from M5, redone for partial sky.
5. **Cross-match plan.** Where DR1 overlaps Quaia/CatWISE/the deep fields, design the
   consistency check: same sky, different selection → does the dipole agree? This is the
   cross-catalogue audit nobody owns.

## Honest open questions (verify before committing numbers)

- Does DR1 ship a science-ready extragalactic/QSO catalogue, or only images + photometry
  we'd have to select from ourselves? (Changes task 1 from "audit" to "build".)
- Is ~1900 deg² enough sky for a dipole measurement with competitive error bars, or is DR1
  strictly a *methods dress-rehearsal* for DR2? Quantify the forecast σ_D on the DR1
  footprint early (task 4 output) — that decides whether Oct is "measure" or "rehearse".
- Footprint geometry: contiguous vs. scattered drives how bad mask-coupling is.

## First action — Gate Verdict Answered (2026-09)

Forecast σ_D on a realistic DR1 footprint (tasks 1+4, parametric) → tells us whether DR1 is
a measurement or a rehearsal:

**Verdict: DRESS REHEARSAL (1.8σ distinguishability)**

On the ~1,900 deg² multi-patch footprint (f_sky ≈ 4.4% across EDF-N, EDF-S, EDF-Fornax):
- **Shot noise** is negligible: σ_shot ≈ 0.00039 (for ~1.97×10⁸ sources at 30 gal/arcmin²).
- **Harmonic leakage** from cosmic clustering (C_2 ≈ 5×10⁻⁵) dominates: σ_leak ≈ 0.00401.
- **Combined uncertainty**: σ_total ≈ 0.00403.
- With ΔD = |0.0120 - 0.0047| = 0.0073, SNR is **1.8σ (< 3σ)**.
- **Strategic conclusion**: DR1 cannot decisively reject D_kin at 3σ without joint multipole
  deprojection or the full-sky DR2 release. October 2026 is definitively a **methods dress-rehearsal
  and cross-catalogue consistency audit**, not the final word.

**Real-footprint rerun (2026-11-27, DR1-Foundation released 12 Nov)**: 10,990 VIS MER tiles from `dr1.mosaic_product` (≈2,750 deg² of tile cores, ≈2,410 deg² at ≥50% HEALPix coverage, dec −71…+79.5) replace the three-patch model. Galaxies at 30/arcmin² give σ_D = 0.0039, still leakage-dominated, so **1.86σ** (model: 1.98σ). A clean quasar sample at 0.08/arcmin² gives 1.27σ. **Verdict unchanged: dress rehearsal.** This is the same l=2-only leakage model; mocks with the full C_ℓ on this mask are the next step. The archive also has `dr1.phz_catalogue` (per-source photo-z) and the `vmpz_healpix_*` footprint, depth and bitmask products, which is the selection function we need. Script: `scripts/dipole/euclid_dr1f_footprint_forecast.py` → `docs/results/euclid_dr1f_footprint_forecast.json`. The source catalogue is `dr1.mer_catalogue_wide_survey` (478 columns). A sample of 6 tiles gives about 16 clean galaxies per arcmin² (vis_det, no spurious or quality flags, I_E < 24.5, point_like_prob < 0.1), not the 30 we assumed. That changes nothing (1.86σ), because shot noise is not what limits DR1. One sampled VIS tile had no wide-survey rows.

**Mocks with the full C_ℓ on the real mask (2026-11-27, rerun item 1 for DR1-F)**: 2,000 Gaussian mocks on Modal with a CCL galaxy C_ℓ (Planck 18, Smail n(z), z_med 0.9, b ∝ 1/D) to ℓ = 191, Poisson-sampled at 16/arcmin² and fitted with the same estimator. Result: **σ_D = 0.0046** (per component 0.0054 / 0.0048 / 0.0033), so 0.012 vs 0.0047 is **1.6σ**. The quadrupole-only model was optimistic: it assumed a C₂ 100× too large but ignored every higher multipole, which this small mask couples into the dipole. The **95th percentile of |D| under the clustering-only null is 0.014**, so on this footprint clustering alone can produce an amplitude as large as the claimed anomaly. Injecting D = 0.012 recovers 0.0121 ± 0.0002, so the estimator is unbiased. Errors here are a lower bound: no stars, depth or extinction systematics yet. DR1-F is a rehearsal. The measurement waits for wider sky (DR2+) or a joint fit with Quaia/CatWISE that shares the cut-sky multipoles. Script: `scripts/dipole/modal_dr1f_mocks.py` → `docs/results/euclid_dr1f_mocks.json`.

## Implementations Built & Operational

All three proposed modules are implemented, hermetically tested, and integrated:

### I. `celestrium/dipole/forecast.py` — σ_D partial-sky forecast (tasks 1+4, gate task) [COMPLETE]
- Models DR1 wide-survey footprint as a HEALPix mask at configurable NSIDE across 3 high-latitude patches.
- Exact partial-sky Fisher information matrix & covariance.
- Harmonic leakage projection matrix mapping quadrupole clustering C_2 into dipole estimator.
- CLI: `celestrium forecast [--area 1900] [--density 30] [--nside 32] [--c2 5e-5] [--json]`
- Capability: `analysis.dr1_forecast` and `analysis.dr1_footprint`.

### II. `celestrium/dipole/mocks.py` — mock + null pipeline (task 4) [COMPLETE]
- Generates Poisson realizations with prescribed source density and injected dipole modulation.
- Full-sky and partial-sky dipole least-squares fits.
- Computes empirical null distribution & 3σ significance threshold.
- CLI: `celestrium mock [--nsources 100000] [--nmock 50] [--seed 42] [--json]`
- Capability: `analysis.dr1_mocks`.

### III. `celestrium/dipole/ellis_baldwin.py` — D_kin for Euclid bands (task 2) [COMPLETE]
- Pre-registers number-count slope x and spectral index α for Euclid VIS (I_E), NISP Y, J, H,
  combined galaxy sample, and AGN/quasars.
- Monte Carlo propagation (50,000 draws) of parameter uncertainties into D_kin.
- Results:
  - VIS (I_E): D_kin = 0.0047 ± 0.0002 toward (l=264.021°, b=48.253°)
  - Combined galaxies: D_kin = 0.0046 ± 0.0001
  - Euclid quasars: D_kin = 0.0056 ± 0.0004
- CLI: `celestrium ellis-baldwin [--band all] [--json]`
- Capability: `analysis.dr1_ellis_baldwin`.

