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
