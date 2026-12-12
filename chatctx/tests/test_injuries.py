import pytest
from argparse import Namespace
import json

import chatctx.injuries as injuries
from chatctx.injuries import (
    cmd_note,
    cmd_notes,
    cmd_plan_apply,
    cmd_show,
    current_plan_week,
    format_period,
    validate_plan_document,
)


def note_args(**overrides):
    args = {
        "injury_id": "injury-1", "note": "…", "source": "chat", "pain": None,
        "date": None, "until": None, "precision": None, "context": None, "workout": None,
    }
    args.update(overrides)
    return Namespace(**args)


def capture_note_request(monkeypatch, args, today="2026-07-14", rows=None):
    captured = {}

    def request(method, path, **kwargs):
        captured.update(method=method, path=path, **kwargs)
        return [{"id": 86}] if rows is None else rows

    monkeypatch.setattr(injuries, "_request", request)
    monkeypatch.setattr(injuries, "user_today", lambda: today)
    cmd_note(args)
    return captured


def capture_note_body(monkeypatch, args, today="2026-07-14"):
    return capture_note_request(monkeypatch, args, today=today)["body"]


def note_update_args(**overrides):
    args = {"note_id": 86, "note": "Corrected observation"}
    args.update(overrides)
    return Namespace(**args)


def note_remove_args(**overrides):
    args = {"note_id": 89}
    args.update(overrides)
    return Namespace(**args)


def exercise(**overrides):
    """Every exercise-kind item is catalog-backed now, so the default fixture
    carries a link (name resolved elsewhere) plus target_sets/target_reps —
    with structured `steps` still attached as plan-item detail (routines
    stay tabular even though the item itself links to the catalog)."""
    item = {
        "name": "Daily mobility",
        "kind": "exercise",
        "start_week": 1,
        "weekly_target": 14,
        "green_min": 10,
        "yellow_min": 7,
        "note": None,
        "exercise": "Daily Mobility Routine",
        "create": None,
        "body_part": None,
        "target_sets": 2,
        "target_reps": 1,
        "steps": [{
            "name": "Straight-knee calf stretch",
            "sets": 2,
            "reps": None,
            "duration_seconds": 30,
            "distance_m": None,
            "per_side": True,
            "note": None,
        }],
    }
    item.update(overrides)
    return item


def test_validation_preserves_start_week():
    normalized = validate_plan_document({"approach": "Stack phases.", "items": [exercise(start_week=3)]})
    assert normalized[0]["start_week"] == 3


def test_validation_requires_start_week():
    with pytest.raises(SystemExit, match="start_week"):
        validate_plan_document({"approach": "Stack phases.", "items": [exercise(start_week=None)]})


def test_validation_accepts_more_than_eight_items():
    items = [exercise(name=f"Exercise {index}") for index in range(10)]
    assert len(validate_plan_document({"approach": "Comprehensive.", "items": items})) == 10


def test_validation_rejects_integer_per_side():
    # 1 slipped through the old `in (True, False, None)` check because
    # Python's bool/int aliasing makes `1 in (True, ...)` true.
    step = dict(exercise()["steps"][0], per_side=1)
    with pytest.raises(SystemExit, match="per_side"):
        validate_plan_document({"approach": "Stack phases.", "items": [exercise(steps=[step])]})


def test_validation_rejects_non_string_note_and_exercise():
    with pytest.raises(SystemExit, match=r"note must be a string"):
        validate_plan_document({"approach": "Stack phases.", "items": [exercise(note=123)]})
    with pytest.raises(SystemExit, match=r"exercise must be a string"):
        validate_plan_document({"approach": "Stack phases.", "items": [exercise(exercise=123)]})


def test_validation_rejects_blank_exercise_link():
    with pytest.raises(SystemExit, match="must not be blank"):
        validate_plan_document({"approach": "Stack phases.", "items": [exercise(exercise="  ")]})


# ---- Every exercise-kind item is catalog-backed now (user overrule of the
# old "home-mobility items may stay unlinked" rule) ----


def test_validation_requires_catalog_link_for_every_exercise_item():
    with pytest.raises(SystemExit, match="require a catalog exercise link"):
        validate_plan_document({"approach": "Stack phases.", "items": [exercise(exercise=None)]})


def test_validation_still_requires_target_sets_and_reps_when_linked():
    with pytest.raises(SystemExit, match="lacks target_sets/target_reps"):
        validate_plan_document({
            "approach": "Stack phases.",
            "items": [exercise(target_sets=None, target_reps=None)],
        })


def test_validation_allows_a_linked_exercise_to_also_carry_steps():
    # Composite-routine detail (steps) is plan-item detail alongside a
    # catalog link now, not mutually exclusive with it — the old "linked
    # exercise cannot also carry steps" rule is gone.
    normalized = validate_plan_document({"approach": "Stack phases.", "items": [exercise()]})
    assert normalized[0]["exercise"] == "Daily Mobility Routine"
    assert normalized[0]["steps"][0]["name"] == "Straight-knee calf stretch"


def test_validation_accepts_linked_exercise_without_steps():
    normalized = validate_plan_document({
        "approach": "Stack phases.", "items": [exercise(steps=None)],
    })
    assert normalized[0]["steps"] is None


def test_validation_defaults_create_to_false():
    normalized = validate_plan_document({"approach": "Stack phases.", "items": [exercise()]})
    assert normalized[0]["create"] is False


def test_validation_rejects_non_boolean_create():
    with pytest.raises(SystemExit, match="create must be true, false, or null"):
        validate_plan_document({"approach": "Stack phases.", "items": [exercise(create=1)]})


def test_validation_accepts_true_create_with_body_part():
    normalized = validate_plan_document({
        "approach": "Stack phases.",
        "items": [exercise(create=True, body_part="legs")],
    })
    assert normalized[0]["create"] is True
    assert normalized[0]["body_part"] == "legs"


def test_validation_rejects_invalid_body_part():
    with pytest.raises(SystemExit, match="body_part must be null"):
        validate_plan_document({
            "approach": "Stack phases.",
            "items": [exercise(create=True, body_part="not-a-body-part")],
        })


def test_validation_rejects_body_part_without_create():
    with pytest.raises(SystemExit, match="body_part only applies"):
        validate_plan_document({
            "approach": "Stack phases.",
            "items": [exercise(create=False, body_part="legs")],
        })


def test_validation_rejects_create_on_constraint_items():
    with pytest.raises(SystemExit, match="constraint carries targets or Gym fields"):
        validate_plan_document({
            "approach": "Stack phases.",
            "items": [{
                "name": "No overhead pressing", "kind": "constraint", "start_week": 1,
                "weekly_target": None, "green_min": None, "yellow_min": None, "note": None,
                "exercise": None, "create": True, "body_part": None,
                "target_sets": None, "target_reps": None, "steps": None,
            }],
        })


def test_validation_rejects_create_on_habit_items():
    with pytest.raises(SystemExit, match="only exercises may carry Gym fields"):
        validate_plan_document({
            "approach": "Stack phases.",
            "items": [{
                "name": "Wear supportive shoes", "kind": "habit", "start_week": 1,
                "weekly_target": None, "green_min": None, "yellow_min": None, "note": None,
                "exercise": None, "create": True, "body_part": None,
                "target_sets": None, "target_reps": None, "steps": None,
            }],
        })


# ---- resolve_exercise: resolve-or-create (mirrors gym.py's resolve_exercise) ----


def test_resolve_exercise_returns_exact_match_without_creating():
    calls = []

    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        if method == "GET" and path == "exercises":
            params = kwargs.get("params") or {}
            if params.get("name_key") == "eq.heel walk":
                return [{"id": "ex-1", "name": "Heel Walk"}]
            return []
        raise AssertionError((method, path))

    import chatctx.injuries as injuries_module
    orig = injuries_module._request
    injuries_module._request = request
    try:
        result = injuries_module.resolve_exercise("Heel Walk", create=False, body_part=None)
    finally:
        injuries_module._request = orig

    assert result == {"id": "ex-1", "name": "Heel Walk"}
    assert not any(method == "POST" for method, _, _ in calls)


def test_resolve_exercise_creates_a_user_row_when_create_true_and_no_match():
    import chatctx.injuries as injuries_module
    created_bodies = []

    def request(method, path, **kwargs):
        if method == "GET" and path == "exercises":
            return []
        if method == "POST" and path == "exercises":
            created_bodies.append(kwargs["body"])
            return [{"id": "new-ex", "name": kwargs["body"]["name"]}]
        raise AssertionError((method, path))

    orig = injuries_module._request
    injuries_module._request = request
    try:
        result = injuries_module.resolve_exercise("Ankle mobility routine", create=True, body_part="legs")
    finally:
        injuries_module._request = orig

    assert result == {"id": "new-ex", "name": "Ankle mobility routine"}
    assert created_bodies == [{"name": "Ankle mobility routine", "body_part": "legs", "source": "user"}]


def test_resolve_exercise_rejects_invalid_body_part_on_create():
    import chatctx.injuries as injuries_module

    def request(method, path, **kwargs):
        if method == "GET" and path == "exercises":
            return []
        raise AssertionError((method, path))

    orig = injuries_module._request
    injuries_module._request = request
    try:
        with pytest.raises(SystemExit, match="invalid body_part"):
            injuries_module.resolve_exercise("Something", create=True, body_part="not-a-part")
    finally:
        injuries_module._request = orig


def test_resolve_exercise_aborts_with_near_matches_when_create_false():
    import chatctx.injuries as injuries_module

    def request(method, path, **kwargs):
        if method == "GET" and path == "exercises":
            params = kwargs.get("params") or {}
            if params.get("name"):
                return [{"name": "Heel Walk"}]
            return []
        raise AssertionError((method, path))

    orig = injuries_module._request
    injuries_module._request = request
    try:
        with pytest.raises(SystemExit, match='add "create": true'):
            injuries_module.resolve_exercise("Heel walks", create=False, body_part=None)
    finally:
        injuries_module._request = orig


# ---- cmd_plan_apply: resolve-or-create end to end via the plan document ----


def test_plan_apply_creates_a_catalog_exercise_when_item_opts_in(monkeypatch, tmp_path):
    item = exercise(exercise="Ankle mobility routine", create=True, body_part="legs", steps=None)
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps({"approach": "Stack phases.", "items": [item]}))
    calls = []

    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        if method == "GET" and path == "injuries":
            return [{"id": "injury-1", "plan_started_at": "2026-06-01"}]
        if method == "GET" and path == "recovery_plan_items":
            return []
        if method == "GET" and path == "exercises":
            return []  # no existing match — forces the create path
        if method == "POST" and path == "exercises":
            return [{"id": "new-ex", "name": kwargs["body"]["name"]}]
        if method == "PATCH" and path == "injuries":
            return []
        if method == "POST" and path == "recovery_plan_items":
            return [{"id": "item-1"}]
        return []

    monkeypatch.setattr(injuries, "_request", request)
    monkeypatch.setattr(injuries, "user_today", lambda: "2026-07-13")
    cmd_plan_apply(Namespace(injury_id="injury-1", file=str(plan_file)))

    create_call = next(kwargs for method, path, kwargs in calls if method == "POST" and path == "exercises")
    assert create_call["body"] == {"name": "Ankle mobility routine", "body_part": "legs", "source": "user"}
    item_post = next(kwargs for method, path, kwargs in calls if method == "POST" and path == "recovery_plan_items")
    assert item_post["body"]["exercise_id"] == "new-ex"
    # create/body_part are consumed by resolution, not persisted on the item row.
    assert "create" not in item_post["body"]
    assert "body_part" not in item_post["body"]


def test_plan_apply_aborts_without_writes_when_link_is_ambiguous(monkeypatch, tmp_path):
    item = exercise(exercise="Some Typo Name", create=False)
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps({"approach": "Stack phases.", "items": [item]}))
    writes = []

    def request(method, path, **kwargs):
        if method == "GET" and path == "injuries":
            return [{"id": "injury-1", "plan_started_at": "2026-06-01"}]
        if method == "GET" and path == "recovery_plan_items":
            return []
        if method == "GET" and path == "exercises":
            return []
        if method in ("POST", "PATCH", "DELETE"):
            writes.append((method, path))
            return []
        return []

    monkeypatch.setattr(injuries, "_request", request)
    monkeypatch.setattr(injuries, "user_today", lambda: "2026-07-13")

    with pytest.raises(SystemExit, match="no exact exercise match"):
        cmd_plan_apply(Namespace(injury_id="injury-1", file=str(plan_file)))

    assert writes == []


# ---- cmd_plan_add / cmd_plan_update: --create / --body-part wiring ----


def plan_add_args(**overrides):
    args = {
        "injury_id": "injury-1", "name": "Ankle mobility routine", "kind": "exercise",
        "start_week": 1, "target": None, "note": None, "exercise": None,
        "create": False, "body_part": None, "green_min": None, "yellow_min": None,
        "target_sets": None, "target_reps": None,
    }
    args.update(overrides)
    return Namespace(**args)


def test_plan_add_creates_exercise_when_create_flag_set(monkeypatch):
    calls = []

    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        if method == "GET" and path == "exercises":
            return []
        if method == "POST" and path == "exercises":
            return [{"id": "new-ex", "name": kwargs["body"]["name"]}]
        if method == "POST" and path == "recovery_plan_items":
            return [{"id": "item-1"}]
        return []

    monkeypatch.setattr(injuries, "_request", request)
    injuries.cmd_plan_add(plan_add_args(exercise="Ankle mobility routine", create=True, body_part="legs"))

    item_post = next(kwargs for method, path, kwargs in calls if method == "POST" and path == "recovery_plan_items")
    assert item_post["body"]["exercise_id"] == "new-ex"


def test_plan_add_rejects_body_part_without_create():
    with pytest.raises(SystemExit, match="--body-part only applies together with --create"):
        injuries.cmd_plan_add(plan_add_args(exercise="Ankle mobility routine", create=False, body_part="legs"))


def test_plan_add_rejects_create_without_exercise():
    with pytest.raises(SystemExit, match="--create requires --exercise"):
        injuries.cmd_plan_add(plan_add_args(exercise=None, create=True))


def plan_update_args(**overrides):
    args = {
        "id": "item-1", "name": None, "kind": None, "start_week": None, "target": None,
        "note": None, "active": None, "exercise": None, "create": False, "body_part": None,
        "green_min": None, "yellow_min": None, "target_sets": None, "target_reps": None,
        "steps_file": None,
    }
    args.update(overrides)
    return Namespace(**args)


def test_plan_update_creates_exercise_when_create_flag_set(monkeypatch):
    calls = []

    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        if method == "GET" and path == "exercises":
            return []
        if method == "POST" and path == "exercises":
            return [{"id": "new-ex", "name": kwargs["body"]["name"]}]
        if method == "PATCH" and path == "recovery_plan_items":
            return []
        return []

    monkeypatch.setattr(injuries, "_request", request)
    injuries.cmd_plan_update(plan_update_args(exercise="Heel walks", create=True, body_part="legs"))

    patch_call = next(kwargs for method, path, kwargs in calls if method == "PATCH" and path == "recovery_plan_items")
    assert patch_call["body"]["exercise_id"] == "new-ex"


def test_plan_update_steps_file_validates_the_steps_alone(monkeypatch, tmp_path):
    """agent_log #56: --steps-file validated through a synthetic exercise item
    with no catalog link, so it failed the plan contract's own catalog check
    whatever steps were passed."""
    calls = []

    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return []

    steps = tmp_path / "steps.json"
    steps.write_text(json.dumps([
        {"name": " 90/90 hold ", "sets": 2, "duration_seconds": 45, "per_side": True},
        {"name": "Ankle circles", "reps": 10},
    ]))
    monkeypatch.setattr(injuries, "_request", request)
    injuries.cmd_plan_update(plan_update_args(steps_file=str(steps)))

    body = next(kw for method, path, kw in calls if method == "PATCH")["body"]
    assert [s["name"] for s in body["steps"]] == ["90/90 hold", "Ankle circles"]
    assert body["steps"][0]["duration_seconds"] == 45 and body["steps"][1]["reps"] == 10


def test_plan_update_steps_file_still_rejects_a_bad_step(monkeypatch, tmp_path):
    steps = tmp_path / "steps.json"
    steps.write_text(json.dumps([{"name": "Hold", "reps": 5, "duration_seconds": 30}]))
    monkeypatch.setattr(injuries, "_request", lambda *a, **k: [])
    with pytest.raises(SystemExit, match="exactly one dose measure"):
        injuries.cmd_plan_update(plan_update_args(steps_file=str(steps)))


def test_plan_update_unlink_with_none_does_not_require_create_flag(monkeypatch):
    calls = []

    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return []

    monkeypatch.setattr(injuries, "_request", request)
    injuries.cmd_plan_update(plan_update_args(exercise="none"))

    patch_call = next(kwargs for method, path, kwargs in calls if method == "PATCH" and path == "recovery_plan_items")
    assert patch_call["body"]["exercise_id"] is None


def test_format_period_renders_only_known_precision():
    assert format_period("2025-03-10", None, "day") == "2025-03-10"
    assert format_period("2025-03-10", None, "month") == "2025-03"
    assert format_period("2025-01-01", None, "year") == "2025"
    assert format_period("2025-01-01", "2026-03-01", "year") == "2025 → 2026"
    assert format_period("2025-03-14", "2025-04-28", "day") == "2025-03-14 → 2025-04-28"
    # An end that collapses to the same rendered value shows as a single date.
    assert format_period("2026-05-01", "2026-05-20", "month") == "2026-05"
    assert format_period(None, None, None) == ""


def test_note_records_span_and_precision(monkeypatch):
    body = capture_note_body(monkeypatch, note_args(
        note="Quiet since", pain=0, date="2025-03-14", until="2025-04-28", precision="day"))
    assert body["entry_date"] == "2025-03-14"
    assert body["entry_end_date"] == "2025-04-28"
    assert body["date_precision"] == "day"
    assert body["pain_level"] == 0


def test_note_requests_representation_and_prints_created_id(monkeypatch, capsys):
    captured = capture_note_request(monkeypatch, note_args(note="Felt better"))

    assert captured["method"] == "POST"
    assert captured["path"] == "injury_notes"
    assert captured["prefer"] == "return=representation"
    assert "logged note 86 on injury injury-1" in capsys.readouterr().out


def test_note_fails_when_post_returns_no_row(monkeypatch):
    with pytest.raises(SystemExit, match="note creation failed"):
        capture_note_request(monkeypatch, note_args(), rows=[])


def test_note_update_patches_exact_id_and_requires_a_returned_row(monkeypatch, capsys):
    captured = {}

    def request(method, path, **kwargs):
        captured.update(method=method, path=path, **kwargs)
        return [{"id": 86}]

    monkeypatch.setattr(injuries, "_request", request)
    injuries.cmd_note_update(note_update_args())

    assert captured == {
        "method": "PATCH",
        "path": "injury_notes",
        "params": {"id": "eq.86"},
        "body": {"note": "Corrected observation"},
        "prefer": "return=representation",
    }
    assert "updated note 86" in capsys.readouterr().out


def test_note_update_fails_when_note_id_is_missing(monkeypatch):
    monkeypatch.setattr(injuries, "_request", lambda *_args, **_kwargs: [])

    with pytest.raises(SystemExit, match="note 86 not found"):
        injuries.cmd_note_update(note_update_args())


def test_note_remove_deletes_exact_id_and_requires_a_returned_row(monkeypatch, capsys):
    captured = {}

    def request(method, path, **kwargs):
        captured.update(method=method, path=path, **kwargs)
        return [{"id": 89}]

    monkeypatch.setattr(injuries, "_request", request)
    injuries.cmd_note_remove(note_remove_args())

    assert captured == {
        "method": "DELETE",
        "path": "injury_notes",
        "params": {"id": "eq.89"},
        "prefer": "return=representation",
    }
    assert "removed note 89" in capsys.readouterr().out


def test_note_remove_fails_when_note_id_is_missing(monkeypatch):
    monkeypatch.setattr(injuries, "_request", lambda *_args, **_kwargs: [])

    with pytest.raises(SystemExit, match="note 89 not found"):
        injuries.cmd_note_remove(note_remove_args())


@pytest.mark.parametrize(
    ("command", "note_id", "extra_args"),
    [
        ("note-update", "not-an-id", ["--note", "Corrected observation"]),
        ("note-update", "0", ["--note", "Corrected observation"]),
        ("note-update", "-2", ["--note", "Corrected observation"]),
        ("note-remove", "not-an-id", []),
        ("note-remove", "0", []),
        ("note-remove", "-2", []),
    ],
)
def test_note_mutations_reject_invalid_ids_before_request(
    monkeypatch, command, note_id, extra_args
):
    requests = []
    monkeypatch.setattr(
        injuries,
        "_request",
        lambda *args, **kwargs: requests.append((args, kwargs)) or [{"id": 86}],
    )
    monkeypatch.setattr(injuries.sys, "argv", ["injuries.py", command, note_id, *extra_args])

    with pytest.raises(SystemExit) as exc:
        injuries.main()

    assert exc.value.code == 2
    assert requests == []


def test_note_span_without_start_defaults_to_today(monkeypatch):
    body = capture_note_body(monkeypatch, note_args(until="2026-08-01"))
    assert body["entry_date"] == "2026-07-14"
    assert body["entry_end_date"] == "2026-08-01"


def test_note_single_day_stays_span_free(monkeypatch):
    body = capture_note_body(monkeypatch, note_args(date="2026-07-10", pain=3))
    assert "entry_end_date" not in body
    assert "date_precision" not in body


def test_note_rejects_backwards_span(monkeypatch):
    with pytest.raises(SystemExit, match="on or after"):
        capture_note_body(monkeypatch, note_args(date="2026-07-10", until="2026-07-01"))


def test_note_rejects_malformed_date(monkeypatch):
    with pytest.raises(SystemExit, match="expected YYYY-MM-DD"):
        capture_note_body(monkeypatch, note_args(date="last may"))


def test_current_plan_week_uses_seven_day_phases():
    assert current_plan_week("2026-07-01", "2026-07-01") == 1
    assert current_plan_week("2026-07-01", "2026-07-07") == 1
    assert current_plan_week("2026-07-01", "2026-07-08") == 2
    assert current_plan_week("2026-07-01", "2026-06-30") == 0
    assert current_plan_week(None, "2026-07-01") is None


def test_notes_selects_and_prints_note_ids(monkeypatch, capsys):
    captured = {}

    def request(method, path, **kwargs):
        captured.update(method=method, path=path, **kwargs)
        return [{
            "id": 86,
            "entry_date": "2026-07-12",
            "source": "user",
            "pain_level": 3,
            "note": "Sore after running.",
        }]

    monkeypatch.setattr(injuries, "_request", request)
    cmd_notes(Namespace(injury_id="injury-1"))

    assert captured["params"]["select"].startswith("id,")
    output = capsys.readouterr().out
    assert "| id | when | source | pain | note |" in output
    assert "| 86 | 2026-07-12 | user | 3 | Sore after running. |" in output


def test_show_prints_injury_notes_and_phase_aware_plan(monkeypatch, capsys):
    def request(method, path, **kwargs):
        assert method == "GET"
        if path == "injuries":
            return [{
                "id": "injury-1",
                "name": "Knee pain",
                "body_area": "ankles",
                "status": "recovering",
                "severity": None,
                "started_at": None,
                "plan_started_at": "2026-07-13",
                "summary": "Running provokes symptoms.",
                "recovery_plan": "Build tolerance progressively.",
            }]
        if path == "injury_notes":
            assert kwargs["params"]["select"].startswith("id,")
            return [{
                "id": 86,
                "entry_date": "2026-07-12",
                "source": "user",
                "pain_level": 3,
                "note": "Sore after running.",
            }]
        if path == "recovery_plan_items":
            return [{
                "id": "item-1",
                "name": "Heel walks",
                "kind": "exercise",
                "start_week": 2,
                "weekly_target": 4,
                "green_min": 3,
                "yellow_min": 2,
                "target_sets": None,
                "target_reps": None,
                "steps": [{"name": "Heel walks", "sets": 2, "distance_m": 20}],
                "note": "Controlled pace.",
                "active": True,
                "exercise": None,
            }]
        raise AssertionError(path)

    monkeypatch.setattr(injuries, "_request", request)
    monkeypatch.setattr(injuries, "user_today", lambda: "2026-07-13")

    cmd_show(Namespace(injury_id="injury-1"))

    output = capsys.readouterr().out
    assert "Knee pain" in output
    assert "current plan week: 1" in output
    assert "| 86 | 2026-07-12 | user | 3 | Sore after running. |" in output
    assert "Sore after running." in output
    assert "Heel walks" in output
    assert "future" in output


@pytest.mark.parametrize(
    ("existing_start", "expected_start"),
    [(None, "2026-07-13"), ("2026-06-01", None)],
)
def test_plan_apply_sets_only_the_initial_plan_start(
    monkeypatch, tmp_path, existing_start, expected_start
):
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps({"approach": "Stack phases.", "items": [exercise()]}))
    patches = []

    def request(method, path, **kwargs):
        if method == "GET" and path == "injuries":
            return [{"id": "injury-1", "plan_started_at": existing_start}]
        if method == "GET" and path == "recovery_plan_items":
            return []
        if method == "GET" and path == "exercises":
            params = kwargs.get("params") or {}
            if params.get("name_key") == "eq.daily mobility routine":
                return [{"id": "ex-1", "name": "Daily Mobility Routine"}]
            return []
        if method == "PATCH" and path == "injuries":
            patches.append(kwargs["body"])
            return []
        if method == "POST" and path == "recovery_plan_items":
            return [{"id": "item-1"}]
        return []

    monkeypatch.setattr(injuries, "_request", request)
    monkeypatch.setattr(injuries, "user_today", lambda: "2026-07-13")
    cmd_plan_apply(Namespace(injury_id="injury-1", file=str(plan_file)))

    assert patches
    assert patches[0].get("plan_started_at") == expected_start


# ── phased frequency ───────────────────────────────────────────────────────
# One weekly_target cannot express "3x in week 1, then daily", which forced a
# second plan row per exercise. A phase overrides the scalars from its from_week.


def _plan(**item_overrides):
    return {"approach": "Ramp the frequency.", "items": [exercise(**item_overrides)]}


def test_plan_accepts_a_ramped_frequency():
    normalized = validate_plan_document(
        _plan(start_week=1, phases=[{"from_week": 2, "weekly_target": 7, "green_min": 6, "yellow_min": 4}])
    )
    assert normalized[0]["phases"] == [
        {"from_week": 2, "weekly_target": 7, "green_min": 6, "yellow_min": 4}
    ]


def test_plan_accepts_several_ascending_phases():
    normalized = validate_plan_document(
        _plan(start_week=1, phases=[
            {"from_week": 2, "weekly_target": 5, "green_min": 4, "yellow_min": 3},
            {"from_week": 4, "weekly_target": 7, "green_min": 6, "yellow_min": 4},
        ])
    )
    assert [p["from_week"] for p in normalized[0]["phases"]] == [2, 4]


def test_plan_normalizes_absent_and_empty_phases_to_none():
    assert validate_plan_document(_plan())[0]["phases"] is None
    assert validate_plan_document(_plan(phases=[]))[0]["phases"] is None


def test_plan_rejects_a_phase_starting_at_or_before_the_item():
    with pytest.raises(SystemExit, match="greater than start_week"):
        validate_plan_document(
            _plan(start_week=2, phases=[{"from_week": 2, "weekly_target": 7, "green_min": 6, "yellow_min": 4}])
        )


def test_plan_rejects_phases_that_do_not_ascend():
    with pytest.raises(SystemExit, match="the previous calendar phase"):
        validate_plan_document(
            _plan(start_week=1, phases=[
                {"from_week": 4, "weekly_target": 7, "green_min": 6, "yellow_min": 4},
                {"from_week": 2, "weekly_target": 5, "green_min": 4, "yellow_min": 3},
            ])
        )


def test_plan_rejects_a_phase_with_inconsistent_thresholds():
    with pytest.raises(SystemExit, match="yellow_min <= green_min <= weekly_target"):
        validate_plan_document(
            _plan(start_week=1, phases=[{"from_week": 2, "weekly_target": 3, "green_min": 6, "yellow_min": 4}])
        )


def test_plan_requires_every_threshold_on_a_phase():
    # A ramp changes what counts as an acceptable dose, so inheriting the
    # previous phase's thresholds would grade week 2 by week 1's standard.
    with pytest.raises(SystemExit, match="green_min"):
        validate_plan_document(_plan(start_week=1, phases=[{"from_week": 2, "weekly_target": 7}]))


def test_plan_rejects_more_phases_than_the_ceiling():
    steps = [
        {"from_week": w, "weekly_target": 7, "green_min": 6, "yellow_min": 4}
        for w in range(2, 2 + injuries.MAX_PHASES + 1)
    ]
    with pytest.raises(SystemExit, match="at most"):
        validate_plan_document(_plan(start_week=1, phases=steps))


def test_plan_rejects_phases_on_a_constraint_item():
    plan = {"approach": "Avoid.", "items": [{
        "name": "No downhill running", "kind": "constraint", "start_week": 1,
        "phases": [{"from_week": 2, "weekly_target": 7, "green_min": 6, "yellow_min": 4}],
    }]}
    with pytest.raises(SystemExit, match="constraint"):
        validate_plan_document(plan)


# ── phase resolution (mirrors resolveItemTargets in lib/injuryStats.ts) ──────


def test_resolve_targets_uses_the_scalars_before_any_phase_starts():
    row = {"weekly_target": 3, "green_min": 3, "yellow_min": 2,
           "phases": [{"from_week": 2, "weekly_target": 7, "green_min": 6, "yellow_min": 4}]}
    assert injuries.resolve_targets(row, 1) == {"weekly_target": 3, "green_min": 3, "yellow_min": 2}


def test_resolve_targets_switches_once_the_phase_begins():
    row = {"weekly_target": 3, "green_min": 3, "yellow_min": 2,
           "phases": [{"from_week": 2, "weekly_target": 7, "green_min": 6, "yellow_min": 4}]}
    assert injuries.resolve_targets(row, 2) == {"weekly_target": 7, "green_min": 6, "yellow_min": 4}
    assert injuries.resolve_targets(row, 9) == {"weekly_target": 7, "green_min": 6, "yellow_min": 4}


def test_resolve_targets_takes_the_last_phase_that_has_started():
    row = {"weekly_target": 3, "green_min": 3, "yellow_min": 2, "phases": [
        {"from_week": 2, "weekly_target": 5, "green_min": 4, "yellow_min": 3},
        {"from_week": 4, "weekly_target": 7, "green_min": 6, "yellow_min": 4},
    ]}
    assert injuries.resolve_targets(row, 3)["weekly_target"] == 5
    assert injuries.resolve_targets(row, 4)["weekly_target"] == 7


def test_resolve_targets_falls_back_to_scalars_without_a_plan_week():
    # A legacy plan with no start date cannot show that any phase has begun.
    row = {"weekly_target": 3, "green_min": 3, "yellow_min": 2,
           "phases": [{"from_week": 2, "weekly_target": 7, "green_min": 6, "yellow_min": 4}]}
    assert injuries.resolve_targets(row, None)["weekly_target"] == 3


def test_phases_text_renders_the_ramp():
    row = {"phases": [{"from_week": 2, "weekly_target": 7, "green_min": 6, "yellow_min": 4}]}
    assert injuries.phases_text(row) == "w2: 7 (4-6)"
    assert injuries.phases_text({"phases": None}) == ""


# --- plan_item_dose_text (agent_log #26) -----------------------------------
# recovery_plan_items has no duration column, so a timed or measured dose lives
# in `steps` and target_reps holds a placeholder 1. Rendering the columns raw
# printed a 3 x 45-second wall sit as "3x1".

def test_dose_text_reads_a_timed_hold_from_its_step():
    row = {"target_sets": 3, "target_reps": 1, "steps": [
        {"name": "Wall sit hold", "sets": 3, "reps": None,
         "duration_seconds": 45, "distance_m": None, "per_side": False},
    ]}
    assert injuries.plan_item_dose_text(row) == "3 × 45 sec"


def test_dose_text_reads_a_distance_step():
    row = {"target_sets": 2, "target_reps": 1, "steps": [
        {"name": "Heel walks", "sets": 2, "reps": None,
         "duration_seconds": None, "distance_m": 20, "per_side": None},
    ]}
    assert injuries.plan_item_dose_text(row) == "2 × 20 m"


def test_dose_text_borrows_the_item_set_count_when_the_step_omits_one():
    row = {"target_sets": 3, "target_reps": 1, "steps": [
        {"name": "Hold", "sets": None, "reps": None,
         "duration_seconds": 30, "distance_m": None, "per_side": None},
    ]}
    assert injuries.plan_item_dose_text(row) == "3 × 30 sec"


def test_dose_text_names_every_movement_of_a_multi_step_routine():
    # No single number is right for four different stretches, so none is shown.
    row = {"target_sets": 2, "target_reps": 1, "steps": [
        {"name": "Calf stretch", "sets": 2, "reps": None,
         "duration_seconds": 30, "distance_m": None, "per_side": True},
        {"name": "Ankle circles", "sets": None, "reps": 10,
         "duration_seconds": None, "distance_m": None, "per_side": True},
    ]}
    assert injuries.plan_item_dose_text(row) == (
        "Calf stretch 2 × 30 sec / side; Ankle circles 10 reps / side"
    )


def test_dose_text_falls_back_to_the_columns_without_steps():
    assert injuries.plan_item_dose_text(
        {"target_sets": 3, "target_reps": 15, "steps": None}) == "3x15"
    assert injuries.plan_item_dose_text(
        {"target_sets": None, "target_reps": None, "steps": None}) == ""


def test_dose_text_drops_a_trailing_zero_from_a_float_duration():
    row = {"target_sets": None, "target_reps": None, "steps": [
        {"name": "Hold", "sets": 2, "reps": None,
         "duration_seconds": 45.0, "distance_m": None, "per_side": None},
    ]}
    assert injuries.plan_item_dose_text(row) == "2 × 45 sec"


# ── symptom-gated phases ─────────────────────────────────────────────────────

def _gate(**overrides):
    gate = {"kind": "pain_clear", "max_pain": 1, "clear_days": 14,
            "note_id": None, "condition": None}
    gate.update(overrides)
    return gate


def _gated_phase(**overrides):
    phase = {"gate": _gate(), "applied_on": None,
             "weekly_target": 3, "green_min": 2, "yellow_min": 1}
    phase.update(overrides)
    return phase


def test_plan_accepts_a_symptom_gated_phase():
    normalized = validate_plan_document(_plan(start_week=1, phases=[_gated_phase()]))
    assert normalized[0]["phases"] == [_gated_phase()]


def test_plan_rejects_a_phase_carrying_both_from_week_and_gate():
    with pytest.raises(SystemExit, match="exactly one of from_week or gate"):
        validate_plan_document(_plan(phases=[_gated_phase(from_week=2)]))


def test_plan_rejects_a_gate_with_a_bad_kind_or_range():
    with pytest.raises(SystemExit, match="gate.kind"):
        validate_plan_document(_plan(phases=[_gated_phase(gate=_gate(kind="date"))]))
    with pytest.raises(SystemExit, match="gate.max_pain"):
        validate_plan_document(_plan(phases=[_gated_phase(gate=_gate(max_pain=11))]))
    with pytest.raises(SystemExit, match="gate.clear_days"):
        validate_plan_document(_plan(phases=[_gated_phase(gate=_gate(clear_days=0))]))


def test_plan_rejects_applied_on_outside_a_gated_phase():
    with pytest.raises(SystemExit, match="applied_on only applies to a gated phase"):
        validate_plan_document(_plan(phases=[
            {"from_week": 2, "weekly_target": 7, "green_min": 6, "yellow_min": 4,
             "applied_on": "2026-08-16"},
        ]))


def test_gated_phases_sit_outside_the_calendar_ascending_chain():
    normalized = validate_plan_document(_plan(start_week=1, phases=[
        _gated_phase(),
        {"from_week": 2, "weekly_target": 7, "green_min": 6, "yellow_min": 4},
    ]))
    assert len(normalized[0]["phases"]) == 2


def test_resolve_targets_ignores_a_pending_gate_however_late_the_week():
    row = {"weekly_target": 7, "green_min": 6, "yellow_min": 4,
           "phases": [_gated_phase()]}
    assert injuries.resolve_targets(row, 40, "2026-07-05")["weekly_target"] == 7


def test_resolve_targets_applies_a_gated_phase_from_its_applied_week():
    row = {"weekly_target": 4, "green_min": 3, "yellow_min": 2,
           "phases": [_gated_phase(applied_on="2026-08-16")]}
    # Plan started 2026-07-05, applied 2026-08-16 = week 7: week 6 keeps the
    # acute dose, week 7 steps down.
    assert injuries.resolve_targets(row, 6, "2026-07-05")["weekly_target"] == 4
    assert injuries.resolve_targets(row, 7, "2026-07-05") == {
        "weekly_target": 3, "green_min": 2, "yellow_min": 1}


def test_gate_status_counts_clean_days_from_the_day_after_the_last_flare():
    # A hypothetical taper: last entry above 1/10 on 03-04 → clean
    # run starts 03-05, earliest eligible 03-18.
    entries = [
        {"entry_date": "2025-03-04", "entry_end_date": None, "pain_level": 3},
        {"entry_date": "2025-03-05", "entry_end_date": None, "pain_level": 1},
        {"entry_date": "2025-03-06", "entry_end_date": None, "pain_level": 0},
    ]
    status = injuries.gate_status(_gated_phase(), entries, "2025-03-06", "2025-02-23")
    assert status["state"] == "pending"
    assert status["clean_days"] == 2
    assert status["eligible_on"] == "2025-03-18"


def test_gate_status_counts_spans_at_their_end_and_reports_eligibility():
    entries = [{"entry_date": "2026-07-20", "entry_end_date": "2026-08-01", "pain_level": 3}]
    status = injuries.gate_status(_gated_phase(), entries, "2026-08-15", "2026-07-05")
    assert status["state"] == "eligible"
    assert status["eligible_on"] == "2026-08-15"


def test_gate_status_flags_a_flare_after_application():
    applied = _gated_phase(applied_on="2026-08-16")
    entries = [{"entry_date": "2026-08-19", "entry_end_date": None, "pain_level": 3}]
    status = injuries.gate_status(applied, entries, "2026-08-20", "2026-07-05")
    assert status["state"] == "applied"
    assert status["flare_after"] == "2026-08-19"


def test_phases_text_renders_gated_steps_with_their_clock():
    row = {"phases": [_gated_phase()]}
    entries = [{"entry_date": "2025-03-04", "entry_end_date": None, "pain_level": 3}]
    text = injuries.phases_text(row, "2025-02-23", entries, "2025-03-06")
    assert "gate <=1/10 x14d -> 3 (1-2)" in text
    assert "clean 2/14d, eligible 2025-03-18" in text


# ── standalone habits ─────────────────────────────────────────────────────────

def _habit_requests(monkeypatch, responses, today="2026-07-15"):
    calls = []

    def request(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return responses(method, path, kwargs)

    monkeypatch.setattr(injuries, "_request", request)
    monkeypatch.setattr(injuries, "user_today", lambda: today)
    return calls


def test_habit_add_creates_an_injury_less_habit(monkeypatch, capsys):
    def responses(method, path, kwargs):
        if method == "GET":
            return []
        return [{"id": "habit-1"}]

    calls = _habit_requests(monkeypatch, responses)
    injuries.cmd_habit_add(Namespace(name="  Morning mobility ", target="5", note="12 min video"))
    post = next(kwargs for method, path, kwargs in calls if method == "POST")
    assert post["body"] == {"injury_id": None, "kind": "habit", "name": "Morning mobility",
                            "weekly_target": 5, "note": "12 min video"}
    assert "created habit habit-1" in capsys.readouterr().out


def test_habit_add_refuses_a_duplicate_name(monkeypatch):
    def responses(method, path, kwargs):
        return [{"id": "habit-1", "name": "Morning Mobility", "active": False}]

    calls = _habit_requests(monkeypatch, responses)
    with pytest.raises(SystemExit, match="already exists"):
        injuries.cmd_habit_add(Namespace(name="morning mobility", target="5", note=None))
    assert all(method != "POST" for method, _, _ in calls)


@pytest.mark.parametrize("target", ["0", "8", "x"])
def test_habit_add_rejects_an_out_of_range_target(monkeypatch, target):
    _habit_requests(monkeypatch, lambda *_: [])
    with pytest.raises(SystemExit, match="target"):
        injuries.cmd_habit_add(Namespace(name="Stretching", target=target, note=None))


def test_habit_update_only_touches_standalone_items(monkeypatch, capsys):
    calls = _habit_requests(monkeypatch, lambda *_: [{"id": "habit-1"}])
    injuries.cmd_habit_update(Namespace(id="habit-1", name=None, target="3", note="none", active="false"))
    method, path, kwargs = calls[0]
    assert (method, path) == ("PATCH", "recovery_plan_items")
    assert kwargs["params"] == {"id": "eq.habit-1", "injury_id": "is.null"}
    assert kwargs["body"]["weekly_target"] == 3
    assert kwargs["body"]["note"] is None
    assert kwargs["body"]["active"] is False


def test_habit_update_reports_an_injury_item(monkeypatch):
    _habit_requests(monkeypatch, lambda *_: [])
    with pytest.raises(SystemExit, match="no standalone habit"):
        injuries.cmd_habit_update(Namespace(id="item-1", name="X", target=None, note=None, active=None))


def test_check_defaults_to_the_users_local_date(monkeypatch):
    calls = _habit_requests(monkeypatch, lambda *_: [{"id": 1}], today="2026-07-15")
    injuries.cmd_check(Namespace(item_id="habit-1", date=None))
    assert calls[0][2]["body"] == {"item_id": "habit-1", "source": "chat", "done_date": "2026-07-15"}


def test_uncheck_deletes_that_days_check(monkeypatch, capsys):
    calls = _habit_requests(monkeypatch, lambda *_: [{"id": 1}], today="2026-07-15")
    injuries.cmd_uncheck(Namespace(item_id="habit-1", date="2026-07-14"))
    method, path, kwargs = calls[0]
    assert (method, path) == ("DELETE", "plan_item_checks")
    assert kwargs["params"] == {"item_id": "eq.habit-1", "done_date": "eq.2026-07-14"}
    assert "unchecked item habit-1 on 2026-07-14" in capsys.readouterr().out


def test_habits_lists_this_weeks_days(monkeypatch, capsys):
    def responses(method, path, kwargs):
        if path == "recovery_plan_items":
            return [{"id": "habit-1", "name": "Morning mobility", "weekly_target": 5,
                     "note": "a|b", "active": True}]
        # Wednesday 2026-07-15: the week runs Mon 13 to Sun 19; a year of
        # history is read for unlock rules.
        assert kwargs["params"]["done_date"] == "gte.2025-07-07"
        return [{"item_id": "habit-1", "done_date": "2026-07-13"},
                {"item_id": "habit-1", "done_date": "2026-07-15"}]

    _habit_requests(monkeypatch, responses, today="2026-07-15")
    injuries.cmd_habits(Namespace())
    out = capsys.readouterr().out
    assert "week 2026-07-13 to 2026-07-19" in out
    assert "| habit-1 | Morning mobility | v1 | current | 2 | 5 | yes | Mon, Wed | a\\|b |" in out


# ── habit versions ────────────────────────────────────────────────────────────

V1 = {"id": "v1", "name": "Morning mobility", "weekly_target": 5, "note": "stage 1", "active": True,
      "family_id": None, "version": 1, "started_on": None, "steps": [{"name": "Hold", "duration_seconds": 30}],
      "exercise_id": "ex-1", "unlock_rule": None}
V2 = {"id": "v2", "name": "Morning mobility", "weekly_target": 5, "note": "stage 2", "active": False,
      "family_id": "v1", "version": 2, "started_on": None, "steps": None, "exercise_id": "ex-1",
      "unlock_rule": {"weeks": 2, "min_per_week": 3}}


def test_version_states():
    family = [dict(V1, family_id="v1"), V2]
    assert injuries.habit_version_state(family[0], family) == "current"
    assert injuries.habit_version_state(V2, family) == "upcoming"
    started = [dict(V1, family_id="v1", active=False), dict(V2, active=True, started_on="2026-07-20")]
    assert injuries.habit_version_state(started[0], started) == "retired"
    assert injuries.habit_version_state(started[1], started) == "current"


def test_weeks_at_minimum_counts_finished_weeks_and_a_reached_current_week():
    # Wed 2026-07-15. Weeks of 6 Jul and 29 Jun have 3 days each; this week 1.
    days = {"2026-07-06", "2026-07-07", "2026-07-08", "2026-06-29", "2026-06-30", "2026-07-01",
            "2026-07-13"}
    assert injuries.weeks_at_minimum(days, 3, "2026-07-15") == 2
    assert injuries.weeks_at_minimum(days | {"2026-07-14", "2026-07-15"}, 3, "2026-07-15") == 3


def _version_args(**overrides):
    args = {"id": "v1", "name": None, "target": None, "note": "stage 2", "steps_file": None,
            "exercise": None, "unlock_weeks": 6, "unlock_min": 2, "unlock_note": "and touch your toes"}
    args.update(overrides)
    return Namespace(**args)


def test_habit_version_creates_a_locked_next_version_in_the_family(monkeypatch, capsys):
    def responses(method, path, kwargs):
        if method == "GET":
            return [dict(V1)]
        if method == "POST":
            return [{"id": "new-v2"}]
        return []

    calls = _habit_requests(monkeypatch, responses)
    injuries.cmd_habit_version(_version_args())
    patch = next(kw for m, p, kw in calls if m == "PATCH")
    assert patch["body"] == {"family_id": "v1"}  # the original joins its own family
    body = next(kw for m, p, kw in calls if m == "POST")["body"]
    assert body["family_id"] == "v1" and body["version"] == 2 and body["active"] is False
    assert body["unlock_rule"] == {"weeks": 6, "min_per_week": 2, "note": "and touch your toes"}
    assert body["steps"] == V1["steps"] and body["exercise_id"] == "ex-1"
    assert "Morning mobility v2 (upcoming)" in capsys.readouterr().out


def test_habit_version_refuses_a_second_upcoming_version(monkeypatch):
    _habit_requests(monkeypatch, lambda m, p, kw: [dict(V1, family_id="v1"), dict(V2)] if m == "GET" else [])
    with pytest.raises(SystemExit, match="already has an upcoming version"):
        injuries.cmd_habit_version(_version_args())


def _promote_responses(checks):
    def responses(method, path, kwargs):
        if method == "GET" and path == "recovery_plan_items":
            return [dict(V1, family_id="v1"), dict(V2)]
        if method == "GET" and path == "plan_item_checks":
            return checks
        return []
    return responses


def test_habit_promote_refuses_while_locked(monkeypatch):
    _habit_requests(monkeypatch, _promote_responses([]), today="2026-07-15")
    with pytest.raises(SystemExit, match="locked: 0/2 weeks at 3\\+"):
        injuries.cmd_habit_promote(Namespace(id="v2", force=False))


def test_habit_promote_starts_the_version_once_unlocked(monkeypatch, capsys):
    days = ["2026-07-06", "2026-07-07", "2026-07-08", "2026-06-29", "2026-06-30", "2026-07-01"]
    checks = [{"item_id": "v1", "done_date": d} for d in days]
    calls = _habit_requests(monkeypatch, _promote_responses(checks), today="2026-07-15")
    injuries.cmd_habit_promote(Namespace(id="v2", force=False))
    patches = [(kw["params"]["id"], kw["body"]) for m, p, kw in calls if m == "PATCH"]
    assert patches[0][0] == "eq.v1" and patches[0][1]["active"] is False
    assert patches[1][0] == "eq.v2" and patches[1][1]["active"] is True
    assert patches[1][1]["started_on"] == "2026-07-15"


def test_habit_promote_force_skips_the_lock(monkeypatch):
    calls = _habit_requests(monkeypatch, _promote_responses([]), today="2026-07-15")
    injuries.cmd_habit_promote(Namespace(id="v2", force=True))
    assert any(kw["body"].get("active") is True for m, p, kw in calls if m == "PATCH")


def test_habit_promote_puts_the_old_version_back_if_the_switch_fails(monkeypatch):
    base = _promote_responses([])

    def responses(method, path, kwargs):
        if method == "PATCH" and kwargs["params"]["id"] == "eq.v2":
            raise SystemExit("request failed (503): invented outage")
        return base(method, path, kwargs)

    calls = _habit_requests(monkeypatch, responses, today="2026-07-15")
    with pytest.raises(SystemExit, match="invented outage"):
        injuries.cmd_habit_promote(Namespace(id="v2", force=True))
    patches = [(kw["params"]["id"], kw["body"]["active"]) for m, p, kw in calls if m == "PATCH"]
    # retired, the failed start, then restored: the habit keeps a current version
    assert patches == [("eq.v1", False), ("eq.v2", True), ("eq.v1", True)]


def test_habit_update_writes_steps_and_unlock_rule(monkeypatch, tmp_path):
    steps = tmp_path / "steps.json"
    steps.write_text(json.dumps([{"name": "Cossack squat", "sets": 2, "reps": 6, "per_side": True}]))
    calls = _habit_requests(monkeypatch, lambda *_: [{"id": "v2"}])
    injuries.cmd_habit_update(Namespace(id="v2", name=None, target=None, note=None, active=None,
                                        steps_file=str(steps), exercise=None,
                                        unlock_weeks=4, unlock_min=3, unlock_note=None))
    body = calls[0][2]["body"]
    assert body["steps"][0]["name"] == "Cossack squat"
    assert body["unlock_rule"] == {"weeks": 4, "min_per_week": 3}


# ── Stretch catalog ──────────────────────────────────────────────────────────
# The same normalization cases are asserted for the app's normalizeMovementName
# (app/src/renderer/src/lib/__tests__/glyphs.test.ts): the agent names steps,
# the app matches them to figures, and the two must agree.
@pytest.mark.parametrize("name,expected", [
    ("Child's Pose", "child pose"),
    ("Doorway stretch (left arm)", "doorway stretch left arm"),
    ("90/90 switches", "90 90 switche"),
    ("Pigeon pose hold", "pigeon pose"),
    ("Hip circles", "hip circle"),
    ("Triceps Press", "tricep press"),
    ("Thread the needle", "thread needle"),
    ("Tibialis raises", "tibialis raise"),
])
def test_normalize_movement_name_matches_the_app(name, expected):
    assert injuries.normalize_movement_name(name) == expected


def test_stretch_catalog_entries_are_complete_and_unambiguous():
    owner = {}
    for entry in injuries.load_stretch_catalog():
        assert set(entry) == {"name", "pose", "kind", "targets", "aliases"}
        assert entry["kind"] in {"stretch", "mobility"}
        assert entry["targets"]
        for label in [entry["name"], *entry["aliases"]]:
            key = injuries.normalize_movement_name(label)
            assert owner.setdefault(key, entry["pose"]) == entry["pose"], label


@pytest.mark.parametrize("name,pose", [
    ("Psoas lunge", "hipFlexor"),
    ("BENT-KNEE calf stretch", "wallCalfBent"),
    ("Calf stretch at the wall, bent knee", "wallCalfBent"),
    ("Straight-knee calf stretch on the wall", "wallCalf"),
    ("Downward dog with a calf stretch", "downDog"),
    ("Seated 90/90 hip stretch", "ninetyNinety"),
    ("Frog stretch, wide knees", "frog"),
])
def test_stretch_entry_for_matches_the_app(name, pose):
    # Same cases as the app's stretchPoseFor test.
    assert injuries.stretch_entry_for(name)["pose"] == pose


def test_stretch_entry_for_leaves_exercises_alone():
    assert injuries.stretch_entry_for("Bench press") is None
    assert injuries.stretch_entry_for("Frog jumps") is None  # one-word alias, not a stretch name


def test_stretch_list_filters_by_query_and_kind(capsys):
    injuries.cmd_stretch_list(Namespace(query="adductors", kind="mobility"))
    out = capsys.readouterr().out
    assert "| Cossack squat | mobility |" in out
    assert "Butterfly stretch" not in out  # a stretch, not a mobility drill
    injuries.cmd_stretch_list(Namespace(query="no such move", kind=None))
    assert "no catalog entry matches" in capsys.readouterr().out


def test_validate_steps_notes_an_uncatalogued_stretch(capsys):
    steps = injuries.validate_steps([
        {"name": "Couch stretch", "duration_seconds": 60},
        {"name": "Scorpion stretch", "reps": 8},
        {"name": "Goblet squat", "reps": 10},
    ], "items[0].steps")
    assert [s["name"] for s in steps] == ["Couch stretch", "Scorpion stretch", "Goblet squat"]
    err = capsys.readouterr().err
    assert "'Scorpion stretch'" in err
    assert "Couch stretch" not in err
