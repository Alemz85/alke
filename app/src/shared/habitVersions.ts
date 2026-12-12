import type { HabitUnlockRule, PlanItemCheck, RecoveryPlanItem } from './types'

/**
 * Habit versions (migration 20261212130000), shared by the main process (which
 * starts a version) and the renderer (which shows them). Mirrors
 * habit_version_state / weeks_at_minimum / unlock_progress in
 * chatctx/injuries.py — keep the two in step.
 *
 * A habit's versions share a family_id (null = the row's own id). One version
 * is CURRENT (active). An UPCOMING version has never run and is later than
 * every version that has; it may carry an unlock rule. Everything else is
 * RETIRED. Day ticks stay on the version they were made on and are summed
 * across the family, so a new version never loses the history.
 */

export type HabitVersionState = 'current' | 'upcoming' | 'retired'

type VersionFields = Pick<RecoveryPlanItem, 'id' | 'active'> &
  Partial<Pick<RecoveryPlanItem, 'family_id' | 'version' | 'started_on'>>

export function habitFamilyId(item: Pick<RecoveryPlanItem, 'id'> & { family_id?: string | null }): string {
  return item.family_id ?? item.id
}

export function habitVersion(item: { version?: number }): number {
  return item.version ?? 1
}

/** Is or has been the current version: active, started, or an original v1. */
function hasRun(item: VersionFields): boolean {
  return item.active || item.started_on != null || habitVersion(item) === 1
}

export function habitVersionState(item: VersionFields, family: VersionFields[]): HabitVersionState {
  if (item.active) return 'current'
  if (hasRun(item)) return 'retired'
  const latestRun = Math.max(0, ...family.filter(hasRun).map(habitVersion))
  return habitVersion(item) > latestRun ? 'upcoming' : 'retired'
}

/** The habit families, keyed by family id, each sorted by version. */
export function habitFamilies<T extends VersionFields>(items: T[]): Map<string, T[]> {
  const families = new Map<string, T[]>()
  for (const item of items) {
    const key = habitFamilyId(item)
    const list = families.get(key) ?? []
    list.push(item)
    families.set(key, list)
  }
  for (const list of families.values()) list.sort((a, b) => habitVersion(a) - habitVersion(b))
  return families
}

/** Days ticked per family id, across all of the family's versions. */
export function doneDaysByFamily(
  checks: Pick<PlanItemCheck, 'item_id' | 'done_date'>[],
  items: VersionFields[]
): Map<string, Set<string>> {
  const familyOf = new Map(items.map((item) => [item.id, habitFamilyId(item)]))
  const byFamily = new Map<string, Set<string>>()
  for (const check of checks) {
    const family = familyOf.get(check.item_id) ?? check.item_id
    let days = byFamily.get(family)
    if (!days) {
      days = new Set()
      byFamily.set(family, days)
    }
    days.add(check.done_date.slice(0, 10))
  }
  return byFamily
}

// ── calendar arithmetic on "YYYY-MM-DD" strings (UTC, no timezone drift) ──────

function toDate(ymd: string): Date {
  return new Date(`${ymd.slice(0, 10)}T00:00:00Z`)
}

export function addDaysYMD(ymd: string, days: number): string {
  const d = toDate(ymd)
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}

/** The Monday of the week containing `ymd` (the app's weeks run Mon–Sun). */
export function mondayOf(ymd: string): string {
  const day = toDate(ymd).getUTCDay() // 0 = Sunday
  return addDaysYMD(ymd, -((day + 6) % 7))
}

export function daysInWeek(days: Set<string> | undefined, weekStart: string): number {
  if (!days) return 0
  let n = 0
  for (let i = 0; i < 7; i++) if (days.has(addDaysYMD(weekStart, i))) n++
  return n
}

/**
 * Weeks in a row with at least `minimum` ticked days, counting back from the
 * last finished week; the current week adds one once it has reached it too, so
 * an unfinished week never breaks a run.
 */
export function weeksAtMinimum(
  days: Set<string> | undefined,
  minimum: number,
  todayYMD: string,
  maxWeeks = 52
): number {
  if (!days || minimum < 1) return 0
  const thisWeek = mondayOf(todayYMD)
  let streak = daysInWeek(days, thisWeek) >= minimum ? 1 : 0
  for (let i = 1; i <= maxWeeks; i++) {
    if (daysInWeek(days, addDaysYMD(thisWeek, -7 * i)) < minimum) break
    streak++
  }
  return streak
}

export interface UnlockProgress {
  done: number
  needed: number
  eligible: boolean
}

export function unlockProgress(
  rule: HabitUnlockRule | null | undefined,
  familyDays: Set<string> | undefined,
  todayYMD: string
): UnlockProgress | null {
  if (!rule || !rule.weeks || !rule.min_per_week) return null
  const done = weeksAtMinimum(familyDays, rule.min_per_week, todayYMD)
  return { done: Math.min(done, rule.weeks), needed: rule.weeks, eligible: done >= rule.weeks }
}
