#!/usr/bin/env python3
"""Write helper for the injury log — the chat agent maintains injuries with this.

`db.py` is read-only (SELECT via RPC); this is the write path, hitting the
PostgREST REST API directly with the service key. Table names are hardcoded
(injuries, injury_notes, recovery_plan_items, plan_item_checks). Stdlib only;
credentials come from ./.env when present, else the process environment (same
resolution as db.py).

Subcommands:
  list                                     list all injuries as a markdown table
  show       <injury_id>                   show one injury, notes, and phase-aware plan
  add        --name ... [options]          create an injury, prints its id
  update     <id> [options]                patch an injury (only given fields)
  note       <injury_id> --note ... [opts] append a dated (or spanned) progress note
  note-update <note_id> --note ...         replace an existing progress note's text
  note-remove <note_id>                    hard-delete an existing progress note
  notes      <injury_id>                   list an injury's notes, newest first
  plan-list  <injury_id>                   list an injury's recovery plan items
  plan-apply <injury_id> --file plan.json  validate and idempotently apply a complete plan
  plan-add   <injury_id> --name ... [opts] create a recovery plan item, prints its id
  plan-update <item_id> [options]          patch a recovery plan item (only given fields)
  plan-remove <item_id>                    hard-delete a recovery plan item (cascades checks)
  check      <item_id> [--date ..]         mark a plan item done for a day (source=chat; default today)
  uncheck    <item_id> [--date ..]         remove that day's check (default today)
  habits                                   list standalone habits (no injury) with this week's days
  habit-add  --name .. --target 1-7 [--note] create a standalone habit, prints its id
  habit-update <item_id> [options]         patch a standalone habit (name, target, note, active)
  stretch-list [--query ..] [--kind ..]    the stretch/mobility catalog: the names the app draws a figure for
"""

from __future__ import annotations

import argparse
import datetime
import http.client
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import unicodedata
import urllib.request
import zoneinfo

REQUIRED_KEYS = ("SUPABASE_URL", "SUPABASE_SERVICE_KEY")

# See gym.py for the full rationale (agent_log #25). Short version: PostgREST
# chunked responses abort mid-read as http.client.IncompleteRead, which is a
# dead connection rather than a server error, so nothing in the HTTPError path
# catches it and the agent gets a traceback where rows should be.
#
# Retries are GET-only on purpose: a POST/PATCH whose response truncated may
# already have been applied server-side, and replaying it would duplicate a
# note or double-check a plan item. Writes surface the error instead.
RETRY_ATTEMPTS = 3
RETRY_BACKOFF_S = 0.5
# json.JSONDecodeError belongs here for the same reason: a body that arrives
# truncated but with a clean connection close fails at the parse, not the read.
TRANSIENT_ERRORS = (http.client.HTTPException, urllib.error.URLError, OSError,
                    json.JSONDecodeError)
VALID_CONTEXTS = ("during_workout", "post_workout", "at_rest", "on_waking")
VALID_PLAN_KINDS = ("exercise", "activity", "habit", "constraint")
VALID_PRECISIONS = ("day", "month", "year")
# Keep in sync with gym.py's BODY_PARTS — both must match the
# exercises.body_part check constraint (see
# supabase/migrations/20260713010000_gym_exercise_catalog.sql). Duplicated
# rather than imported: injuries.py and gym.py are independent CLI entry
# points with their own argparse/main, and importing one write-helper module
# from the other for a single tuple isn't worth the coupling.
BODY_PARTS = ("chest", "back", "shoulders", "arms", "legs", "core", "full body")


def positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("expected a positive integer") from error
    if parsed <= 0:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return parsed


def parse_ymd(value: str, label: str) -> str:
    """Accept a YYYY-MM-DD date or exit; returns it unchanged for chaining."""
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        sys.exit(f"invalid {label} {value!r} — expected YYYY-MM-DD")
    return value


def format_period(start: str | None, end: str | None, precision: str | None) -> str:
    """Render a note's when only as precisely as it is known: a year, a month,
    a day, or a "start → end" span."""
    precision = precision or "day"

    def fmt(value: str | None) -> str:
        if not value:
            return ""
        text = value[:10]
        if precision == "year":
            return text[:4]
        if precision == "month":
            return text[:7]
        return text

    a, b = fmt(start), fmt(end)
    return f"{a} → {b}" if b and b != a else a


def current_plan_week(plan_started_at: str | None, today: str) -> int | None:
    """Return the 1-based cumulative plan week, 0 before start, or None for legacy plans."""
    if not plan_started_at:
        return None
    start = datetime.date.fromisoformat(plan_started_at[:10])
    current = datetime.date.fromisoformat(today[:10])
    elapsed = (current - start).days
    return 0 if elapsed < 0 else elapsed // 7 + 1


def user_today() -> str:
    rows = _request("GET", "user_config", params={"id": "eq.1", "select": "timezone"})
    timezone_name = rows[0].get("timezone") if rows else None
    timezone = zoneinfo.ZoneInfo(timezone_name) if timezone_name else datetime.timezone.utc
    return datetime.datetime.now(timezone).date().isoformat()


def load_env() -> dict:
    env = {}
    env_path = pathlib.Path(__file__).parent / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                env[key.strip()] = value.strip()
    if not all(env.get(k) for k in REQUIRED_KEYS):
        for key in REQUIRED_KEYS:
            if os.environ.get(key):
                env[key] = os.environ[key]
    if not all(env.get(k) for k in REQUIRED_KEYS):
        sys.exit(
            "missing SUPABASE_URL/SUPABASE_SERVICE_KEY — set chatctx/.env "
            "(copy .env.example and fill in credentials) or export them in the environment"
        )
    return env


def _request(method: str, path: str, *, params: dict | None = None, body: dict | None = None,
             prefer: str | None = None, on_conflict: str | None = None) -> list[dict]:
    env = load_env()
    url = f"{env['SUPABASE_URL']}/rest/v1/{path}"
    all_params = dict(params or {})
    if on_conflict:
        all_params["on_conflict"] = on_conflict
    if all_params:
        url += "?" + urllib.parse.urlencode(all_params)
    key = env["SUPABASE_SERVICE_KEY"]
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    data = json.dumps(body).encode() if body is not None else None
    attempts = RETRY_ATTEMPTS if method == "GET" else 1
    for attempt in range(1, attempts + 1):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
            return json.loads(raw) if raw else []
        except urllib.error.HTTPError as e:
            # A real HTTP status: deterministic, so report it rather than retry.
            detail = e.read().decode()
            try:
                detail = json.loads(detail).get("message", detail)
            except json.JSONDecodeError:
                pass
            sys.exit(f"request failed ({e.code}): {detail}")
        except TRANSIENT_ERRORS as e:
            if attempt == attempts:
                sys.exit(f"request failed after {attempt} attempt(s): {type(e).__name__}: {e}")
            time.sleep(RETRY_BACKOFF_S * 2 ** (attempt - 1))
    raise AssertionError("unreachable")  # the loop returns or sys.exits


def cmd_list(_args) -> None:
    today = user_today()
    rows = _request("GET", "injuries", params={
        "select": "id,name,body_area,status,severity,started_at,plan_started_at",
        "order": "status,updated_at.desc",
    })
    if not rows:
        print("_no injuries logged_")
    else:
        print("| id | name | area | status | severity | started | plan start | current plan week |")
        print("| --- | --- | --- | --- | --- | --- | --- | --- |")
        for r in rows:
            plan_week = current_plan_week(r.get("plan_started_at"), today)
            print(f"| {r['id']} | {r.get('name') or ''} | {r.get('body_area') or ''} | "
                  f"{r.get('status') or ''} | {r.get('severity') or ''} | {r.get('started_at') or ''} | "
                  f"{r.get('plan_started_at') or ''} | {'' if plan_week is None else plan_week} |")
    # Standalone habits share this tab in the app; point at them so a broad
    # read of the user's frame does not miss them.
    habits = _request("GET", "recovery_plan_items", params={
        "injury_id": "is.null", "active": "is.true", "select": "name", "order": "created_at",
    })
    if habits:
        names = ", ".join(h.get("name") or "" for h in habits)
        print(f"\nActive standalone habits ({len(habits)}): {names} · details: `injuries.py habits`")


def cmd_add(args) -> None:
    body = {"name": args.name}
    for field, value in (
        ("body_area", args.body_area), ("status", args.status), ("severity", args.severity),
        ("started_at", args.started), ("summary", args.summary), ("recovery_plan", args.recovery_plan),
    ):
        if value is not None:
            body[field] = value
    rows = _request("POST", "injuries", body=body, prefer="return=representation")
    print(f"created injury {rows[0]['id']}")


def cmd_update(args) -> None:
    body = {"updated_at": "now()"}
    for field, value in (
        ("name", args.name), ("body_area", args.body_area), ("status", args.status),
        ("severity", args.severity), ("started_at", args.started), ("resolved_at", args.resolved),
        ("plan_started_at", args.plan_started), ("summary", args.summary),
        ("recovery_plan", args.recovery_plan),
    ):
        if value is not None:
            body[field] = value
    _request("PATCH", "injuries", params={"id": f"eq.{args.id}"}, body=body, prefer="return=minimal")
    print(f"updated injury {args.id}")


def cmd_note(args) -> None:
    body = {"injury_id": args.injury_id, "note": args.note, "source": args.source}
    if args.pain is not None:
        body["pain_level"] = args.pain

    start = parse_ymd(args.date, "--date") if args.date is not None else None
    end = parse_ymd(args.until, "--until") if args.until is not None else None
    if end is not None:
        # A span needs a known start to be coherent and orderable; default it to
        # today when only an end was given.
        if start is None:
            start = user_today()
        if end < start:
            sys.exit(f"invalid --until {end!r} — must be on or after the start ({start})")
        body["entry_end_date"] = end
    if start is not None:
        body["entry_date"] = start
    if args.precision is not None:
        body["date_precision"] = args.precision

    if args.context is not None:
        tags = [t.strip() for t in args.context.split(",") if t.strip()]
        invalid = [t for t in tags if t not in VALID_CONTEXTS]
        if invalid:
            sys.exit(f"invalid --context value(s): {', '.join(invalid)} — valid: {', '.join(VALID_CONTEXTS)}")
        body["context"] = tags
    if args.workout is not None:
        body["workout_id"] = args.workout
    rows = _request("POST", "injury_notes", body=body, prefer="return=representation")
    if not rows:
        sys.exit(f"note creation failed for injury {args.injury_id}: no row returned")
    span = f" ({start} → {end})" if end is not None else ""
    print(f"logged note {rows[0]['id']} on injury {args.injury_id}{span}")


def cmd_note_update(args) -> None:
    rows = _request(
        "PATCH",
        "injury_notes",
        params={"id": f"eq.{args.note_id}"},
        body={"note": args.note},
        prefer="return=representation",
    )
    if not rows:
        sys.exit(f"note {args.note_id} not found")
    print(f"updated note {args.note_id}")


def cmd_note_remove(args) -> None:
    rows = _request(
        "DELETE",
        "injury_notes",
        params={"id": f"eq.{args.note_id}"},
        prefer="return=representation",
    )
    if not rows:
        sys.exit(f"note {args.note_id} not found")
    print(f"removed note {args.note_id}")


def cmd_notes(args) -> None:
    rows = _request("GET", "injury_notes", params={
        "injury_id": f"eq.{args.injury_id}",
        "select": "id,entry_date,entry_end_date,date_precision,source,pain_level,note",
        "order": "entry_date.desc,noted_at.desc",
    })
    if not rows:
        print("_no notes_")
        return
    print("| id | when | source | pain | note |")
    print("| --- | --- | --- | --- | --- |")
    for r in rows:
        pain = "" if r.get("pain_level") is None else r["pain_level"]
        note = (r.get("note") or "").replace("|", "\\|").replace("\n", " ")
        when = format_period(r.get("entry_date"), r.get("entry_end_date"), r.get("date_precision"))
        print(f"| {r.get('id') or ''} | {when} | {r.get('source') or ''} | {pain} | {note} |")


def cmd_show(args) -> None:
    """Print the complete context for one injury in a single agent-friendly call."""
    injury_rows = _request("GET", "injuries", params={
        "id": f"eq.{args.injury_id}",
        "select": "id,name,body_area,status,severity,started_at,plan_started_at,summary,recovery_plan",
        "limit": "1",
    })
    if not injury_rows:
        sys.exit(f"injury {args.injury_id} not found")
    injury = injury_rows[0]
    today = user_today()
    plan_week = current_plan_week(injury.get("plan_started_at"), today)
    notes = _request("GET", "injury_notes", params={
        "injury_id": f"eq.{args.injury_id}",
        "select": "id,entry_date,entry_end_date,date_precision,source,pain_level,note",
        "order": "entry_date.desc,noted_at.desc",
    })
    items = _request("GET", "recovery_plan_items", params={
        "injury_id": f"eq.{args.injury_id}",
        "select": "id,name,kind,start_week,weekly_target,green_min,yellow_min,phases,target_sets,target_reps,steps,note,active,exercise:exercises(name)",
        "order": "active.desc,start_week,kind,name",
    })

    print(f"# {injury.get('name') or 'Unnamed injury'}")
    print(f"id: {injury['id']}")
    print(f"area: {injury.get('body_area') or 'not set'} · status: {injury.get('status') or 'not set'} "
          f"· severity: {injury.get('severity') or 'not set'}")
    print(f"injury start: {injury.get('started_at') or 'not set'} · plan start: "
          f"{injury.get('plan_started_at') or 'not set'} · current plan week: "
          f"{plan_week if plan_week is not None else 'legacy'}")
    print(f"\n## Summary\n{injury.get('summary') or '_not set_'}")
    print(f"\n## Plan approach\n{injury.get('recovery_plan') or '_not set_'}")

    print("\n## Notes")
    if not notes:
        print("_no notes_")
    else:
        print("| id | when | source | pain | note |")
        print("| --- | --- | --- | --- | --- |")
        for row in notes:
            pain = "" if row.get("pain_level") is None else row["pain_level"]
            note = (row.get("note") or "").replace("|", "\\|").replace("\n", " ")
            when = format_period(row.get("entry_date"), row.get("entry_end_date"), row.get("date_precision"))
            print(f"| {row.get('id') or ''} | {when} | {row.get('source') or ''} | {pain} | {note} |")

    print("\n## Recovery plan items")
    if not items:
        print("_no recovery plan items_")
        return
    print("| id | name | kind | starts | phase | weekly target | thresholds | later phases | dose / steps | note | active |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for row in items:
        starts = row.get("start_week") or 1
        phase = "future" if plan_week is not None and starts > plan_week else "accountable"
        # Targets shown are the ones in force THIS week, not the item's
        # week-1 values — a ramped item is judged by the phase it is in.
        current = resolve_targets(row, plan_week, injury.get("plan_started_at"))
        target = "" if current["weekly_target"] is None else current["weekly_target"]
        yellow = "" if current["yellow_min"] is None else current["yellow_min"]
        green = "" if current["green_min"] is None else current["green_min"]
        exercise = (row.get("exercise") or {}).get("name")
        dose = plan_item_dose_text(row)
        if exercise:
            dose = f"{exercise}: {dose or '?'}"
        dose = dose.replace("|", "\\|").replace("\n", " ")
        note = (row.get("note") or "").replace("|", "\\|").replace("\n", " ")
        schedule = phases_text(row, injury.get("plan_started_at"), notes, today)
        print(f"| {row['id']} | {row.get('name') or ''} | {row.get('kind') or ''} | week {starts} | "
              f"{phase} | {target} | {yellow}-{green} | {schedule} | {dose} | {note} | "
              f"{row.get('active')} |")


def resolve_exercise(name: str, *, create: bool = False, body_part: str | None = None) -> dict:
    """Resolve an exercise name (case-insensitive, matches aliases too) to its
    catalog row. Exits with candidates on no/ambiguous match unless
    create=True, in which case an unknown name becomes a new source='user'
    catalog row instead of aborting — mirrors gym.py's resolve_exercise
    exactly, so a recovery-plan item's exercise link behaves identically to a
    Gym-logged one. create defaults False: a typo must not silently spawn a
    catalog row, so callers that accept a plan document's opt-in "create"
    field are the only ones that should pass create=True."""
    key = name.strip().lower()
    rows = _request("GET", "exercises", params={
        "name_key": f"eq.{key}", "select": "id,name", "limit": "1",
    })
    if not rows:
        rows = _request("GET", "exercises", params={
            "aliases": f"cs.{{{key}}}", "select": "id,name", "limit": "2",
        })
    if len(rows) == 1:
        return rows[0]
    if create:
        if body_part is not None and body_part not in BODY_PARTS:
            sys.exit(f"invalid body_part {body_part!r} — valid: {', '.join(BODY_PARTS)}")
        created = _request("POST", "exercises",
                           body={"name": name.strip(), "body_part": body_part, "source": "user"},
                           prefer="return=representation")
        return created[0]
    near = _request("GET", "exercises", params={
        "name": f"ilike.*{name.strip()}*", "select": "name", "limit": "6",
    })
    hint = ", ".join(r["name"] for r in near) if near else "none"
    sys.exit(
        f"no exact exercise match for {name!r} (near matches: {hint}) — "
        'use the exact catalog name, or add "create": true (with an optional body_part) '
        "to make a new custom exercise"
    )


def parse_threshold(value: str, label: str) -> int | None:
    """--green-min/--yellow-min value: 1-14, or 'none' to clear."""
    if value == "none":
        return None
    try:
        n = int(value)
    except ValueError:
        n = -1
    if not 1 <= n <= 14:
        sys.exit(f"invalid --{label} {value!r} — must be 1-14 or 'none'")
    return n


def parse_optional_count(value: str, label: str, maximum: int) -> int | None:
    if value == "none":
        return None
    try:
        number = int(value)
    except ValueError:
        number = -1
    if not 1 <= number <= maximum:
        sys.exit(f"invalid --{label} {value!r} — must be 1-{maximum} or 'none'")
    return number


MAX_PHASES = 8


def phase_effective_week(phase: dict, plan_started_at: str | None) -> int | None:
    """The plan week a phase step comes into force, or None while it has not.
    Calendar steps carry their own from_week; a gated step has no week until
    applied_on is stamped, and then starts in the week containing that date."""
    if phase.get("gate") is not None:
        applied_on = phase.get("applied_on")
        if not applied_on or not plan_started_at:
            return None
        return current_plan_week(plan_started_at, applied_on)
    return phase.get("from_week")


def resolve_targets(row: dict, plan_week: int | None, plan_started_at: str | None = None) -> dict:
    """The dose in force for `plan_week`. The scalar columns cover the item from
    its start_week; each phase overrides them once it starts — calendar phases
    from their from_week, gated phases from the week they were applied_on — and
    the LAST phase that has started wins (array order breaks ties). A pending
    gate never changes targets. Mirrors resolveItemTargets() in the app's
    lib/injuryStats.ts — keep the two in step."""
    active = {field: row.get(field) for field in ("weekly_target", "green_min", "yellow_min")}
    phases = row.get("phases") or []
    if plan_week is None or not phases:
        return active
    started = []
    for index, phase in enumerate(phases):
        week = phase_effective_week(phase, plan_started_at)
        if week is not None and week <= plan_week:
            started.append((week, index, phase))
    if started:
        phase = sorted(started)[-1][2]
        active = {field: phase.get(field) for field in ("weekly_target", "green_min", "yellow_min")}
    return active


def gate_status(phase: dict, pain_entries: list[dict], today: str,
                plan_started_at: str | None) -> dict | None:
    """Live status of a gated phase against the injury log. The clean-day clock
    counts from the day after the last entry whose pain exceeds the gate (spans
    count at their END date); with no exceeding entry ever, from the plan
    start. Eligibility says the CLOCK is satisfied — the judgment half of the
    trigger (gate['condition']) still needs a human or agent call. Mirrors
    phaseGateStatus() in the app's lib/injuryStats.ts — keep the two in step."""
    gate = phase.get("gate")
    if not gate:
        return None
    exceed = []
    for entry in pain_entries:
        if entry.get("pain_level") is None or entry["pain_level"] <= gate["max_pain"]:
            continue
        when = entry.get("entry_end_date") or entry.get("entry_date")
        if when:
            exceed.append(when[:10])
    applied_on = phase.get("applied_on")
    if applied_on:
        after = [d for d in exceed if d > applied_on]
        return {"state": "applied", "applied_on": applied_on,
                "flare_after": max(after) if after else None,
                "clean_days": None, "clear_days": gate["clear_days"], "eligible_on": None}
    if exceed:
        clock_start = (datetime.date.fromisoformat(max(exceed)) + datetime.timedelta(days=1)).isoformat()
    elif plan_started_at:
        clock_start = plan_started_at[:10]
    else:
        return {"state": "pending", "applied_on": None, "flare_after": None,
                "clean_days": None, "clear_days": gate["clear_days"], "eligible_on": None}
    clean_days = max(0, (datetime.date.fromisoformat(today[:10])
                         - datetime.date.fromisoformat(clock_start)).days + 1)
    eligible_on = (datetime.date.fromisoformat(clock_start)
                   + datetime.timedelta(days=gate["clear_days"] - 1)).isoformat()
    return {"state": "eligible" if clean_days >= gate["clear_days"] else "pending",
            "applied_on": None, "flare_after": None, "clean_days": clean_days,
            "clear_days": gate["clear_days"], "eligible_on": eligible_on}


def gate_status_text(status: dict | None) -> str:
    if status is None:
        return ""
    if status["state"] == "applied":
        text = f"applied {status['applied_on']}"
        if status["flare_after"]:
            text += f", FLARE {status['flare_after']} after step-down — review"
        return text
    if status["state"] == "eligible":
        return f"ELIGIBLE since {status['eligible_on']} — verify the judgment condition, then plan-advance"
    if status["clean_days"] is None:
        return "pending, no clock (no plan start date)"
    return f"clean {status['clean_days']}/{status['clear_days']}d, eligible {status['eligible_on']}"


def phases_text(row: dict, plan_started_at: str | None = None,
                pain_entries: list[dict] | None = None, today: str | None = None) -> str:
    """"w2: 7 (4-6)" per later step — the ramp, readable at a glance. A gated
    step shows its trigger and, when the injury log is provided, its live
    clock: "gate <=1/10 x14d -> 3 (1-2) [clean 8/14d, eligible <date>]"."""
    phases = row.get("phases") or []
    if not phases:
        return ""
    calendar = [p for p in phases if p.get("gate") is None]
    gated = [p for p in phases if p.get("gate") is not None]
    parts = [
        f"w{p.get('from_week')}: {p.get('weekly_target')} ({p.get('yellow_min')}-{p.get('green_min')})"
        for p in sorted(calendar, key=lambda p: p.get("from_week", 0))
    ]
    for p in gated:
        gate = p["gate"]
        text = (f"gate <={gate['max_pain']}/10 x{gate['clear_days']}d -> "
                f"{p.get('weekly_target')} ({p.get('yellow_min')}-{p.get('green_min')})")
        status = gate_status(p, pain_entries, today, plan_started_at) if pain_entries is not None and today else None
        if status:
            text += f" [{gate_status_text(status)}]"
        elif p.get("applied_on"):
            text += f" [applied {p['applied_on']}]"
        parts.append(text)
    return "; ".join(parts)


def _measure_text(value) -> str:
    """Drop a trailing .0 so 45.0 seconds prints as "45 sec"."""
    return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)


def step_dose_text(step: dict) -> str:
    """One step's prescription: "3 × 45 sec", "2 × 20 m", "10 reps / side"."""
    if step.get("duration_seconds") is not None:
        measure = f"{_measure_text(step['duration_seconds'])} sec"
    elif step.get("distance_m") is not None:
        measure = f"{_measure_text(step['distance_m'])} m"
    elif step.get("reps") is not None:
        measure = f"{step['reps']} reps"
    else:
        measure = "as directed"
    if step.get("sets") is not None:
        measure = f"{step['sets']} × {measure}"
    if step.get("per_side"):
        measure += " / side"
    return measure


def plan_item_dose_text(row: dict) -> str:
    """The prescription for one plan item, in the measure it was actually given.

    `recovery_plan_items` has no duration column, so a timed or measured dose
    lives in a structured `steps` entry and `target_reps` is left holding a
    placeholder 1. Printing the columns raw therefore rendered a 3 × 45-second
    wall sit as "3x1" — a real 45-second hold surfaced as a single rep, which is
    precisely the misreading `_shared.md` forbids when logging holds
    (agent_log #26). The steps carry the truth, so they are read first.

    A single step IS the item's dose. A multi-step routine has no one dose, so
    every movement is named rather than collapsed into a number that would be
    wrong for all of them.
    """
    steps = row.get("steps") or []
    if len(steps) == 1:
        step = dict(steps[0])
        # The item's set count stands in when the step itself omits one.
        if step.get("sets") is None and row.get("target_sets") is not None:
            step["sets"] = row["target_sets"]
        return step_dose_text(step)
    if steps:
        return "; ".join(
            f"{s.get('name') or '?'} {step_dose_text(s)}" for s in steps
        )
    sets, reps = row.get("target_sets"), row.get("target_reps")
    if sets is not None and reps is not None:
        return f"{sets}x{reps}"
    if sets is not None:
        return f"{sets} sets"
    if reps is not None:
        return f"{reps} reps"
    return ""


def validate_gate(raw: object, where: str) -> dict:
    """Validate one phase's symptom gate. The gate holds the measurable half of
    an agreed trigger ("two clean weeks below 1/10"); the judgment half lives in
    `condition` as prose and is deliberately not machine-evaluated."""
    if not isinstance(raw, dict):
        sys.exit(f"invalid plan: {where}.gate must be an object")
    if raw.get("kind") != "pain_clear":
        sys.exit(f"invalid plan: {where}.gate.kind must be 'pain_clear'")
    max_pain = raw.get("max_pain")
    if isinstance(max_pain, bool) or not isinstance(max_pain, int) or not 0 <= max_pain <= 10:
        sys.exit(f"invalid plan: {where}.gate.max_pain must be an integer 0-10")
    clear_days = raw.get("clear_days")
    if isinstance(clear_days, bool) or not isinstance(clear_days, int) or not 1 <= clear_days <= 365:
        sys.exit(f"invalid plan: {where}.gate.clear_days must be an integer 1-365")
    note_id = raw.get("note_id")
    if note_id is not None and (isinstance(note_id, bool) or not isinstance(note_id, int) or note_id < 1):
        sys.exit(f"invalid plan: {where}.gate.note_id must be a positive integer or null")
    condition = raw.get("condition")
    if condition is not None and (not isinstance(condition, str) or not condition.strip() or len(condition) > 300):
        sys.exit(f"invalid plan: {where}.gate.condition must be a non-empty string up to 300 chars, or null")
    return {"kind": "pain_clear", "max_pain": max_pain, "clear_days": clear_days,
            "note_id": note_id, "condition": condition.strip() if condition else None}


def validate_phases(phases: object, start_week: int, at: str) -> list[dict] | None:
    """Validate an item's frequency SCHEDULE — the later dose steps.

    Clinicians ramp rehab ("3x in week 1, then daily"), and a single
    weekly_target cannot say that. Each phase overrides the item's scalar
    targets once it starts; the scalars cover `start_week` until the first
    phase begins. None/[] means a flat prescription.

    A step starts either on a calendar week (`from_week`) or on a symptom
    `gate` — exactly one of the two. A gated step additionally carries
    `applied_on` (null until someone explicitly applies the step-down; the
    clean-day clock alone never changes a dose, because agreed gates include
    judgment clauses no query can evaluate).

    Every phase carries a COMPLETE threshold set on purpose: a ramp changes what
    counts as an acceptable dose, so inheriting green_min/yellow_min from the
    previous phase would silently keep grading week 2 by week 1's standard.
    """
    if phases is None:
        return None
    if not isinstance(phases, list):
        sys.exit(f"invalid plan: {at}.phases must be an array or null")
    if not phases:
        return None
    if len(phases) > MAX_PHASES:
        sys.exit(f"invalid plan: {at}.phases must contain at most {MAX_PHASES} steps")
    normalized: list[dict] = []
    previous_from = start_week
    for k, raw in enumerate(phases):
        where = f"{at}.phases[{k}]"
        if not isinstance(raw, dict):
            sys.exit(f"invalid plan: {where} must be an object")
        if (raw.get("from_week") is None) == (raw.get("gate") is None):
            sys.exit(f"invalid plan: {where} requires exactly one of from_week or gate")
        phase: dict = {}
        for field, maximum in (("weekly_target", 14), ("green_min", 14), ("yellow_min", 14)):
            value = raw.get(field)
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
                sys.exit(f"invalid plan: {where}.{field} must be an integer 1-{maximum}")
            phase[field] = value
        if not phase["yellow_min"] <= phase["green_min"] <= phase["weekly_target"]:
            sys.exit(f"invalid plan: {where} requires yellow_min <= green_min <= weekly_target")
        if raw.get("gate") is not None:
            applied_on = raw.get("applied_on")
            if applied_on is not None:
                if not isinstance(applied_on, str):
                    sys.exit(f"invalid plan: {where}.applied_on must be a YYYY-MM-DD date or null")
                parse_ymd(applied_on, f"{where}.applied_on")
            normalized.append({"gate": validate_gate(raw["gate"], where),
                               "applied_on": applied_on, **phase})
            continue
        if raw.get("applied_on") is not None:
            sys.exit(f"invalid plan: {where}.applied_on only applies to a gated phase")
        from_week = raw.get("from_week")
        if isinstance(from_week, bool) or not isinstance(from_week, int) or not 1 <= from_week <= 52:
            sys.exit(f"invalid plan: {where}.from_week must be an integer 1-52")
        # Calendar steps stay strictly increasing, and after the item's own
        # start: a phase at or before start_week would be dead weight the
        # scalars already cover. Gated steps have no date, so they are outside
        # this chain.
        if from_week <= previous_from:
            sys.exit(
                f"invalid plan: {where}.from_week must be greater than "
                f"{'the previous calendar phase' if previous_from != start_week else 'start_week'} ({previous_from})"
            )
        previous_from = from_week
        normalized.append({"from_week": from_week, **phase})
    return normalized


# ── Stretch catalog ──────────────────────────────────────────────────────────
# stretches.json is shared with the app, which draws one figure per entry and
# matches step names to it after normalize_movement_name. Naming a stretch or
# mobility step from the catalog is what gets it an icon.
STRETCH_CATALOG_PATH = pathlib.Path(__file__).with_name("stretches.json")
# Mirrors FILLER and the plural rule in the app's lib/glyphs/resolve.ts
# (normalizeMovementName) — keep the two in step; both test the same cases.
_MOVEMENT_FILLER = {"hold", "timed", "routine", "drill", "exercise", "the", "a", "an"}
_STRETCH_WORDS = re.compile(r"\b(stretch|stretching|mobility|yoga|pose)\b")
_stretch_catalog: list[dict] | None = None


def normalize_movement_name(name: str) -> str:
    """"Child's Pose (hold)" -> "child pose": lowercase, accents and
    apostrophes dropped, punctuation to spaces, filler words out, and a plural s
    off each word (not in -ss/-us/-is), so spelling variants meet."""
    text = unicodedata.normalize("NFD", name)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = re.sub(r"['’]", "", text)
    words = [w for w in re.sub(r"[^a-z0-9]+", " ", text).split() if w not in _MOVEMENT_FILLER]
    return " ".join(w[:-1] if len(w) > 3 and re.search(r"[^sui]s$", w) else w for w in words)


def load_stretch_catalog() -> list[dict]:
    global _stretch_catalog
    if _stretch_catalog is None:
        _stretch_catalog = json.loads(STRETCH_CATALOG_PATH.read_text())["stretches"]
    return _stretch_catalog


def stretch_entry_for(name: str) -> dict | None:
    """The catalog entry a step name means, or None. Same rule as the app's
    stretchPoseFor (lib/glyphs/resolve.ts): an exact name or alias, else the
    label whose words the name all contains (most words wins, then the one
    starting earliest); a one-word label only counts in a name that says
    stretch or mobility."""
    key = normalize_movement_name(name)
    if not key:
        return None
    labels = [(entry, normalize_movement_name(label))
              for entry in load_stretch_catalog() for label in [entry["name"], *entry["aliases"]]]
    for entry, label in labels:
        if label == key:
            return entry
    words = key.split()
    stretchy = bool(_STRETCH_WORDS.search(key))
    best = None
    for entry, label in labels:
        label_words = list(dict.fromkeys(label.split()))
        if (len(label_words) < 2 and not stretchy) or not all(w in words for w in label_words):
            continue
        rank = (len(label_words), -words.index(label_words[0]))
        if best is None or rank > best[0]:
            best = (rank, entry)
    return best[1] if best else None


def uncatalogued_stretch_names(steps: list[dict]) -> list[str]:
    """Step names that read as a stretch or mobility move but match no catalog
    entry: the app can only draw its generic figure for them."""
    return [step["name"] for step in steps
            if _STRETCH_WORDS.search(normalize_movement_name(step["name"])) and stretch_entry_for(step["name"]) is None]


def cmd_stretch_list(args) -> None:
    query = normalize_movement_name(args.query) if args.query else ""
    rows = []
    for entry in load_stretch_catalog():
        if args.kind and entry["kind"] != args.kind:
            continue
        haystack = " | ".join(normalize_movement_name(x) for x in [entry["name"], *entry["aliases"], *entry["targets"]])
        if query and query not in haystack:
            continue
        rows.append(entry)
    if not rows:
        print("no catalog entry matches; a plain descriptive name still works, it just gets the generic figure")
        return
    print("| name | kind | targets | also matches |")
    print("|---|---|---|---|")
    for entry in rows:
        print(f"| {entry['name']} | {entry['kind']} | {', '.join(entry['targets'])} | {'; '.join(entry['aliases']) or '—'} |")


def validate_steps(steps: object, where: str) -> list[dict] | None:
    """Validate and normalize a structured `steps` array (or null) on its own.

    Shared by the plan contract and by `plan-update --steps-file` /
    `habit-update --steps-file`, which used to validate through a synthetic
    exercise wrapper with no catalog link and so failed the plan contract's
    own catalog check whatever steps were passed (agent_log #56)."""
    if steps is None:
        return None
    if not isinstance(steps, list):
        sys.exit(f"invalid plan: {where} must be an array or null")
    normalized = []
    for j, step in enumerate(steps):
        if not isinstance(step, dict) or not isinstance(step.get("name"), str) or not step["name"].strip():
            sys.exit(f"invalid plan: {where}[{j}] requires a name")
        normalized_step = {key: step.get(key) for key in (
            "name", "sets", "reps", "duration_seconds", "distance_m", "per_side", "note")}
        for field, maximum in (("sets", 20), ("reps", 1000), ("duration_seconds", 3600), ("distance_m", 10000)):
            value = normalized_step[field]
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0 or value > maximum):
                sys.exit(f"invalid plan: {where}[{j}].{field} is out of range")
        if normalized_step["per_side"] is not None and not isinstance(normalized_step["per_side"], bool):
            sys.exit(f"invalid plan: {where}[{j}].per_side must be boolean or null")
        if sum(normalized_step[field] is not None for field in ("reps", "duration_seconds", "distance_m")) != 1:
            sys.exit(f"invalid plan: {where}[{j}] requires exactly one dose measure")
        if normalized_step["note"] is not None and not isinstance(normalized_step["note"], str):
            sys.exit(f"invalid plan: {where}[{j}].note must be a string or null")
        normalized_step["name"] = normalized_step["name"].strip()
        normalized.append(normalized_step)
    unknown = uncatalogued_stretch_names(normalized)
    if unknown:
        print(f"note: {where}: {', '.join(repr(n) for n in unknown)} not in the stretch catalog, so the app shows a "
              "generic figure. Use a catalog name if one fits (python3 injuries.py stretch-list --query ..).",
              file=sys.stderr)
    return normalized


def validate_plan_document(plan: object) -> list[dict]:
    """Validate the complete canonical plan before any network mutation."""
    if not isinstance(plan, dict) or not isinstance(plan.get("approach"), str) or not plan["approach"].strip():
        sys.exit("invalid plan: approach must be a non-empty string")
    if len(plan["approach"].strip()) > 500:
        sys.exit("invalid plan: approach must be 500 characters or fewer")
    items = plan.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 16:
        sys.exit("invalid plan: items must contain 1-16 entries")
    names = set()
    normalized = []
    for i, raw in enumerate(items):
        if not isinstance(raw, dict):
            sys.exit(f"invalid plan: items[{i}] must be an object")
        item = {key: raw.get(key) for key in (
            "name", "kind", "weekly_target", "green_min", "yellow_min", "note",
            "start_week", "exercise", "create", "body_part", "target_sets", "target_reps",
            "steps", "phases")}
        name = item["name"].strip() if isinstance(item["name"], str) else ""
        if not name or name.lower() in names:
            sys.exit(f"invalid plan: items[{i}] name is empty or duplicated")
        names.add(name.lower())
        item["name"] = name
        if item["kind"] not in VALID_PLAN_KINDS:
            sys.exit(f"invalid plan: items[{i}] kind is invalid")
        if isinstance(item["start_week"], bool) or not isinstance(item["start_week"], int) or not 1 <= item["start_week"] <= 52:
            sys.exit(f"invalid plan: items[{i}].start_week must be 1-52")
        for field, maximum in (("weekly_target", 14), ("green_min", 14), ("yellow_min", 14),
                               ("target_sets", 20), ("target_reps", 100)):
            value = item[field]
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum):
                sys.exit(f"invalid plan: items[{i}].{field} must be null or 1-{maximum}")
        for field in ("note", "exercise", "body_part"):
            value = item[field]
            if value is not None and not isinstance(value, str):
                sys.exit(f"invalid plan: items[{i}].{field} must be a string or null")
        if item["exercise"] is not None and not item["exercise"].strip():
            sys.exit(f"invalid plan: items[{i}].exercise must not be blank")
        if item["body_part"] is not None and item["body_part"] not in BODY_PARTS:
            sys.exit(f"invalid plan: items[{i}].body_part must be null or one of: {', '.join(BODY_PARTS)}")
        # `1 in (True, False, None)` is True under Python's bool/int aliasing —
        # an isinstance check is the only honest boolean gate (see the
        # per_side check below for the same trap).
        if item["create"] is not None and not isinstance(item["create"], bool):
            sys.exit(f"invalid plan: items[{i}].create must be true, false, or null")
        item["create"] = bool(item["create"])
        item["steps"] = validate_steps(item["steps"], f"items[{i}].steps")
        item["phases"] = validate_phases(item["phases"], item["start_week"], f"items[{i}]")
        if item["kind"] == "constraint":
            if any(item[field] is not None for field in ("weekly_target", "green_min", "yellow_min", "exercise", "body_part", "target_sets", "target_reps", "steps", "phases")) or item["create"]:
                sys.exit(f"invalid plan: items[{i}] constraint carries targets or Gym fields")
        elif item["kind"] == "exercise":
            if any(item[field] is None for field in ("weekly_target", "green_min", "yellow_min")):
                sys.exit(f"invalid plan: items[{i}] exercise lacks weekly efficacy thresholds")
            if not item["yellow_min"] <= item["green_min"] <= item["weekly_target"]:
                sys.exit(f"invalid plan: items[{i}] requires yellow_min <= green_min <= weekly_target")
            # Every exercise-kind item is catalog-backed now: it either links
            # to an existing exercises row or (with the explicit opt-in
            # "create": true) mints one — there is no more off-catalog,
            # steps-only exercise item. A typo must not silently spawn a
            # catalog row, so "create" is a deliberate per-item flag, not a
            # default.
            if not item["exercise"]:
                sys.exit(f"invalid plan: items[{i}] exercise items require a catalog exercise link "
                          '(set "exercise" to an existing name, or "exercise" + "create": true to make one)')
            if item["target_sets"] is None or item["target_reps"] is None:
                sys.exit(f"invalid plan: items[{i}] linked exercise lacks target_sets/target_reps")
            if item["body_part"] is not None and not item["create"]:
                sys.exit(f"invalid plan: items[{i}].body_part only applies when \"create\": true")
        elif any(item[field] is not None for field in ("exercise", "body_part", "target_sets", "target_reps", "steps", "phases")) or item["create"]:
            sys.exit(f"invalid plan: items[{i}] only exercises may carry Gym fields")
        normalized.append(item)
    return normalized


def cmd_plan_apply(args) -> None:
    try:
        plan = json.loads(pathlib.Path(args.file).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"cannot read plan JSON: {exc}")
    items = validate_plan_document(plan)
    # Resolve-or-create every catalog reference before the first write:
    # application is all-or-nothing with respect to validation and ambiguous
    # exercise names. create/body_part are consumed here, not stored — they
    # only steer this one resolution step.
    for item in items:
        exercise_name = item.pop("exercise")
        create = item.pop("create")
        body_part = item.pop("body_part")
        if exercise_name:
            exercise = resolve_exercise(exercise_name, create=create, body_part=body_part)
            item["exercise_id"] = exercise["id"]
        else:
            item["exercise_id"] = None
    injury_rows = _request("GET", "injuries", params={
        "id": f"eq.{args.injury_id}", "select": "id,plan_started_at", "limit": "1"
    })
    if not injury_rows:
        sys.exit(f"injury {args.injury_id} not found")
    existing = _request("GET", "recovery_plan_items", params={
        "injury_id": f"eq.{args.injury_id}", "select": "id,name,active"
    })
    by_name = {row["name"].strip().lower(): row for row in existing}
    injury_patch = {"recovery_plan": plan["approach"].strip(), "updated_at": "now()"}
    if not injury_rows[0].get("plan_started_at"):
        injury_patch["plan_started_at"] = user_today()
    _request("PATCH", "injuries", params={"id": f"eq.{args.injury_id}"},
             body=injury_patch, prefer="return=minimal")
    kept = set()
    for item in items:
        key = item["name"].lower()
        body = {**item, "injury_id": args.injury_id, "active": True, "updated_at": "now()"}
        if key in by_name:
            kept.add(by_name[key]["id"])
            body.pop("injury_id")
            _request("PATCH", "recovery_plan_items", params={"id": f"eq.{by_name[key]['id']}"}, body=body, prefer="return=minimal")
        else:
            rows = _request("POST", "recovery_plan_items", body=body, prefer="return=representation")
            kept.add(rows[0]["id"])
    for row in existing:
        if row["id"] not in kept and row.get("active"):
            _request("PATCH", "recovery_plan_items", params={"id": f"eq.{row['id']}"},
                     body={"active": False, "updated_at": "now()"}, prefer="return=minimal")
    print(f"applied {len(items)} plan items to injury {args.injury_id}")


def fetch_pain_entries(injury_id: str) -> list[dict]:
    """The minimal injury-log slice a gate clock needs."""
    return _request("GET", "injury_notes", params={
        "injury_id": f"eq.{injury_id}",
        "select": "entry_date,entry_end_date,pain_level",
        "pain_level": "not.is.null",
    })


def cmd_plan_list(args) -> None:
    injury_rows = _request("GET", "injuries", params={
        "id": f"eq.{args.injury_id}", "select": "plan_started_at", "limit": "1"
    })
    plan_started_at = injury_rows[0].get("plan_started_at") if injury_rows else None
    today = user_today()
    plan_week = current_plan_week(plan_started_at, today)
    rows = _request("GET", "recovery_plan_items", params={
        "injury_id": f"eq.{args.injury_id}",
        "select": "id,name,kind,start_week,weekly_target,green_min,yellow_min,phases,target_sets,target_reps,steps,note,active,exercise:exercises(name)",
        "order": "active.desc,start_week,kind,name",
    })
    if not rows:
        print("_no recovery plan items_")
        return
    # Gate clocks only need the pain-logged entries, and only when some item
    # actually carries a gated phase.
    pain_entries: list[dict] | None = None
    if any(p.get("gate") for r in rows for p in (r.get("phases") or [])):
        pain_entries = fetch_pain_entries(args.injury_id)
    print(f"Plan start: {plan_started_at or 'not set'} · current plan week: {plan_week if plan_week is not None else 'legacy'}")
    print("| id | name | kind | starts | phase | weekly target | thresholds | later phases | gym dose | note | active | gym exercise |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in rows:
        current = resolve_targets(r, plan_week, plan_started_at)
        target = "" if current["weekly_target"] is None else current["weekly_target"]
        green = "" if current["green_min"] is None else current["green_min"]
        yellow = "" if current["yellow_min"] is None else current["yellow_min"]
        note = (r.get("note") or "").replace("|", "\\|").replace("\n", " ")
        exercise = (r.get("exercise") or {}).get("name") or ""
        dose = plan_item_dose_text(r).replace("|", "\\|").replace("\n", " ")
        starts = r.get("start_week") or 1
        phase = "future" if plan_week is not None and starts > plan_week else "accountable"
        schedule = phases_text(r, plan_started_at, pain_entries, today)
        print(f"| {r['id']} | {r.get('name') or ''} | {r.get('kind') or ''} | week {starts} | {phase} | {target} | "
              f"{yellow}-{green} | {schedule} | {dose} | {note} | {r.get('active')} | {exercise} |")


def parse_phases_arg(value: str, start_week: int, at: str) -> list[dict] | None:
    """--phases takes either 'none' (clear the ramp) or inline JSON, so a single
    item can be given a schedule without authoring a whole plan document."""
    if value.strip().lower() == "none":
        return None
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        sys.exit(f"invalid --phases JSON: {exc}")
    return validate_phases(parsed, start_week, at)


def cmd_plan_add(args) -> None:
    body = {"injury_id": args.injury_id, "name": args.name, "start_week": args.start_week}
    for field, value in (("kind", args.kind), ("weekly_target", args.target), ("note", args.note)):
        if value is not None:
            body[field] = value
    if args.body_part is not None and not args.create:
        sys.exit("--body-part only applies together with --create")
    if args.exercise is not None:
        exercise = resolve_exercise(args.exercise, create=args.create, body_part=args.body_part)
        body["exercise_id"] = exercise["id"]
    elif args.create:
        sys.exit("--create requires --exercise")
    if args.green_min is not None:
        body["green_min"] = parse_threshold(args.green_min, "green-min")
    if args.yellow_min is not None:
        body["yellow_min"] = parse_threshold(args.yellow_min, "yellow-min")
    if args.target_sets is not None:
        body["target_sets"] = parse_optional_count(args.target_sets, "target-sets", 20)
    if args.target_reps is not None:
        body["target_reps"] = parse_optional_count(args.target_reps, "target-reps", 100)
    phases_arg = getattr(args, "phases", None)
    if phases_arg is not None:
        body["phases"] = parse_phases_arg(phases_arg, args.start_week, "plan-add")
    rows = _request("POST", "recovery_plan_items", body=body, prefer="return=representation")
    print(f"created plan item {rows[0]['id']}")


def cmd_plan_update(args) -> None:
    body = {"updated_at": "now()"}
    for field, value in (("name", args.name), ("kind", args.kind), ("note", args.note)):
        if value is not None:
            body[field] = value
    if args.start_week is not None:
        body["start_week"] = args.start_week
    if args.body_part is not None and not args.create:
        sys.exit("--body-part only applies together with --create")
    if args.exercise is not None:
        if args.exercise == "none":
            body["exercise_id"] = None
        else:
            exercise = resolve_exercise(args.exercise, create=args.create, body_part=args.body_part)
            body["exercise_id"] = exercise["id"]
    elif args.create:
        sys.exit("--create requires --exercise")
    if args.green_min is not None:
        body["green_min"] = parse_threshold(args.green_min, "green-min")
    if args.yellow_min is not None:
        body["yellow_min"] = parse_threshold(args.yellow_min, "yellow-min")
    if args.target_sets is not None:
        body["target_sets"] = parse_optional_count(args.target_sets, "target-sets", 20)
    if args.target_reps is not None:
        body["target_reps"] = parse_optional_count(args.target_reps, "target-reps", 100)
    phases_arg = getattr(args, "phases", None)
    if phases_arg is not None:
        # An update may not know the row's start_week, so read it back — the
        # first phase must begin AFTER the item becomes accountable.
        start_week = args.start_week
        if start_week is None:
            current = _request("GET", "recovery_plan_items", params={
                "id": f"eq.{args.id}", "select": "start_week", "limit": "1",
            })
            if not current:
                sys.exit(f"plan item {args.id} not found")
            start_week = current[0].get("start_week") or 1
        body["phases"] = parse_phases_arg(phases_arg, start_week, "plan-update")
    if args.steps_file is not None:
        if args.steps_file == "none":
            body["steps"] = None
        else:
            try:
                raw_steps = json.loads(pathlib.Path(args.steps_file).read_text())
            except (OSError, json.JSONDecodeError) as exc:
                sys.exit(f"cannot read steps JSON: {exc}")
            body["steps"] = validate_steps(raw_steps, "steps")
    if args.target is not None:
        if args.target == "none":
            body["weekly_target"] = None
        else:
            try:
                target = int(args.target)
            except ValueError:
                target = -1
            if not 1 <= target <= 14:
                sys.exit(f"invalid --target {args.target!r} — must be 1-14 or 'none'")
            body["weekly_target"] = target
    if args.active is not None:
        body["active"] = args.active == "true"
    _request("PATCH", "recovery_plan_items", params={"id": f"eq.{args.id}"}, body=body, prefer="return=minimal")
    print(f"updated plan item {args.id}")


def cmd_plan_advance(args) -> None:
    """Apply (or undo) a plan item's symptom-gated step-down.

    The clean-day clock is advisory: this command prints it, refuses to apply
    an unmet gate without --force, and reminds the caller of the judgment
    condition — but the application itself is always an explicit human/agent
    decision, never an automatic consequence of the clock.
    """
    rows = _request("GET", "recovery_plan_items", params={
        "id": f"eq.{args.item_id}",
        "select": "id,name,injury_id,phases,weekly_target,green_min,yellow_min",
        "limit": "1",
    })
    if not rows:
        sys.exit(f"plan item {args.item_id} not found")
    row = rows[0]
    phases = row.get("phases") or []
    gated = [(index, phase) for index, phase in enumerate(phases) if phase.get("gate")]
    if not gated:
        sys.exit(f"plan item {args.item_id} has no gated phase — nothing to advance")

    if args.undo:
        applied = [(index, phase) for index, phase in gated if phase.get("applied_on")]
        if not applied:
            sys.exit("no applied gated phase to undo")
        index, phase = applied[-1]
        was = phase["applied_on"]
        phases[index] = {**phase, "applied_on": None}
        _request("PATCH", "recovery_plan_items", params={"id": f"eq.{args.item_id}"},
                 body={"phases": phases, "updated_at": "now()"}, prefer="return=minimal")
        print(f"cleared applied_on ({was}) on {row.get('name')!r} — the pre-gate dose is in force again; "
              "log WHY as an injury note (a reversion is a clinical event)")
        return

    pending = [(index, phase) for index, phase in gated if not phase.get("applied_on")]
    if not pending:
        sys.exit("every gated phase on this item is already applied")
    index, phase = pending[0]
    gate = phase["gate"]

    injury_rows = _request("GET", "injuries", params={
        "id": f"eq.{row['injury_id']}", "select": "plan_started_at", "limit": "1",
    })
    plan_started_at = injury_rows[0].get("plan_started_at") if injury_rows else None
    today = user_today()
    status = gate_status(phase, fetch_pain_entries(row["injury_id"]), today, plan_started_at)
    print(f"gate on {row.get('name')!r}: <={gate['max_pain']}/10 x{gate['clear_days']}d "
          f"-> {phase.get('weekly_target')}x/week — {gate_status_text(status)}")
    if status and status["state"] != "eligible" and not args.force:
        sys.exit("the clean-day clock is not satisfied — do not pre-apply an agreed taper. "
                 "If the user has explicitly confirmed anyway, re-run with --force.")
    if gate.get("condition"):
        print(f"judgment condition (verify before relying on the clock alone): {gate['condition']}")

    applied_on = parse_ymd(args.date, "--date") if args.date else today
    phases[index] = {**phase, "applied_on": applied_on}
    _request("PATCH", "recovery_plan_items", params={"id": f"eq.{args.item_id}"},
             body={"phases": phases, "updated_at": "now()"}, prefer="return=minimal")
    old = {field: row.get(field) for field in ("weekly_target", "green_min", "yellow_min")}
    print(f"applied gated step-down on {row.get('name')!r} as of {applied_on}: "
          f"{old['weekly_target']} ({old['yellow_min']}-{old['green_min']}) -> "
          f"{phase.get('weekly_target')} ({phase.get('yellow_min')}-{phase.get('green_min')})")
    if gate.get("note_id"):
        print(f"agreed in injury note {gate['note_id']} — log a dated note that the step-down was taken")


def cmd_plan_remove(args) -> None:
    _request("DELETE", "recovery_plan_items", params={"id": f"eq.{args.id}"}, prefer="return=minimal")
    print(f"removed plan item {args.id}")


def cmd_check(args) -> None:
    # The user's local date, not the database's UTC current_date: a habit done
    # just after local midnight belongs to the new day.
    body = {"item_id": args.item_id, "source": "chat",
            "done_date": args.date if args.date is not None else user_today()}
    rows = _request("POST", "plan_item_checks", body=body,
                     prefer="return=representation,resolution=ignore-duplicates",
                     on_conflict="item_id,done_date")
    if rows:
        print(f"checked item {args.item_id}")
    else:
        print(f"already checked item {args.item_id}")


def cmd_uncheck(args) -> None:
    done_date = args.date if args.date is not None else user_today()
    rows = _request("DELETE", "plan_item_checks", params={
        "item_id": f"eq.{args.item_id}", "done_date": f"eq.{done_date}",
    }, prefer="return=representation")
    if rows:
        print(f"unchecked item {args.item_id} on {done_date}")
    else:
        print(f"item {args.item_id} was not checked on {done_date}")


# ── standalone habits ─────────────────────────────────────────────────────────
# A habit with no injury is a recovery_plan_items row with injury_id null and
# kind 'habit' (migration 20261206120000): a daily mobility routine, stretching.
# The app shows them in the Body care tab's Habits section; `check`/`uncheck`
# work on them exactly as on plan items.

HABIT_TARGET_HELP = "days a week, 1-7"


def parse_habit_target(value) -> int:
    try:
        target = int(value)
    except (TypeError, ValueError):
        sys.exit(f"--target must be a whole number ({HABIT_TARGET_HELP})")
    if not 1 <= target <= 7:
        sys.exit(f"--target must be {HABIT_TARGET_HELP}")
    return target


def week_bounds(today: str) -> tuple[str, str]:
    """Monday..Sunday of the week containing `today` (the app's week)."""
    day = datetime.date.fromisoformat(today[:10])
    monday = day - datetime.timedelta(days=day.weekday())
    return monday.isoformat(), (monday + datetime.timedelta(days=6)).isoformat()


def habit_family(row: dict) -> str:
    """A habit's version family: its family_id, or its own id (every habit made
    before versions existed is a family of one)."""
    return row.get("family_id") or row["id"]


def _has_run(row: dict) -> bool:
    """A version that is or has been the current one: active, started, or an
    original v1 (which predates start dates)."""
    return bool(row.get("active")) or row.get("started_on") is not None or (row.get("version") or 1) == 1


def habit_version_state(row: dict, family: list[dict]) -> str:
    """'current' (active), 'upcoming' (never run, later than every version that
    has) or 'retired'. Mirrors habitVersionState in the app's lib/habits.ts —
    keep the two in step."""
    if row.get("active"):
        return "current"
    if _has_run(row):
        return "retired"
    latest_run = max((r.get("version") or 1 for r in family if _has_run(r)), default=0)
    return "upcoming" if (row.get("version") or 1) > latest_run else "retired"


def weeks_at_minimum(days: set[str], minimum: int, today: str, max_weeks: int = 52) -> int:
    """Weeks in a row with at least `minimum` ticked days, counting back from the
    last finished week; the current week adds one once it has reached it too, so
    an unfinished week never breaks a run. Mirrors targetStreakWeeks in the app."""
    monday = datetime.date.fromisoformat(week_bounds(today)[0])

    def count(start: datetime.date) -> int:
        return sum((start + datetime.timedelta(days=i)).isoformat() in days for i in range(7))

    streak = 1 if count(monday) >= minimum else 0
    for back in range(1, max_weeks + 1):
        if count(monday - datetime.timedelta(days=7 * back)) < minimum:
            break
        streak += 1
    return streak


def unlock_progress(rule: dict | None, family_days: set[str], today: str) -> tuple[int, int, bool] | None:
    """(weeks done, weeks needed, eligible) for an upcoming version's unlock rule."""
    if not rule or not rule.get("weeks") or not rule.get("min_per_week"):
        return None
    done = weeks_at_minimum(family_days, int(rule["min_per_week"]), today)
    return min(done, int(rule["weeks"])), int(rule["weeks"]), done >= int(rule["weeks"])


def _habit_rows() -> list[dict]:
    # select=* so this reads a database before or after the versions migration.
    return _request("GET", "recovery_plan_items", params={
        "injury_id": "is.null", "select": "*", "order": "created_at",
    })


def _checks_for(ids: list[str], since: str | None = None) -> list[dict]:
    if not ids:
        return []
    params = {"item_id": f"in.({','.join(ids)})", "select": "item_id,done_date"}
    if since:
        params["done_date"] = f"gte.{since}"
    return _request("GET", "plan_item_checks", params=params)


def cmd_habits(_args) -> None:
    rows = _habit_rows()
    if not rows:
        print("_no standalone habits_")
        return
    today = user_today()
    monday, sunday = week_bounds(today)
    families: dict[str, list[dict]] = {}
    for r in rows:
        families.setdefault(habit_family(r), []).append(r)
    since = (datetime.date.fromisoformat(monday) - datetime.timedelta(days=7 * 53)).isoformat()
    checks = _checks_for([r["id"] for r in rows], since)
    family_of = {r["id"]: habit_family(r) for r in rows}
    days_by_family: dict[str, set[str]] = {}
    for check in checks:
        days_by_family.setdefault(family_of[check["item_id"]], set()).add(check["done_date"][:10])
    print(f"Today {today} · week {monday} to {sunday}. Ticks count across a habit's versions.")
    print("| id | name | version | state | this week | target/wk | done today | days this week | note |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    upcoming_lines = []
    for family_id, family in families.items():
        days = days_by_family.get(family_id, set())
        week_days = sorted(d for d in days if monday <= d <= sunday)
        weekdays = ", ".join(datetime.date.fromisoformat(d).strftime("%a") for d in week_days)
        for r in sorted(family, key=lambda r: r.get("version") or 1):
            state = habit_version_state(r, family)
            if state == "retired" and any(x.get("active") for x in family):
                continue  # history of a live habit: `habit-versions <id>` shows it
            note = (r.get("note") or "").replace("|", "\\|").replace("\n", " ")
            if len(note) > 160:
                note = note[:159] + "…"
            print(f"| {r['id']} | {r.get('name') or ''} | v{r.get('version') or 1} | "
                  f"{state if r.get('active') or state == 'upcoming' else 'archived'} | {len(week_days)} | "
                  f"{r.get('weekly_target') or ''} | {'yes' if today in days else 'no'} | {weekdays} | {note} |")
            if state == "upcoming":
                progress = unlock_progress(r.get("unlock_rule"), days, today)
                rule = r.get("unlock_rule") or {}
                text = (f"{progress[0]}/{progress[1]} weeks at {rule['min_per_week']}+"
                        f"{' — ELIGIBLE: start it with habit-promote' if progress[2] else ''}"
                        if progress else "no unlock rule (start it any time)")
                extra = f"; also: {rule['note']}" if rule.get("note") else ""
                upcoming_lines.append(f"- {r.get('name')} v{r.get('version')} ({r['id']}): {text}{extra}")
    if upcoming_lines:
        print("\nUpcoming versions:")
        print("\n".join(upcoming_lines))


def cmd_habit_versions(args) -> None:
    rows = _habit_rows()
    row = next((r for r in rows if r["id"] == args.id), None)
    if row is None:
        sys.exit(f"no standalone habit with id {args.id}")
    family = [r for r in rows if habit_family(r) == habit_family(row)]
    checks = _checks_for([r["id"] for r in family])
    per_item: dict[str, int] = {}
    for c in checks:
        per_item[c["item_id"]] = per_item.get(c["item_id"], 0) + 1
    print(f"{row.get('name')}: {len(family)} version(s), {len(checks)} ticked days in total")
    for r in sorted(family, key=lambda r: r.get("version") or 1):
        steps = r.get("steps") or []
        print(f"\n## v{r.get('version') or 1} · {habit_version_state(r, family)} · id {r['id']}"
              f" · started {r.get('started_on') or 'original'} · {per_item.get(r['id'], 0)} days ticked")
        print(f"target {r.get('weekly_target')}/wk · unlock rule: {json.dumps(r.get('unlock_rule'))}")
        if r.get("note"):
            print(f"note: {r['note']}")
        for step in steps:
            print(f"- {step.get('name')}: {step_dose_text(step)}" + (f" ({step['note']})" if step.get("note") else ""))


def cmd_habit_add(args) -> None:
    name = (args.name or "").strip()
    if not name:
        sys.exit("--name is required")
    existing = _request("GET", "recovery_plan_items", params={
        "injury_id": "is.null", "select": "id,name,active",
    })
    for row in existing:
        if (row.get("name") or "").strip().lower() == name.lower():
            state = "active" if row.get("active") else "archived"
            sys.exit(f"a habit named {row['name']!r} already exists ({state}): {row['id']}")
    body = {"injury_id": None, "kind": "habit", "name": name,
            "weekly_target": parse_habit_target(args.target)}
    if args.note is not None:
        body["note"] = args.note
    rows = _request("POST", "recovery_plan_items", body=body, prefer="return=representation")
    print(f"created habit {rows[0]['id']}")


def parse_unlock_rule(args) -> dict | None:
    """--unlock-weeks / --unlock-min / --unlock-note → the unlock_rule jsonb."""
    weeks, minimum, note = args.unlock_weeks, args.unlock_min, args.unlock_note
    if weeks is None and minimum is None and note is None:
        return None
    if weeks is None or minimum is None:
        sys.exit("an unlock rule needs both --unlock-weeks and --unlock-min")
    if not 1 <= weeks <= 26 or not 1 <= minimum <= 7:
        sys.exit("--unlock-weeks must be 1-26 and --unlock-min 1-7")
    rule = {"weeks": weeks, "min_per_week": minimum}
    if note and note.strip():
        rule["note"] = note.strip()
    return rule


def _steps_from_file(path: str) -> list[dict] | None:
    if path == "none":
        return None
    try:
        raw_steps = json.loads(pathlib.Path(path).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"cannot read steps JSON: {exc}")
    return validate_steps(raw_steps, "steps")


def cmd_habit_update(args) -> None:
    body: dict = {"updated_at": "now()"}
    if args.name is not None:
        if not args.name.strip():
            sys.exit("--name cannot be empty")
        body["name"] = args.name.strip()
    if args.target is not None:
        body["weekly_target"] = parse_habit_target(args.target)
    if args.note is not None:
        body["note"] = None if args.note.strip().lower() == "none" else args.note
    if args.active is not None:
        body["active"] = args.active == "true"
    if getattr(args, "steps_file", None) is not None:
        body["steps"] = _steps_from_file(args.steps_file)
    if getattr(args, "exercise", None) is not None:
        body["exercise_id"] = None if args.exercise == "none" else resolve_exercise(args.exercise)["id"]
    rule = parse_unlock_rule(args) if hasattr(args, "unlock_weeks") else None
    if rule is not None:
        body["unlock_rule"] = rule
    if len(body) == 1:
        sys.exit("nothing to update: pass --name, --target, --note, --active, --steps-file, "
                 "--exercise or an unlock rule")
    # injury_id=is.null keeps this verb from touching an injury's plan item.
    rows = _request("PATCH", "recovery_plan_items",
                    params={"id": f"eq.{args.id}", "injury_id": "is.null"},
                    body=body, prefer="return=representation")
    if not rows:
        sys.exit(f"no standalone habit with id {args.id} (an injury's plan item? use plan-update)")
    print(f"updated habit {args.id}")


def cmd_habit_version(args) -> None:
    """Create the next version of a habit: inactive and not started (UPCOMING),
    usually with an unlock rule. Ticks keep counting on the current version until
    `habit-promote` starts this one."""
    rows = _habit_rows()
    base = next((r for r in rows if r["id"] == args.id), None)
    if base is None:
        sys.exit(f"no standalone habit with id {args.id}")
    family_id = habit_family(base)
    family = [r for r in rows if habit_family(r) == family_id]
    if any(habit_version_state(r, family) == "upcoming" for r in family):
        sys.exit("this habit already has an upcoming version: edit it with habit-update")
    if not base.get("family_id"):
        # The original row joins its own family explicitly.
        _request("PATCH", "recovery_plan_items", params={"id": f"eq.{base['id']}", "injury_id": "is.null"},
                 body={"family_id": family_id}, prefer="return=minimal")
    body = {
        "injury_id": None, "kind": "habit", "active": False,
        "family_id": family_id,
        "version": max(r.get("version") or 1 for r in family) + 1,
        "name": (args.name or base.get("name") or "").strip(),
        "weekly_target": parse_habit_target(args.target) if args.target else base.get("weekly_target"),
        "note": args.note if args.note is not None else base.get("note"),
        "exercise_id": base.get("exercise_id"),
        "steps": _steps_from_file(args.steps_file) if args.steps_file else base.get("steps"),
        "unlock_rule": parse_unlock_rule(args),
    }
    if args.exercise:
        body["exercise_id"] = None if args.exercise == "none" else resolve_exercise(args.exercise)["id"]
    created = _request("POST", "recovery_plan_items", body=body, prefer="return=representation")
    print(f"created {body['name']} v{body['version']} (upcoming): {created[0]['id']}")


def cmd_habit_promote(args) -> None:
    """Make an upcoming version current: it becomes active from today and the
    version before it is retired. Refuses while the unlock rule is unmet unless
    --force (the user asked to start early)."""
    rows = _habit_rows()
    target = next((r for r in rows if r["id"] == args.id), None)
    if target is None:
        sys.exit(f"no standalone habit with id {args.id}")
    family = [r for r in rows if habit_family(r) == habit_family(target)]
    if habit_version_state(target, family) != "upcoming":
        sys.exit("only an upcoming version can be started")
    today = user_today()
    if not args.force:
        checks = _checks_for([r["id"] for r in family])
        days = {c["done_date"][:10] for c in checks}
        progress = unlock_progress(target.get("unlock_rule"), days, today)
        if progress is not None and not progress[2]:
            sys.exit(f"locked: {progress[0]}/{progress[1]} weeks at {target['unlock_rule']['min_per_week']}+ "
                     "so far (pass --force only if the user asked to start early)")
    retired = [r for r in family if r.get("active")]
    for r in retired:
        _request("PATCH", "recovery_plan_items", params={"id": f"eq.{r['id']}", "injury_id": "is.null"},
                 body={"active": False, "updated_at": "now()"}, prefer="return=minimal")
    try:
        _request("PATCH", "recovery_plan_items", params={"id": f"eq.{target['id']}", "injury_id": "is.null"},
                 body={"active": True, "started_on": today, "updated_at": "now()"}, prefer="return=minimal")
    except SystemExit:
        # The two writes are separate requests. If the second fails, put the
        # retired version back, or the habit is left with no current version.
        for r in retired:
            try:
                _request("PATCH", "recovery_plan_items", params={"id": f"eq.{r['id']}", "injury_id": "is.null"},
                         body={"active": True, "updated_at": "now()"}, prefer="return=minimal")
            except SystemExit:
                pass  # report the original failure; `habit-update --active true` repairs this one
        raise
    print(f"started {target.get('name')} v{target.get('version')} today ({today})")


def main() -> None:
    parser = argparse.ArgumentParser(description="Injury log write helper")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="List all injuries").set_defaults(func=cmd_list)

    p_add = sub.add_parser("add", help="Create a new injury")
    p_add.add_argument("--name", required=True)
    p_add.add_argument("--body-area", dest="body_area")
    p_add.add_argument("--status", choices=["active", "recovering", "resolved"])
    p_add.add_argument("--severity", choices=["mild", "moderate", "severe"])
    p_add.add_argument("--started", help="YYYY-MM-DD")
    p_add.add_argument("--summary")
    p_add.add_argument("--recovery-plan", dest="recovery_plan")
    p_add.set_defaults(func=cmd_add)

    p_upd = sub.add_parser("update", help="Update an existing injury")
    p_upd.add_argument("id")
    p_upd.add_argument("--name")
    p_upd.add_argument("--body-area", dest="body_area")
    p_upd.add_argument("--status", choices=["active", "recovering", "resolved"])
    p_upd.add_argument("--severity", choices=["mild", "moderate", "severe"])
    p_upd.add_argument("--started", help="YYYY-MM-DD")
    p_upd.add_argument("--plan-started", dest="plan_started", help="YYYY-MM-DD")
    p_upd.add_argument("--resolved", help="YYYY-MM-DD")
    p_upd.add_argument("--summary")
    p_upd.add_argument("--recovery-plan", dest="recovery_plan")
    p_upd.set_defaults(func=cmd_update)

    p_note = sub.add_parser("note", help="Append a progress note")
    p_note.add_argument("injury_id")
    p_note.add_argument("--note", required=True)
    p_note.add_argument("--pain", type=int, choices=range(0, 11), metavar="0-10")
    p_note.add_argument("--date", help="YYYY-MM-DD (defaults to today); the START of a span")
    p_note.add_argument("--until", help="YYYY-MM-DD — end of a span; --date (or today) is the start")
    p_note.add_argument("--precision", choices=list(VALID_PRECISIONS),
                        help="how coarse the date(s) are (default day) — use 'year' for ~2025")
    p_note.add_argument("--source", default="chat", choices=["chat", "user"])
    p_note.add_argument("--context", help="comma-separated: " + ",".join(VALID_CONTEXTS))
    p_note.add_argument("--workout", help="workout id this note relates to")
    p_note.set_defaults(func=cmd_note)

    p_note_upd = sub.add_parser("note-update", help="Replace a progress note's text")
    p_note_upd.add_argument("note_id", type=positive_int)
    p_note_upd.add_argument("--note", required=True)
    p_note_upd.set_defaults(func=cmd_note_update)

    p_note_rm = sub.add_parser("note-remove", help="Hard-delete a progress note")
    p_note_rm.add_argument("note_id", type=positive_int)
    p_note_rm.set_defaults(func=cmd_note_remove)

    p_notes = sub.add_parser("notes", help="List an injury's notes")
    p_notes.add_argument("injury_id")
    p_notes.set_defaults(func=cmd_notes)

    p_show = sub.add_parser("show", help="Show one injury with notes and its phase-aware plan")
    p_show.add_argument("injury_id")
    p_show.set_defaults(func=cmd_show)

    p_plan_list = sub.add_parser("plan-list", help="List an injury's recovery plan items")
    p_plan_list.add_argument("injury_id")
    p_plan_list.set_defaults(func=cmd_plan_list)

    p_plan_apply = sub.add_parser("plan-apply", help="Validate and idempotently apply a complete plan JSON document")
    p_plan_apply.add_argument("injury_id")
    p_plan_apply.add_argument("--file", required=True)
    p_plan_apply.set_defaults(func=cmd_plan_apply)

    p_plan_add = sub.add_parser("plan-add", help="Create a recovery plan item")
    p_plan_add.add_argument("injury_id")
    p_plan_add.add_argument("--name", required=True)
    p_plan_add.add_argument("--kind", choices=["exercise", "habit", "constraint", "activity"])
    p_plan_add.add_argument("--start-week", type=int, choices=range(1, 53), default=1)
    p_plan_add.add_argument("--target", type=int, choices=range(1, 15), metavar="1-14")
    p_plan_add.add_argument("--note")
    p_plan_add.add_argument("--exercise",
                            help="gym exercises-catalog name to link (gym logs then auto-check this item)")
    p_plan_add.add_argument("--create", action="store_true",
                            help='with --exercise: create it (source=user) if no exact catalog match exists, '
                                 "instead of aborting with near-matches")
    p_plan_add.add_argument("--body-part", dest="body_part", choices=list(BODY_PARTS),
                            help="only with --create: the new catalog row's body_part")
    p_plan_add.add_argument("--green-min", dest="green_min",
                            help="weekly count that is an acceptable therapeutic dose (1-14)")
    p_plan_add.add_argument("--yellow-min", dest="yellow_min",
                            help="weekly count that is the minimum-effective dose (1-14)")
    p_plan_add.add_argument("--target-sets", dest="target_sets", help="Gym prescription sets (1-20)")
    p_plan_add.add_argument("--target-reps", dest="target_reps", help="Gym prescription reps (1-100)")
    p_plan_add.add_argument(
        "--phases",
        help="JSON array of later dose steps — calendar "
             '\'[{"from_week":2,"weekly_target":7,"green_min":6,"yellow_min":4}]\' '
             'or symptom-gated \'[{"gate":{"kind":"pain_clear","max_pain":1,"clear_days":14,'
             '"note_id":151,"condition":"..."},"applied_on":null,"weekly_target":3,'
             '"green_min":2,"yellow_min":1}]\''
    )
    p_plan_add.set_defaults(func=cmd_plan_add)

    p_plan_upd = sub.add_parser("plan-update", help="Update an existing recovery plan item")
    p_plan_upd.add_argument("id")
    p_plan_upd.add_argument("--name")
    p_plan_upd.add_argument("--kind", choices=["exercise", "habit", "constraint", "activity"])
    p_plan_upd.add_argument("--start-week", type=int, choices=range(1, 53))
    p_plan_upd.add_argument("--target", help="1-14, or 'none' to clear")
    p_plan_upd.add_argument("--note")
    p_plan_upd.add_argument("--active", choices=["true", "false"])
    p_plan_upd.add_argument("--exercise",
                            help="gym exercises-catalog name to link, or 'none' to unlink")
    p_plan_upd.add_argument("--create", action="store_true",
                            help='with --exercise: create it (source=user) if no exact catalog match exists, '
                                 "instead of aborting with near-matches")
    p_plan_upd.add_argument("--body-part", dest="body_part", choices=list(BODY_PARTS),
                            help="only with --create: the new catalog row's body_part")
    p_plan_upd.add_argument("--green-min", dest="green_min",
                            help="acceptable therapeutic dose per week (1-14), or 'none' to clear")
    p_plan_upd.add_argument("--yellow-min", dest="yellow_min",
                            help="minimum-effective dose per week (1-14), or 'none' to clear")
    p_plan_upd.add_argument("--target-sets", dest="target_sets", help="Gym prescription sets (1-20), or 'none'")
    p_plan_upd.add_argument("--target-reps", dest="target_reps", help="Gym prescription reps (1-100), or 'none'")
    p_plan_upd.add_argument(
        "--phases",
        help="JSON array of later dose steps (same shapes as plan-add, calendar or gated), "
             "or 'none' to clear"
    )
    p_plan_upd.add_argument("--steps-file", dest="steps_file",
                            help="JSON array of structured routine steps, or 'none' to clear")
    p_plan_upd.set_defaults(func=cmd_plan_update)

    p_plan_adv = sub.add_parser(
        "plan-advance",
        help="Apply a plan item's symptom-gated step-down (or --undo the last applied one)")
    p_plan_adv.add_argument("item_id")
    p_plan_adv.add_argument("--date", help="YYYY-MM-DD the step-down takes effect (defaults to today)")
    p_plan_adv.add_argument("--undo", action="store_true",
                            help="clear the most recently applied gated phase — the pre-gate dose returns "
                                 "(the agreed reversion rule when a flare follows a step-down)")
    p_plan_adv.add_argument("--force", action="store_true",
                            help="apply even though the clean-day clock is not satisfied "
                                 "(only with the user's explicit confirmation)")
    p_plan_adv.set_defaults(func=cmd_plan_advance)

    p_plan_rm = sub.add_parser("plan-remove", help="Hard-delete a recovery plan item")
    p_plan_rm.add_argument("id")
    p_plan_rm.set_defaults(func=cmd_plan_remove)

    p_check = sub.add_parser("check", help="Mark a plan item done for a day")
    p_check.add_argument("item_id")
    p_check.add_argument("--date", help="YYYY-MM-DD (defaults to today)")
    p_check.set_defaults(func=cmd_check)

    p_uncheck = sub.add_parser("uncheck", help="Remove a day's check from a plan item or habit")
    p_uncheck.add_argument("item_id")
    p_uncheck.add_argument("--date", help="YYYY-MM-DD (defaults to today)")
    p_uncheck.set_defaults(func=cmd_uncheck)

    sub.add_parser("habits", help="List standalone habits with this week's days").set_defaults(func=cmd_habits)

    p_habit_add = sub.add_parser("habit-add", help="Create a standalone habit (no injury)")
    p_habit_add.add_argument("--name", required=True)
    p_habit_add.add_argument("--target", required=True, help=HABIT_TARGET_HELP)
    p_habit_add.add_argument("--note", help="cue, dose or a link to the routine")
    p_habit_add.set_defaults(func=cmd_habit_add)

    p_habit_upd = sub.add_parser("habit-update", help="Update a standalone habit")
    p_habit_upd.add_argument("id")
    p_habit_upd.add_argument("--name")
    p_habit_upd.add_argument("--target", help=HABIT_TARGET_HELP)
    p_habit_upd.add_argument("--note", help="new note, or 'none' to clear it")
    p_habit_upd.add_argument("--active", choices=["true", "false"], help="false archives it")
    p_habit_upd.add_argument("--steps-file", dest="steps_file",
                             help="JSON array of structured steps, or 'none' to clear them")
    p_habit_upd.add_argument("--exercise", help="catalog exercise to link (a Gym log of it ticks the habit), or 'none'")
    p_habit_upd.add_argument("--unlock-weeks", dest="unlock_weeks", type=int,
                             help="upcoming version: weeks in a row needed to unlock it (the current "
                                  "week counts once it has reached --unlock-min)")
    p_habit_upd.add_argument("--unlock-min", dest="unlock_min", type=int,
                             help="upcoming version: ticked days a week that count toward --unlock-weeks")
    p_habit_upd.add_argument("--unlock-note", dest="unlock_note",
                             help="upcoming version: a further condition the user judges, shown as text")
    p_habit_upd.set_defaults(func=cmd_habit_update)

    p_habit_vers = sub.add_parser("habit-versions", help="Show every version of a habit with its steps")
    p_habit_vers.add_argument("id", help="id of any version of the habit")
    p_habit_vers.set_defaults(func=cmd_habit_versions)

    p_habit_ver = sub.add_parser("habit-version",
                                 help="Create the next (upcoming, locked) version of a habit")
    p_habit_ver.add_argument("id", help="id of the habit's current version")
    p_habit_ver.add_argument("--name", help="defaults to the current name")
    p_habit_ver.add_argument("--target", help=f"{HABIT_TARGET_HELP}; defaults to the current target")
    p_habit_ver.add_argument("--note", help="the version's description; defaults to the current note")
    p_habit_ver.add_argument("--steps-file", dest="steps_file", help="JSON array of structured steps")
    p_habit_ver.add_argument("--exercise", help="catalog exercise to link, or 'none'")
    p_habit_ver.add_argument("--unlock-weeks", dest="unlock_weeks", type=int)
    p_habit_ver.add_argument("--unlock-min", dest="unlock_min", type=int)
    p_habit_ver.add_argument("--unlock-note", dest="unlock_note")
    p_habit_ver.set_defaults(func=cmd_habit_version)

    p_habit_pro = sub.add_parser("habit-promote", help="Start an upcoming habit version (retires the current one)")
    p_habit_pro.add_argument("id", help="id of the upcoming version")
    p_habit_pro.add_argument("--force", action="store_true",
                             help="start before the unlock rule is met, only when the user asks")
    p_habit_pro.set_defaults(func=cmd_habit_promote)

    p_stretch = sub.add_parser("stretch-list",
                               help="List the stretch/mobility catalog (names the app draws a figure for)")
    p_stretch.add_argument("--query", help="filter by name, alias or target muscle")
    p_stretch.add_argument("--kind", choices=["stretch", "mobility"])
    p_stretch.set_defaults(func=cmd_stretch_list)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
