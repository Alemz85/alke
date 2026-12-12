// Shared types between main, preload, and renderer processes.
// Numeric columns from PostgREST may arrive as strings; db.ts normalizes them
// to numbers before they cross the IPC boundary, so these types describe the
// *normalized* shape the renderer can rely on.

export interface Workout {
  id: string
  external_id: string | null
  type: string
  start_at: string
  end_at: string | null
  duration_s: number | null
  distance_m: number | null
  energy_kcal: number | null
  avg_hr: number | null
  max_hr: number | null
  source: string | null
  // --- Owner-entered indoor-cardio EF inputs (migration 20260830120000) ---
  // Indoor sessions carry no trustworthy distance, so they never reached the
  // Zone-2 model's efficiency channel. These three fields are the manual way in,
  // one per machine. Nothing in the ingest path writes them, so a Health Auto
  // Export re-delivery cannot overwrite them. `null` always means "not logged"
  // — never zero — and db.ts normalizes an absent column to null too, so the
  // app keeps working against a database where the migration is not applied yet.
  // Declared OPTIONAL for that same reason: a row read from a pre-migration
  // schema genuinely has no such property, and `undefined` is the honest type for
  // it. Read them as `?? null`.
  /** Average power in watts, read off an indoor bike console. Feeds power EF (W/bpm). */
  manual_avg_watts?: number | null
  /** True distance in metres; SUPERSEDES `distance_m` when computing EF. */
  manual_distance_m?: number | null
  /** Treadmill grade in percent. Required (and must be near-flat) for treadmill EF. */
  manual_incline_pct?: number | null
  // `raw` (the ingest archive column) is intentionally NOT projected here —
  // nothing in the app reads it; db.ts's WORKOUT_COLUMNS omits it too.
  // Joined from computed_workout (left join — may be null if not yet computed)
  computed: ComputedWorkout | null
}

/**
 * The only columns updateWorkoutManualInputs may write. Every field is
 * optional; an explicit `null` CLEARS the stored value (that is how the UI
 * un-logs a mistyped entry), while an omitted field is left untouched.
 */
export interface WorkoutManualInputsPatch {
  manual_avg_watts?: number | null
  manual_distance_m?: number | null
  manual_incline_pct?: number | null
}

export interface WorkoutHrSample {
  workout_id: string
  offset_s: number
  bpm: number
}

// One detected swim set (ingest-derived from HAE per-second swim series).
// Pace/SWOLF are intentionally NOT stored — derive via renderer lib/swimSets.ts.
export interface SwimSet {
  workout_id: string
  set_index: number
  start_offset_s: number
  duration_s: number
  distance_m: number
  strokes: number
  rest_after_s: number | null
}

export interface ComputedWorkout {
  workout_id: string
  time_in_zones: Record<string, unknown> | null
  trimp: number | null
  /** Speed efficiency factor: metres per minute, per beat. */
  ef: number | null
  /**
   * Cycling power efficiency factor: WATTS per beat, from `manual_avg_watts`.
   * A different unit from `ef` — never compare, average, or chart the two on one
   * axis. Its own column for exactly that reason (migration 20260830120000).
   * Optional for the same pre-migration reason as the workout manual_* fields.
   */
  power_ef?: number | null
  decoupling_pct: number | null
  hrr60: number | null
  computed_at: string | null
}

// One downsampled GPS point on a workout's route polyline, ordered by `seq`.
export interface RoutePoint {
  seq: number
  lat: number
  lon: number
  elevation_m: number | null
}

// Reverse-geocoded location for a workout (workout_geo table).
export interface WorkoutGeo {
  city: string | null
  country: string | null
  admin: string | null
  lat: number
  lon: number
}

/** Lightweight batched geography projection for history/summary views. */
export interface WorkoutPlace {
  workout_id: string
  city: string | null
  country: string | null
  admin: string | null
}

export interface WorkoutDetail {
  workout: Omit<Workout, 'computed'>
  hrSamples: WorkoutHrSample[]
  swimSets: SwimSet[]
  computed: ComputedWorkout | null
  route: RoutePoint[]
  geo: WorkoutGeo | null
}

export interface DailyMetric {
  date: string
  resting_hr: number | null
  hrv_sdnn_ms: number | null
  respiratory_rate: number | null
  sleep_start: string | null
  sleep_end: string | null
  sleep_duration_min: number | null
  sleep_stages: Record<string, unknown> | null
  vo2max: number | null
  steps: number | null
  active_energy_kcal: number | null
  wrist_temp_deviation_c: number | null
  weight_kg: number | null
  /** Body fat as a percentage 0-100 (not a 0-1 fraction), paired with weight_kg. */
  body_fat_pct: number | null
  walking_running_distance_m: number | null
  /** Watch-tracked TOTAL daily cycling distance, incl. unrecorded rides. NULL before 2026-08-26 (ingest started then; history not backfilled). */
  cycling_distance_m: number | null
  flights_climbed: number | null
}

export interface ComputedDaily {
  date: string
  trimp_total: number | null
  ctl: number | null
  atl: number | null
  tsb: number | null
  acwr: number | null
  rhr_baseline_60d: number | null
  rhr_dev: number | null
  hrv_baseline_60d: number | null
  hrv_dev: number | null
  flags: Flag[] | null
  computed_at: string | null
}

export const ZONE2_BAND_MODES = ['fitness', 'fixed'] as const
export type Zone2BandMode = (typeof ZONE2_BAND_MODES)[number]

export const USER_SEXES = ['male', 'female', 'other'] as const
export type UserSex = (typeof USER_SEXES)[number]

export interface UserConfig {
  id: number
  hr_max: number | null
  swim_hr_offset: number | null
  zone2_low_frac: number | null
  zone2_high_frac: number | null
  // 'fitness' (default): the nightly job moves the Zone 2 band with watch VO2max
  // (metrics/models.py fitness_z2_band), keeping the low..high width. 'fixed':
  // zone2_low_frac..zone2_high_frac as entered. Null on a pre-migration database.
  zone2_band_mode: Zone2BandMode | null
  zone2_weekly_target_min: number
  sleep_goal_min: number
  bedtime_goal_min: number
  weekly_min_sessions: Record<string, unknown> | null
  timezone: string | null
  // Free-text personal context the user maintains on the Profile tab; read by
  // the chat agent so it knows who it's coaching.
  about_me: string | null
  // Structured identity fields for the Profile "About me" card. All nullable
  // until the owner fills them in Settings; age is never stored — it's
  // computed from birthdate at read time (see lib/profileStats.ts).
  sex: UserSex | null
  birthdate: string | null
  height_cm: number | null
  // Daily protein target in grams, nullable until the owner sets one in
  // Settings. Check constraint on the column: 0 < x < 400.
  protein_target_g: number | null
}

// Editable subset of UserConfig — excludes `id`, which is fixed at 1.
export type UserConfigPatch = Partial<
  Pick<
    UserConfig,
    | 'hr_max'
    | 'swim_hr_offset'
    | 'zone2_low_frac'
    | 'zone2_high_frac'
    | 'zone2_band_mode'
    | 'zone2_weekly_target_min'
    | 'sleep_goal_min'
    | 'bedtime_goal_min'
    | 'weekly_min_sessions'
    | 'timezone'
    | 'about_me'
    | 'sex'
    | 'birthdate'
    | 'height_cm'
    | 'protein_target_g'
  >
>

export interface Flag {
  type: string
  message: string
  severity?: 'info' | 'warn'
  [key: string]: unknown
}

export interface DbStatus {
  connected: boolean
  error?: string
}

// Blood panels / lab reports (migration 20260805010000_blood_panels.sql). The
// source PDFs never leave the owner's disk — only extracted results are stored,
// so nothing here carries an identifier. Read-only in the app: panels are
// imported by scripts/import_blood_panel.py from a reviewed JSON transcription.
export interface BloodMarker {
  id: string
  panel_id: string
  /** Canonical analyte key ('hemoglobin', 'ferritin') — stable across labs and languages. */
  code: string
  /** The analyte name exactly as the report printed it, e.g. 'HGB'. */
  label_raw: string
  category: string | null
  value_num: number | null
  /** Set when the result isn't a plain number, e.g. '< 0.4'. Prefer it for display. */
  value_text: string | null
  unit: string | null
  ref_low: number | null
  ref_high: number | null
  /** The reference range as printed. Always shown — many ranges are prose, not bounds. */
  ref_text: string | null
  /** Null when no comparison was possible; never guessed. */
  flag: 'low' | 'normal' | 'high' | 'abnormal' | null
  method: string | null
  position: number
}

export interface BloodPanel {
  id: string
  /** Sample/accession date — the axis panels are ordered and trended on. */
  collected_on: string
  lab: string | null
  panel_name: string
  source_file: string | null
  notes: string | null
  created_at: string | null
  updated_at: string | null
  markers: BloodMarker[]
}

export interface Injury {
  id: string
  name: string
  body_area: string | null
  status: 'active' | 'recovering' | 'resolved'
  severity: 'mild' | 'moderate' | 'severe' | null
  started_at: string | null
  // Start of the current recovery plan, distinct from injury onset.
  plan_started_at: string | null
  resolved_at: string | null
  summary: string | null
  recovery_plan: string | null
  created_at: string | null
  updated_at: string | null
}

export const INJURY_CONTEXTS = ['during_workout', 'post_workout', 'at_rest', 'on_waking'] as const
export type InjuryNoteContext = (typeof INJURY_CONTEXTS)[number]

// A log entry can describe a single day or a SPAN. date_precision governs how
// both endpoints are read/rendered so an approximate date ("~2025") is never
// shown as a precise one.
export const INJURY_DATE_PRECISIONS = ['day', 'month', 'year'] as const
export type InjuryDatePrecision = (typeof INJURY_DATE_PRECISIONS)[number]

export interface InjuryLogEntry {
  id: number
  injury_id: string
  // Start of the period the note is about (single day when entry_end_date is null).
  entry_date: string
  // Inclusive end of the period; null = a single-day note.
  entry_end_date: string | null
  // How coarse entry_date/entry_end_date are: exact day, a month, or a year.
  date_precision: InjuryDatePrecision
  noted_at: string | null
  source: string | null
  note: string
  pain_level: number | null
  context: string[] | null
  workout_id: string | null
}

// User quick log from the Injuries tab (source is set to 'user' by the main
// process — not caller-controlled).
export interface NewInjuryLog {
  injury_id: string
  note: string
  pain_level: number | null
  context: InjuryNoteContext[]
  workout_id?: string | null
  entry_date?: string // YYYY-MM-DD, defaults to today
}

export interface RecoveryPlanStep {
  name: string
  sets: number | null
  reps: number | null
  duration_seconds: number | null
  distance_m: number | null
  per_side: boolean | null
  note: string | null
}

/**
 * Symptom gate on a phase step. The clinically normal taper is not "week 5"
 * but "once two clean weeks pass" — a condition, not a date. The gate holds
 * that condition so the clean-day clock is computable from the injury log,
 * but the step is only IN FORCE once someone stamps `applied_on`: agreed
 * gates carry judgment clauses ("confirmed under normal daily load") that no
 * query can evaluate, so application stays an explicit act.
 */
export interface RecoveryPhaseGate {
  kind: 'pain_clear'
  /** Log entries with pain_level strictly above this restart the clock (0–10). */
  max_pain: number
  /** Consecutive clean days required, counted from the day after the last exceeding entry. */
  clear_days: number
  /** injury_notes row recording the agreed decision, for provenance. */
  note_id?: number | null
  /** The judgment half of the trigger, e.g. "confirmed under normal daily load". */
  condition?: string | null
}

/**
 * One later step in an item's frequency schedule. Clinicians ramp rehab —
 * "3× in week 1, then daily" — and a single weekly_target cannot say that, so
 * a phase overrides the item's scalar targets once it starts. A step starts
 * either on a calendar week (`from_week`) or when its symptom `gate` is met
 * and explicitly applied — exactly one of the two is set.
 */
export interface RecoveryPlanPhase {
  /** Cumulative plan week this dose starts in. Always after the item's start_week. */
  from_week?: number | null
  /** Symptom-gated step: in force only once `applied_on` is stamped. */
  gate?: RecoveryPhaseGate | null
  /** Date a gated step was actually applied (YYYY-MM-DD); null/absent = pending. */
  applied_on?: string | null
  weekly_target: number
  green_min: number
  yellow_min: number
}

export interface RecoveryPlanItem {
  id: string
  // Null for a standalone habit (kind 'habit' only): a routine that belongs to
  // no injury, shown in the Body care tab's Habits section.
  injury_id: string | null
  name: string
  // 'exercise' = rehab work (counts toward adherence); 'activity' = cleared/
  // allowed training (tracked, not scored); 'habit' = recurring non-exercise
  // behavior; 'constraint' = standing rule (no checks).
  kind: 'exercise' | 'habit' | 'constraint' | 'activity'
  weekly_target: number | null
  // Per-item efficacy thresholds (agent-assigned, nullable): green_min = the
  // weekly count that is an acceptable therapeutic dose, yellow_min = the true
  // minimum-effective dose. Below yellow_min rates red even when non-zero.
  // Both null → the app's provisional blanket rating applies.
  green_min: number | null
  yellow_min: number | null
  // Cumulative plan phase: week 1 starts at injury.plan_started_at.
  start_week: number
  // Later dose steps, ordered by from_week. The scalar targets above cover
  // `start_week` until the first phase begins; each phase then overrides them
  // from its own from_week. Null/empty = a flat prescription, the prior
  // behaviour. Resolve with resolveItemTargets() — never read the scalars
  // directly when scoring a specific week.
  phases: RecoveryPlanPhase[] | null
  // Structured exercise dose authored by the recovery-plan agent. When the
  // item is linked to the exercise catalog these values prefill Gym logging.
  target_sets: number | null
  target_reps: number | null
  // Composite routines that do not map to one catalog exercise remain fully
  // structured instead of hiding their dose inside prose.
  steps: RecoveryPlanStep[] | null
  note: string | null
  active: boolean
  // Linked exercises-catalog entry (agent-maintained via injuries.py): gym
  // sessions logging this exercise auto-check the item (source='gym').
  exercise_id: string | null
  created_at: string | null
  updated_at: string | null
  // Habit versions (migration 20261212130000). Optional: a database without
  // the migration omits them, and every habit then reads as its own v1.
  // Versions of one habit share family_id (null = the row's own id); exactly
  // one is current (active). See habitVersionState in lib/habits.ts.
  family_id?: string | null
  version?: number
  // An upcoming version's lock: `weeks` weeks in a row (the current week counts
  // once it has reached the minimum; an unfinished one never breaks a run) with at least
  // `min_per_week` ticked days (across the family) before it can be started.
  unlock_rule?: HabitUnlockRule | null
  // The day this version became current; null for an original v1.
  started_on?: string | null
}

export interface HabitUnlockRule {
  weeks: number
  min_per_week: number
  // A further condition the user judges for themselves, shown as text.
  note?: string
}

// A standalone habit is a RecoveryPlanItem with injury_id null and kind 'habit'.
export interface NewHabit {
  name: string
  weekly_target: number // 1–7 days a week (one check per day)
  note?: string | null // cue, dose or a link to the routine
}

export type HabitPatch = Partial<Pick<RecoveryPlanItem, 'name' | 'weekly_target' | 'note' | 'active'>>

export interface PlanItemCheck {
  id: number
  item_id: string
  done_date: string
  source: string
}

// Body-part vocabulary shared by the exercise catalog, the picker's filter
// flow, and body-parts-only quick logs. Must match the CHECK constraints in
// the gym_exercise_catalog migration.
export const GYM_BODY_PARTS = [
  'chest',
  'back',
  'shoulders',
  'arms',
  'legs',
  'core',
  'full body'
] as const
export type GymBodyPart = (typeof GYM_BODY_PARTS)[number]

// Canonical exercise catalog for the Gym tab: curated rows seeded from
// data/exercise-catalog/ (source='catalog', structured metadata + lowercase
// aliases incl. non-English gym terms) plus user rows from create-on-type
// (source='user', name + optional body_part only). Case-insensitively unique
// by name; never deleted from the UI so set history keeps meaning.
export interface Exercise {
  id: string
  name: string
  aliases: string[]
  body_part: string | null
  primary_muscles: string[]
  secondary_muscles: string[]
  equipment: string | null
  mechanics: string | null
  movement_pattern: string | null
  source: string
  created_at: string | null
}

// One line of a gym template: an exercise plus optional targets ("3×8 @ 60kg",
// or "3 × 45s" for a hold).
export interface GymTemplateItem {
  id: string
  template_id: string
  exercise_id: string
  exercise_name: string // joined from exercises at read time
  position: number
  target_sets: number | null
  // A template line carries ONE dose measure: reps OR duration, never both
  // (DB constraint gym_template_exercises_single_dose_measure). A prescribed
  // hold — "wall sit 3 × 45s" — is time-counted; encoding it as 1 rep would
  // misreport it everywhere it renders.
  target_reps: number | null
  target_duration_seconds: number | null
  target_weight_kg: number | null
  // Per-exercise rest override in seconds. null = fall back to the template's
  // default_rest_s. The effective rest is `rest_after_s ?? default_rest_s`.
  rest_after_s: number | null
  note: string | null
}

// One start→end period a template was in use. A new run opens when a template
// is activated/resurrected and closes on "mark complete" (or coach archive).
export interface GymTemplateRun {
  id: string
  template_id: string
  started_at: string
  ended_at: string | null // null = currently active
  source: string
}

export interface GymTemplate {
  id: string
  name: string
  notes: string | null
  archived: boolean
  // Default rest between sets (seconds) applied to every exercise unless the
  // exercise sets its own rest_after_s. null = no default configured.
  default_rest_s: number | null
  // Versioning: every version of a template shares family_id; version counts up;
  // is_current marks the one the app logs against and defaults the dropdown to.
  family_id: string
  version: number
  is_current: boolean
  items: GymTemplateItem[]
  // This version's run history, most recent first. A trailing run with
  // ended_at === null means the template is currently active.
  runs: GymTemplateRun[]
  created_at: string | null
  updated_at: string | null
}

export interface GymSet {
  id: number
  session_id: string
  exercise_id: string
  exercise_name: string // joined from exercises at read time
  position: number
  // A set records ONE dose measure: reps OR a held duration, never both (DB
  // constraint gym_sets_single_dose_measure). Both null is still valid — a
  // blank row is an existing granularity tier. Logging a 45-second wall sit as
  // `reps: 1` is what this column exists to stop.
  reps: number | null
  duration_s: number | null
  // null is OVERLOADED: no external load (a pelvic drop) OR a weight nobody
  // recorded (a leg extension logged in a hurry). Nothing in the row tells the
  // two apart — read the exercise's catalog `equipment` before calling a blank
  // "bodyweight" (see formatSetLine; chatctx agent_log #17).
  weight_kg: number | null
  rpe: number | null
  is_warmup: boolean
  is_eccentric: boolean
  // This set was performed single-arm/single-leg (e.g. a single-arm cable
  // row) — its weight must never be compared against bilateral sets of the
  // same exercise.
  is_unilateral: boolean
  note: string | null
}

// A logged gym session. `sets` empty = quick log ("did legs, roughly template
// X"); sets present = full per-set log. Dual granularity is a data shape, not
// a mode. workout_id links the Apple-Health-synced workout (one log per
// workout); null = logged without a synced workout.
export interface GymSession {
  id: string
  workout_id: string | null
  /** Legacy primary template, kept for older records and quick summaries. */
  template_id: string | null
  /** Every template applied to this log, in editor insertion order. */
  template_ids: string[]
  performed_at: string
  title: string | null
  notes: string | null
  source: string
  // User-declared body parts — the laziest logging tier ("did legs + core").
  // When sets exist the renderer derives body parts from the sets' exercises
  // instead; this column is the fallback for set-less logs.
  body_parts: string[] | null
  sets: GymSet[]
  created_at: string | null
  updated_at: string | null
}

export interface NewGymSet {
  exercise_id: string
  // One dose measure per set — reps OR duration. Sending both is rejected.
  reps: number | null
  duration_s?: number | null
  weight_kg: number | null
  rpe?: number | null
  is_warmup?: boolean
  is_eccentric?: boolean
  is_unilateral?: boolean
  note?: string | null
}

// New session log from the Gym tab (source is set to 'user' by the main
// process — not caller-controlled). When workout_id is set, performed_at is
// derived server-side from the linked workout and the field here is ignored.
export interface NewGymSession {
  workout_id?: string | null
  /** Legacy primary template. Prefer template_ids for new logs. */
  template_id?: string | null
  /** Templates whose exercise blocks were added to this log. */
  template_ids?: string[]
  performed_at?: string // ISO instant; only used when workout_id is null
  title?: string | null
  notes?: string | null
  body_parts?: GymBodyPart[] | null
  sets: NewGymSet[]
}

// Editable subset of a logged session; `sets`, when present, replaces the
// session's whole set list.
export interface GymSessionPatch {
  /** ISO instant; editable only for sessions not linked to a synced workout. */
  performed_at?: string
  title?: string | null
  notes?: string | null
  template_id?: string | null
  /** Replaces this session's full applied-template list. */
  template_ids?: string[]
  body_parts?: GymBodyPart[] | null
  sets?: NewGymSet[]
}

export interface NewGymTemplateItem {
  exercise_id: string
  target_sets: number | null
  // One dose measure per item — reps OR duration. Sending both is rejected.
  target_reps: number | null
  target_duration_seconds?: number | null
  target_weight_kg: number | null
  // Per-exercise rest override in seconds; null/omitted = use the template default.
  rest_after_s?: number | null
  note?: string | null
}

export interface NewGymTemplate {
  name: string
  notes: string | null
  // Default rest between sets (seconds) for the whole template; null = none.
  default_rest_s?: number | null
  items: NewGymTemplateItem[]
}

// `items`, when present, replaces the template's whole item list.
export interface GymTemplatePatch {
  name?: string
  notes?: string | null
  archived?: boolean
  default_rest_s?: number | null
  items?: NewGymTemplateItem[]
}

// Manual protein tracker: one daily-total row (protein_log table). grams is
// additive across the day — addProtein increments the existing row rather
// than replacing it, so "40g at lunch, +40g at dinner" becomes {grams: 80}.
// setProtein overwrites instead, for corrections.
export interface ProteinDay {
  log_date: string // YYYY-MM-DD
  grams: number
}

/** Returned instead of a database row when a supported write is durable locally. */
export interface QueuedWriteReceipt {
  queued: true
  operationId: string
}

export type QueueableWriteResult<T> = T | QueuedWriteReceipt

export interface OfflineQueueStatus {
  pending: number
  failed: number
  syncing: boolean
  lastError: string | null
}

export interface Goal {
  id: string
  title: string
  description: string | null
  status: 'active' | 'on_hold' | 'completed' | 'abandoned'
  started_at: string
  // When the status last changed (drives the card's "active for X since …").
  status_changed_at: string | null
  duration_days: number | null
  created_by: 'user' | 'chat'
  // AI-built progress metric — all null until the chat agent defines it.
  metric_name: string | null
  metric_description: string | null
  metric_sql: string | null
  metric_direction: 'up' | 'down' | null
  metric_unit: string | null
  metric_baseline: number | null
  metric_target: number | null
  created_at: string | null
  updated_at: string | null
}

export interface GoalProgressPoint {
  goal_id: string
  date: string
  value: number
}

// User-created goal card from the Profile tab (created_by is set to 'user' by
// the main process — not caller-controlled). Metric fields are agent-owned and
// intentionally absent here.
export interface NewGoal {
  title: string
  description: string | null
  duration_days: number | null
  started_at?: string // YYYY-MM-DD, defaults to today
}

// User-editable subset of an existing goal. Metric fields stay agent-owned.
export type GoalPatch = Partial<Pick<Goal, 'title' | 'description' | 'status' | 'duration_days'>>

// One nightly row of the Zone-2-scoped fitness model (docs/zone2-fitness-model.md).
// Two independent numbers, NEVER summed: durable_base (slow, VO2max-anchored
// headline) and sharpness (fast current-form companion). Distinct from the
// whole-body ctl/atl/tsb in ComputedDaily.
export type Zone2EvidenceState = 'ok' | 'insufficient' | 'ambiguous' | 'low_confidence'
export type Zone2Stage = 'literature' | 'lightly_tuned' | 'personalized'

// Fixed-ceiling two-component model (docs/zone2-fitness-model.md v2): the headline
// index is durable_base + sharpness, each bounded by its own FIXED ceiling. These
// are design constants — the split never shifts with training age.
export const ZONE2_DURABLE_CEILING = 70
export const ZONE2_FAST_CEILING = 30
export const ZONE2_INDEX_CEILING = ZONE2_DURABLE_CEILING + ZONE2_FAST_CEILING // 100

export interface Zone2Fitness {
  date: string
  // two fixed-ceiling components summed into the headline index (= durable_base +
  // sharpness). durable_base ∈ [0, ZONE2_DURABLE_CEILING]; sharpness ∈
  // [0, ZONE2_FAST_CEILING]. The band columns are the INDEX band.
  durable_base: number | null
  durable_band_lo: number | null
  durable_band_hi: number | null
  sharpness: number | null
  // provenance / anchor
  vo2max_anchor_score: number | null
  days_since_vo2max: number | null
  // internal state (for the projection trail + audit)
  durable_load: number | null
  sharp_load: number | null
  base_accum_b: number | null
  tau_slow_days: number | null
  floor_score: number | null
  // confidence + evidence
  confidence: number | null
  evidence_state: Zone2EvidenceState
  contributing: Record<string, number> | null
  stage: Zone2Stage
  // maintenance / degradation warning + coaching horizons — ALL derived by the
  // nightly job from its own forward projection (docs v3 pt6). The renderer
  // only places these as dates from the row's date; it derives nothing itself.
  maintenance_met: boolean | null
  warn_after_days: number | null // continuous decay-onset horizon (days from row date)
  maintain_horizon_days: number | null // last day one session still holds the level
  build_interval_days: number | null // cadence where a session's build outpaces fast decay
  expected_session_build: number | null // per-session index increment used above (provenance)
  // The Zone 2 band (%HRR fractions) this day's workouts were classified with,
  // and whether it was VO2max-scaled ('fitness') or the configured one ('fixed').
  // Null on rows written before migration 20261205120000.
  z2_band_low_frac: number | null
  z2_band_high_frac: number | null
  z2_band_source: Zone2BandMode | null
  flags: Flag[]
  computed_at: string | null
}

// The typed surface exposed on window.api by the preload script.
export interface HealthApi {
  getWorkouts(fromIso: string, toIso: string): Promise<Workout[]>
  getWorkoutDetail(id: string): Promise<WorkoutDetail>
  /**
   * Write the owner-entered indoor-cardio EF inputs on one workout. Touches ONLY
   * the manual_* columns — every ingested field is left exactly as delivered.
   * Not routed through the offline write queue: these values only matter once the
   * nightly metrics job re-reads them, so a failed write is better surfaced
   * immediately than replayed silently later.
   */
  updateWorkoutManualInputs(
    id: string,
    patch: WorkoutManualInputsPatch
  ): Promise<Omit<Workout, 'computed'>>
  getSwimSets(fromIso: string, toIso: string): Promise<SwimSet[]>
  getDailyMetrics(fromDate: string, toDate: string): Promise<DailyMetric[]>
  getComputedDaily(fromDate: string, toDate: string): Promise<ComputedDaily[]>
  getUserConfig(): Promise<UserConfig>
  updateUserConfig(patch: UserConfigPatch): Promise<QueueableWriteResult<UserConfig>>
  getTodayFlags(): Promise<Flag[]>
  getBloodPanels(): Promise<BloodPanel[]>
  getInjuries(): Promise<Injury[]>
  getInjuryLog(injuryId: string): Promise<InjuryLogEntry[]>
  addInjuryLog(entry: NewInjuryLog): Promise<QueueableWriteResult<InjuryLogEntry>>
  deleteInjuryLog(id: number): Promise<QueueableWriteResult<void>>
  // End/reopen a recovery plan: 'resolved' marks it healed (sets resolved_at
  // server-side); 'active'/'recovering' reopen it (clears resolved_at).
  updateInjuryStatus(
    injuryId: string,
    status: Injury['status']
  ): Promise<QueueableWriteResult<Injury>>
  // Permanently delete an injury and its logs/plan (cascade). Distinct from
  // resolving, which keeps it archived.
  deleteInjury(id: string): Promise<QueueableWriteResult<void>>
  getInjuryPlan(injuryId: string): Promise<RecoveryPlanItem[]>
  updateInjuryPlanStart(injuryId: string, planStartedAt: string): Promise<QueueableWriteResult<Injury>>
  // Edit when the injury itself began (distinct from when the recovery plan started).
  updateInjuryStartedAt(injuryId: string, startedAt: string): Promise<QueueableWriteResult<Injury>>
  getInjuryPlanChecks(injuryId: string, fromDate: string): Promise<PlanItemCheck[]>
  setPlanItemCheck(itemId: string, doneDate: string, done: boolean): Promise<QueueableWriteResult<void>>
  // Standalone habits (plan items with no injury); checks go through setPlanItemCheck.
  getHabits(): Promise<RecoveryPlanItem[]>
  getHabitChecks(fromDate: string): Promise<PlanItemCheck[]>
  addHabit(habit: NewHabit): Promise<QueueableWriteResult<RecoveryPlanItem>>
  updateHabit(id: string, patch: HabitPatch): Promise<QueueableWriteResult<RecoveryPlanItem>>
  deleteHabit(id: string): Promise<QueueableWriteResult<void>>
  // Start an upcoming habit version: it becomes current today, the version
  // before it is retired. Online only; refuses while its unlock rule is unmet.
  promoteHabitVersion(id: string): Promise<RecoveryPlanItem>
  getExercises(): Promise<Exercise[]>
  addExercise(name: string, bodyPart: GymBodyPart | null): Promise<QueueableWriteResult<Exercise>>
  getGymTemplates(): Promise<GymTemplate[]>
  addGymTemplate(template: NewGymTemplate): Promise<QueueableWriteResult<GymTemplate>>
  updateGymTemplate(id: string, patch: GymTemplatePatch): Promise<QueueableWriteResult<GymTemplate>>
  deleteGymTemplate(id: string): Promise<QueueableWriteResult<void>>
  // Save an edited template as the next version in its family (previous versions
  // stay in history; the new one becomes current).
  createGymTemplateVersion(
    baseTemplateId: string,
    template: NewGymTemplate
  ): Promise<QueueableWriteResult<GymTemplate>>
  // All versions of a template family, ascending by version — powers the dropdown.
  getGymTemplateVersions(familyId: string): Promise<GymTemplate[]>
  // Open a run (activate / resurrect). No-op returning the open run if one exists.
  startGymTemplateRun(templateId: string): Promise<QueueableWriteResult<GymTemplateRun>>
  // Close the open run ("mark complete" / coach archive). Returns null if none open.
  completeGymTemplateRun(templateId: string): Promise<QueueableWriteResult<GymTemplateRun | null>>
  getGymSessions(fromIso: string, toIso: string): Promise<GymSession[]>
  addGymSession(session: NewGymSession): Promise<QueueableWriteResult<GymSession>>
  updateGymSession(id: string, patch: GymSessionPatch): Promise<QueueableWriteResult<GymSession>>
  deleteGymSession(id: string): Promise<QueueableWriteResult<void>>
  getGoals(): Promise<Goal[]>
  getGoalProgress(goalId: string): Promise<GoalProgressPoint[]>
  addGoal(goal: NewGoal): Promise<QueueableWriteResult<Goal>>
  updateGoal(id: string, patch: GoalPatch): Promise<QueueableWriteResult<Goal>>
  // Permanently delete a goal and its metric/progress (cascade). Distinct from
  // abandoning, which keeps it archived.
  deleteGoal(id: string): Promise<QueueableWriteResult<void>>
  // Spawns a headless chat-agent run (cwd chatctx/) that designs the goal's
  // progress metric via goals.py; resolves when the run exits. Long-running.
  buildGoalMetric(goalId: string): Promise<{ ok: boolean; error?: string }>
  getZone2Fitness(fromDate: string, toDate: string): Promise<Zone2Fitness[]>
  getProteinLog(fromDate: string, toDate: string): Promise<ProteinDay[]>
  /** Increments the day's existing total (additive stacking — "+40g at dinner"). */
  addProtein(date: string, grams: number): Promise<QueueableWriteResult<ProteinDay>>
  /** Overwrites the day's total outright — for corrections, not stacking. */
  setProtein(date: string, grams: number): Promise<QueueableWriteResult<ProteinDay>>
  getOfflineQueueStatus(): Promise<OfflineQueueStatus>
  retryOfflineQueue(): Promise<OfflineQueueStatus>
  onOfflineQueueStatus(listener: (status: OfflineQueueStatus) => void): () => void
  getDbStatus(): Promise<DbStatus>
  /** Most recent raw_payloads.received_at (ISO string), or null if no payloads. Used as the data-freshness probe behind the Refresh button. */
  getLastIngestAt(): Promise<string | null>
  /** Tokenized URL of the phone gym card (the gymcard-web Vercel deployment),
   *  or null when GYMCARD_URL / GYMCARD_TOKEN are absent from the environment. */
  getGymCardUrl(): Promise<string | null>
  getInsightCorrelations(): Promise<InsightCorrelation[]>
  getInsightModels(): Promise<InsightModel[]>
  // Runs the nightly metrics job (`python -m metrics.compute`) on demand.
  // Long-running (~30-90s locally, up to the 10-minute kill timeout).
  runMetricsJob(): Promise<MetricsJobResult>
  chatStatus(): Promise<ChatStatus>
  chatListSessions(): Promise<ChatSessionMeta[]>
  chatGetSession(id: string): Promise<ChatSession | null>
  chatGetRuntime(): Promise<ChatRuntimeSnapshot | null>
  chatPickAttachments(): Promise<ChatAttachment[]>
  // Validate drag-and-dropped file paths through the same size/type/existence
  // checks as the picker; returns the accepted attachments or throws.
  chatValidateAttachments(paths: string[]): Promise<ChatAttachment[]>
  // Resolve the absolute filesystem path of a dropped File. Runs in the preload
  // via Electron's webUtils (dropped File objects no longer expose `.path`).
  getPathForFile(file: File): string
  chatSend(
    sessionId: string | null,
    message: string,
    attachmentPaths?: string[],
    mode?: ChatMode
  ): Promise<{ sessionId: string; generationId: string }>
  chatContinue(sessionId: string): Promise<{ sessionId: string; generationId: string }>
  chatStop(sessionId: string): Promise<boolean>
  chatRename(id: string, title: string): Promise<void>
  chatDelete(id: string): Promise<void>
  onChatStream(listener: (payload: ChatRuntimeEnvelope) => void): () => void
  // Confirm action of a chat proposal block: applies via the chatctx write
  // scripts (long-running: spawns python3 in chatctx/). Serialized main-side —
  // a second call while one runs rejects.
  chatApplyProposal(request: ChatProposalRequest): Promise<ChatProposalResult>
  // Persist a proposal block's resolved state onto the assistant message at
  // messageIndex in the session's messages array (must be an assistant row).
  chatSetBlockDecision(
    sessionId: string,
    messageIndex: number,
    blockId: string,
    decision: ChatBlockDecision
  ): Promise<void>
}

export const IPC_CHANNELS = {
  getWorkouts: 'db:getWorkouts',
  getWorkoutDetail: 'db:getWorkoutDetail',
  updateWorkoutManualInputs: 'db:updateWorkoutManualInputs',
  getSwimSets: 'db:getSwimSets',
  getDailyMetrics: 'db:getDailyMetrics',
  getComputedDaily: 'db:getComputedDaily',
  getUserConfig: 'db:getUserConfig',
  updateUserConfig: 'db:updateUserConfig',
  getTodayFlags: 'db:getTodayFlags',
  getBloodPanels: 'db:getBloodPanels',
  getInjuries: 'db:getInjuries',
  getInjuryLog: 'db:getInjuryLog',
  addInjuryLog: 'db:addInjuryLog',
  deleteInjuryLog: 'db:deleteInjuryLog',
  updateInjuryStatus: 'db:updateInjuryStatus',
  deleteInjury: 'db:deleteInjury',
  getInjuryPlan: 'db:getInjuryPlan',
  updateInjuryPlanStart: 'db:updateInjuryPlanStart',
  updateInjuryStartedAt: 'db:updateInjuryStartedAt',
  getInjuryPlanChecks: 'db:getInjuryPlanChecks',
  setPlanItemCheck: 'db:setPlanItemCheck',
  getHabits: 'db:getHabits',
  getHabitChecks: 'db:getHabitChecks',
  addHabit: 'db:addHabit',
  updateHabit: 'db:updateHabit',
  deleteHabit: 'db:deleteHabit',
  promoteHabitVersion: 'db:promoteHabitVersion',
  getExercises: 'db:getExercises',
  addExercise: 'db:addExercise',
  getGymTemplates: 'db:getGymTemplates',
  addGymTemplate: 'db:addGymTemplate',
  updateGymTemplate: 'db:updateGymTemplate',
  deleteGymTemplate: 'db:deleteGymTemplate',
  createGymTemplateVersion: 'db:createGymTemplateVersion',
  getGymTemplateVersions: 'db:getGymTemplateVersions',
  startGymTemplateRun: 'db:startGymTemplateRun',
  completeGymTemplateRun: 'db:completeGymTemplateRun',
  getGymSessions: 'db:getGymSessions',
  addGymSession: 'db:addGymSession',
  updateGymSession: 'db:updateGymSession',
  deleteGymSession: 'db:deleteGymSession',
  getGoals: 'db:getGoals',
  getGoalProgress: 'db:getGoalProgress',
  addGoal: 'db:addGoal',
  updateGoal: 'db:updateGoal',
  deleteGoal: 'db:deleteGoal',
  getZone2Fitness: 'db:getZone2Fitness',
  getProteinLog: 'db:getProteinLog',
  addProtein: 'db:addProtein',
  setProtein: 'db:setProtein',
  getOfflineQueueStatus: 'offlineQueue:getStatus',
  retryOfflineQueue: 'offlineQueue:retry',
  offlineQueueStatus: 'offlineQueue:status',
  // Handler in index.ts delegates to chat.ts, which owns CLI process spawning.
  buildGoalMetric: 'goals:buildMetric',
  getDbStatus: 'db:getDbStatus',
  getLastIngestAt: 'db:getLastIngestAt',
  getGymCardUrl: 'app:getGymCardUrl',
  getInsightCorrelations: 'db:getInsightCorrelations',
  getInsightModels: 'db:getInsightModels',
  // Registered in index.ts, delegates to metricsJob.ts (owns the child-process
  // lifecycle for the nightly metrics job — same split as chat.ts/chatStop).
  runMetricsJob: 'metrics:run',
  chatStatus: 'chat:status',
  chatListSessions: 'chat:listSessions',
  chatGetSession: 'chat:getSession',
  chatGetRuntime: 'chat:getRuntime',
  chatPickAttachments: 'chat:pickAttachments',
  chatValidateAttachments: 'chat:validateAttachments',
  chatSend: 'chat:send',
  chatContinue: 'chat:continue',
  chatStream: 'chat:stream',
  // Registered in chat.ts (not main/index.ts) since chat.ts owns process lifecycle.
  chatStop: 'chat:stop',
  chatRename: 'chat:rename',
  chatDelete: 'chat:delete',
  // Registered in chatProposals.ts (owns the chatctx python apply spawns).
  chatApplyProposal: 'chat:applyProposal',
  chatSetBlockDecision: 'chat:setBlockDecision'
} as const

/** A user-selected local file. Contents never cross into the renderer process. */
export interface ChatAttachment {
  path: string
  name: string
  sizeBytes: number
}

export const MAX_CHAT_ATTACHMENTS = 8

export interface InsightCorrelation {
  computed_at: string | null
  var_x: string
  var_y: string
  lag_days: number
  r: number
  n: number
  /** Autocorrelation-corrected (effective-sample-size) p — the honest one. */
  p_value: number
  /** Effective n behind the correction; null on rows from older nightly runs. */
  n_eff: number | null
  /** Uncorrected iid p, kept for comparison. */
  p_value_naive: number | null
  /** Benjamini-Hochberg q across the whole sweep (~100 tests). */
  q_value: number | null
  /** Rank correlation sensitivity check; null on pre-robustness rows. */
  spearman_r: number | null
  /** True when Pearson and Spearman tell materially different stories. */
  rank_disagree: boolean | null
}

export interface InsightModel {
  name: string
  computed_at: string | null
  spec: string | null
  coefficients: Record<
    string,
    { coef: number; ci_low: number; ci_high: number; p_value: number }
  > | null
  diagnostics: { n?: number; r2?: number; caveat?: string } | null
}

export interface ChatStatus {
  available: boolean
  version?: string
  error?: string
}

/** Result of an on-demand `python -m metrics.compute` run (see metricsJob.ts). */
export interface MetricsJobResult {
  ok: boolean
  // Last ~6 meaningful stdout lines (one per compute.py stage), for a concise
  // completion summary. Empty on a spawn failure before any output arrived.
  summaryLines: string[]
  durationMs: number
  error?: string
  // True when a cloud run outlived the polling budget: it is still executing
  // and will land its rows on its own — an info state, not an error.
  pending?: boolean
}

// Chat sessions are routed to a role via chatctx's `health` skill: the first
// message of a fresh CLI session opens with `/health <mode>`, which makes the
// agent read that mode's instruction files (chatctx/modes/). Resumed CLI
// sessions already carry the mode files in context, so no prefix is re-sent
// (see chat.ts's sendMessage) — the mode is fixed for a CLI session's lifetime
// and is never persisted to the DB. The in-app chat always sends 'analysis'
// (the agent reads deeper role files itself mid-session); 'injuries'/'goals'
// remain for headless runs pinned to one role (e.g. buildGoalMetric).
export const CHAT_MODES = ['analysis', 'injuries', 'goals'] as const
export type ChatMode = (typeof CHAT_MODES)[number]

export interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  ts: string
  attachments?: ChatAttachment[]
  // Resolved state of proposal blocks embedded in this assistant message's
  // content (```alke:template / ```alke:recovery-plan fences), keyed by the
  // block's `id` payload field. Absent key = still undecided.
  blockDecisions?: Record<string, ChatBlockDecision>
}

export interface ChatBlockDecision {
  status: 'applied' | 'discarded' | 'failed'
  at: string
  // Failure reason, or the apply command's trailing output — shown in the card.
  detail?: string
}

// A proposal block's Confirm action, routed to the same chatctx write contracts
// the agent itself uses (gym.py template-apply / create-version, injuries.py
// plan-apply). The document is passed through opaquely: those scripts are the
// validation authority and abort without writes on a bad document.
export type ChatProposalRequest =
  | {
      kind: 'gym-template'
      // 'apply' = new template or in-place edit of the family's current
      // version; 'create-version' = next version in the family (history kept).
      action: 'apply' | 'create-version'
      baseTemplateId?: string
      document: unknown
    }
  | { kind: 'recovery-plan'; injuryId: string; document: unknown }

export interface ChatProposalResult {
  ok: boolean
  output?: string
  error?: string
}

export interface ChatSessionMeta {
  id: string
  started_at: string
  title: string | null
}

export interface ChatSession extends ChatSessionMeta {
  claude_session_id: string | null
  messages: ChatMessage[]
}

export type ChatStreamEvent =
  | { kind: 'text'; text: string }
  | { kind: 'tool'; name: string; detail: string }
  | { kind: 'status'; label: string; detail?: string }
  | { kind: 'done' }
  | { kind: 'error'; message: string }

export type ChatRuntimePhase =
  | 'starting'
  | 'running'
  | 'stopping'
  | 'completed'
  | 'failed'
  | 'interrupted'

export interface ChatWorkLogEntry {
  sequence: number
  at: string
  kind: 'status' | 'tool'
  label: string
  detail: string
}

export interface ChatRuntimeSnapshot {
  version: 1
  generationId: string
  sessionId: string
  originalMessage: string
  mode: ChatMode
  attachments: ChatAttachment[]
  startedAt: string
  updatedAt: string
  phase: ChatRuntimePhase
  assistantText: string
  workLog: ChatWorkLogEntry[]
  error: string | null
  resumeAvailable: boolean
  lastSequence: number
}

export interface ChatRuntimeEnvelope {
  generationId: string
  sessionId: string
  sequence: number
  event: ChatStreamEvent
}
