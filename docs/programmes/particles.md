# P5 · Particles and the dark sector (open collider and indirect-detection data)

**Status**: opened 2026-11-27. First stream is live (CMS 2012 dimuons); dark-sector threads are planned · **Code**: [`celestrium/particles/`](../../celestrium/particles/) · [`scripts/particles/`](../../scripts/particles/)
**Ledger**: EXP-2026-06

## Question

The world's particle data is now mostly public: the LHC experiments' open data (CMS 2010–2016, ATLAS 13 TeV PHYSLITE,
LHCb ntupling service, ALICE), HEPData's published likelihoods and tables, Fermi-LAT photons, IceCube and Auger event
releases. What can a small team with calibrated inference and cloud compute say honestly with it? The house rules
carry over from the astronomy programmes. Every excess is quoted with a toy-calibrated global significance. Every
null result comes with a limit. Nothing gets compared with a published claim unless our selection really matches theirs.

## EXP-2026-06 · CMS 2012 dimuon spectrum and a calibrated narrow-resonance scan

Data: [CERN Open Data record 12341](https://opendata.cern.ch/record/12341), 61.5M CMS events from 2012 Run B+C
(8 TeV, DoubleMuParked, about 11.6 fb⁻¹), reduced to muon kinematics. Script: `scripts/particles/cms2012_dimuon.py`
(`hist` → `analyse` → `toys --modal`). Results: `docs/results/p5_cms2012_dimuon.json`.

**Result (2026-11-27).** 61,540,413 events; 31.1M with exactly two muons; 23.9M opposite-sign pairs.

![cms2012_dimuon_spectrum](../figures/particles/cms2012_dimuon_spectrum.png)

*Calibration on known resonances.* Fitted masses are low by a consistent per-mille amount: J/ψ -1.22 ± 0.04 ‰, ψ(2S) -1.19 ± 0.07 ‰, Υ(1S) -1.47 ± 0.06 ‰, Z -4.2 ± 0.04 ‰. That is about −1.2 ‰ at low mass growing to −4 ‰ at the Z, which is consistent with the missing muon momentum-scale corrections and final-state radiation pulling the Z peak down. Errors are inflated by √(deviance/dof) because the simple line shapes miss radiative tails. Relative resolution: about 1.0 % (J/ψ, Υ) to 1.5 % (Z). These points define the scan's σ(m).

*Narrow-resonance scan.* The scan covers 12.8–18 GeV and 24–65 GeV: 206 masses, half-σ steps, ±6σ windows, and a local exp-cubic background. The 18–24 GeV band is excluded. It holds the HLT_Mu17_Mu8 turn-on knee, which appears in both opposite- and same-sign pairs and produces fake ±8σ "signals" for any smooth background. The window/order rule is logged in the script header. **It was not pre-registered**: the diagnostic runs that chose it printed per-configuration local-Z summaries over the scan region, maxima included. For a null result this cannot inflate significance, but a future excess on this scan should be checked against the alternatives in the table of configurations (win 6/8/10 × order 2–6), not only the chosen one. Local Z over the scan: mean 0.03, std 1.01, no |Z| > 3. **Largest excess: local 2.42σ at 30.6 GeV.** Against 1,000 background-only toys on Modal, **p_global = 0.63** (95% CI 0.60–0.66). In 95% of the toys the largest local excess is below 3.42σ. **No narrow dimuon resonance is seen.** At 28 GeV: local Z = +1.00, fitted yield 1072 ± 1067 events, 95% UL 2828 events. This inclusive sample is not the b-jet-tagged selection of the CMS hint, so the number neither confirms nor excludes it.

![cms2012_dimuon_scan](../figures/particles/cms2012_dimuon_scan.png)

**Limits of this dataset.** It has no luminosity mask, efficiencies or muon momentum corrections, so yields are in
events, not σ×B, and the mass scale is raw reconstruction. The CMS 28 GeV hint (JHEP 11 (2018) 161) used b-jet + forward-jet
categories. This inclusive scan can show only whether something there is visible without those cuts. It cannot test the hint.

## Dark-sector threads (from the 2026-11-27 sweep)

| Thread | Claim / status | Public data? | What we could do |
|---|---|---|---|
| **D1 · Fermi 20 GeV halo** | Totani 2025 (JCAP 11 (2025) 080, arXiv:2507.07209): a halo-like excess in Fermi-LAT diffuse emission peaking near 20 GeV (\|l\| ≤ 60°, 10° ≤ \|b\| ≤ 60°), fit by m_χ ≈ 0.5–0.8 TeV b b̄ at ⟨σv⟩ ≈ (5–8)×10⁻²⁵ cm³ s⁻¹ (above dwarf limits and the thermal relic value). Linked to LZ230616 (Le-Yaouanc & Richard, arXiv:2609.15413). **Already stress-tested**: Abazajian, Li & Macias (arXiv:2610.23713, Oct 2026) reproduce it and run 281 diffuse models plus several bubble and Loop I templates. The NFW-correlated residual survives (1–18σ) but its amplitude and spectrum depend strongly on the foreground. Simulations show mismodelling can fake it, and no foreground gives one NFW normalisation across the sky. That weakens the common origin with LZ. | Yes: Fermi-LAT photons (FSSC). | **Don't duplicate the foreground grid.** The open angle is a test that is independent of the foregrounds: dark-matter annihilation traces the halo, and diffuse mismodelling traces gas and cosmic rays. So cross-correlate the 10–50 GeV residual with an independent dark-matter tracer, such as a stellar-halo or Gaia-DR4 kinematics-derived density, or check its north–south and east–west symmetry. Novelty check before building. |
| **D2 · LZ230616** | One nuclear-recoil-like event at 248 ± 23 ± 23 keV (event 16 Jun 2023), 2.6σ global, in LZ's extended-energy EFT search (announced 1 Sep 2026). "We are not claiming to have seen dark matter." | No (collaboration data). | Watch XENONnT / PandaX-4T extended-window results; reinterpret if HEPData tables appear. Calendar `lz230616-followup`. |
| **D3 · Terrestrial-field dark photons** | Taruya, Nishizawa, Himemoto, Nomura (PTEP 2026; PRD 113): Earth–ionosphere cavity search, Eskdalemuir 2012–22. Axion limits; "several" unexplained dark-photon candidates. | Partly. INTERMAGNET 1 Hz data is too slow for an 8 Hz resonance; the induction-coil data has to be requested. | Low priority until the candidate frequencies are published. Then test them against an independent magnetometer network (multi-station coherence is the test). |
| **D4 · UHECR dipole × cosmic dipole** | Auger's > 8 EeV arrival-direction dipole (6.9σ, Science 2017 and updates) points about 67° from the CMB dipole, toward (l, b) ≈ (233°, −13°). | Yes: Auger open data (10% of events, plus summary maps). | A cross-programme check with P1: is the Auger dipole direction consistent with the large-scale-structure expectation, given the magnetic deflection priors? Mainly a literature thread. |

## Other open-data streams worth opening

- **HEPData**: published likelihoods and tables for reinterpretation (e.g. dark-photon and ALP limits combined across experiments). Cheap, high-leverage, no detector simulation needed.
- **CMS 2016 NanoAOD** (Run 2, 13 TeV): the same dimuon machinery at higher energy. Also Higgs → 4ℓ as a showcase.
- **ATLAS 13 TeV open data** (PHYSLITE, 2024/25): a cross-experiment check of anything seen in CMS.
- **IceCube 10-year point-source release**: neutrino–source correlations with our catalogues (T CrB as a nova-shock neutrino target, AAS Nova 2026-11-17).

## Scope: the CMS 28 GeV hint with open data (2026-11-27)

- **Source:** the hint is in CMS-HIG-16-017 (arXiv:1808.01890).
  - At 8 TeV: SR1 4.2σ local / 3.0σ global, SR2 2.9σ, m = 28.3 GeV, width 1.8 GeV.
  - At 13 TeV (2016): SR1 +2.0σ, SR2 −1.4σ.
- **Other searches:** ATLAS-CONF-2019-036 (139 fb⁻¹) sees nothing. No follow-up since; INSPIRE shows the topic dormant from 2023 to 2026.
- **Open data:** CMS 2016 NanoAODv9 SingleMuon G+H (records 30530 and 30563, 16.4 fb⁻¹; validated runs 14220; luminosity 1059) has jets, b-tags and forward jets. The 2012 SingleMu B+C records (31127 and 31133, 11.5 fb⁻¹) have ak5 jets and CSV b-tags. Running it costs under $3 of Modal.
- **Verdict:** this would only reproduce CMS on a subset of their own events, so it is not independent evidence. Worth doing only to validate a jets + b-tag pipeline, pre-registered first. The independent test would be ATLAS open data (13 TeV, 2015–16; availability not yet checked).

## Rerun / next queue

1. EXP-2026-06 toys on Modal (look-elsewhere-corrected global p); then extend the scan below the Υ (5–8.5 GeV) and above the Z.
2. D1: novelty check (ADS) on a foreground-independent test of the halo residual (correlation with an independent dark-matter tracer; hemisphere symmetry). Build only if nobody has done it; Abazajian+ 2026 already covers the foreground grid.
3. HEPData reinterpretation harness (one likelihood loader, one limit plotter).
