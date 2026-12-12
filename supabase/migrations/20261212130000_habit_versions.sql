-- Versions for standalone habits, like gym template versions.
--
-- A habit's versions are recovery_plan_items rows sharing a family_id (a row
-- whose family_id is NULL is its own family: every habit made before this
-- migration). Exactly one version of a family is the current one (active); an
-- UPCOMING version is inactive and not yet started, and may carry an unlock
-- rule; a RETIRED version is inactive with a start date, or any inactive row
-- once a later version has started. Day ticks stay on the version they were
-- made on, and the app sums them across the family, so moving to a new
-- version never loses the cumulative history.
--
--   family_id    the family the version belongs to (NULL = the row's own id)
--   version      1, 2, 3 ... within the family
--   unlock_rule  for an upcoming version: {"weeks": 4, "min_per_week": 3,
--                "note": "a condition the user judges, shown as text"} — the
--                family must have `weeks` finished weeks in a row with at
--                least `min_per_week` ticked days before it can be started
--   started_on   the day the version became current (NULL for an original v1)
alter table recovery_plan_items
  add column if not exists family_id uuid,
  add column if not exists version smallint not null default 1,
  add column if not exists unlock_rule jsonb,
  add column if not exists started_on date;

alter table recovery_plan_items
  drop constraint if exists recovery_plan_items_version_positive;
alter table recovery_plan_items
  add constraint recovery_plan_items_version_positive check (version >= 1);

create index if not exists recovery_plan_items_family_idx
  on recovery_plan_items (family_id) where family_id is not null;
