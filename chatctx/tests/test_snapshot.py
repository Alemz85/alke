"""snapshot.py: the full snapshot and the catch-up, rendered from invented rows."""

from __future__ import annotations

import ast
import datetime as dt
import pathlib
import re
import sys

import pytest

CHATCTX = pathlib.Path(__file__).resolve().parents[1]
REPO = CHATCTX.parent
sys.path.insert(0, str(CHATCTX))
import snapshot  # noqa: E402  (needs chatctx/ on the path for its db/gym/injuries imports)

TZ = "Europe/Paris"
# Wednesday 10 June 2026, 09:30 local (07:30 UTC). Week starts Monday 8 June.
NOW = dt.datetime(2026, 6, 10, 7, 30, tzinfo=dt.timezone.utc)

CONFIG = {
    "timezone": TZ,
    "about_me": "Invented test athlete. Likes rowing.",
    "birthdate": "1990-01-15",
    "sex": "female",
    "height_cm": 170,
    "hr_max": 188,
    "weekly_min_sessions": {"lift": 2, "swim": 1},
    "zone2_weekly_target_min": 90,
    "sleep_goal_min": 450,
    "bedtime_goal_min": 1380,
    "protein_target_g": 100,
    "zone2_band_mode": "fitness",
}

INJURY_ID = "11111111-1111-1111-1111-111111111111"
ITEM_ID = "22222222-2222-2222-2222-222222222222"
HABIT_ID = "33333333-3333-3333-3333-333333333333"


def fixtures() -> dict:
    return {
        "workouts": [
            {"id": "w-old", "type": "pool_swim", "start_at": "2026-06-01T16:00:00+00:00",
             "end_at": "2026-06-01T16:40:00+00:00", "duration_s": 2400, "distance_m": 1500,
             "avg_hr": 128, "trimp": 50, "time_in_zones": {"z2": 1200}},
            {"id": "w-lift", "type": "functional_strength_training", "start_at": "2026-06-08T17:00:00Z",
             "end_at": "2026-06-08T18:30:00Z", "duration_s": 5400, "manual_end_at": "2026-06-08T18:00:00.12345Z",
             "avg_hr": 110, "trimp": 40, "time_in_zones": {"z2": 300}, "gym_title": "Legs"},
            {"id": "w-row", "type": "rowing", "start_at": "2026-06-09T06:00:00+00:00",
             "end_at": "2026-06-09T06:30:00+00:00", "duration_s": 1800, "manual_distance_m": 6000,
             "avg_hr": 135, "trimp": 45, "time_in_zones": {"z2": 1500}},
        ],
        "daily": [
            {"date": f"2026-06-{d:02d}", "resting_hr": 55 + d % 3, "hrv_sdnn_ms": 60, "steps": 8000 + d,
             "active_energy_kcal": 400, "sleep_duration_min": 420, "sleep_start": "2026-06-01T21:40:00+00:00",
             "walking_running_distance_m": 5000, "flights_climbed": 6, "weight_kg": 70.0 if d % 7 == 0 else None}
            for d in range(1, 11)
        ] + [{"date": f"2026-05-{d:02d}", "weight_kg": 71.0, "steps": 7000} for d in range(6, 14)],
        "load": [
            {"date": f"2026-06-{d:02d}", "trimp_total": 40 if d in (1, 8, 9) else 0, "ctl": 20 + d / 10,
             "atl": 15 + d, "tsb": 5 - d, "acwr": 1.1, "rhr_dev": 0.5, "hrv_dev": -2.0,
             "flags": [{"type": "acwr_high", "severity": "warn", "message": "Invented ramp flag."}] if d == 9 else []}
            for d in range(1, 10)
        ] + [{"date": "2026-05-12", "trimp_total": 10, "ctl": 18, "atl": 12, "tsb": 6, "acwr": 0.9}],
        "marks": [{"vo2max": {"date": "2026-06-01", "value": 41.2}, "weight": {"date": "2026-06-07", "value": 70.0},
                   "body_fat": None, "load_since": "2026-01-01", "load_computed_at": "2026-06-10T01:30:00+00:00",
                   "daily_through": "2026-06-10", "last_workout": "2026-06-09T06:00:00+00:00",
                   "last_sync": "2026-06-10T06:00:00+00:00"}],
        "gym": [
            {"id": "g1", "performed_at": "2026-06-08T17:00:00+00:00", "created_at": "2026-06-08T19:00:00+00:00",
             "title": "Legs", "templates": "Invented Plan", "workout_id": "w-lift", "body_parts": None,
             "sets": [{"exercise": "Goblet Squat", "equipment": "dumbbell", "reps": 10, "weight_kg": 12},
                      {"exercise": "Goblet Squat", "equipment": "dumbbell", "reps": 8, "weight_kg": 12},
                      {"exercise": "Leg Extension", "equipment": "machine", "reps": 12, "weight_kg": None},
                      {"exercise": "Warm-up Row", "equipment": "machine", "reps": 10, "is_warmup": True}]},
        ],
        "runs": [{"id": "t1", "name": "Invented Plan", "version": 1, "started_at": "2026-05-01", "exercises": 6,
                  "sessions_in_run": 4, "last_session": "2026-06-08T17:00:00+00:00"}],
        "injuries": [
            {"id": INJURY_ID, "name": "Invented knee", "body_area": "knee", "status": "active", "severity": "mild",
             "started_at": "2026-03-01", "plan_started_at": "2026-05-04", "summary": "Invented summary text.",
             "updated_at": "2026-05-04T10:00:00+00:00"},
            {"id": "inj-old", "name": "Old wrist", "status": "resolved", "resolved_at": "2026-05-20",
             "updated_at": "2026-05-20T10:00:00+00:00"},
        ],
        "notes": [
            {"injury_id": INJURY_ID, "injury": "Invented knee", "entry_date": d, "noted_at": f"{d}T08:00:00+00:00",
             "pain_level": p, "note": text}
            for d, p, text in (("2026-06-02", 0, "Feeling fine"), ("2026-06-05", 0, "Feeling fine"),
                               ("2026-06-09", 2, "Twinged on the stairs after rowing, settled within the hour."))
        ],
        "pain": [{"injury_id": INJURY_ID, "entry_date": "2026-06-09", "pain_level": 2}],
        "items": [
            {"id": ITEM_ID, "injury_id": INJURY_ID, "name": "Invented wall sit", "kind": "exercise",
             "weekly_target": 3, "green_min": 2, "yellow_min": 1, "start_week": 1,
             "steps": [{"name": "Wall sit", "sets": 3, "duration_seconds": 40}],
             "updated_at": "2026-05-04T10:00:00+00:00"},
            {"id": HABIT_ID, "injury_id": None, "name": "Invented stretching", "kind": "habit", "weekly_target": 4,
             "updated_at": "2026-06-09T20:00:00+00:00"},
        ],
        "checks": [
            {"item_id": ITEM_ID, "done_date": "2026-06-08", "created_at": "2026-06-08T19:00:00+00:00"},
            {"item_id": ITEM_ID, "done_date": "2026-06-03", "created_at": "2026-06-03T19:00:00+00:00"},
            {"item_id": HABIT_ID, "done_date": "2026-06-09", "created_at": "2026-06-09T20:00:00+00:00"},
        ],
        "last_checks": [{"item_id": ITEM_ID, "last_done": "2026-06-08", "total": 9},
                        {"item_id": HABIT_ID, "last_done": "2026-06-09", "total": 1}],
        "goals": [{"id": "goal1", "title": "Invented goal", "description": "Row a steady 30 minutes.",
                   "status": "active", "started_at": "2026-01-01", "metric_name": "Rows per week",
                   "metric_unit": "sessions", "created_at": "2026-01-01T00:00:00+00:00"}],
        "handoffs": [{"created_at": "2026-03-01T10:00:00+00:00", "mode": "analysis",
                      "summary": "Invented handoff summary.", "open_threads": "Invented thread.", "next_steps": ""}],
        "zone2": [{"date": "2026-06-09", "stage": "literature", "evidence_state": "ok", "maintenance_met": True,
                   "confidence": 0.5, "z2_band_low_frac": 0.5, "z2_band_high_frac": 0.6, "z2_band_source": "fitness"}],
        "protein": [{"log_date": "2026-06-08", "grams": 90}, {"log_date": "2026-06-09", "grams": 110}],
        "blood": [],
        "insights": [],
    }


def make_runner(rows: dict, fail: tuple = ()):
    """Stands in for db.fetch_rows: build_queries is patched so each query's SQL
    is just its name."""
    def runner(sql: str):
        if sql.startswith("SELECT * FROM user_config"):
            return [CONFIG]
        if sql in fail:
            raise snapshot.db.QueryError("invented outage")
        return rows.get(sql, [])
    return runner


@pytest.fixture
def named_queries(monkeypatch):
    real = snapshot.build_queries
    monkeypatch.setattr(snapshot, "build_queries",
                        lambda ctx, window, since=None: {name: name for name in real(ctx, window, since)})


def full(rows=None, fail=()):
    return snapshot.build(now=NOW, runner=make_runner(rows or fixtures(), fail))


def catchup(since: str, rows=None):
    return snapshot.build(since=snapshot.parse_ts(since), now=NOW, runner=make_runner(rows or fixtures()))


# --- definitions kept in step -------------------------------------------------

def test_goal_synonyms_match_the_metrics_job():
    tree = ast.parse((REPO / "metrics" / "compute.py").read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "GOAL_SYNONYMS" for t in node.targets):
            assert ast.literal_eval(node.value) == snapshot.GOAL_SYNONYMS
            return
    pytest.fail("GOAL_SYNONYMS not found in metrics/compute.py")


def test_every_query_is_accepted_by_exec_readonly_sql():
    ctx = snapshot.make_ctx(CONFIG, NOW)
    for since in (None, NOW - dt.timedelta(days=2)):
        for name, sql in snapshot.build_queries(ctx, dt.date(2026, 3, 1), since).items():
            assert re.match(r"^\s*(select|with)\b", sql, re.IGNORECASE), name
            assert not sql.rstrip().endswith(";"), name


# --- small pieces ---------------------------------------------------------------

@pytest.mark.parametrize("raw, expected", [
    ("2026-06-08T18:00:00Z", dt.datetime(2026, 6, 8, 18, tzinfo=dt.timezone.utc)),
    ("2026-06-08T18:00:00.12345+00:00", dt.datetime(2026, 6, 8, 18, 0, 0, 123450, tzinfo=dt.timezone.utc)),
    ("2026-06-08 18:00:00+00", dt.datetime(2026, 6, 8, 18, tzinfo=dt.timezone.utc)),
    ("2026-06-08T20:00:00+02:00", dt.datetime(2026, 6, 8, 18, tzinfo=dt.timezone.utc)),
])
def test_parse_ts_accepts_what_postgres_emits(raw, expected):
    assert snapshot.parse_ts(raw) == expected


def test_manual_end_truncates_only_when_inside_the_session():
    base = {"start_at": "2026-06-08T17:00:00Z", "end_at": "2026-06-08T18:30:00Z", "duration_s": 5400}
    assert snapshot.effective_minutes({**base, "manual_end_at": "2026-06-08T18:00:00Z"}) == 60
    assert snapshot.effective_minutes({**base, "manual_end_at": "2026-06-08T19:00:00Z"}) == 90  # inert
    assert snapshot.effective_minutes(base) == 90


def test_quick_check_ins_are_grouped_and_written_notes_quoted():
    lines = snapshot.notes_digest(fixtures()["notes"])
    assert lines[0].startswith("- check-in “Feeling fine” ×2, pain 0 (02 Jun, 05 Jun)")
    assert "Twinged on the stairs" in lines[1] and "pain 2/10" in lines[1]


# --- full snapshot ----------------------------------------------------------------

def test_full_snapshot_covers_the_frame(named_queries):
    text = full()
    assert text.startswith("# Snapshot — Wednesday 10 June 2026, 09:30 (Europe/Paris)")
    assert "Invented test athlete" in text and "age 36" in text
    assert "**Invented goal**" in text and "Rows per week" in text
    # Workouts carry their ids for alke:workout cards, and the manual end is honoured.
    assert "| w-lift |" in text and "| Mon 08 Jun | 19:00 | functional_strength_training | 60 |" in text
    # Gym content reuses gym.py's load rules: per-hand dumbbells, missing weight shown as unknown.
    assert "Goblet Squat 10x12/hand 8x12/hand" in text and "Leg Extension 12x?kg" in text
    assert "Warm-up Row" not in text
    # Week targets: one lift (Monday) of 2, no swim yet this week; Z2 from cardio only (the row).
    assert "This week so far: lift 1/2 · swim 0/1 · Zone 2 25/90 min." in text
    assert "Last week: lift 0/2 · swim 1/1 · Zone 2 20/90 min." in text
    # Plan items: this week's days, the target in force, and a standalone habit.
    assert re.search(r"\| Invented wall sit \| exercise \| 3 × 40 sec \| 3/wk \(green ≥2, yellow ≥1\) \| 1 \(Mon\) \|", text)
    assert "| Invented stretching | habit |" in text and "Resolved recently: Old wrist" in text
    assert "Flags on Tue 09 Jun:" in text and "Invented ramp flag." in text
    assert "Wed 10 Jun (today, partial)" in text
    assert "Old: treat it as history" in text


def test_a_locked_next_habit_version_shows_its_unlock_progress(named_queries):
    rows = fixtures()
    rows["upcoming_habits"] = [{"id": "habit-v2", "name": "Invented stretching", "family_id": HABIT_ID,
                                "version": 2, "unlock_rule": {"weeks": 4, "min_per_week": 1,
                                                              "note": "an invented condition"}}]
    rows["items"][1]["family_id"] = HABIT_ID
    text = full(rows)
    assert "Next version: Invented stretching v2 (`habit-v2`), unlocks after 4 weeks in a row at 1+ days" in text
    assert "also: an invented condition" in text


def test_a_failed_query_blanks_only_its_section(named_queries):
    text = full(fail=("gym",))
    assert "Some sections failed to load: gym." in text
    assert "_unavailable — gym: invented outage_" in text
    assert "| w-lift |" in text  # everything else still renders


def test_no_workouts_says_when_the_last_one_was(named_queries):
    rows = fixtures()
    rows["workouts"] = []
    rows["marks"][0]["last_workout"] = "2026-04-20T10:00:00+00:00"
    assert "None. The last workout on record was Mon 20 Apr." in full(rows)


# --- catch-up -------------------------------------------------------------------

def test_catch_up_lists_only_what_happened_since(named_queries):
    text = catchup("2026-06-08T20:30:00+00:00")  # Monday evening, after the lift was logged
    assert text.startswith("# Catch-up — Wednesday 10 June 2026, 09:30")
    assert "The previous message in this conversation was Monday 08 June, 22:30 — 1 day, 11 h ago." in text
    workouts = text.split("## Workouts since")[1].split("##")[0]
    assert "w-row" in workouts and "w-lift" not in workouts
    assert "## Gym logs since" not in text
    assert "Twinged on the stairs" in text and "Feeling fine" not in text
    assert "Invented stretching (Tue 09)" in text and "Invented wall sit (" not in text
    assert "Plan items added or edited: Invented stretching" in text
    assert "at the previous message (Mon 08 Jun)" in text
    assert "## Weeks completed since" not in text  # same week
    assert "This week so far: lift 1/2" in text


def test_catch_up_across_a_week_boundary_rolls_up_the_finished_week(named_queries):
    text = catchup("2026-06-05T18:00:00+00:00")  # the Friday before
    assert "## Weeks completed since" in text
    assert "- Week of 01 Jun: lift 0/2 · swim 1/1 · Zone 2 20/90 min" in text
    assert "## Gym logs since" in text


def test_a_long_gap_becomes_a_full_refresh(named_queries):
    text = catchup("2026-05-01T10:00:00+00:00")
    assert text.startswith("The previous message in this conversation was 39 days")
    assert "# Snapshot —" in text and "# Catch-up" not in text


def test_cli_rejects_a_bad_since(capsys):
    assert snapshot.main(["--since", "yesterday"]) == 2
    assert "not an ISO8601 timestamp" in capsys.readouterr().err


def test_an_old_handoff_is_excerpted_and_a_recent_one_quoted(named_queries):
    old = fixtures()
    old["handoffs"] = [{"created_at": "2026-03-01T10:00:00+00:00", "mode": "analysis",
                        "summary": "Invented opening. " + "Invented detail. " * 60,
                        "open_threads": "Invented thread.", "next_steps": "Invented step."}]
    text = full(old)
    assert "Only its opening is quoted; `python3 session.py read` prints all of it." in text
    assert "**Summary (opening):** Invented opening." in text
    assert "Invented thread." not in text and "Invented step." not in text
    handoff = text[text.index("## Last session handoff"):]
    assert len(handoff) < 700  # the full text would be over 1,100 characters

    recent = fixtures()
    recent["handoffs"] = [{"created_at": "2026-06-08T10:00:00+00:00", "mode": "analysis",
                           "summary": "Invented recent summary.", "open_threads": "Invented thread.",
                           "next_steps": "Invented step."}]
    text = full(recent)
    assert "Old: treat it as history" not in text
    assert "**Summary:** Invented recent summary." in text
    assert "**Open threads:** Invented thread." in text and "**Next steps:** Invented step." in text
