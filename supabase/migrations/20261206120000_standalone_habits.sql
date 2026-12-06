-- Standalone habits: plan items that belong to no injury.
--
-- recovery_plan_items already models a recurring behaviour (kind = 'habit',
-- weekly_target, one plan_item_checks row per day done), but every item had to
-- hang off an injury. A daily mobility routine or a stretching habit has no
-- injury to belong to, so it had nowhere to go. Such a habit is now an item
-- with injury_id null; it keeps the same checks, the same offline-queued
-- toggle in the app and the same `injuries.py check` in chat.
--
-- Only habits may stand alone: an exercise, activity or constraint without an
-- injury would be read as rehab work for nothing. Gym auto-matching joins
-- injuries with an inner join, so standalone habits are never auto-checked by
-- a logged gym session.
alter table recovery_plan_items
  alter column injury_id drop not null;

alter table recovery_plan_items
  add constraint recovery_plan_items_standalone_is_habit
    check (injury_id is not null or kind = 'habit');

create index if not exists recovery_plan_items_standalone_idx
  on recovery_plan_items (created_at)
  where injury_id is null;

comment on column recovery_plan_items.injury_id is
  'The injury this item belongs to; null for a standalone habit (kind = ''habit'' only).';
