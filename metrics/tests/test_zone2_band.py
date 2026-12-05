"""v6 — fitness-scaled Zone 2 band, and deliberate walks as Zone 2 sessions.

All numbers here are invented test values, not anyone's data.
"""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from metrics import compute, db
from metrics.models import (
    Z2_BAND_TOP_FRAC_MAX,
    Z2_VT1_ANCHORS_FEMALE,
    Z2_VT1_ANCHORS_MALE,
    Z2_VT1_EXTRAPOLATE_ML,
    fitness_z2_band,
    is_deliberate_z2_walk,
    vt1_hrmax_frac,
    zone_bounds,
)

# ── VT1 curve ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("sex, anchors", [("male", Z2_VT1_ANCHORS_MALE),
                                          ("female", Z2_VT1_ANCHORS_FEMALE)])
def test_vt1_curve_passes_through_its_anchors(sex, anchors):
    for vo2, frac in anchors:
        assert vt1_hrmax_frac(vo2, sex) == pytest.approx(frac)


def test_vt1_rises_with_fitness():
    values = [vt1_hrmax_frac(v, "male") for v in (35, 40, 45, 50, 55, 60, 64)]
    assert values == sorted(values)
    assert len(set(values)) == len(values)


def test_vt1_below_the_data_extends_the_first_slope_then_holds():
    (x0, y0), (x1, y1) = Z2_VT1_ANCHORS_MALE[:2]
    slope = (y1 - y0) / (x1 - x0)
    assert vt1_hrmax_frac(x0 - 5, "male") == pytest.approx(y0 - 5 * slope)
    floor = vt1_hrmax_frac(x0 - Z2_VT1_EXTRAPOLATE_ML, "male")
    assert vt1_hrmax_frac(x0 - Z2_VT1_EXTRAPOLATE_ML - 10, "male") == pytest.approx(floor)


def test_vt1_above_the_data_is_held_not_extrapolated():
    top = Z2_VT1_ANCHORS_MALE[-1][1]
    assert vt1_hrmax_frac(80, "male") == pytest.approx(top)


def test_vt1_unknown_sex_is_the_mean_of_both_curves():
    assert vt1_hrmax_frac(50, None) == pytest.approx(
        0.5 * (vt1_hrmax_frac(50, "male") + vt1_hrmax_frac(50, "female"))
    )


# ── the band ───────────────────────────────────────────────────────────────


def test_band_needs_a_vo2max_reading():
    assert fitness_z2_band(190, 60, None, "male") is None
    assert fitness_z2_band(190, 60, float("nan"), "male") is None


def test_band_top_sits_at_the_vt1_heart_rate_and_keeps_the_width():
    low, high = fitness_z2_band(190, 60, 54.0, "male", width_frac=0.10)
    vt1_bpm = 0.786 * 190
    assert 60 + high * 130 == pytest.approx(vt1_bpm)
    assert high - low == pytest.approx(0.10)


def test_low_fitness_band_sits_below_the_fixed_band_and_high_fitness_above():
    low_fit = fitness_z2_band(190, 65, 38.0, "male")
    high_fit = fitness_z2_band(190, 48, 64.0, "male")
    assert low_fit[1] < 0.70
    assert high_fit[1] > 0.70


def test_band_leaves_room_for_the_zones_above_it():
    low, high = fitness_z2_band(200, 30, 64.0, "female")
    assert high <= Z2_BAND_TOP_FRAC_MAX
    bounds = zone_bounds(200, 30, low, high)
    assert bounds[-1] < 200


# ── which band a day uses ──────────────────────────────────────────────────

DAY = date(2026, 3, 10)
RHR = {DAY - timedelta(days=i): 58.0 for i in range(7)}


def test_fixed_mode_uses_the_configured_fractions():
    config = {"zone2_band_mode": "fixed", "zone2_low_frac": 0.6, "zone2_high_frac": 0.7}
    assert compute.zone2_band_for(DAY, 190, RHR, {DAY: 40.0}, config) == (0.6, 0.7, "fixed")


def test_fitness_mode_is_the_default_and_follows_vo2max():
    config = {"zone2_low_frac": 0.6, "zone2_high_frac": 0.7, "sex": "male"}
    low, high, source = compute.zone2_band_for(DAY, 190, RHR, {DAY: 40.0}, config)
    assert source == "fitness"
    assert (low, high) == pytest.approx(fitness_z2_band(190, 58, 40.0, "male", 0.10))


def test_fitness_mode_falls_back_to_fixed_before_any_vo2max_reading():
    config = {"zone2_low_frac": 0.6, "zone2_high_frac": 0.7}
    later = {DAY + timedelta(days=1): 40.0}  # causal: a later reading never reaches back
    assert compute.zone2_band_for(DAY, 190, RHR, later, config) == (0.6, 0.7, "fixed")


# ── deliberate walks ───────────────────────────────────────────────────────


def test_deliberate_walk_needs_twenty_minutes_in_z2_or_z3():
    assert is_deliberate_z2_walk({"z1": 600, "z2": 900, "z3": 300})
    assert not is_deliberate_z2_walk({"z1": 3000, "z2": 1100, "z1b": 3000})
    assert not is_deliberate_z2_walk(None)
    assert is_deliberate_z2_walk({2: 1200})


TZ = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 3, 31, 3, 30, tzinfo=timezone.utc)


def _final_loads(monkeypatch, walk_zones=None):
    """60 quiet days with a constant 700 kcal of daily active energy. On day 50
    the same 250 kcal walk happens either unlogged (walk_zones=None) or logged
    with the given zones. Returns the last row's (durable_load, sharp_load)."""
    today = NOW.astimezone(TZ).date()
    days = [today - timedelta(days=59 - i) for i in range(60)]
    workouts, zones = [], {}
    if walk_zones is not None:
        d = days[50]
        workouts.append({"id": "walk", "type": "indoor_walk",
                         "start_at": f"{d.isoformat()}T17:00:00Z", "duration_s": 1800,
                         "distance_m": 3000, "energy_kcal": 250.0,
                         "avg_hr": 130, "max_hr": 140})
        zones["walk"] = walk_zones
    daily_metrics = [
        {"date": d.isoformat(), "resting_hr": 57.0, "hrv_sdnn_ms": 45.0,
         "steps": 8000, "vo2max": None, "active_energy_kcal": 700.0,
         "walking_running_distance_m": 6000.0}
        for d in days
    ]
    daily_rows = [{"date": d.isoformat(), "rhr_dev": 0.0, "hrv_dev": 0.0} for d in days]
    captured = {}
    monkeypatch.setattr(db, "fetch_zone2_fitness_params", lambda sb: {"id": 1})
    monkeypatch.setattr(db, "fetch_computed_workout_zones", lambda sb: zones)
    monkeypatch.setattr(db, "fetch_computed_workouts", lambda sb: [])
    monkeypatch.setattr(db, "fetch_active_injury_holds",
                        lambda sb: {"active_injuries": 0, "active_constraints": 0})
    monkeypatch.setattr(db, "upsert_computed_zone2_fitness",
                        lambda sb, rows: captured.setdefault("rows", rows))
    monkeypatch.setattr(db, "update_zone2_fitted_from", lambda sb, ff: None)
    compute.run_zone2_fitness(None, workouts, daily_metrics, daily_rows, days, TZ, NOW)
    last = captured["rows"][-1]
    return last["durable_load"], last["sharp_load"]


def test_logging_an_ordinary_walk_moves_no_number(monkeypatch):
    """The v5 contract, now actually held: a logged walk that is not a Zone 2
    session is credited exactly like the same walk unlogged."""
    unlogged = _final_loads(monkeypatch, walk_zones=None)
    logged = _final_loads(monkeypatch, walk_zones={"z1": 1800, "z2": 0, "z3": 0, "z1b": 1500})
    assert logged == pytest.approx(unlogged)


def test_a_deliberate_zone2_walk_counts_as_a_session(monkeypatch):
    unlogged = _final_loads(monkeypatch, walk_zones=None)
    deliberate = _final_loads(monkeypatch, walk_zones={"z1": 300, "z2": 1500, "z3": 0, "z1b": 300})
    assert deliberate[1] > unlogged[1]
    assert deliberate[0] > unlogged[0]


def test_rows_carry_the_band_when_given(monkeypatch):
    today = NOW.astimezone(TZ).date()
    days = [today - timedelta(days=9 - i) for i in range(10)]
    captured = {}
    monkeypatch.setattr(db, "fetch_zone2_fitness_params", lambda sb: {"id": 1})
    monkeypatch.setattr(db, "fetch_computed_workout_zones", lambda sb: {})
    monkeypatch.setattr(db, "fetch_computed_workouts", lambda sb: [])
    monkeypatch.setattr(db, "fetch_active_injury_holds",
                        lambda sb: {"active_injuries": 0, "active_constraints": 0})
    monkeypatch.setattr(db, "upsert_computed_zone2_fitness",
                        lambda sb, rows: captured.setdefault("rows", rows))
    monkeypatch.setattr(db, "update_zone2_fitted_from", lambda sb, ff: None)
    metrics = [{"date": d.isoformat(), "resting_hr": 60.0, "steps": 5000} for d in days]
    daily_rows = [{"date": d.isoformat()} for d in days]
    compute.run_zone2_fitness(None, [], metrics, daily_rows, days, TZ, NOW,
                              band_for=lambda d: (0.5, 0.6, "fitness"))
    row = captured["rows"][-1]
    assert (row["z2_band_low_frac"], row["z2_band_high_frac"], row["z2_band_source"]) == (
        0.5, 0.6, "fitness")
