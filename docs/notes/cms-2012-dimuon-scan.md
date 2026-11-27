# No narrow dimuon resonance between 13 and 65 GeV in 61.5 million CMS events

**Date**: 2026-11-27
**Programme**: P5 · particles and the dark sector
**Verdict**: null; global p = 0.63

A narrow state decaying to two muons would appear as a bump of detector-resolution width on a smooth invariant-mass spectrum. We scanned the public CMS 2012 dimuon sample for such a bump from 12.8 to 65 GeV, calibrating the look-elsewhere effect with background-only pseudo-experiments. The largest excess is 2.4σ local at 30.6 GeV. Sixty-three per cent of background-only skies produce a larger one somewhere.

![Dimuon spectrum](../figures/particles/cms2012_dimuon_spectrum.png)

## Data

CERN Open Data record 12341 contains muon kinematics for 61,540,413 events from 2012 Runs B and C (8 TeV, DoubleMuParked). 31.1 million events have exactly two muons: 23.9 million opposite-sign pairs and 6.9 million same-sign pairs. The record has no luminosity mask, efficiency maps or muon momentum corrections. Yields below are therefore events, not cross-sections, and masses are raw reconstruction.

## Calibration on known resonances

| resonance | fitted mass offset from PDG | relative resolution |
|---|---|---|
| J/ψ | −1.22 ± 0.04 ‰ | 1.0 % |
| ψ(2S) | −1.19 ± 0.07 ‰ | 1.0 % |
| Υ(1S) | −1.47 ± 0.06 ‰ | 1.1 % |
| Z | −4.2 ± 0.04 ‰ | 1.5 % |

Every peak sits low by about a per mille, with the offset growing at the Z. That is the expected size of the missing momentum-scale correction, plus final-state radiation pulling the Z line shape down. The three resolution points define σ(m) for the scan.

## The scan

At each test mass, a Gaussian of width σ(m) on a local exp-cubic background is fitted by Poisson likelihood in a ±6σ window, at half-σ steps (206 masses).

The band 18–24 GeV is excluded. It contains the turn-on of the HLT_Mu17_Mu8 trigger, visible equally in opposite- and same-sign pairs. No low-order background follows that knee, and scanning through it produces ±8σ artefacts. Including it would have generated a false discovery.

The window and polynomial order were chosen as the lowest order whose local-Z distribution has unit variance. This choice was **not** pre-registered: the diagnostics that selected it displayed the scan-region maxima. For a null result that cannot inflate a significance.

Outside the excluded band the local Z values have mean 0.03 and standard deviation 1.01, and none exceeds 3. 1,000 background-only toys drawn from a smooth fit to the same spectrum give the distribution of the maximum local Z. Its 95th percentile is 3.42, against the observed 2.42.

![Scan](../figures/particles/cms2012_dimuon_scan.png)

## The 28 GeV hint

In 8 TeV events with one b-tagged jet and one forward jet, CMS reported a dimuon excess at 28.3 GeV: 4.2σ local, 3.0σ global (arXiv:1808.01890). The same paper's 13 TeV data split, with +2.0σ in that category and −1.4σ in the other. ATLAS sees nothing (ATLAS-CONF-2019-036).

Our inclusive sample at 28.0 GeV gives local Z = +1.0, a fitted yield of 1,070 ± 1,070 events, and a 95 % upper limit of 2,830 events. It does not apply the b-jet selection, so it neither confirms nor excludes the hint.

A proper test needs jets. The CMS 2016 open release has them, but every such event was already in CMS's own analysis, so it would reproduce their result rather than test it independently. The independent test is ATLAS open data.

## Reproduce

`python scripts/particles/cms2012_dimuon.py hist` → `analyse` → `toys --modal`. Numbers: [`p5_cms2012_dimuon.json`](../results/p5_cms2012_dimuon.json).
