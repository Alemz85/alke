import { useEffect, useMemo, useState, type ReactElement } from 'react'
import { Archive, ArrowUpRight, ChevronLeft, ChevronRight, Lock, Pencil, Play } from 'lucide-react'
import type { PlanItemCheck, RecoveryPlanItem, RecoveryPlanStep } from '@shared/types'
import {
  habitVersion,
  habitVersionState,
  unlockProgress,
  type HabitVersionState
} from '@shared/habitVersions'
import { Dropdown } from '../components/Dropdown'
import { ExerciseGlyph } from '../components/ExerciseGlyph'
import { formatRecoveryStepDose } from '../lib/recoveryPlan'
import {
  MONTH_LABEL,
  linkHost,
  monthCells,
  monthStats,
  splitNoteLink,
  targetStreakWeeks,
  yearStats
} from '../lib/habits'
import './GymView.css'
import './HabitDetailModal.css'

/**
 * A habit opened from its card, built like the template view: a head with the
 * version switcher and Edit, a row of facts, the description, the routine as
 * a numbered list, then how it has gone (a month of dots beside the figures)
 * and, when one exists, the next version with its unlock progress. Ticks are
 * counted across every version of the habit, so a new version starts with the
 * history it built on.
 */

const DAY_LABELS = ['M', 'T', 'W', 'T', 'F', 'S', 'S']
const SHORT_DATE = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const PREVIEW_STEPS = 4

function fmtDay(ymd: string): string {
  return SHORT_DATE.format(new Date(`${ymd.slice(0, 10)}T00:00:00Z`))
}

function fmtOne(value: number): string {
  return value.toFixed(1).replace(/\.0$/, '')
}

function versionLabel(state: HabitVersionState): string {
  return state === 'current' ? 'current' : state === 'upcoming' ? 'locked' : 'retired'
}

function RoutineList({ steps, limit }: { steps: RecoveryPlanStep[]; limit?: number }): ReactElement {
  const shown = limit != null ? steps.slice(0, limit) : steps
  return (
    <ol className="gym-tv-exercises hd-routine">
      {shown.map((step, i) => (
        <li key={`${step.name}-${i}`} className="gym-tv-exercise">
          <span className="gym-tv-exercise-index tabular-nums">{i + 1}</span>
          {/* As tall as the name plus one line of note; the preview shows no notes. */}
          <ExerciseGlyph name={step.name} size={limit != null ? 32 : 40} />
          <span className="gym-tv-exercise-main">
            <span className="gym-tv-exercise-name">{step.name}</span>
            {step.note && limit == null && <span className="gym-tv-exercise-note">{step.note}</span>}
          </span>
          <span className="gym-tv-exercise-target tabular-nums">{formatRecoveryStepDose(step)}</span>
        </li>
      ))}
    </ol>
  )
}

function Stat({ label, value, unit }: { label: string; value: string; unit?: string }): ReactElement {
  return (
    <div className="hd-stat">
      <dt>{label}</dt>
      <dd>
        <span className="hd-stat-value tabular-nums">{value}</span>
        {unit && <span className="hd-stat-unit">{unit}</span>}
      </dd>
    </div>
  )
}

function History({
  days,
  todayYMD,
  firstDayYMD,
  versionStarts,
  target
}: {
  days: Set<string> | undefined
  todayYMD: string
  firstDayYMD: string | null
  versionStarts: Map<string, number>
  target: number | null
}): ReactElement {
  const [year, setYear] = useState(Number(todayYMD.slice(0, 4)))
  const [month, setMonth] = useState(Number(todayYMD.slice(5, 7)))
  const monthKey = `${year}-${month.toString().padStart(2, '0')}`
  const monthName = MONTH_LABEL.format(new Date(`${monthKey}-01T00:00:00Z`))
  const atLatest = monthKey >= todayYMD.slice(0, 7)
  const atEarliest = firstDayYMD != null && monthKey <= firstDayYMD.slice(0, 7)
  const step = (delta: number): void => {
    const index = year * 12 + (month - 1) + delta
    setYear(Math.floor(index / 12))
    setMonth((index % 12) + 1)
  }
  const stats = monthStats(days, year, month, todayYMD, target)
  const yearly = yearStats(days, todayYMD, target, firstDayYMD)
  const streak = targetStreakWeeks(days, target, todayYMD)

  return (
    <div className="hd-history">
      <div className="hd-calendar">
        <div className="hd-calendar-head">
          <span className="hd-calendar-title">{monthName}</span>
          <span className="hd-calendar-nav">
            <button
              type="button"
              className="habit-icon-btn"
              aria-label="Previous month"
              disabled={atEarliest}
              onClick={() => step(-1)}
            >
              <ChevronLeft size={16} strokeWidth={1.75} />
            </button>
            <button
              type="button"
              className="habit-icon-btn"
              aria-label="Next month"
              disabled={atLatest}
              onClick={() => step(1)}
            >
              <ChevronRight size={16} strokeWidth={1.75} />
            </button>
          </span>
        </div>
        <div className="hd-grid" role="grid" aria-label={`Days done in ${monthName}`}>
          {DAY_LABELS.map((label, i) => (
            <span key={`h${i}`} className="hd-weekday" aria-hidden="true">
              {label}
            </span>
          ))}
          {monthCells(year, month).map((day, i) => {
            if (!day) return <span key={`b${i}`} aria-hidden="true" />
            const done = days?.has(day) ?? false
            const outside = day > todayYMD || (firstDayYMD != null && day < firstDayYMD)
            const version = versionStarts.get(day)
            return (
              <span
                key={day}
                role="gridcell"
                aria-label={`${fmtDay(day)}${done ? ', done' : ''}${version ? `, v${version} started` : ''}`}
                title={version ? `v${version} started` : fmtDay(day)}
                className={`hd-day${done ? ' is-done' : ''}${day === todayYMD ? ' is-today' : ''}${outside ? ' is-outside' : ''}${version ? ' is-version' : ''}`}
              >
                <span className="hd-dot" />
                <span className="hd-day-num tabular-nums">{Number(day.slice(8, 10))}</span>
              </span>
            )
          })}
        </div>
      </div>

      <dl className="hd-stats">
        <Stat label={monthName.split(' ')[0]} value={`${stats.done}`} unit={`of ${stats.elapsed} days`} />
        <Stat label="Per week" value={fmtOne(stats.perWeek)} unit="days this month" />
        {target != null && (
          <Stat
            label="Weeks at target"
            value={stats.weeksCounted > 0 ? `${stats.weeksAtTarget}` : '–'}
            unit={stats.weeksCounted > 0 ? `of ${stats.weeksCounted} this month` : 'no full week yet'}
          />
        )}
        <Stat
          label="12-month average"
          value={yearly.weeks > 0 ? fmtOne(yearly.perWeek) : '–'}
          unit={yearly.weeks > 0 ? `days a week, ${yearly.weeks} week${yearly.weeks === 1 ? '' : 's'}` : 'no full week yet'}
        />
        <Stat label="Last 12 months" value={`${yearly.total}`} unit="days done" />
        <Stat label="Streak" value={`${streak}`} unit={`week${streak === 1 ? '' : 's'} at target`} />
      </dl>
    </div>
  )
}

export function HabitDetailModal({
  family,
  checks,
  familyDays,
  todayYMD,
  onClose,
  onEdit,
  onArchive,
  onPromote,
  promotePending,
  promoteError
}: {
  family: RecoveryPlanItem[]
  checks: PlanItemCheck[]
  familyDays: Set<string> | undefined
  todayYMD: string
  onClose: () => void
  onEdit?: () => void
  onArchive?: () => void
  onPromote: (id: string) => void
  promotePending: boolean
  promoteError: string | null
}): ReactElement {
  useEffect(() => {
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const versions = useMemo(() => [...family].sort((a, b) => habitVersion(a) - habitVersion(b)), [family])
  const current = versions.find((v) => v.active) ?? versions[versions.length - 1]
  const upcoming = versions.find((v) => habitVersionState(v, versions) === 'upcoming') ?? null
  const [shownId, setShownId] = useState(current.id)
  const shown = versions.find((v) => v.id === shownId) ?? current
  const shownState = habitVersionState(shown, versions)

  const firstDay = useMemo(() => {
    const created = versions.map((v) => (v.created_at ?? '').slice(0, 10)).filter(Boolean)
    return [...created, ...(familyDays ?? [])].sort()[0] ?? null
  }, [versions, familyDays])
  const versionStarts = useMemo(
    () => new Map(versions.filter((v) => v.started_on).map((v) => [v.started_on!.slice(0, 10), habitVersion(v)])),
    [versions]
  )
  const ticksOnShown = useMemo(() => checks.filter((c) => c.item_id === shown.id).length, [checks, shown.id])
  const progress = upcoming ? unlockProgress(upcoming.unlock_rule, familyDays, todayYMD) : null
  const canStart = upcoming != null && (progress == null || progress.eligible)
  const steps = shown.steps ?? []
  const { text, url } = splitNoteLink(shown.note)

  const versionOptions = versions.map((v) => {
    const state = habitVersionState(v, versions)
    return { value: v.id, label: `v${habitVersion(v)}${state === 'current' ? ' (current)' : state === 'upcoming' ? ' (locked)' : ''}` }
  })

  return (
    <div className="gym-modal-overlay" onClick={onClose}>
      <div
        className="gym-modal gym-modal--wide hd-modal"
        role="dialog"
        aria-modal="true"
        aria-label={`Habit ${current.name}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="gym-modal-head">
          <h3 className="gym-modal-title">{current.name}</h3>
          <div className="gym-tv-head-actions">
            {versions.length > 1 && (
              <Dropdown
                ariaLabel="Habit version"
                value={shown.id}
                options={versionOptions}
                onChange={setShownId}
                align="left"
              />
            )}
            {upcoming && canStart && (
              <button
                type="button"
                className="gym-btn gym-tv-lifecycle-btn"
                disabled={promotePending}
                onClick={() => onPromote(upcoming.id)}
              >
                <Play size={14} strokeWidth={2} />
                {promotePending ? 'Starting…' : `Start v${habitVersion(upcoming)}`}
              </button>
            )}
            {onEdit && shownState === 'current' && (
              <button type="button" className="gym-btn gym-btn--primary gym-tv-edit" onClick={onEdit}>
                <Pencil size={14} strokeWidth={2} />
                Edit
              </button>
            )}
            <button type="button" className="gym-modal-close" aria-label="Close" onClick={onClose}>
              ×
            </button>
          </div>
        </div>

        <div className="gym-modal-body">
          <div className="gym-tv-meta">
            {versions.length > 1 && (
              <span className="gym-tv-chip">
                v{habitVersion(shown)} · {versionLabel(shownState)}
              </span>
            )}
            {shownState !== 'upcoming' && (
              <span className="gym-tv-chip">
                Since {fmtDay(shown.started_on ?? shown.created_at ?? todayYMD)}
              </span>
            )}
            {shown.weekly_target != null && (
              <span className="gym-tv-chip">
                {shown.weekly_target} day{shown.weekly_target === 1 ? '' : 's'} a week
              </span>
            )}
            {shownState !== 'upcoming' && (
              <span className="gym-tv-chip">
                Done {versions.length > 1 ? ticksOnShown : (familyDays?.size ?? 0)}×
              </span>
            )}
            {steps.length > 0 && (
              <span className="gym-tv-chip">
                {steps.length} movement{steps.length === 1 ? '' : 's'}
              </span>
            )}
            {url && (
              <a className="gym-tv-chip hd-chip-link" href={url} target="_blank" rel="noreferrer">
                {linkHost(url)}
                <ArrowUpRight size={12} strokeWidth={2} aria-hidden="true" />
              </a>
            )}
          </div>

          {text && <p className="gym-tv-notes hd-notes">{text}</p>}

          {shownState === 'upcoming' && progress && (
            <UnlockPanel progress={progress} rule={shown.unlock_rule ?? null} />
          )}

          <h4 className="gym-modal-section-title">Routine</h4>
          {steps.length > 0 ? (
            <RoutineList steps={steps} />
          ) : (
            <p className="gym-quicklog-hint">No routine written for this version yet. The chat can add one.</p>
          )}

          {shownState !== 'upcoming' && (
            <>
              <h4 className="gym-modal-section-title">History</h4>
              <History
                days={familyDays}
                todayYMD={todayYMD}
                firstDayYMD={firstDay}
                versionStarts={versionStarts}
                target={current.weekly_target}
              />
            </>
          )}

          {upcoming && shown.id !== upcoming.id && (
            <>
              <h4 className="gym-modal-section-title">Next: v{habitVersion(upcoming)}</h4>
              <div className="hd-next">
                {progress && <UnlockPanel progress={progress} rule={upcoming.unlock_rule ?? null} />}
                {upcoming.steps && upcoming.steps.length > 0 && (
                  <>
                    <RoutineList steps={upcoming.steps} limit={PREVIEW_STEPS} />
                    <button type="button" className="hd-more" onClick={() => setShownId(upcoming.id)}>
                      {upcoming.steps.length > PREVIEW_STEPS
                        ? `See all ${upcoming.steps.length} movements of v${habitVersion(upcoming)}`
                        : `See v${habitVersion(upcoming)}`}
                    </button>
                  </>
                )}
              </div>
            </>
          )}
          {promoteError && <p className="hd-error">{promoteError}</p>}
        </div>

        {onArchive && shownState === 'current' && (
          <div className="gym-tv-footer">
            <button type="button" className="gym-btn hd-archive" onClick={onArchive}>
              <Archive size={14} strokeWidth={1.6} aria-hidden="true" />
              Archive habit
            </button>
          </div>
        )}
      </div>
    </div>
  )
}

function UnlockPanel({
  progress,
  rule
}: {
  progress: { done: number; needed: number; eligible: boolean }
  rule: { min_per_week: number; note?: string } | null
}): ReactElement {
  return (
    <div className="hd-unlock">
      <div className="hd-unlock-head">
        {!progress.eligible && <Lock size={14} strokeWidth={2} aria-hidden="true" />}
        <span className="hd-unlock-title">
          {progress.eligible ? 'Unlocked' : `Unlocks after ${progress.needed} weeks in a row at ${rule?.min_per_week}+ days`}
        </span>
        <span className="hd-unlock-count tabular-nums">
          {progress.done} / {progress.needed}
        </span>
      </div>
      <div className="hd-unlock-weeks" aria-hidden="true">
        {Array.from({ length: progress.needed }, (_, i) => (
          <span key={i} className={i < progress.done ? 'is-done' : ''} />
        ))}
      </div>
      {rule?.note && <p className="hd-unlock-note">And when {rule.note}.</p>}
    </div>
  )
}
