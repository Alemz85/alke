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

// ── detail view: month calendar and statistics ────────────────────────────────

export const MONTH_LABEL = new Intl.DateTimeFormat('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })

function ymd(year: number, month: number, day: number): string {
  return `${year.toString().padStart(4, '0')}-${month.toString().padStart(2, '0')}-${day.toString().padStart(2, '0')}`
}

function daysInMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate()
}

/** The month's cells, Monday first: null for the blanks before the 1st. */
export function monthCells(year: number, month: number): (string | null)[] {
  const first = ymd(year, month, 1)
  const lead = (new Date(`${first}T00:00:00Z`).getUTCDay() + 6) % 7
  const cells: (string | null)[] = Array.from({ length: lead }, () => null)
  for (let d = 1; d <= daysInMonth(year, month); d++) cells.push(ymd(year, month, d))
  while (cells.length % 7 !== 0) cells.push(null)
  return cells
}

export interface HabitMonthStats {
  done: number
  /** Days of the month so far (the whole month once it is over). */
  elapsed: number
  /** Average ticked days per week over the elapsed part of the month. */
  perWeek: number
  /** Weeks starting this month that reached the target, out of weeksCounted. */
  weeksAtTarget: number
  weeksCounted: number
}

export function monthStats(
  days: Set<string> | undefined,
  year: number,
  month: number,
  todayYMD: string,
  target: number | null
): HabitMonthStats {
  const first = ymd(year, month, 1)
  const last = ymd(year, month, daysInMonth(year, month))
  const end = last < todayYMD ? last : todayYMD
  if (first > todayYMD) return { done: 0, elapsed: 0, perWeek: 0, weeksAtTarget: 0, weeksCounted: 0 }
  const elapsed = Math.round((Date.parse(`${end}T00:00:00Z`) - Date.parse(`${first}T00:00:00Z`)) / 86_400_000) + 1
  let done = 0
  for (const day of days ?? []) if (day >= first && day <= end) done++
  let weeksAtTarget = 0
  let weeksCounted = 0
  const thisWeek = isoWeekStart(todayYMD)
  for (let monday = isoWeekStart(first); monday <= end; monday = shiftYMD(monday, 7)) {
    if (monday < first) continue
    const reached = target != null && countInWeek(days, monday) >= target
    // An unfinished week counts only once it has reached the target.
    if (monday === thisWeek && !reached) continue
    weeksCounted++
    if (reached) weeksAtTarget++
  }
  return { done, elapsed, perWeek: elapsed > 0 ? (done / elapsed) * 7 : 0, weeksAtTarget, weeksCounted }
}

export interface HabitYearStats {
  /** Finished weeks averaged (up to 52, from the habit's first week). */
  weeks: number
  perWeek: number
  /** Share of those weeks at target, or null with no target or no weeks. */
  atTargetShare: number | null
  /** Ticked days in the last 365 days. */
  total: number
}

export function yearStats(
  days: Set<string> | undefined,
  todayYMD: string,
  target: number | null,
  firstDayYMD: string | null
): HabitYearStats {
  const thisWeek = isoWeekStart(todayYMD)
  const firstWeek = firstDayYMD ? isoWeekStart(firstDayYMD) : shiftYMD(thisWeek, -7 * 52)
  let weeks = 0
  let ticks = 0
  let atTarget = 0
  for (let i = 1; i <= 52; i++) {
    const monday = shiftYMD(thisWeek, -7 * i)
    if (monday < firstWeek) break
    const n = countInWeek(days, monday)
    weeks++
    ticks += n
    if (target != null && n >= target) atTarget++
  }
  const yearAgo = shiftYMD(todayYMD, -364)
  let total = 0
  for (const day of days ?? []) if (day >= yearAgo && day <= todayYMD) total++
  return {
    weeks,
    perWeek: weeks > 0 ? ticks / weeks : 0,
    atTargetShare: weeks > 0 && target != null ? atTarget / weeks : null,
    total
  }
}
