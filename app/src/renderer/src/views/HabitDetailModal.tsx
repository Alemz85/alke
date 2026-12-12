import { useEffect, useMemo, useState, type ReactElement } from 'react'
import { ArrowUpRight, ChevronLeft, ChevronRight, Lock, Pencil, Play } from 'lucide-react'
import type { PlanItemCheck, RecoveryPlanItem } from '@shared/types'
import {
  habitVersion,
  habitVersionState,
  unlockProgress,
  type HabitVersionState
} from '@shared/habitVersions'
import { Dropdown } from '../components/Dropdown'
import { RecoveryRoutineTable } from '../components/RecoveryPlanDetail'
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
 * A habit opened from its card, laid out like a template's view: what it is
 * (description and routine), how it has gone (a month calendar with a dot per
 * ticked day, the month's and the last year's figures) and its versions, with
 * the next one's unlock progress. Ticks are counted across every version of
 * the habit, so a new version starts with the history it built on.
 */

const DAY_LABELS = ['M', 'T', 'W', 'T', 'F', 'S', 'S']
const SHORT_DATE = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })

function fmtDay(ymd: string): string {
  return SHORT_DATE.format(new Date(`${ymd.slice(0, 10)}T00:00:00Z`))
}

function fmtPerWeek(value: number): string {
  return value.toFixed(1).replace(/\.0$/, '')
}

function stateLabel(state: HabitVersionState): string {
  return state === 'current' ? 'current' : state === 'upcoming' ? 'locked' : 'retired'
}

function HabitNote({ note }: { note: string | null }): ReactElement | null {
  const { text, url } = splitNoteLink(note)
  if (!text && !url) return null
  return (
    <p className="hd-note">
      {text}
      {url && (
        <a className="habit-link" href={url} target="_blank" rel="noreferrer">
          {linkHost(url)}
          <ArrowUpRight size={12} strokeWidth={2} aria-hidden="true" />
        </a>
      )}
    </p>
  )
}

function MonthCalendar({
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
  const atLatest = monthKey >= todayYMD.slice(0, 7)
  const atEarliest = firstDayYMD != null && monthKey <= firstDayYMD.slice(0, 7)
  const step = (delta: number): void => {
    const index = year * 12 + (month - 1) + delta
    setYear(Math.floor(index / 12))
    setMonth((index % 12) + 1)
  }
  const stats = monthStats(days, year, month, todayYMD, target)
  const cells = monthCells(year, month)

  return (
    <div className="hd-calendar">
      <div className="hd-calendar-head">
        <button
          type="button"
          className="habit-icon-btn"
          aria-label="Previous month"
          disabled={atEarliest}
          onClick={() => step(-1)}
        >
          <ChevronLeft size={16} strokeWidth={1.75} />
        </button>
        <span className="hd-calendar-title">{MONTH_LABEL.format(new Date(`${monthKey}-01T00:00:00Z`))}</span>
        <button
          type="button"
          className="habit-icon-btn"
          aria-label="Next month"
          disabled={atLatest}
          onClick={() => step(1)}
        >
          <ChevronRight size={16} strokeWidth={1.75} />
        </button>
      </div>
      <div className="hd-grid" role="grid" aria-label={`Days done in ${MONTH_LABEL.format(new Date(`${monthKey}-01T00:00:00Z`))}`}>
        {DAY_LABELS.map((label, i) => (
          <span key={`h${i}`} className="hd-weekday" aria-hidden="true">
            {label}
          </span>
        ))}
        {cells.map((day, i) => {
          if (!day) return <span key={`b${i}`} className="hd-cell hd-cell--blank" aria-hidden="true" />
          const done = days?.has(day) ?? false
          const future = day > todayYMD
          const before = firstDayYMD != null && day < firstDayYMD
          const version = versionStarts.get(day)
          const label = `${fmtDay(day)}${done ? ', done' : ''}${version ? `, v${version} started` : ''}`
          return (
            <span
              key={day}
              role="gridcell"
              aria-label={label}
              title={version ? `v${version} started` : undefined}
              className={`hd-cell${done ? ' hd-cell--done' : ''}${day === todayYMD ? ' hd-cell--today' : ''}${future || before ? ' hd-cell--quiet' : ''}${version ? ' hd-cell--version' : ''}`}
            >
              <span className="hd-cell-num tabular-nums">{Number(day.slice(8, 10))}</span>
              <span className="hd-dot" aria-hidden="true" />
            </span>
          )
        })}
      </div>
      <dl className="hd-stats">
        <div>
          <dt>This month</dt>
          <dd className="tabular-nums">
            {stats.done} <span>of {stats.elapsed} days</span>
          </dd>
        </div>
        <div>
          <dt>Per week</dt>
          <dd className="tabular-nums">
            {fmtPerWeek(stats.perWeek)} <span>days</span>
          </dd>
        </div>
        {target != null && (
          <div>
            <dt>Weeks at target</dt>
            <dd className="tabular-nums">
              {stats.weeksAtTarget} <span>of {stats.weeksCounted}</span>
            </dd>
          </div>
        )}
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

  const versions = useMemo(
    () => [...family].sort((a, b) => habitVersion(a) - habitVersion(b)),
    [family]
  )
  const current = versions.find((v) => v.active) ?? versions[versions.length - 1]
  const upcoming = versions.find((v) => habitVersionState(v, versions) === 'upcoming') ?? null
  const [shownId, setShownId] = useState(current.id)
  const shown = versions.find((v) => v.id === shownId) ?? current
  const shownState = habitVersionState(shown, versions)

  const target = current.weekly_target
  const firstDay = useMemo(() => {
    const created = versions.map((v) => (v.created_at ?? '').slice(0, 10)).filter(Boolean)
    const ticked = [...(familyDays ?? [])]
    const all = [...created, ...ticked].sort()
    return all[0] ?? null
  }, [versions, familyDays])
  const versionStarts = useMemo(
    () => new Map(versions.filter((v) => v.started_on).map((v) => [v.started_on!.slice(0, 10), habitVersion(v)])),
    [versions]
  )
  const ticksByVersion = useMemo(() => {
    const counts = new Map<string, number>()
    for (const check of checks) counts.set(check.item_id, (counts.get(check.item_id) ?? 0) + 1)
    return counts
  }, [checks])

  const year = yearStats(familyDays, todayYMD, target, firstDay)
  const streak = targetStreakWeeks(familyDays, target, todayYMD)
  const progress = upcoming ? unlockProgress(upcoming.unlock_rule, familyDays, todayYMD) : null
  const canStart = upcoming != null && (progress == null || progress.eligible)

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
          <div>
            <span className="gym-field-label">Habit</span>
            <h3 className="gym-modal-title">{current.name}</h3>
          </div>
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
            {onEdit && (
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
            <span className="gym-tv-chip">
              v{habitVersion(shown)} · {stateLabel(shownState)}
              {shown.started_on ? ` since ${fmtDay(shown.started_on)}` : ''}
            </span>
            {shown.weekly_target != null && (
              <span className="gym-tv-chip">
                {shown.weekly_target} day{shown.weekly_target === 1 ? '' : 's'} a week
              </span>
            )}
            <span className="gym-tv-chip">{familyDays?.size ?? 0} days done in total</span>
            {streak >= 2 && <span className="gym-tv-chip">{streak} weeks in a row at target</span>}
          </div>

          <HabitNote note={shown.note} />

          <h4 className="gym-modal-section-title">Routine</h4>
          {shown.steps && shown.steps.length > 0 ? (
            <RecoveryRoutineTable item={shown} />
          ) : (
            <p className="gym-quicklog-hint">No routine written for this version yet. The chat can add one.</p>
          )}

          <h4 className="gym-modal-section-title">How it&rsquo;s going</h4>
          <MonthCalendar
            days={familyDays}
            todayYMD={todayYMD}
            firstDayYMD={firstDay}
            versionStarts={versionStarts}
            target={target}
          />
          <dl className="hd-stats hd-stats--year">
            <div>
              <dt>Last 12 months</dt>
              <dd className="tabular-nums">
                {fmtPerWeek(year.perWeek)} <span>days a week on average</span>
              </dd>
            </div>
            {year.atTargetShare != null && (
              <div>
                <dt>Weeks at target</dt>
                <dd className="tabular-nums">
                  {Math.round(year.atTargetShare * 100)}% <span>of {year.weeks}</span>
                </dd>
              </div>
            )}
            <div>
              <dt>Days done</dt>
              <dd className="tabular-nums">
                {year.total} <span>in the last year</span>
              </dd>
            </div>
          </dl>

          {upcoming && shown.id !== upcoming.id && (
            <>
              <h4 className="gym-modal-section-title">Next: v{habitVersion(upcoming)}</h4>
              <div className="hd-next">
                {progress ? (
                  <div className="hd-unlock">
                    <div className="hd-unlock-row">
                      {!progress.eligible && <Lock size={14} strokeWidth={2} aria-hidden="true" />}
                      <span>
                        {progress.eligible
                          ? 'Unlocked'
                          : `${progress.done} of ${progress.needed} weeks in a row at ${upcoming.unlock_rule?.min_per_week}+ days`}
                      </span>
                    </div>
                    <div
                      className="hd-unlock-bar"
                      role="progressbar"
                      aria-valuemin={0}
                      aria-valuemax={progress.needed}
                      aria-valuenow={progress.done}
                    >
                      <span style={{ width: `${(progress.done / progress.needed) * 100}%` }} />
                    </div>
                    {upcoming.unlock_rule?.note && (
                      <p className="hd-unlock-note">And: {upcoming.unlock_rule.note}</p>
                    )}
                  </div>
                ) : (
                  <p className="hd-unlock-note">No unlock rule: start it whenever you&rsquo;re ready.</p>
                )}
                <HabitNote note={upcoming.note} />
                {upcoming.steps && upcoming.steps.length > 0 && <RecoveryRoutineTable item={upcoming} />}
                <div className="hd-next-actions">
                  <button
                    type="button"
                    className="gym-btn gym-btn--primary"
                    disabled={!canStart || promotePending}
                    onClick={() => onPromote(upcoming.id)}
                  >
                    <Play size={14} strokeWidth={2} aria-hidden="true" />
                    {promotePending ? 'Starting…' : `Start v${habitVersion(upcoming)}`}
                  </button>
                  {!canStart && (
                    <span className="hd-unlock-note">Ask the chat if you want to start it early.</span>
                  )}
                  {promoteError && <span className="hd-error">{promoteError}</span>}
                </div>
              </div>
            </>
          )}

          {versions.length > 1 && (
            <>
              <h4 className="gym-modal-section-title">Versions</h4>
              <ul className="hd-versions">
                {versions.map((v) => {
                  const state = habitVersionState(v, versions)
                  return (
                    <li key={v.id} className="hd-version">
                      <button type="button" className="hd-version-btn" onClick={() => setShownId(v.id)}>
                        <span className="hd-version-name">v{habitVersion(v)}</span>
                        <span className="hd-version-meta">
                          {stateLabel(state)}
                          {v.started_on ? ` · since ${fmtDay(v.started_on)}` : state === 'upcoming' ? '' : ' · original'}
                        </span>
                        <span className="hd-version-count tabular-nums">
                          {ticksByVersion.get(v.id) ?? 0} days
                        </span>
                      </button>
                    </li>
                  )
                })}
              </ul>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
