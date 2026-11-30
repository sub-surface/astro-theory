# The quasar dipole excess lives where the systematics are

**Date**: 2026-11-28
**Programme**: P1 · cosmic dipole
**Verdict**: ~2× kinematic in the cleanest quasars, at 1.5–2.6σ; the high-significance claims come from contaminated subsets

If the cosmic microwave background dipole is purely kinematic, distant quasars should show a number-count dipole of known amplitude, about 0.005–0.007 for these samples, pointing towards the CMB dipole. CatWISE quasars show 2.2 times that, reported at 4.9σ (Secrest et al. 2021). Whether this means the matter and radiation rest frames differ is one of the sharpest open tests of the cosmological principle.

We remeasured the dipole in 34 subsamples of the two leading catalogues, with errors from 2,000 mocks per subsample. The excess survives in the cleanest quasars at about twice the kinematic amplitude, but only at 1.5–2.6σ. Every result above 4σ comes from a subsample whose map also carries excess large-scale power.

## Method

The same estimator is used throughout:
- **Model:** a Poisson fit of monopole, dipole and an ecliptic-latitude template, multiplied by the catalogue's selection function, on HEALPix nside 64 maps in ICRS.
- **Mocks:** 2,000 Gaussian clustering realisations plus the kinematic dipole, Poisson-sampled through the same mask and selection. The clustering amplitude is not assumed. A CCL angular power spectrum is rescaled to the data's own residual pseudo-C_ℓ at ℓ = 8–60, so the mocks carry exactly as much large-scale power as the real map.
- **Diagnostic:** the rescaling factor r is a free byproduct. A clean map has r ≈ 1; a map with uncorrected systematics has r ≫ 1.
- **Kinematic prediction:** computed per subsample from its own count slope and spectral indices. For two-band selections it is computed empirically: every object's fluxes are Doppler-boosted with its own spectral indices and the set is recounted.

## Reproduction

On the published Secrest et al. sample (Zenodo 8303800, their 292 exclusion regions) we recover D = 0.0158 towards (l, b) = (240°, 28°), against their 0.0155 towards (238°, 29°). With clustering-calibrated mocks the excess over kinematic is **4.0σ, not 4.9σ**, consistent with Bashir et al. (2025; arXiv:2511.00822). Clustering itself is a minor term: it raises σ_D by 5–10 % over shot noise.

## Four findings

**1. CatWISE is stable; Quaia is not.**
- CatWISE: across Galactic cuts |b| > 30°, 40° and 50°, the amplitude stays at 1.8–2.2× kinematic and the direction moves by less than 10°. The significance falls (4.0 → 1.8 → 1.2σ) only because sky is lost.
- Quaia G < 20: the dipole is 3.4× kinematic at |b| > 30° but kinematic at |b| > 40° (p = 0.13, 5° from the CMB direction). Its excess lives in the 30–40° latitude band.
- Quaia G < 20.5: the direction drifts by 80° across cuts, the signature of an inadequate selection function.

**2. In redshift, the Quaia dipole is kinematic except at z ≥ 2.5.** At |b| > 40° the four bins below z = 2.5 lie 0.0–0.9σ from the kinematic expectation. The bin at z ≥ 2.5 shows D = 0.039 ± 0.011, seven times kinematic, with r = 4 (local p = 0.012; 0.06 after five redshift bins). Its cause is not stellar contamination: see the update below.

![Quaia dipole by redshift](../figures/dipole/qd_tomography.png)

**3. The two catalogues are not independent, and splitting them is revealing.**
- **Overlap:** 67 % of Quaia G < 20 quasars are also in the CatWISE sample (2″ match). Their dipoles share most of their shot noise and any WISE-side systematic, so they cannot be combined as independent confirmations.
- **The split:** we divided the objects into three disjoint sets (in both catalogues, CatWISE-only, Quaia-only), modelling the Gaia selection that membership imports (fitted against the external Quaia selection map, f = 0.06 + 0.25 S). A closure check, recombining the first two, recovers the Secrest dipole exactly.

| disjoint set, \|b\| > 30° / 40° | N | D / D_kin | excess | r |
|---|---|---|---|---|
| in both catalogues | 361k | 2.7 / 2.0 | 2.6σ / 1.5σ | 1.4 / 1.3 |
| CatWISE only | 882k | 2.3 / 1.8 | 4.1σ / 1.5σ | 3.7 / 3.8 |
| Quaia only | 121k | 9.1 / 8.5 | 4.5σ / 3.0σ | 29 / 36 |

The doubly confirmed quasars are the cleanest sample available: r ≈ 1.3, so no excess power beyond clustering. They still prefer about twice the kinematic amplitude, at 2.6σ (|b| > 30°) and 1.5σ (|b| > 40°), pointing 15–23° from the CMB direction. The Quaia-only set is dominated by contamination, with residual power thirty times the clustering expectation.

**4. The excess tracks excess large-scale power.** Across all 34 variants the excess significance and r are rank-correlated (Spearman ρ = 0.56; 0.75 without Quaia G < 20.5, whose failure shows up as direction drift rather than as excess power). The variants are nested subsets, so the formal p-values overstate the evidence. The qualitative pattern is unambiguous: every result above 4σ comes from a map with r ≳ 3 or an unstable direction.

![Excess versus residual power](../figures/dipole/qd_excess_vs_power.png)

![Directions](../figures/dipole/qd_directions.png)

## Update, 30 November: the z ≥ 2.5 excess is not stars

The first version of this note attributed the z ≥ 2.5 excess to stellar contamination. DESI DR1 refutes that. We matched Quaia G < 20 to 6.2 million DESI spectra classified as STAR or QSO, giving 158,891 Quaia objects with a DESI spectrum at |b| > 30°.

| Quaia redshift | with DESI spectrum | spectroscopically a star | wrong redshift (\|Δz\|/(1+z) > 0.2) |
|---|---|---|---|
| 0–1.5 | 80,779 | 0.04–0.07 % | 3.4–3.9 % |
| 1.5–2.5 | 60,589 | 0.07–0.13 % | 4.5–8.3 % |
| ≥ 2.5 | 17,523 | 0.07 % | 15.1 % |
| ≥ 2.5, G < 19 | 3,394 | 0 (< 0.11 %, 95 %) | 7.7 % |

DESI's quasar targets are colour-selected, which could hide stellar interlopers. Its bright programme, however, observes stars at G ≲ 19 regardless of colour, and there it finds none.

- **Stars cannot carry the signal.** A contaminant fraction of 0.1 % cannot add 0.03 to the dipole, however anisotropic it is.
- **Neither can wrong redshifts.** Wrong redshifts are frequent at z ≥ 2.5; the true redshifts are mostly 1.4–2.1. But their rate is the same towards the excess direction (15.9 %) and away from it (15.2 %). Within the DESI footprint, the dipole they could induce is 0.004 ± 0.004.
- **A mis-scaled selection function is not enough.** Letting the selection map enter each redshift bin with a free power, S^k, the data prefer k = 0.75 at z < 1 and k = 1.25 at z ≥ 2. This is the expected pattern if fainter, higher-redshift quasars are more sensitive to Gaia's scanning depth. Refitting with the preferred k lowers the z ≥ 2.5 dipole only from 0.039 to 0.033.

The z ≥ 2.5 excess therefore remains, at about 2σ after trials, with residual large-scale power four times the clustering expectation, and with no identified cause. This was exploratory, after seeing the data. Script: [`quaia_desi_purity.py`](../../scripts/dipole/quaia_desi_purity.py); numbers: [`p1_quaia_desi_purity.json`](../results/p1_quaia_desi_purity.json).

## What this means

The data do not support a 4–5σ rejection of the kinematic dipole from these catalogues. They do not support "it is all systematics" either. In the subset where Gaia and WISE agree an object is a quasar, and the map shows no excess large-scale power, the amplitude ratio is about 2.0–2.7 with 1σ uncertainty of about 0.6–0.7. The ratio 1 is excluded at 1.5–2.6σ.

The anomaly is therefore an open question about a factor of two at modest significance, not a settled tension. It needs a sample with an independent selection function and a clean map. Euclid's footprint will be large enough only from DR2 onward; on DR1-Foundation we forecast 1.6σ separation even with perfect systematics.

**Caveats:**
- Gaussian, not lognormal, mocks.
- The CatWISE clustering template borrows Quaia's n(z), so r of about 3 for CatWISE subsets mixes template mismatch with systematics. An r near 30 is unambiguous.
- Stellar contamination and redshift errors were measured against DESI only inside its footprint.
- Quaia spectral indices use approximate Gaia zero points.

## Reproduce

`scripts/dipole/quasar_dipole_maps.py` and `quasar_disjoint_maps.py` build the maps; `modal_quasar_dipole.py --samples <set:cut>` runs fits and mocks on Modal; `plot_quasar_dipole_note.py` draws the figures. All 34 variants: [`p1_quasar_dipole_rerun.json`](../results/p1_quasar_dipole_rerun.json).
