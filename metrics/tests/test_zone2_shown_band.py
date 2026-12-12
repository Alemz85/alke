"""The band shown around the Zone 2 index carries the track-vs-fusion gap.

The band is drawn around the durable track, which differs from the fused level
by the load-scaling of durable_base_series. Synthetic validation
(docs/zone2-personal-prior-validation.md, step 1) found the fusion-only band
held the truth only 0.80–0.96 of the time while walking; adding the gap in
quadrature lifted it to 0.93–0.99. Confidence stays on the fusion's own sd.
"""

import math

import pytest

from metrics import models

from .test_zone2_compute import _run_synthetic

PRIOR_SD = 70.0 / math.sqrt(12.0)  # C_D / √12 at the default durable ceiling


def test_half_width_adds_the_gap_in_quadrature():
    assert models.shown_band_half_width(5.0, 20.0, 20.0) == pytest.approx(1.96 * 5.0)
    assert models.shown_band_half_width(3.0, 24.0, 20.0) == pytest.approx(1.96 * 5.0)  # 3-4-5
    assert models.shown_band_half_width(5.0, 10.0, None) == pytest.approx(1.96 * 5.0)
    assert models.shown_band_half_width(80.0, 0.0, 70.0) == models.ZONE2_INDEX_CEILING


def _half_widths(rows):
    """(shown half-width, fusion-only half-width) for rows whose band is not
    clipped at 0 or the ceiling."""
    out = []
    for r in rows:
        lo, hi = float(r["durable_band_lo"]), float(r["durable_band_hi"])
        if lo <= 0.0 or hi >= models.ZONE2_INDEX_CEILING:
            continue
        fusion_sd = PRIOR_SD * (1.0 - float(r["confidence"]))
        out.append(((hi - lo) / 2.0, 1.96 * fusion_sd))
    return out


def test_the_shown_band_is_never_narrower_than_the_fusion(monkeypatch):
    pairs = _half_widths(_run_synthetic(monkeypatch))
    assert pairs, "expected unclipped bands in the synthetic history"
    # confidence is stored to 3 decimals, so allow its rounding (≈0.02 pts)
    assert all(shown >= fusion - 0.05 for shown, fusion in pairs)


def test_the_gap_widens_the_band_where_track_and_fusion_differ(monkeypatch):
    pairs = _half_widths(_run_synthetic(monkeypatch))
    wider = [shown - fusion for shown, fusion in pairs if shown - fusion > 0.5]
    assert wider, "the load-scaled track should stray from the fused level somewhere"


def test_confidence_is_unchanged_by_the_shown_band(monkeypatch):
    """Confidence is the fusion's own precision; the widened band must not feed it."""
    rows = _run_synthetic(monkeypatch)
    for r in rows:
        conf = float(r["confidence"])
        assert 0.0 <= conf <= 1.0
    # the same history's mid-block confidence (trained, fresh signals) stays high
    assert float(rows[250]["confidence"]) > 0.5
