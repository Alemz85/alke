"""v7: VO2max readings from steady treadmill walks with a known distance and grade.

Before v7 an incline walk was training load only. A treadmill walk that carries
its distance and climb (GymKit, or the owner's manual entries) has a known
metabolic cost, and heart-rate reserve then estimates VO2max. Layers:
  1. pure rules        (models.treadmill_walk_workload / walk_vo2max_estimate)
  2. per-workout wiring (compute.run writes computed_workout.walk_vo2max)
  3. the Zone-2 channel (inert until its baseline is ratified, never pooled)
"""

import pytest

from metrics import db, models

from .test_manual_cardio_inputs import _run_over, _steady_samples, _workout
from .test_zone2_compute import _run_synthetic

GYMKIT_RAW = {
    "isIndoor": True,
    "elevationUp": {"qty": 150, "units": "m"},
    "metadata": {"HKFitnessMachineDuration": {"qty": 1900, "units": "s"}},
}


def treadmill_walk(**extra):
    row = {"type": "indoor_walk", "distance_m": 2200.0, "duration_s": 2000, "raw": GYMKIT_RAW}
    row.update(extra)
    return row


# ---------------------------------------------------------------------------
# 1. Pure rules
# ---------------------------------------------------------------------------


def test_machine_reported_walk_has_a_known_workload():
    speed, grade, source = models.treadmill_walk_workload(treadmill_walk())
    assert source == "treadmill"
    assert speed == pytest.approx(2200 / (1900 / 60))  # belt time, not the wrist's
    assert grade == pytest.approx(150 / 2200)


def test_a_climb_on_an_indoor_walk_counts_as_machine_data_without_metadata():
    raw = {"isIndoor": True, "elevationUp": {"qty": 150, "units": "m"}}
    load = models.treadmill_walk_workload(treadmill_walk(raw=raw))
    assert load is not None and load[2] == "treadmill"


def test_wrist_estimated_indoor_distance_never_counts():
    assert models.treadmill_walk_workload(treadmill_walk(raw={"isIndoor": True})) is None


def test_manual_entries_open_a_walk_the_machine_did_not_report():
    walk = treadmill_walk(raw={"isIndoor": True}, manual_distance_m=2100.0, manual_incline_pct=6.0)
    speed, grade, source = models.treadmill_walk_workload(walk)
    assert source == "manual" and grade == pytest.approx(0.06)
    assert speed == pytest.approx(2100 / (2000 / 60))


def test_manual_incline_wins_over_the_machine_climb():
    _, grade, _ = models.treadmill_walk_workload(treadmill_walk(manual_incline_pct=5.0))
    assert grade == pytest.approx(0.05)


def test_unknown_incline_is_not_flat():
    walk = treadmill_walk(raw={"isIndoor": True}, manual_distance_m=2100.0)
    assert models.treadmill_walk_workload(walk) is None


def test_outdoor_walks_are_left_to_the_watch_vo2max():
    outdoor = {"type": "outdoor_walk", "distance_m": 4000.0, "duration_s": 2700,
               "raw": {"elevationUp": {"qty": 5, "units": "m"}}}
    assert models.treadmill_walk_workload(outdoor) is None


def test_speeds_outside_the_walking_equation_are_refused():
    assert models.treadmill_walk_workload(treadmill_walk(distance_m=6000.0)) is None  # ~171 m/min


def test_vo2max_estimate_follows_heart_rate_reserve():
    walk = treadmill_walk()
    speed, grade, _ = models.treadmill_walk_workload(walk)
    cost = models.acsm_walking_vo2(speed, grade)
    est = models.walk_vo2max_estimate(walk, avg_hr=125, rhr=58, hr_max=188)
    assert est == pytest.approx(3.5 + (cost - 3.5) / ((125 - 58) / (188 - 58)))
    # Same walk at a lower heart rate reads as fitter.
    assert models.walk_vo2max_estimate(walk, avg_hr=115, rhr=58, hr_max=188) > est


def test_too_little_heart_rate_reserve_is_noise_not_a_reading():
    assert models.walk_vo2max_estimate(treadmill_walk(), avg_hr=90, rhr=58, hr_max=188) is None


# ---------------------------------------------------------------------------
# 2. Per-workout wiring
# ---------------------------------------------------------------------------


def test_compute_writes_a_walk_reading_and_leaves_speed_ef_alone(monkeypatch):
    walk = _workout("walk", "indoor_walk", duration_s=2000, distance_m=2200.0,
                    avg_hr=128, raw=GYMKIT_RAW)
    outdoor = _workout("out", "outdoor_walk", duration_s=2000, distance_m=2200.0,
                       avg_hr=128, raw={"elevationUp": {"qty": 5}})
    rows = _run_over(monkeypatch, [walk, outdoor],
                     {"walk": _steady_samples(2000), "out": _steady_samples(2000)})
    assert rows["walk"]["walk_vo2max"] is not None
    assert rows["walk"]["ef"] is None
    assert rows["out"]["walk_vo2max"] is None


def test_upsert_retries_without_walk_vo2max(monkeypatch):
    attempts = []

    def fake_write(sb, rows):
        attempts.append(rows)
        if any("walk_vo2max" in r for r in rows):
            raise RuntimeError("column computed_workout.walk_vo2max does not exist")

    monkeypatch.setattr(db, "_upsert_computed_workout_rows", fake_write)
    db.upsert_computed_workouts(None, [{"workout_id": "a", "power_ef": 1.0, "walk_vo2max": 41.0}])
    assert len(attempts) == 2
    assert "walk_vo2max" not in attempts[1][0] and attempts[1][0]["power_ef"] == 1.0


# ---------------------------------------------------------------------------
# 3. The Zone-2 channel
# ---------------------------------------------------------------------------

BASE_PARAMS = {"id": 1, "stage": "literature", "fast_sat": 26, "rhr_top_amateur": 48,
               "ef_top_factor": 1.6, "b_ref_min_per_wk": 0}


def test_walk_channel_is_inert_without_a_ratified_baseline(monkeypatch):
    rows = _run_synthetic(monkeypatch, aerobic_type="indoor_walk", with_vo2=False,
                          params=dict(BASE_PARAMS))
    assert rows[-1]["contributing"]["walk_vo2"] == 0.0


def test_ratified_walk_baseline_wakes_only_its_own_channel(monkeypatch):
    ratified = _run_synthetic(monkeypatch, aerobic_type="indoor_walk", with_vo2=False,
                              params={**BASE_PARAMS, "walk_vo2max_baseline": 41.0})
    monkeypatch.undo()
    unratified = _run_synthetic(monkeypatch, aerobic_type="indoor_walk", with_vo2=False,
                                params=dict(BASE_PARAMS))
    weights = ratified[-1]["contributing"]
    assert weights["walk_vo2"] > 0.0
    assert all(weights[c] == 0.0 for c in ("run_ef", "bike_ef", "treadmill_ef", "row_ef", "bike_power_ef"))
    mid = 250  # inside the training block, while the walk readings are fresh
    assert ratified[mid]["confidence"] > unratified[mid]["confidence"]


# ---------------------------------------------------------------------------
# 4. Pooling: every reading to date, discounted by age, never over-precise
# ---------------------------------------------------------------------------

from datetime import date as _date, timedelta as _td  # noqa: E402

D0 = _date(2026, 3, 2)


def test_pooled_reading_weights_newer_readings_more():
    readings = [(D0, 38.0), (D0 + _td(days=30), 42.0)]
    value, variance = models.pooled_reading(readings, D0 + _td(days=30), 64.0, 4.0)
    w_old = 1 / models.staleness_inflated_variance(64.0, 30)
    w_new = 1 / 64.0
    assert value == pytest.approx((38.0 * w_old + 42.0 * w_new) / (w_old + w_new))
    assert 40.0 < value < 42.0
    assert variance == pytest.approx(1 / (w_old + w_new))


def test_pooled_variance_never_claims_more_than_the_effective_cap():
    same_day = [(D0, 40.0)] * 10
    _, variance = models.pooled_reading(same_day, D0, 64.0, 4.0)
    assert variance == pytest.approx(16.0)  # not 6.4


def test_pooled_reading_is_causal():
    readings = [(D0, 38.0), (D0 + _td(days=5), 60.0)]
    assert models.pooled_reading(readings, D0 - _td(days=1), 64.0, 4.0) is None
    value, _ = models.pooled_reading(readings, D0 + _td(days=2), 64.0, 4.0)
    assert value == pytest.approx(38.0)  # the later reading never reaches back


def test_one_noisy_walk_moves_the_pooled_reading_far_less_than_the_latest():
    steady = [(D0 + _td(days=2 * i), 40.0) for i in range(10)]
    outlier = steady + [(D0 + _td(days=20), 47.0)]
    value, _ = models.pooled_reading(outlier, D0 + _td(days=20), 64.0, 4.0)
    assert value - 40.0 < 1.5  # the latest-only reading would have moved 7


def test_the_walk_channel_fuses_the_pooled_variance(monkeypatch):
    rows = _run_synthetic(monkeypatch, aerobic_type="indoor_walk", with_vo2=False,
                          params={**BASE_PARAMS, "walk_vo2max_baseline": 41.0})
    weight = rows[250]["contributing"]["walk_vo2"]
    # more than one fresh reading's worth (pooled), capped at four readings' worth
    assert 1 / 64 < weight <= 4 / 64 + 1e-9


# ---------------------------------------------------------------------------
# 5. Staleness is shared by the pool: a pause costs confidence whatever the count
# ---------------------------------------------------------------------------

def _walks(n, every_days=2, value=38.0, start=D0):
    return [(start + _td(days=every_days * i), value) for i in range(n)]


def test_a_single_reading_follows_the_staleness_rule_exactly():
    _, variance = models.pooled_reading([(D0, 40.0)], D0 + _td(days=60), 64.0, 4.0)
    assert variance == pytest.approx(models.staleness_inflated_variance(64.0, 60))


def test_readings_taken_together_give_their_plain_mean():
    value, _ = models.pooled_reading([(D0, 36.0), (D0, 40.0), (D0, 44.0), (D0, 41.0)], D0, 64.0, 4.0)
    assert value == pytest.approx(40.25)


def test_a_pause_costs_confidence_however_many_walks_came_before():
    many, few = _walks(12), _walks(2, start=D0 + _td(days=20))
    last = many[-1][0]
    assert few[-1][0] == last
    for gap in (60, 90, 120):
        day = last + _td(days=gap)
        drift = models.staleness_inflated_variance(64.0, gap) - 64.0
        single = models.staleness_inflated_variance(64.0, gap)
        _, v_many = models.pooled_reading(many, day, 64.0, 4.0)
        _, v_few = models.pooled_reading(few, day, 64.0, 4.0)
        # the time since the last walk is paid in full by both ...
        assert v_many >= drift and v_few >= drift
        # ... so twelve old walks buy little over two, and never beat the floor
        assert 16.0 + drift <= v_many <= v_few <= single
        assert (v_few - v_many) / v_many < 0.15


def test_after_a_break_new_readings_outweigh_the_old():
    old = _walks(12, value=38.0)
    back = old[-1][0] + _td(days=60)
    one, _ = models.pooled_reading(old + [(back, 42.0)], back, 64.0, 4.0)
    assert one > 40.5  # twelve stale walks no longer outvote a fresh one
    three = old + [(back + _td(days=2 * i), 42.0) for i in range(3)]
    value, variance = models.pooled_reading(three, three[-1][0], 64.0, 4.0)
    assert value > 41.5
    # the variance claimed covers what is left of the old level
    assert abs(42.0 - value) < 2 * (variance ** 0.5) / (70 / (62 - 38))


def test_the_pooled_variance_only_grows_while_no_walk_arrives():
    walks = _walks(8)
    last = walks[-1][0]
    variances = [models.pooled_reading(walks, last + _td(days=g), 64.0, 4.0)[1] for g in (0, 10, 30, 60, 120)]
    assert variances == sorted(variances)
    assert variances[0] == pytest.approx(16.0)


# ---------------------------------------------------------------------------
# 5. A reference ratified as a set of walks survives an hr_max change
# ---------------------------------------------------------------------------

from datetime import datetime as _dt, timezone as _tz  # noqa: E402
from zoneinfo import ZoneInfo as _Zone  # noqa: E402

from metrics import compute  # noqa: E402


def test_walk_reference_is_the_median_of_its_window_with_a_fallback():
    readings = [(D0, 40.0), (D0 + _td(days=3), 44.0), (D0 + _td(days=6), 41.0), (D0 + _td(days=40), 50.0)]
    assert models.walk_reference(readings, D0.isoformat(), (D0 + _td(days=6)).isoformat(), 30.0) == 41.0
    assert models.walk_reference(readings, None, None, 30.0) == 30.0
    empty = (D0 + _td(days=100)).isoformat()
    assert models.walk_reference(readings, empty, empty, 30.0) == 30.0
    assert models.walk_reference(readings, None, None, None) is None


def _walk_history(monkeypatch, hr_max, params):
    """120 days; a steady GymKit treadmill walk every 3rd day from day 30, always
    at the same heart rate, so the true fitness never changes."""
    tz = _Zone("Europe/Paris")
    now = _dt(2026, 6, 30, 3, 30, tzinfo=_tz.utc)
    today = now.astimezone(tz).date()
    days = [today - _td(days=119 - i) for i in range(120)]
    workouts, zones = [], {}
    for i, d in enumerate(days):
        if i >= 30 and i % 3 == 0:
            wid = f"walk{i}"
            workouts.append({"id": wid, "type": "indoor_walk", "start_at": f"{d.isoformat()}T17:00:00Z",
                             "end_at": f"{d.isoformat()}T17:35:00Z", "duration_s": 2000,
                             "distance_m": 2200.0, "avg_hr": 128, "max_hr": 140, "raw": GYMKIT_RAW})
            zones[wid] = {"z1": 300, "z2": 1400, "z3": 300, "z4": 0, "z5": 0}
    daily = [{"date": d.isoformat(), "resting_hr": 58.0, "hrv_sdnn_ms": 45.0, "steps": 1000, "vo2max": None}
             for d in days]
    daily_rows = [{"date": d.isoformat(), "rhr_dev": 0.0, "hrv_dev": 0.0} for d in days]
    captured = {}
    monkeypatch.setattr(db, "fetch_zone2_fitness_params", lambda sb: params)
    monkeypatch.setattr(db, "fetch_computed_workout_zones", lambda sb: zones)
    monkeypatch.setattr(db, "fetch_computed_workouts", lambda sb: [])  # nothing stored: recomputed
    monkeypatch.setattr(db, "fetch_active_injury_holds", lambda sb: {"active_injuries": 0, "active_constraints": 0})
    monkeypatch.setattr(db, "upsert_computed_zone2_fitness", lambda sb, rows: captured.setdefault("rows", rows))
    monkeypatch.setattr(db, "update_zone2_fitted_from", lambda sb, ff: None)
    compute.run_zone2_fitness(None, workouts, daily, daily_rows, days, tz, now, hr_max=hr_max)
    return captured["rows"][-1]


WINDOW = {**BASE_PARAMS, "walk_vo2max_reference_start": "2026-04-01", "walk_vo2max_reference_end": "2026-05-15"}


def test_walk_readings_are_recomputed_in_the_fusion(monkeypatch):
    row = _walk_history(monkeypatch, 188, WINDOW)
    assert row["contributing"]["walk_vo2"] > 0.0  # nothing stored, the channel still reads


def test_a_raised_hr_max_moves_reading_and_reference_together(monkeypatch):
    before = _walk_history(monkeypatch, 188, WINDOW)
    monkeypatch.undo()
    after = _walk_history(monkeypatch, 193, WINDOW)
    assert abs(after["durable_base"] - before["durable_base"]) < 0.5


def test_a_fixed_number_reference_would_read_the_same_change_as_fitness(monkeypatch):
    """The failure the window fixes: hold the reference as the number ratified at
    hr_max 188, then raise hr_max to 193 with no change in fitness."""
    speed, grade, _ = models.treadmill_walk_workload({"type": "indoor_walk", "distance_m": 2200.0,
                                                      "duration_s": 2000, "raw": GYMKIT_RAW})
    reference_at_188 = models.walk_vo2max_estimate({"type": "indoor_walk", "distance_m": 2200.0,
                                                    "duration_s": 2000, "raw": GYMKIT_RAW}, 128, 58, 188)
    fixed = {**BASE_PARAMS, "walk_vo2max_baseline": reference_at_188}
    before = _walk_history(monkeypatch, 188, fixed)
    monkeypatch.undo()
    after = _walk_history(monkeypatch, 193, fixed)
    windowed_before = _walk_history(monkeypatch, 188, WINDOW)
    monkeypatch.undo()
    windowed_after = _walk_history(monkeypatch, 193, WINDOW)
    fixed_shift = after["durable_base"] - before["durable_base"]
    windowed_shift = abs(windowed_after["durable_base"] - windowed_before["durable_base"])
    assert fixed_shift > 1.0 and fixed_shift > 3 * windowed_shift
