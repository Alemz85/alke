#!/usr/bin/env python3
"""The user's current state in one read, so a conversation can start informed.

usage:
  python3 snapshot.py                     full snapshot: the start of a conversation
  python3 snapshot.py --since <ISO8601>   catch-up: what changed since that instant,
                                          for a conversation resumed on a later day

The desktop app runs the full snapshot itself on a conversation's first message
and puts it at the top (inside an <alke-context> block), so the chat agent
starts with it instead of spending a dozen tool calls rebuilding the same
picture. When a conversation resumes on a later day, the app only adds a short
new-day note, and the agent decides whether to run the catch-up (--since): a
conversation resumed to continue the same topic doesn't need one. The agent
can also run either mode whenever it wants a fresh read.

It is a starting point, not the record: every section is a summary of tables
the agent can still query directly, and the output says so.

Design:
- One sequential read (user_config, for the timezone), then every other query
  in parallel threads, so the wall time is about two round trips.
- A failed query blanks only its own section ("_unavailable: ..._"); the rest
  of the snapshot still prints.
- Both modes read the same data; they differ in the window fetched and in what
  gets rendered. Rendering is pure (rows in, markdown out) and tested with
  invented rows.
- Definitions are borrowed, not re-derived: plan targets, gate clocks and doses
  come from injuries.py, set and load text from gym.py, weekly-minimum matching
  mirrors metrics/compute.py (a test keeps the two in step).

Runs on macOS's stock python3 (3.9): stdlib only, no 3.10+ syntax at runtime.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import statistics
import sys
import zoneinfo
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import db
import gym
import injuries

ROLLUP_WEEKS = 12          # weekly rollup depth in the full snapshot
DAY_ROWS = 7               # daily table depth in the full snapshot
BASELINE_DAYS = 28         # the median row under the daily table
RECENT_WORKOUT_DAYS = 14
GYM_DAYS = 21
NOTE_DAYS = 30             # pain-log window per injury
RECENT_NOTES = 3           # notes quoted per injury
NOTE_CHARS = 400
QUICK_NOTE_CHARS = 40      # shorter notes are one-tap check-ins, grouped rather than quoted
CHECK_WEEKS = 4            # completed weeks of adherence history per plan item
RESOLVED_RECENT_DAYS = 60
CATCHUP_MAX_DAYS = 21      # beyond this gap, a catch-up becomes a full refresh
OLD_HANDOFF_CHARS = 300    # a handoff older than CATCHUP_MAX_DAYS is excerpted, not quoted
CATCHUP_DAY_ROWS = 14
QUERY_WORKERS = 8

# weekly_min_sessions keys -> workout-type substrings. A copy of GOAL_SYNONYMS
# in metrics/compute.py (the metrics job is not bundled into the app, so it
# cannot be imported here); test_snapshot.py fails if the two drift.
GOAL_SYNONYMS = {
    "lift": ["strength", "weight"],
    "swim": ["swim"],
    "bike": ["cycling", "biking"],
    "row": ["rowing"],
    "cardio": ["swim", "run", "cycling", "biking", "rowing", "elliptical", "walk", "hiking"],
}

# Short modality labels for the rollups, first match wins.
MODALITY_RULES = (
    ("gym", ("strength", "core", "weight")),
    ("swim", ("swim",)),
    ("run", ("run",)),
    ("bike", ("cycling", "biking")),
    ("row", ("rowing",)),
    ("walk", ("walk", "hiking")),
)

NON_CARDIO_RE = re.compile(r"strength|core|other", re.IGNORECASE)
FRACTION_RE = re.compile(r"\.(\d+)")


# --- time -------------------------------------------------------------------

@dataclass(frozen=True)
class Ctx:
    now: dt.datetime            # aware, in the user's timezone
    tz: dt.tzinfo
    tz_name: str

    @property
    def today(self) -> dt.date:
        return self.now.date()

    @property
    def week_start(self) -> dt.date:
        return self.today - dt.timedelta(days=self.today.weekday())


def parse_ts(value: str | None) -> dt.datetime | None:
    """A Postgres/PostgREST timestamp as an aware datetime. Python 3.9's
    fromisoformat rejects 'Z' and fractions that are not 3 or 6 digits, both of
    which Postgres emits, so normalize first."""
    if not value:
        return None
    text = value.strip().replace(" ", "T").replace("Z", "+00:00")
    text = FRACTION_RE.sub(lambda m: "." + (m.group(1) + "000000")[:6], text, count=1)
    if re.search(r"[+-]\d{2}$", text):
        text += ":00"
    parsed = dt.datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def local_dt(value: str | None, ctx: Ctx) -> dt.datetime | None:
    parsed = parse_ts(value)
    return parsed.astimezone(ctx.tz) if parsed else None


def as_date(value) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value)[:10])


def utc_bound(day: dt.date, ctx: Ctx) -> str:
    """Local midnight of `day` as a UTC timestamp literal for SQL."""
    midnight = dt.datetime.combine(day, dt.time(), tzinfo=ctx.tz)
    return midnight.astimezone(dt.timezone.utc).isoformat()


def week_of(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def day_label(day: dt.date) -> str:
    return day.strftime("%a %d %b")


def ago_text(delta: dt.timedelta) -> str:
    hours = int(delta.total_seconds() // 3600)
    days, hours = divmod(hours, 24)
    if days and hours:
        return f"{days} day{'s' if days != 1 else ''}, {hours} h"
    if days:
        return f"{days} day{'s' if days != 1 else ''}"
    return f"{hours} h"


# --- formatting ---------------------------------------------------------------

def num(value, digits: int = 0, dash: str = "–") -> str:
    if value is None or value == "":
        return dash
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if digits == 0:
        return str(int(round(number)))
    return f"{number:.{digits}f}"


def signed(value, digits: int = 1) -> str:
    if value is None:
        return "–"
    number = float(value)
    return f"{number:+.{digits}f}"


def cell(value) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def table(headers: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in rows]
    return "\n".join(lines)


def excerpt(text: str | None, limit: int = NOTE_CHARS) -> str:
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def minutes_hhmm(value) -> str:
    if value is None:
        return "–"
    total = int(value) % 1440
    return f"{total // 60:02d}:{total % 60:02d}"


def median(values: list) -> float | None:
    clean = [float(v) for v in values if v is not None]
    return statistics.median(clean) if clean else None


def mean(values: list) -> float | None:
    clean = [float(v) for v in values if v is not None]
    return sum(clean) / len(clean) if clean else None


# --- workouts -----------------------------------------------------------------

def modality(workout_type: str | None) -> str:
    t = (workout_type or "").lower()
    for label, needles in MODALITY_RULES:
        if any(n in t for n in needles):
            return label
    return "other"


def goal_matches(workout_type: str | None, goal: str) -> bool:
    if not workout_type:
        return False
    t, g = workout_type.lower(), goal.lower()
    return g in t or any(s in t for s in GOAL_SYNONYMS.get(g, []))


def is_cardio(workout_type: str | None) -> bool:
    """The Zone 2 tab's cardio test: anything that isn't gym or 'other'."""
    return bool(workout_type) and not NON_CARDIO_RE.search(workout_type or "")


def effective_minutes(w: dict) -> float | None:
    """Session length, honouring a manual_end_at truncation (the watch kept
    recording after the session ended). A value at or after end_at is inert."""
    start, end, manual = parse_ts(w.get("start_at")), parse_ts(w.get("end_at")), parse_ts(w.get("manual_end_at"))
    if start and manual and manual > start and (end is None or manual < end):
        return (manual - start).total_seconds() / 60
    if w.get("duration_s") is not None:
        return float(w["duration_s"]) / 60
    if start and end:
        return (end - start).total_seconds() / 60
    return None


def z2_minutes(w: dict) -> float:
    zones = w.get("time_in_zones") or {}
    seconds = zones.get("z2") if isinstance(zones, dict) else None
    return float(seconds) / 60 if isinstance(seconds, (int, float)) else 0.0


def workout_note(w: dict, minutes: float | None) -> str:
    notes = []
    if w.get("gym_title"):
        notes.append(f"gym log: {w['gym_title']}")
    manual_end = parse_ts(w.get("manual_end_at"))
    end = parse_ts(w.get("end_at"))
    if manual_end and end and manual_end < end and minutes is not None:
        notes.append(f"ended early by hand (watch {num(float(w.get('duration_s') or 0) / 60)} min)")
    if w.get("walk_vo2max") is not None:
        notes.append(f"treadmill-walk VO2max ≈ {num(w['walk_vo2max'], 1)}")
    if w.get("manual_avg_watts") is not None:
        notes.append(f"{num(w['manual_avg_watts'])} W")
    if w.get("manual_incline_pct") is not None:
        notes.append(f"incline {num(w['manual_incline_pct'], 1)}%")
    if w.get("city"):
        notes.append(str(w["city"]))
    return "; ".join(notes)


def distance_text(w: dict) -> str:
    meters = w.get("manual_distance_m") if w.get("manual_distance_m") is not None else w.get("distance_m")
    if meters is None or float(meters) <= 0:
        return ""
    meters = float(meters)
    return f"{meters:.0f} m" if meters < 3000 and "swim" in (w.get("type") or "") else f"{meters / 1000:.1f} km"


def workout_rows(workouts: list[dict], ctx: Ctx) -> list[list]:
    rows = []
    for w in workouts:
        start = local_dt(w.get("start_at"), ctx)
        minutes = effective_minutes(w)
        rows.append([
            day_label(start.date()) if start else "?",
            start.strftime("%H:%M") if start else "",
            w.get("type") or "?",
            num(minutes),
            num(w.get("avg_hr")),
            num(w.get("trimp")),
            num(z2_minutes(w)) if w.get("time_in_zones") else "–",
            distance_text(w),
            workout_note(w, minutes),
            w.get("id") or "",
        ])
    return rows


WORKOUT_HEADERS = ["date", "start", "type", "min", "avg HR", "TRIMP", "Z2 min", "distance", "notes", "id"]


# --- data ---------------------------------------------------------------------

@dataclass
class Data:
    config: dict
    rows: dict          # query name -> list[dict]
    errors: dict        # query name -> error text

    def get(self, name: str) -> list[dict]:
        return self.rows.get(name) or []

    def missing(self, *names: str) -> str:
        """An "_unavailable — ..._" line when any of these queries failed, else ""."""
        failed = [f"{n}: {self.errors[n]}" for n in names if n in self.errors]
        return "_unavailable — " + "; ".join(failed) + "_" if failed else ""


def sql_literal(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def build_queries(ctx: Ctx, window_start: dt.date, since: dt.datetime | None = None) -> dict:
    """Every read the snapshot needs, keyed by name. `window_start` (a local
    date) bounds the time series; `since` additionally scopes the change feeds
    of a catch-up."""
    w_day = sql_literal(window_start.isoformat())
    w_ts = sql_literal(utc_bound(window_start, ctx))
    gym_from = min(ctx.today - dt.timedelta(days=GYM_DAYS), window_start)
    notes_from = min(ctx.today - dt.timedelta(days=NOTE_DAYS), window_start)
    checks_from = min(ctx.week_start - dt.timedelta(days=7 * CHECK_WEEKS), window_start)
    resolved_from = ctx.today - dt.timedelta(days=RESOLVED_RECENT_DAYS)
    handoff_filter = (f"WHERE created_at > {sql_literal(since.astimezone(dt.timezone.utc).isoformat())}"
                      if since else "")
    handoff_limit = 5 if since else 1
    return {
        "workouts": f"""
            SELECT w.id, w.type, w.start_at, w.end_at, w.duration_s, w.manual_end_at, w.distance_m,
                   w.manual_distance_m, w.manual_avg_watts, w.manual_incline_pct, w.avg_hr,
                   c.trimp, c.time_in_zones, g.city,
                   -- read through jsonb so the query survives a database where the
                   -- walk_vo2max migration has not been applied yet
                   to_jsonb(c)->>'walk_vo2max' AS walk_vo2max,
                   (SELECT s.title FROM gym_sessions s WHERE s.workout_id = w.id
                     ORDER BY s.performed_at LIMIT 1) AS gym_title
            FROM workouts w
            LEFT JOIN computed_workout c ON c.workout_id = w.id
            LEFT JOIN workout_geo g ON g.workout_id = w.id
            WHERE w.start_at >= {w_ts}
            ORDER BY w.start_at""",
        "daily": f"""
            SELECT date, resting_hr, hrv_sdnn_ms, respiratory_rate, sleep_start, sleep_end,
                   sleep_duration_min, vo2max, steps, active_energy_kcal, cycling_distance_m,
                   walking_running_distance_m, flights_climbed, weight_kg, body_fat_pct
            FROM daily_metrics WHERE date >= {w_day} ORDER BY date""",
        "load": f"""
            SELECT date, trimp_total, ctl, atl, tsb, acwr, rhr_dev, hrv_dev, flags
            FROM computed_daily WHERE date >= {w_day} ORDER BY date""",
        "marks": """
            SELECT
              (SELECT json_build_object('date', date, 'value', vo2max) FROM daily_metrics
                WHERE vo2max IS NOT NULL ORDER BY date DESC LIMIT 1) AS vo2max,
              (SELECT json_build_object('date', date, 'value', weight_kg) FROM daily_metrics
                WHERE weight_kg IS NOT NULL ORDER BY date DESC LIMIT 1) AS weight,
              (SELECT json_build_object('date', date, 'value', body_fat_pct) FROM daily_metrics
                WHERE body_fat_pct IS NOT NULL ORDER BY date DESC LIMIT 1) AS body_fat,
              (SELECT min(date) FROM computed_daily) AS load_since,
              (SELECT max(computed_at) FROM computed_daily) AS load_computed_at,
              (SELECT max(date) FROM daily_metrics) AS daily_through,
              (SELECT max(start_at) FROM workouts) AS last_workout,
              (SELECT received_at FROM raw_payloads ORDER BY id DESC LIMIT 1) AS last_sync""",
        "gym": f"""
            SELECT s.id, s.performed_at, s.created_at, s.title, s.body_parts, s.workout_id,
                   (SELECT string_agg(DISTINCT t.name, ', ') FROM gym_templates t
                     WHERE t.id = s.template_id
                        OR t.id IN (SELECT st.template_id FROM gym_session_templates st
                                    WHERE st.session_id = s.id)) AS templates,
                   (SELECT json_agg(json_build_object(
                              'exercise', e.name, 'equipment', e.equipment, 'reps', gs.reps,
                              'duration_s', gs.duration_s, 'weight_kg', gs.weight_kg,
                              'is_warmup', gs.is_warmup, 'is_unilateral', gs.is_unilateral)
                            ORDER BY gs.position, gs.id)
                      FROM gym_sets gs LEFT JOIN exercises e ON e.id = gs.exercise_id
                     WHERE gs.session_id = s.id) AS sets
            FROM gym_sessions s
            WHERE s.performed_at >= {sql_literal(utc_bound(gym_from, ctx))}
            ORDER BY s.performed_at DESC""",
        "runs": """
            SELECT t.id, t.name, t.version, r.started_at,
                   (SELECT count(*) FROM gym_template_exercises te WHERE te.template_id = t.id) AS exercises,
                   (SELECT count(DISTINCT s.id) FROM gym_sessions s
                     WHERE (s.template_id = t.id OR s.id IN (SELECT st.session_id FROM gym_session_templates st
                                                             WHERE st.template_id = t.id))
                       AND s.performed_at >= r.started_at) AS sessions_in_run,
                   (SELECT max(s.performed_at) FROM gym_sessions s
                     WHERE s.template_id = t.id OR s.id IN (SELECT st.session_id FROM gym_session_templates st
                                                            WHERE st.template_id = t.id)) AS last_session
            FROM gym_template_runs r JOIN gym_templates t ON t.id = r.template_id
            WHERE r.ended_at IS NULL ORDER BY r.started_at""",
        "injuries": f"""
            SELECT id, name, body_area, status, severity, started_at, resolved_at, plan_started_at,
                   summary, updated_at
            FROM injuries
            WHERE status <> 'resolved' OR resolved_at >= {sql_literal(resolved_from.isoformat())}
               OR updated_at >= {w_ts}
            ORDER BY status, started_at""",
        "notes": f"""
            SELECT n.id, n.injury_id, i.name AS injury, n.entry_date, n.entry_end_date, n.date_precision,
                   n.noted_at, n.pain_level, n.context, n.source, n.note
            FROM injury_notes n JOIN injuries i ON i.id = n.injury_id
            WHERE coalesce(n.entry_end_date, n.entry_date) >= {sql_literal(notes_from.isoformat())}
               OR n.noted_at >= {sql_literal(utc_bound(notes_from, ctx))}
            ORDER BY coalesce(n.entry_end_date, n.entry_date), n.noted_at""",
        "pain": """
            SELECT injury_id, entry_date, entry_end_date, pain_level
            FROM injury_notes WHERE pain_level IS NOT NULL""",
        "items": """
            SELECT i.id, i.injury_id, i.name, i.kind, i.weekly_target, i.green_min, i.yellow_min,
                   i.start_week, i.phases, i.note, i.target_sets, i.target_reps, i.steps, i.active,
                   i.created_at, i.updated_at, e.name AS exercise,
                   -- habit versions; read through jsonb so the query survives a
                   -- database without the habit-versions migration
                   coalesce(to_jsonb(i)->>'family_id', i.id::text) AS family_id,
                   coalesce((to_jsonb(i)->>'version')::int, 1) AS version
            FROM recovery_plan_items i LEFT JOIN exercises e ON e.id = i.exercise_id
            WHERE i.active
            ORDER BY i.injury_id NULLS LAST, i.start_week, i.kind, i.name""",
        "upcoming_habits": """
            SELECT i.id, i.name, coalesce(to_jsonb(i)->>'family_id', i.id::text) AS family_id,
                   coalesce((to_jsonb(i)->>'version')::int, 1) AS version,
                   to_jsonb(i)->'unlock_rule' AS unlock_rule, i.updated_at
            FROM recovery_plan_items i
            WHERE i.injury_id IS NULL AND NOT i.active
              AND to_jsonb(i)->>'started_on' IS NULL
              AND coalesce((to_jsonb(i)->>'version')::int, 1) > 1
            ORDER BY i.name""",
        "checks": f"""
            SELECT c.item_id, c.done_date, c.source, c.created_at
            FROM plan_item_checks c JOIN recovery_plan_items i ON i.id = c.item_id
            WHERE i.active AND c.done_date >= {sql_literal(checks_from.isoformat())}
            ORDER BY c.done_date""",
        "last_checks": """
            SELECT c.item_id, max(c.done_date) AS last_done, count(*) AS total
            FROM plan_item_checks c JOIN recovery_plan_items i ON i.id = c.item_id
            WHERE i.active GROUP BY c.item_id""",
        "goals": f"""
            SELECT id, title, description, status, started_at, duration_days, metric_name, metric_unit,
                   status_changed_at, created_at
            FROM goals
            WHERE status = 'active' OR status_changed_at >= {w_ts} OR created_at >= {w_ts}
            ORDER BY status, started_at""",
        "handoffs": f"""
            SELECT created_at, mode, summary, open_threads, next_steps
            FROM session_handoffs {handoff_filter}
            ORDER BY created_at DESC LIMIT {handoff_limit}""",
        "zone2": f"""
            SELECT date, stage, evidence_state, maintenance_met, confidence, z2_band_low_frac,
                   z2_band_high_frac, z2_band_source
            FROM computed_zone2_fitness WHERE date >= {w_day} ORDER BY date DESC LIMIT 1""",
        "protein": f"""
            SELECT log_date, grams FROM protein_log
            WHERE log_date >= {sql_literal((ctx.today - dt.timedelta(days=13)).isoformat())}
            ORDER BY log_date""",
        "blood": """
            SELECT p.collected_on, p.lab, p.panel_name, count(m.id) AS markers,
                   count(m.id) FILTER (WHERE m.flag IN ('low', 'high', 'abnormal')) AS flagged
            FROM blood_panels p LEFT JOIN blood_markers m ON m.panel_id = p.id
            GROUP BY p.id ORDER BY p.collected_on DESC LIMIT 1""",
        "insights": """
            SELECT m.name AS model, c->>'label' AS label, c->>'status' AS status,
                   c->>'partial_r' AS partial_r, coalesce(c->>'n_days', c->>'n') AS n,
                   m.diagnostics->'placebo'->>'signal_count' AS placebo_signals
            FROM insight_models m
            CROSS JOIN LATERAL jsonb_array_elements(
              CASE WHEN jsonb_typeof(m.diagnostics->'candidates') = 'array'
                   THEN m.diagnostics->'candidates' ELSE '[]'::jsonb END) c
            WHERE c->>'status' IN ('signal', 'watch')""",
    }


def fetch(ctx: Ctx, config: dict, window_start: dt.date, since: dt.datetime | None = None,
          runner=db.fetch_rows) -> Data:
    queries = build_queries(ctx, window_start, since)
    rows, errors = {}, {}

    def run(name: str):
        try:
            return name, runner(queries[name]), None
        except Exception as e:  # one section's failure must not sink the snapshot
            return name, None, str(e) or type(e).__name__

    with ThreadPoolExecutor(max_workers=QUERY_WORKERS) as pool:
        for name, result, error in pool.map(run, list(queries)):
            if error is None:
                rows[name] = result
            else:
                errors[name] = error
    return Data(config=config, rows=rows, errors=errors)


# --- derived views ------------------------------------------------------------

def daily_by_date(data: Data) -> dict:
    merged: dict = {}
    for row in data.get("daily"):
        merged.setdefault(as_date(row["date"]), {}).update(row)
    for row in data.get("load"):
        merged.setdefault(as_date(row["date"]), {}).update(row)
    return merged


def workouts_by_week(data: Data, ctx: Ctx) -> dict:
    weeks: dict = {}
    for w in data.get("workouts"):
        start = local_dt(w.get("start_at"), ctx)
        if start:
            weeks.setdefault(week_of(start.date()), []).append(w)
    return weeks


def week_summary(monday: dt.date, workouts: list[dict], days: dict, ctx: Ctx) -> dict:
    last_day = min(monday + dt.timedelta(days=6), ctx.today)
    span = [monday + dt.timedelta(days=i) for i in range((last_day - monday).days + 1)]
    day_rows = [days.get(d, {}) for d in span]
    kinds: dict = {}
    for w in workouts:
        label = modality(w.get("type"))
        kinds[label] = kinds.get(label, 0) + 1
    return {
        "monday": monday,
        "days": len(span),
        "sessions": len(workouts),
        "kinds": ", ".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda kv: -kv[1])),
        "minutes": sum(effective_minutes(w) or 0 for w in workouts),
        "trimp": sum(float(r["trimp_total"]) for r in day_rows if r.get("trimp_total") is not None),
        "z2": sum(z2_minutes(w) for w in workouts if is_cardio(w.get("type"))),
        "active_kcal": mean([r.get("active_energy_kcal") for r in day_rows]),
        "steps": mean([r.get("steps") for r in day_rows]),
        "sleep_h": (mean([r.get("sleep_duration_min") for r in day_rows]) or 0) / 60 or None,
        "weight": mean([r.get("weight_kg") for r in day_rows]),
        "workouts": workouts,
    }


def rollup_table(summaries: list[dict], ctx: Ctx) -> str:
    rows = []
    for s in summaries:
        label = s["monday"].strftime("%d %b")
        if s["monday"] == ctx.week_start:
            label += f" (so far, {s['days']}d)"
        rows.append([label, s["sessions"], s["kinds"] or "–", num(s["minutes"]), num(s["trimp"]),
                     num(s["z2"]), num(s["active_kcal"]), num(s["steps"]), num(s["sleep_h"], 1),
                     num(s["weight"], 1)])
    return table(["week of", "sessions", "by type", "min", "TRIMP", "Z2 min", "active kcal/day",
                  "steps/day", "sleep h", "weight"], rows)


def targets_line(summary: dict, config: dict) -> str:
    parts = []
    minimums = config.get("weekly_min_sessions") or {}
    for goal, minimum in minimums.items():
        if int(minimum or 0) > 0:
            done = sum(1 for w in summary["workouts"] if goal_matches(w.get("type"), goal))
            parts.append(f"{goal} {done}/{minimum}")
    if config.get("zone2_weekly_target_min"):
        parts.append(f"Zone 2 {num(summary['z2'])}/{config['zone2_weekly_target_min']} min")
    return " · ".join(parts)


def daily_table(dates: list[dt.date], days: dict, ctx: Ctx, baseline: bool = True) -> str:
    rows = []
    for d in dates:
        r = days.get(d, {})
        onset = local_dt(r.get("sleep_start"), ctx)
        rows.append([
            day_label(d) + (" (today, partial)" if d == ctx.today else ""),
            num((r.get("sleep_duration_min") or 0) / 60, 1) if r.get("sleep_duration_min") is not None else "–",
            onset.strftime("%H:%M") if onset else "–",
            num(r.get("resting_hr")), num(r.get("hrv_sdnn_ms")), num(r.get("steps")),
            num(r.get("active_energy_kcal")),
            num((r.get("walking_running_distance_m") or 0) / 1000, 1)
            if r.get("walking_running_distance_m") is not None else "–",
            num((r.get("cycling_distance_m") or 0) / 1000, 1) if r.get("cycling_distance_m") is not None else "–",
            num(r.get("flights_climbed")), num(r.get("trimp_total")), num(r.get("weight_kg"), 1),
        ])
    if baseline:
        window = [ctx.today - dt.timedelta(days=i) for i in range(1, BASELINE_DAYS + 1)]
        base = [days.get(d, {}) for d in window]

        def med(key, scale=1.0, digits=0):
            value = median([r.get(key) for r in base])
            return num(value / scale if value is not None else None, digits)

        rows.append([f"median, prior {BASELINE_DAYS}d", med("sleep_duration_min", 60, 1), "",
                     med("resting_hr"), med("hrv_sdnn_ms"), med("steps"), med("active_energy_kcal"),
                     med("walking_running_distance_m", 1000, 1), med("cycling_distance_m", 1000, 1),
                     med("flights_climbed"), med("trimp_total"), med("weight_kg", 1, 1)])
    return table(["date", "sleep h", "onset", "RHR", "HRV", "steps", "active kcal", "walk km",
                  "bike km", "flights", "TRIMP", "weight"], rows)


def load_row(label: str, row: dict | None) -> list:
    row = row or {}
    return [label, num(row.get("ctl"), 1), num(row.get("atl"), 1), num(row.get("tsb"), 1),
            num(row.get("acwr"), 2), signed(row.get("rhr_dev")), signed(row.get("hrv_dev"))]


LOAD_HEADERS = ["", "CTL", "ATL", "TSB", "ACWR", "RHR dev", "HRV dev"]


def load_on_or_before(days: dict, day: dt.date) -> tuple[dt.date | None, dict | None]:
    candidates = [d for d, r in days.items() if d <= day and r.get("ctl") is not None]
    if not candidates:
        return None, None
    latest = max(candidates)
    return latest, days[latest]


def flags_lines(row: dict | None) -> list[str]:
    flags = (row or {}).get("flags") or []
    return [f"- {f.get('severity', 'info')}: {f.get('message', f.get('type', ''))}" for f in flags
            if isinstance(f, dict)]


def gym_content(session: dict) -> str:
    sets = [s for s in (session.get("sets") or []) if not s.get("is_warmup")]
    if sets:
        by_ex: dict = {}
        for s in sets:
            by_ex.setdefault(s.get("exercise") or "?", []).append(s)
        return "; ".join(
            f"{name} " + " ".join(
                f"{gym.set_dose_text(s)}x{gym.load_text(s.get('weight_kg'), s.get('equipment'))}"
                f"{'·uni' if s.get('is_unilateral') else ''}" for s in ex_sets)
            for name, ex_sets in by_ex.items())
    if session.get("body_parts"):
        return "body parts: " + ", ".join(session["body_parts"])
    return "quick log (no sets)"


def gym_table(sessions: list[dict], ctx: Ctx) -> str:
    rows = []
    for s in sessions:
        when = local_dt(s.get("performed_at"), ctx)
        rows.append([day_label(when.date()) if when else "?", s.get("title") or "",
                     s.get("templates") or "", gym_content(s), "yes" if s.get("workout_id") else ""])
    return table(["date", "title", "template", "content", "synced"], rows)


def item_week_counts(item_id: str, checks: list[dict], ctx: Ctx) -> tuple[list[str], list[int]]:
    """This week's check days, and counts for the CHECK_WEEKS completed weeks
    before it (oldest first)."""
    this_week, history = [], [0] * CHECK_WEEKS
    for c in checks:
        if c.get("item_id") != item_id:
            continue
        day = as_date(c.get("done_date"))
        if day is None:
            continue
        if ctx.week_start <= day <= ctx.today:
            this_week.append(day.strftime("%a"))
            continue
        weeks_back = (ctx.week_start - week_of(day)).days // 7
        if 1 <= weeks_back <= CHECK_WEEKS:
            history[CHECK_WEEKS - weeks_back] += 1
    return this_week, history


def plan_items_table(items: list[dict], injury: dict | None, data: Data, ctx: Ctx) -> str:
    checks, last = data.get("checks"), {r["item_id"]: r for r in data.get("last_checks")}
    plan_started = (injury or {}).get("plan_started_at")
    plan_week = injuries.current_plan_week(plan_started, ctx.today.isoformat()) if injury else None
    pain = [p for p in data.get("pain") if injury and p.get("injury_id") == injury["id"]]
    rows = []
    for item in items:
        targets = injuries.resolve_targets(item, plan_week, plan_started)
        days, history = item_week_counts(item["id"], checks, ctx)
        last_row = last.get(item["id"]) or {}
        starts = item.get("start_week") or 1
        target = targets.get("weekly_target")
        if plan_week is not None and starts > plan_week:
            target_text = f"starts week {starts}"
        else:
            target_text = "–" if target is None else f"{target}/wk"
            if targets.get("green_min") is not None:
                target_text += f" (green ≥{targets['green_min']}, yellow ≥{targets.get('yellow_min')})"
        later = injuries.phases_text(item, plan_started, pain, ctx.today.isoformat()) if injury else ""
        dose = injuries.plan_item_dose_text(item)
        rows.append([
            item.get("name") or "?", item.get("kind") or "", dose, target_text,
            f"{len(days)}" + (f" ({', '.join(days)})" if days else ""),
            " ".join(str(n) for n in history),
            f"{last_row.get('last_done') or 'never'} ({last_row.get('total') or 0} total)",
            later,
        ])
    return table(["item", "kind", "dose", "target now", "this week", f"prior {CHECK_WEEKS} wks",
                  "last done", "later steps / gate"], rows)


def upcoming_habit_lines(data: Data, ctx: Ctx, habits: list[dict]) -> list[str]:
    """One line per locked next version of a habit, with its unlock progress
    (ticks count across the habit's versions)."""
    lines = []
    current_by_family = {h.get("family_id") or h["id"]: h for h in habits}
    for up in data.get("upcoming_habits"):
        current = current_by_family.get(up.get("family_id"))
        rule = up.get("unlock_rule") or {}
        if isinstance(rule, str):
            rule = json.loads(rule)
        days = {str(c.get("done_date"))[:10] for c in data.get("checks")
                if current and c.get("item_id") == current["id"]}
        if rule.get("weeks") and rule.get("min_per_week"):
            done = injuries.weeks_at_minimum(days, int(rule["min_per_week"]), ctx.today.isoformat(),
                                             max_weeks=CHECK_WEEKS)
            progress = (f"unlocks after {rule['weeks']} weeks in a row at {rule['min_per_week']}+ days: "
                        f"{min(done, int(rule['weeks']))} so far"
                        + (" — ELIGIBLE, the user can start it" if done >= int(rule["weeks"]) else ""))
        else:
            progress = "no unlock rule"
        extra = f"; also: {rule['note']}" if rule.get("note") else ""
        lines.append(f"- Next version: {up.get('name')} v{up.get('version')} (`{up['id']}`), {progress}{extra}. "
                     "Its routine: `injuries.py habit-versions <id>`.")
    return lines + ([""] if lines else [])


def note_line(note: dict) -> str:
    when = format_entry_date(note)
    pain = f"pain {note['pain_level']}/10" if note.get("pain_level") is not None else "no pain score"
    context = f" [{', '.join(note['context'])}]" if note.get("context") else ""
    return f"- {when} · {pain}{context}: {excerpt(note.get('note'))}"


def is_quick_note(note: dict) -> bool:
    """A one-tap check-in ("Feeling fine", "Flare-up") rather than written text."""
    return len(" ".join((note.get("note") or "").split())) <= QUICK_NOTE_CHARS


def notes_digest(notes: list[dict], written_limit: int | None = None) -> list[str]:
    """Notes in chronological order, condensed: one-tap check-ins grouped by
    their text (count, dates, pain range), written notes quoted one per line
    (newest `written_limit` of them, when given)."""
    groups: dict = {}
    for n in notes:
        if is_quick_note(n):
            groups.setdefault(" ".join((n.get("note") or "").split()) or "(no text)", []).append(n)
    lines = []
    for text, group in groups.items():
        pains = [n["pain_level"] for n in group if n.get("pain_level") is not None]
        pain = ""
        if pains:
            pain = f", pain {min(pains)}" if min(pains) == max(pains) else f", pain {min(pains)}–{max(pains)}"
        dates = ", ".join((as_date(n.get("entry_end_date") or n.get("entry_date")) or dt.date.min).strftime("%d %b")
                          for n in group)
        lines.append(f"- check-in “{text}” ×{len(group)}{pain} ({dates})")
    written = [n for n in notes if not is_quick_note(n)]
    if written_limit is not None:
        written = written[-written_limit:] if written_limit else []
    lines += [note_line(n) for n in written]
    return lines


def format_entry_date(note: dict) -> str:
    return injuries.format_period(note.get("entry_date"), note.get("entry_end_date"), note.get("date_precision")) \
        or str(note.get("entry_date") or "?")


# --- full snapshot ------------------------------------------------------------

def header(ctx: Ctx, data: Data, title: str) -> list[str]:
    marks = (data.get("marks") or [{}])[0]
    fresh = []
    last_sync = local_dt(marks.get("last_sync"), ctx)
    if last_sync:
        fresh.append(f"last Health sync {last_sync.strftime('%a %d %b %H:%M')}")
    daily_through = as_date(marks.get("daily_through"))
    if daily_through:
        fresh.append(f"daily metrics through {day_label(daily_through)}")
    computed = local_dt(marks.get("load_computed_at"), ctx)
    if computed:
        fresh.append(f"load model computed {computed.strftime('%a %d %b %H:%M')}")
    last_workout = local_dt(marks.get("last_workout"), ctx)
    if last_workout:
        fresh.append(f"last workout {last_workout.strftime('%a %d %b %H:%M')}")
    lines = [f"# {title} — {ctx.now.strftime('%A %d %B %Y, %H:%M')} ({ctx.tz_name})", ""]
    lines.append(f"Today is day {ctx.today.weekday() + 1} of the week (weeks run Monday to Sunday).")
    if fresh:
        lines.append("Data freshness: " + " · ".join(fresh) + ".")
    if data.errors:
        lines.append(f"Some sections failed to load: {', '.join(sorted(data.errors))}. Query those tables directly.")
    return lines


def section_profile(data: Data, ctx: Ctx) -> list[str]:
    c = data.config
    lines = ["## About the user (user_config)", ""]
    if c.get("about_me"):
        lines += ["about_me:", "", "> " + "\n> ".join(c["about_me"].strip().splitlines()), ""]
    facts = []
    birth = as_date(c.get("birthdate"))
    if birth:
        age = ctx.today.year - birth.year - ((ctx.today.month, ctx.today.day) < (birth.month, birth.day))
        facts.append(f"age {age}")
    if c.get("sex"):
        facts.append(str(c["sex"]))
    if c.get("height_cm"):
        facts.append(f"{num(c['height_cm'])} cm")
    if c.get("hr_max"):
        facts.append(f"HR max {c['hr_max']}")
    if facts:
        lines.append("- " + ", ".join(facts))
    targets = []
    if c.get("weekly_min_sessions"):
        targets.append("weekly session minimums " + ", ".join(
            f"{k} {v}" for k, v in c["weekly_min_sessions"].items()))
    if c.get("zone2_weekly_target_min"):
        targets.append(f"Zone 2 {c['zone2_weekly_target_min']} min/week")
    if c.get("sleep_goal_min"):
        targets.append(f"sleep {num(c['sleep_goal_min'] / 60, 1)} h")
    if c.get("bedtime_goal_min") is not None:
        targets.append(f"bedtime {minutes_hhmm(c['bedtime_goal_min'])} (watch onset is not bedtime)")
    if c.get("protein_target_g"):
        targets.append(f"protein {c['protein_target_g']} g/day")
    if targets:
        lines.append("- Targets: " + "; ".join(targets))
    band = (data.get("zone2") or [{}])[0]
    if band.get("z2_band_low_frac") is not None:
        lines.append(
            f"- Zone 2 band ({c.get('zone2_band_mode') or 'fixed'} mode, {band.get('date')}): "
            f"{num(float(band['z2_band_low_frac']) * 100)}–{num(float(band['z2_band_high_frac']) * 100)}% "
            f"of heart-rate reserve ({band.get('z2_band_source') or 'source unknown'})")
    return lines


def section_goals(data: Data, ctx: Ctx, since: dt.datetime | None = None) -> list[str]:
    if data.missing("goals"):
        return ["## Goals", "", data.missing("goals")]
    goals = data.get("goals")
    if since is not None:
        goals = [g for g in goals
                 if (parse_ts(g.get("status_changed_at")) or dt.datetime.min.replace(tzinfo=dt.timezone.utc)) > since
                 or (parse_ts(g.get("created_at")) or dt.datetime.min.replace(tzinfo=dt.timezone.utc)) > since]
        if not goals:
            return []
        lines = ["## Goals changed since", ""]
    else:
        lines = ["## Goals (what they are aiming at; framing, not a scoreboard)", ""]
    for g in goals:
        metric = f"; card metric: {g['metric_name']}" + (f" ({g['metric_unit']})" if g.get("metric_unit") else "") \
            if g.get("metric_name") else ""
        status = "" if g.get("status") == "active" and since is None else f" [{g.get('status')}]"
        lines.append(f"- **{g.get('title')}**{status} (since {g.get('started_at') or '?'}{metric}): "
                     f"{excerpt(g.get('description'), 600)}")
    if since is None:
        lines.append("")
        lines.append("Progress values: `goals.py list`.")
    return lines


def section_body_care(data: Data, ctx: Ctx) -> list[str]:
    lines = ["## Body care: injuries, plans and habits", ""]
    missing = data.missing("injuries", "items", "checks", "notes")
    if missing:
        lines += [missing, ""]
    items = data.get("items")
    notes = data.get("notes")
    current = [i for i in data.get("injuries") if i.get("status") != "resolved"]
    if not current:
        lines.append("No open injuries.")
    for inj in current:
        plan_week = injuries.current_plan_week(inj.get("plan_started_at"), ctx.today.isoformat())
        bits = [inj.get("body_area"), f"{inj.get('status')}" + (f", {inj['severity']}" if inj.get("severity") else ""),
                f"since {inj.get('started_at')}"]
        if plan_week is not None:
            bits.append(f"plan week {plan_week} (plan start {inj.get('plan_started_at')})")
        lines += [f"### {inj.get('name')} — " + " · ".join(b for b in bits if b), ""]
        if inj.get("summary"):
            lines += [f"Summary: {' '.join(inj['summary'].split())}", ""]
        own = [n for n in notes if n.get("injury_id") == inj["id"]]
        window_start = ctx.today - dt.timedelta(days=NOTE_DAYS)
        recent = [n for n in own if (as_date(n.get("entry_end_date") or n.get("entry_date")) or ctx.today) >= window_start]
        scored = [n["pain_level"] for n in recent if n.get("pain_level") is not None]
        if recent:
            lines.append(f"Log, last {NOTE_DAYS} days: {len(recent)} entries"
                         + (f", pain max {max(scored)}/10, latest {scored[-1]}/10" if scored else "")
                         + f" (latest {RECENT_NOTES} written notes quoted):")
            lines += notes_digest(recent, RECENT_NOTES)
        else:
            lines.append(f"Log: no entries in the last {NOTE_DAYS} days.")
        own_items = [i for i in items if i.get("injury_id") == inj["id"]]
        if own_items:
            lines += ["", plan_items_table(own_items, inj, data, ctx)]
        lines.append("")
    habits = [i for i in items if i.get("injury_id") is None]
    if habits:
        named = [dict(h, name=f"{h.get('name')} (v{h['version']})") if (h.get("version") or 1) > 1 else h
                 for h in habits]
        lines += ["### Standalone habits", "", plan_items_table(named, None, data, ctx), ""]
        lines += upcoming_habit_lines(data, ctx, habits)
    resolved = [i for i in data.get("injuries") if i.get("status") == "resolved"]
    if resolved:
        lines.append("Resolved recently: " + "; ".join(
            f"{i.get('name')} (resolved {i.get('resolved_at') or '?'})" for i in resolved))
    lines.append("Full composite for one injury (every note, plan history): `injuries.py show <id>`; "
                 "ids: " + ", ".join(f"{i.get('name')} `{i['id']}`" for i in current) if current else "")
    return [line for line in lines if line]


def section_days(data: Data, ctx: Ctx, days: dict) -> list[str]:
    missing = data.missing("daily", "load")
    dates = [ctx.today - dt.timedelta(days=i) for i in range(DAY_ROWS - 1, -1, -1)]
    lines = [f"## Last {DAY_ROWS} days (sleep = the night ending that morning; onset is the watch's sleep onset)", ""]
    if missing:
        lines += [missing, ""]
    lines.append(daily_table(dates, days, ctx))
    return lines


def section_load(data: Data, ctx: Ctx, days: dict) -> list[str]:
    lines = ["## Training load model", ""]
    if data.missing("load"):
        return lines + [data.missing("load")]
    latest_day, latest = load_on_or_before(days, ctx.today)
    if latest is None or latest_day is None:
        return lines + ["No computed load in the window."]
    week_day, week_row = load_on_or_before(days, latest_day - dt.timedelta(days=7))
    month_day, month_row = load_on_or_before(days, latest_day - dt.timedelta(days=28))
    rows = [load_row(f"latest ({day_label(latest_day)})", latest)]
    if week_row and week_day:
        rows.append(load_row(f"7 days earlier ({day_label(week_day)})", week_row))
    if month_row and month_day:
        rows.append(load_row(f"28 days earlier ({day_label(month_day)})", month_row))
    lines.append(table(LOAD_HEADERS, rows))
    marks = (data.get("marks") or [{}])[0]
    if marks.get("load_since"):
        lines.append(f"\nLoad history starts {marks['load_since']}; read CTL/TSB/ACWR as provisional "
                     "right after a long gap in training.")
    flags = flags_lines(latest)
    if flags:
        lines += ["", f"Flags on {day_label(latest_day)}:"] + flags
    return lines


def section_weeks(data: Data, ctx: Ctx, days: dict) -> list[str]:
    by_week = workouts_by_week(data, ctx)
    mondays = [ctx.week_start - dt.timedelta(days=7 * i) for i in range(ROLLUP_WEEKS - 1, -1, -1)]
    summaries = [week_summary(m, by_week.get(m, []), days, ctx) for m in mondays]
    lines = [f"## Weekly rollup, last {ROLLUP_WEEKS} weeks", ""]
    missing = data.missing("workouts", "daily", "load")
    if missing:
        lines += [missing, ""]
    lines.append(f"This week so far: {targets_line(summaries[-1], data.config) or 'no weekly targets set'}. "
                 f"Last week: {targets_line(summaries[-2], data.config) or '–'}.")
    lines += ["", rollup_table(summaries, ctx)]
    return lines


def section_workouts(data: Data, ctx: Ctx) -> list[str]:
    since = ctx.today - dt.timedelta(days=RECENT_WORKOUT_DAYS - 1)
    recent = [w for w in data.get("workouts")
              if (local_dt(w.get("start_at"), ctx) or ctx.now).date() >= since]
    lines = [f"## Workouts, last {RECENT_WORKOUT_DAYS} days (ids work in alke:workout cards)", ""]
    if data.missing("workouts"):
        return lines + [data.missing("workouts")]
    if not recent:
        last = (data.get("marks") or [{}])[0].get("last_workout")
        when = local_dt(last, ctx)
        return lines + ["None." + (f" The last workout on record was {day_label(when.date())}." if when else "")]
    return lines + [table(WORKOUT_HEADERS, workout_rows(list(reversed(recent)), ctx))]


def section_gym(data: Data, ctx: Ctx) -> list[str]:
    lines = [f"## Gym logs, last {GYM_DAYS} days", ""]
    if data.missing("gym"):
        lines += [data.missing("gym")]
    elif data.get("gym"):
        lines.append(gym_table(data.get("gym"), ctx))
    else:
        lines.append("None logged.")
    runs = data.get("runs")
    if runs:
        lines += ["", "Open template runs:"]
        for r in runs:
            last = local_dt(r.get("last_session"), ctx)
            lines.append(f"- {r.get('name')} v{r.get('version') or 1} ({r.get('exercises')} exercises) · run since "
                         f"{r.get('started_at')} · {r.get('sessions_in_run')} sessions in this run · last session "
                         f"{day_label(last.date()) if last else 'never'}")
    lines.append("Templates with their exercises: `gym.py template-list`.")
    return lines


def section_markers(data: Data, ctx: Ctx, days: dict) -> list[str]:
    lines = ["## Other markers", ""]
    marks = (data.get("marks") or [{}])[0]
    for key, label, digits in (("vo2max", "VO2max", 1), ("weight", "Weight (kg)", 1), ("body_fat", "Body fat %", 1)):
        mark = marks.get(key)
        if isinstance(mark, dict) and mark.get("value") is not None:
            lines.append(f"- {label}: {num(mark['value'], digits)} on {mark.get('date')}")
    recent_w = mean([days.get(ctx.today - dt.timedelta(days=i), {}).get("weight_kg") for i in range(7)])
    earlier_w = mean([days.get(ctx.today - dt.timedelta(days=i), {}).get("weight_kg") for i in range(28, 35)])
    if recent_w is not None and earlier_w is not None:
        lines.append(f"- Weight, mean of weigh-ins: last 7 days {recent_w:.1f} kg vs 4 weeks earlier {earlier_w:.1f} kg")
    protein = data.get("protein")
    target = data.config.get("protein_target_g")
    if protein:
        week = [p for p in protein
                if (as_date(p["log_date"]) or dt.date.min) > ctx.today - dt.timedelta(days=7)]
        if week:
            avg = mean([p.get("grams") for p in week])
            lines.append(f"- Protein, last 7 days: logged on {len(week)} days, mean {num(avg)} g"
                         + (f" (target {target} g)" if target else ""))
    elif not data.missing("protein"):
        lines.append("- Protein: nothing logged in the last 14 days")
    z2 = (data.get("zone2") or [{}])[0]
    if z2.get("stage"):
        lines.append(f"- Zone 2 fitness model ({z2.get('date')}): stage {z2.get('stage')}, evidence "
                     f"{z2.get('evidence_state')}, maintenance met {z2.get('maintenance_met')}, "
                     f"confidence {num(z2.get('confidence'), 2)}")
    blood = (data.get("blood") or [{}])[0]
    if blood.get("collected_on"):
        lines.append(f"- Latest blood panel: {blood['collected_on']} ({blood.get('lab') or 'lab ?'}), "
                     f"{blood.get('markers')} markers, {blood.get('flagged')} flagged out of range. "
                     "Read the blood-panel rules in _shared.md before using any of it.")
    insights = data.get("insights")
    if insights:
        lines.append("- Insight finder, surfaced: " + "; ".join(
            f"{i.get('label')} ({i.get('status')}, partial r {num(i.get('partial_r'), 2)}, n {i.get('n')})"
            for i in insights))
        placebo = {i.get("model"): i.get("placebo_signals") for i in insights}
        noisy = [str(m) for m, s in placebo.items() if s not in (None, "0")]
        if noisy:
            lines.append(f"  Placebo drivers also passed the gates in: {', '.join(noisy)}; extra skepticism.")
    return lines


def section_handoff(data: Data, ctx: Ctx, rows: list[dict], title: str) -> list[str]:
    lines = []
    for h in rows:
        when = local_dt(h.get("created_at"), ctx)
        stamp = f"{when.strftime('%a %d %b %Y %H:%M')}, {ago_text(ctx.now - when)} ago" if when else "?"
        lines += [f"## {title} ({stamp}, {h.get('mode')} mode)", ""]
        if when and ctx.now - when > dt.timedelta(days=CATCHUP_MAX_DAYS):
            # A months-old thread is history, not the state of things: quoted in
            # full it was a fifth of the snapshot and read as current.
            lines += ["Old: treat it as history, and check anything in it against the current data and what "
                      "the user says now. Only its opening is quoted; `python3 session.py read` prints "
                      "all of it.", ""]
            if h.get("summary"):
                lines += [f"**Summary (opening):** {excerpt(h['summary'], OLD_HANDOFF_CHARS)}", ""]
            continue
        for key, label in (("summary", "Summary"), ("open_threads", "Open threads"), ("next_steps", "Next steps")):
            if h.get(key):
                lines.append(f"**{label}:** {h[key].strip()}")
                lines.append("")
    return lines


def render_full(ctx: Ctx, data: Data) -> str:
    days = daily_by_date(data)
    parts = [
        header(ctx, data, "Snapshot"),
        ["", "A summary of the live database at the time above. Use it as your starting picture and query "
             "for anything it does not cover or that you want to check in detail."],
        section_profile(data, ctx),
        section_goals(data, ctx),
        section_body_care(data, ctx),
        section_days(data, ctx, days),
        section_load(data, ctx, days),
        section_weeks(data, ctx, days),
        section_workouts(data, ctx),
        section_gym(data, ctx),
        section_markers(data, ctx, days),
        section_handoff(data, ctx, data.get("handoffs"), "Last session handoff")
        or ["## Last session handoff", "", data.missing("handoffs") or "None recorded."],
    ]
    return "\n\n".join("\n".join(p).strip() for p in parts if p).strip() + "\n"


# --- catch-up -----------------------------------------------------------------

def render_catchup(ctx: Ctx, data: Data, since: dt.datetime) -> str:
    since_local = since.astimezone(ctx.tz)
    since_day = since_local.date()
    days = daily_by_date(data)
    parts = [header(ctx, data, "Catch-up")]
    parts.append(["", f"The previous message in this conversation was {since_local.strftime('%A %d %B, %H:%M')} — "
                      f"{ago_text(ctx.now - since_local)} ago. Below is what the database recorded since then; "
                      "anything else, query as usual."])

    new_workouts = [w for w in data.get("workouts") if (parse_ts(w.get("start_at")) or since) > since]
    block = ["## Workouts since", ""]
    if data.missing("workouts"):
        block.append(data.missing("workouts"))
    elif new_workouts:
        block.append(table(WORKOUT_HEADERS, workout_rows(new_workouts, ctx)))
    else:
        block.append("None.")
    parts.append(block)

    span = (ctx.today - since_day).days + 1
    first = max(since_day, ctx.today - dt.timedelta(days=CATCHUP_DAY_ROWS - 1))
    dates = [first + dt.timedelta(days=i) for i in range((ctx.today - first).days + 1)]
    note = "" if span <= CATCHUP_DAY_ROWS else f" (last {CATCHUP_DAY_ROWS} of {span} days)"
    parts.append([f"## Days since{note}", "", data.missing("daily") or daily_table(dates, days, ctx)])

    then_day, then_row = load_on_or_before(days, since_day)
    now_day, now_row = load_on_or_before(days, ctx.today)
    if now_row and now_day:
        rows = [load_row(f"latest ({day_label(now_day)})", now_row)]
        if then_row and then_day and then_day != now_day:
            rows.append(load_row(f"at the previous message ({day_label(then_day)})", then_row))
        block = ["## Training load", "", table(LOAD_HEADERS, rows)]
        flags = flags_lines(now_row)
        if flags and now_day:
            block += ["", f"Flags on {day_label(now_day)}:"] + flags
        parts.append(block)

    by_week = workouts_by_week(data, ctx)
    crossed = []
    monday = week_of(since_day)
    while monday < ctx.week_start:
        crossed.append(monday)
        monday += dt.timedelta(days=7)
    if crossed:
        summaries = [week_summary(m, by_week.get(m, []), days, ctx) for m in crossed + [ctx.week_start]]
        prior = [week_summary(crossed[0] - dt.timedelta(days=7 * i), by_week.get(crossed[0] - dt.timedelta(days=7 * i), []),
                              days, ctx) for i in range(4, 0, -1)]
        block = ["## Weeks completed since (with the 4 weeks before, for comparison)", ""]
        for s in summaries[:-1]:
            block.append(f"- Week of {s['monday'].strftime('%d %b')}: {targets_line(s, data.config) or 'no targets set'}")
        block.append(f"- This week so far: {targets_line(summaries[-1], data.config) or '–'}")
        block += ["", rollup_table(prior + summaries, ctx)]
        parts.append(block)
    else:
        parts.append([f"This week so far: {targets_line(week_summary(ctx.week_start, by_week.get(ctx.week_start, []), days, ctx), data.config) or 'no weekly targets set'}."])

    parts.append(catchup_body_care(data, ctx, since))

    # created_at too: a session logged after the last message can carry an
    # earlier performed_at (a back-filled day).
    gym_new = [s for s in data.get("gym")
               if any((parse_ts(s.get(k)) or since) > since for k in ("performed_at", "created_at"))]
    if gym_new:
        parts.append(["## Gym logs since", "", gym_table(gym_new, ctx)])

    goals = section_goals(data, ctx, since)
    if goals:
        parts.append(goals)
    handoffs = data.get("handoffs")
    if handoffs:
        parts.append(section_handoff(data, ctx, list(reversed(handoffs)), "Handoff written since"))
    return "\n\n".join("\n".join(p).strip() for p in parts if p).strip() + "\n"


def catchup_body_care(data: Data, ctx: Ctx, since: dt.datetime) -> list[str]:
    lines = ["## Body care since", ""]
    missing = data.missing("injuries", "notes", "checks", "items")
    if missing:
        lines += [missing, ""]
    since_day = since.astimezone(ctx.tz).date()
    changed = [i for i in data.get("injuries") if (parse_ts(i.get("updated_at")) or since) > since]
    for inj in changed:
        lines.append(f"- Injury record updated: {inj.get('name')} — now {inj.get('status')}"
                     + (f", {inj['severity']}" if inj.get("severity") else ""))
    new_notes = [n for n in data.get("notes")
                 if (parse_ts(n.get("noted_at")) or since) > since
                 or (as_date(n.get("entry_end_date") or n.get("entry_date")) or since_day) > since_day]
    if new_notes:
        lines.append("New log entries:")
        by_injury: dict = {}
        for n in new_notes:
            by_injury.setdefault(n.get("injury") or "?", []).append(n)
        for name, group in by_injury.items():
            lines.append(f"- {name}:")
            lines += ["  " + line for line in notes_digest(group)]
    items = {i["id"]: i for i in data.get("items")}
    done: dict = {}
    for c in data.get("checks"):
        day = as_date(c.get("done_date"))
        created = parse_ts(c.get("created_at"))
        if (day and day > since_day) or (created and created > since):
            done.setdefault(c["item_id"], []).append(day.strftime("%a %d") if day else "?")
    if done:
        lines.append("Plan items and habits done: " + "; ".join(
            f"{items.get(k, {}).get('name', '?')} ({', '.join(v)})" for k, v in done.items()))
    new_items = [i for i in data.get("items") if (parse_ts(i.get("updated_at")) or since) > since]
    if new_items:
        lines.append("Plan items added or edited: " + ", ".join(i.get("name") or "?" for i in new_items))
    if len(lines) == 2 or (missing and len(lines) == 4):
        lines.append("Nothing new.")
    lines.append("Current plan status for any injury: `injuries.py show <id>`; habits: `injuries.py habits`.")
    return lines


# --- entry point ----------------------------------------------------------------

def load_config(runner=db.fetch_rows) -> dict:
    rows = runner("SELECT * FROM user_config ORDER BY id LIMIT 1")
    return rows[0] if rows else {}


def make_ctx(config: dict, now: dt.datetime | None = None) -> Ctx:
    tz_name = config.get("timezone") or "UTC"
    try:
        tz = zoneinfo.ZoneInfo(tz_name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        tz_name, tz = "UTC", dt.timezone.utc
    now = now or dt.datetime.now(dt.timezone.utc)
    return Ctx(now=now.astimezone(tz), tz=tz, tz_name=tz_name)


def build(since: dt.datetime | None = None, now: dt.datetime | None = None, runner=db.fetch_rows) -> str:
    config = load_config(runner)
    ctx = make_ctx(config, now)
    if since is not None and (ctx.now - since) > dt.timedelta(days=CATCHUP_MAX_DAYS):
        intro = (f"The previous message in this conversation was {ago_text(ctx.now - since)} ago, so this is a "
                 "full refresh rather than a list of changes.\n\n")
        since = None
    else:
        intro = ""
    if since is None:
        window = ctx.week_start - dt.timedelta(days=7 * (ROLLUP_WEEKS - 1))
        window = min(window, ctx.today - dt.timedelta(days=BASELINE_DAYS + DAY_ROWS))
        return intro + render_full(ctx, fetch(ctx, config, window, runner=runner))
    since_day = since.astimezone(ctx.tz).date()
    window = min(week_of(since_day) - dt.timedelta(days=7 * 4), ctx.today - dt.timedelta(days=BASELINE_DAYS + 1))
    return render_catchup(ctx, fetch(ctx, config, window, since, runner=runner), since)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--since", help="ISO8601 instant: print a catch-up of what changed since then")
    args = parser.parse_args(argv)
    since = None
    if args.since:
        try:
            since = parse_ts(args.since)
        except ValueError:
            print(f"snapshot.py: --since is not an ISO8601 timestamp: {args.since}", file=sys.stderr)
            return 2
    try:
        sys.stdout.write(build(since))
    except db.QueryError as e:
        print(f"snapshot.py: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
