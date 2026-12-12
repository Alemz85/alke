-- v7 Zone 2 model: VO2max readings from steady treadmill walks.
--
-- A treadmill walk that carries its distance and climb (reported by the machine
-- through GymKit, or entered by the owner) has a known metabolic cost (ACSM
-- walking equation); heart-rate reserve then estimates VO2max for the session.
-- See metrics/models.py, "v7 — TREADMILL-WALK VO2max".
--
-- computed_workout.walk_vo2max: the per-session estimate, ml/kg/min. Its own
-- column: the unit is neither `ef` (m/min per bpm) nor `power_ef` (W/bpm).
--
-- zone2_fitness_params.walk_vo2max_baseline: the owner-ratified detrained
-- reference for this channel, like the other EF baselines. NULL = the readings
-- are computed and stored but withheld from the level fusion.
alter table computed_workout
  add column if not exists walk_vo2max numeric;

alter table zone2_fitness_params
  add column if not exists walk_vo2max_baseline numeric;

comment on column computed_workout.walk_vo2max is
  'VO2max (ml/kg/min) estimated from a steady treadmill walk with known distance and grade (v7)';
comment on column zone2_fitness_params.walk_vo2max_baseline is
  'Owner-ratified detrained reference for the treadmill-walk VO2max channel; NULL withholds it';
