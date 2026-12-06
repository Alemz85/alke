import type { NewHabit, PlanItemCheck, RecoveryPlanItem } from '@shared/types'
import { isoWeekStart, shiftYMD } from './injuryStats'

/**
 * Standalone habits: plan items with no injury (migration 20261206120000).
 * Pure helpers for the Body care tab's Habits section; the week runs Monday to
 * Sunday like every other week in the app.
 */

export const OPTIMISTIC_HABIT_PREFIX = 'optimistic:'

export function isStandaloneHabit(item: RecoveryPlanItem): boolean {
  return item.injury_id == null
}

/** A habit added offline has no server id yet, so its days cannot be ticked. */
export function isOptimisticHabit(item: Pick<RecoveryPlanItem, 'id'>): boolean {
  return item.id.startsWith(OPTIMISTIC_HABIT_PREFIX)
}

/** The seven dates (Mon..Sun) of the week that starts on `weekStart`. */
export function weekDays(weekStart: string): string[] {
  return Array.from({ length: 7 }, (_, i) => shiftYMD(weekStart, i))
}

/** Days done per habit id. */
export function doneDaysByHabit(checks: PlanItemCheck[]): Map<string, Set<string>> {
  const byHabit = new Map<string, Set<string>>()
  for (const check of checks) {
    const day = check.done_date.slice(0, 10)
    let days = byHabit.get(check.item_id)
    if (!days) {
      days = new Set()
      byHabit.set(check.item_id, days)
    }
    days.add(day)
  }
  return byHabit
}

export function countInWeek(days: Set<string> | undefined, weekStart: string): number {
  if (!days) return 0
  return weekDays(weekStart).filter((day) => days.has(day)).length
}

/**
 * Weeks in a row that reached the target, counting back from the last
 * finished week; the current week adds one once it has reached the target too,
 * so an unfinished week never breaks a streak.
 */
export function targetStreakWeeks(
  days: Set<string> | undefined,
  target: number | null,
  todayYMD: string,
  maxWeeks = 52
): number {
  if (!days || target == null || target < 1) return 0
  const thisWeek = isoWeekStart(todayYMD)
  let streak = countInWeek(days, thisWeek) >= target ? 1 : 0
  for (let i = 1; i <= maxWeeks; i++) {
    if (countInWeek(days, shiftYMD(thisWeek, -7 * i)) < target) break
    streak++
  }
  return streak
}

const SHORT_DAY = new Intl.DateTimeFormat('en-GB', { weekday: 'short', timeZone: 'UTC' })
const DAY_MONTH = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })

function utcDate(ymd: string): Date {
  return new Date(`${ymd}T00:00:00Z`)
}

/** "Mon", "Tue", … */
export function shortWeekday(ymd: string): string {
  return SHORT_DAY.format(utcDate(ymd))
}

/** "This week", "Last week", or "30 Nov – 6 Dec". */
export function weekLabel(weekStart: string, todayYMD: string): string {
  const thisWeek = isoWeekStart(todayYMD)
  if (weekStart === thisWeek) return 'This week'
  if (weekStart === shiftYMD(thisWeek, -7)) return 'Last week'
  return `${DAY_MONTH.format(utcDate(weekStart))} – ${DAY_MONTH.format(utcDate(shiftYMD(weekStart, 6)))}`
}

const URL_RE = /https?:\/\/[^\s<>"')]+/i

/** Splits a note into its text and the first http(s) link in it, if any. */
export function splitNoteLink(note: string | null): { text: string; url: string | null } {
  if (!note) return { text: '', url: null }
  const match = note.match(URL_RE)
  if (!match) return { text: note.trim(), url: null }
  const text = note.replace(match[0], '').replace(/\s{2,}/g, ' ').trim()
  return { text, url: match[0] }
}

/** A short label for a link: its host without "www.". */
export function linkHost(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

/** The optimistic row shown while a new habit is being saved. */
export function makeOptimisticHabit(habit: NewHabit, id: string, nowIso: string): RecoveryPlanItem {
  return {
    id,
    injury_id: null,
    name: habit.name.trim(),
    kind: 'habit',
    weekly_target: habit.weekly_target,
    green_min: null,
    yellow_min: null,
    start_week: 1,
    phases: null,
    target_sets: null,
    target_reps: null,
    steps: null,
    note: habit.note?.trim() || null,
    active: true,
    exercise_id: null,
    created_at: nowIso,
    updated_at: nowIso
  }
}

/** Validates the add/edit form; returns an error message or null. */
export function habitFormError(name: string, target: number): string | null {
  if (name.trim().length === 0) return 'Give the habit a name.'
  if (name.trim().length > 120) return 'Keep the name under 120 characters.'
  if (!Number.isInteger(target) || target < 1 || target > 7) return 'Pick 1 to 7 days a week.'
  return null
}
