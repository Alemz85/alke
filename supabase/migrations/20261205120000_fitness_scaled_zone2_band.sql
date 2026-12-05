-- Fitness-scaled Zone 2 band (metrics/models.py fitness_z2_band, v6).
--
-- WHY. Zone 2 is the intensity just below the first ventilatory threshold (VT1),
-- and VT1 is not a fixed fraction of heart-rate reserve: it sits lower for a
-- low-fitness user and higher for a trained one (cross-sectional treadmill data,
-- 1,272 adults: men VT1 74.6 %HRmax at VO2max 45 -> 80.8 % at 64). A fixed
-- 60-70 %HRR band puts a low-fitness user's "Zone 2" at or above their VT1.
--
-- user_config.zone2_band_mode
--   'fitness' (default)  the band TOP follows the VT1 implied by the latest watch
--                        VO2max; the band keeps the width of zone2_low_frac ..
--                        zone2_high_frac. Falls back to the fixed band on days
--                        with no VO2max reading yet.
--   'fixed'              zone2_low_frac / zone2_high_frac as before (use this
--                        after a lab or field VT1 test).
alter table user_config
  add column if not exists zone2_band_mode text not null default 'fitness'
    check (zone2_band_mode in ('fitness', 'fixed'));

comment on column user_config.zone2_band_mode is
  'fitness = Zone 2 band top follows the VT1 implied by watch VO2max (width from zone2_low/high_frac); fixed = zone2_low_frac..zone2_high_frac.';

-- The band each day's workouts were classified with, stored by the nightly job
-- so the app displays the band actually used instead of re-deriving it.
alter table computed_zone2_fitness
  add column if not exists z2_band_low_frac numeric,
  add column if not exists z2_band_high_frac numeric,
  add column if not exists z2_band_source text;

comment on column computed_zone2_fitness.z2_band_low_frac is
  'Zone 2 lower bound (%HRR fraction) used for this day''s workouts.';
comment on column computed_zone2_fitness.z2_band_high_frac is
  'Zone 2 upper bound (%HRR fraction) used for this day''s workouts.';
comment on column computed_zone2_fitness.z2_band_source is
  'fitness (VO2max-scaled) or fixed (configured fractions).';
