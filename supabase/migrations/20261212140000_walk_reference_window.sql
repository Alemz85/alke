-- v7 Zone 2 model: the treadmill-walk reference is ratified as a set of walks.
--
-- walk_vo2max_baseline held the reference as a fixed number, but every
-- walk_vo2max reading scales with the heart-rate reserve, and the nightly job
-- raises hr_max whenever a workout exceeds it. A raised hr_max lifted every
-- recomputed reading while the number stayed put, which read as a fitness gain.
-- With a window, the reference is the median of the readings of the walks in it,
-- recomputed each night with the current hr_max like every other reading, so
-- the two move together. walk_vo2max_baseline stays as the fallback when no
-- window is set or no walk falls inside it.
alter table zone2_fitness_params
  add column if not exists walk_vo2max_reference_start date,
  add column if not exists walk_vo2max_reference_end date;

comment on column zone2_fitness_params.walk_vo2max_reference_start is
  'First day of the walks whose median reading is the treadmill-walk reference (v7)';
comment on column zone2_fitness_params.walk_vo2max_reference_end is
  'Last day of the walks whose median reading is the treadmill-walk reference (v7)';
