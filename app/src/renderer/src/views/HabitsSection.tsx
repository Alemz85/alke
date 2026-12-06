import { useEffect, useMemo, useState, type FormEvent, type ReactElement } from 'react'
import { useMutation, useQuery, useQueryClient, type QueryKey } from '@tanstack/react-query'
import { Archive, ArrowUpRight, Check, ChevronLeft, ChevronRight, Pencil, Plus } from 'lucide-react'
import type { HabitPatch, NewHabit, PlanItemCheck, RecoveryPlanItem } from '@shared/types'
import { applyPlanCheckOptimistic } from '../lib/offlineOptimistic'
import { isQueuedWriteReceipt, replaceById } from '../lib/optimisticEntities'
import { isoWeekStart, shiftYMD } from '../lib/injuryStats'
import {
  OPTIMISTIC_HABIT_PREFIX,
  countInWeek,
  doneDaysByHabit,
  habitFormError,
  isOptimisticHabit,
  linkHost,
  makeOptimisticHabit,
  shortWeekday,
  splitNoteLink,
  targetStreakWeeks,
  weekDays,
  weekLabel
} from '../lib/habits'
import './HabitsSection.css'

/**
 * The Body care tab's Habits section: routines with no injury (a morning
 * mobility video, stretching), each ticked off per day. A habit is a plan item
 * with injury_id null, so a tick is the same plan_item_checks row an injury's
 * rehab check writes, through the same offline-queued setPlanItemCheck.
 */

const HABITS_KEY = ['habits', 'list'] as const
const CHECKS_KEY = ['habits', 'checks'] as const

type Snapshot = [QueryKey, unknown]

function restore(queryClient: ReturnType<typeof useQueryClient>, snapshots: Snapshot[] | undefined): void {
  for (const [queryKey, data] of snapshots ?? []) queryClient.setQueryData(queryKey, data)
}

// ── data ──────────────────────────────────────────────────────────────────────

function useHabitData(todayYMD: string): {
  habits: RecoveryPlanItem[]
  checks: PlanItemCheck[]
  loading: boolean
} {
  // A year back covers the week browser and the target streak.
  const fromDate = shiftYMD(isoWeekStart(todayYMD), -364)
  const habitsQuery = useQuery({
    queryKey: HABITS_KEY,
    queryFn: () => window.api.getHabits(),
    staleTime: 60_000
  })
  const checksQuery = useQuery({
    queryKey: [...CHECKS_KEY, fromDate],
    queryFn: () => window.api.getHabitChecks(fromDate),
    staleTime: 60_000
  })
  return {
    habits: habitsQuery.data ?? [],
    checks: checksQuery.data ?? [],
    loading: habitsQuery.isLoading || checksQuery.isLoading
  }
}

function useHabitMutations() {
  const queryClient = useQueryClient()

  const snapshotHabits = async (): Promise<Snapshot[]> => {
    await queryClient.cancelQueries({ queryKey: HABITS_KEY })
    return queryClient.getQueriesData<RecoveryPlanItem[]>({ queryKey: HABITS_KEY }) as Snapshot[]
  }
  const settle = (result: unknown): void => {
    if (!isQueuedWriteReceipt(result)) void queryClient.invalidateQueries({ queryKey: ['habits'] })
  }

  const add = useMutation({
    mutationFn: (habit: NewHabit) => window.api.addHabit(habit),
    scope: { id: 'habits' },
    meta: { errorMessage: 'Couldn’t add the habit. It was removed from the list.' },
    onMutate: async (habit) => {
      const previous = await snapshotHabits()
      const temporaryId = `${OPTIMISTIC_HABIT_PREFIX}${crypto.randomUUID()}`
      const temporary = makeOptimisticHabit(habit, temporaryId, new Date().toISOString())
      queryClient.setQueryData<RecoveryPlanItem[]>(HABITS_KEY, (rows = []) => [...rows, temporary])
      return { previous, temporaryId }
    },
    onSuccess: (result, _habit, context) => {
      if (isQueuedWriteReceipt(result)) return
      queryClient.setQueryData<RecoveryPlanItem[]>(HABITS_KEY, (rows = []) =>
        replaceById(rows, context.temporaryId, result)
      )
      settle(result)
    },
    onError: (_error, _habit, context) => restore(queryClient, context?.previous)
  })

  const update = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: HabitPatch }) => window.api.updateHabit(id, patch),
    scope: { id: 'habits' },
    meta: { errorMessage: 'Couldn’t save the habit. The previous version was restored.' },
    onMutate: async ({ id, patch }) => {
      const previous = await snapshotHabits()
      queryClient.setQueryData<RecoveryPlanItem[]>(HABITS_KEY, (rows = []) =>
        rows.map((row) => (row.id === id ? { ...row, ...patch } : row))
      )
      return { previous }
    },
    onSuccess: settle,
    onError: (_error, _variables, context) => restore(queryClient, context?.previous)
  })

  const remove = useMutation({
    mutationFn: (id: string) => window.api.deleteHabit(id),
    scope: { id: 'habits' },
    meta: { errorMessage: 'Couldn’t delete the habit. It has been put back.' },
    onMutate: async (id) => {
      const previous = await snapshotHabits()
      queryClient.setQueryData<RecoveryPlanItem[]>(HABITS_KEY, (rows = []) =>
        rows.filter((row) => row.id !== id)
      )
      return { previous }
    },
    onSuccess: settle,
    onError: (_error, _id, context) => restore(queryClient, context?.previous)
  })

  const check = useMutation({
    mutationFn: ({ itemId, dateYMD, done }: { itemId: string; dateYMD: string; done: boolean }) =>
      window.api.setPlanItemCheck(itemId, dateYMD, done),
    scope: { id: 'habit-checks' },
    meta: { errorMessage: 'Couldn’t update the habit. The day was restored.' },
    onMutate: async ({ itemId, dateYMD, done }) => {
      await queryClient.cancelQueries({ queryKey: CHECKS_KEY })
      const previous = queryClient.getQueriesData<PlanItemCheck[]>({ queryKey: CHECKS_KEY }) as Snapshot[]
      queryClient.setQueriesData<PlanItemCheck[]>({ queryKey: CHECKS_KEY }, (current) =>
        current ? applyPlanCheckOptimistic(current, itemId, dateYMD, done) : current
      )
      return { previous }
    },
    onSuccess: settle,
    onError: (_error, _variables, context) => restore(queryClient, context?.previous)
  })

  return { add, update, remove, check }
}

// ── form (add and edit) ───────────────────────────────────────────────────────

function HabitForm({
  initial,
  submitLabel,
  pending,
  onSubmit,
  onCancel
}: {
  initial?: RecoveryPlanItem
  submitLabel: string
  pending: boolean
  onSubmit: (habit: NewHabit) => void
  onCancel: () => void
}): ReactElement {
  const [name, setName] = useState(initial?.name ?? '')
  const [target, setTarget] = useState<number>(Math.min(initial?.weekly_target ?? 5, 7))
  const [note, setNote] = useState(initial?.note ?? '')
  const [tried, setTried] = useState(false)
  const error = habitFormError(name, target)

  const submit = (e: FormEvent): void => {
    e.preventDefault()
    setTried(true)
    if (error || pending) return
    onSubmit({ name: name.trim(), weekly_target: target, note: note.trim() || null })
  }

  return (
    <form className="habit-card habit-form" onSubmit={submit}>
      <label className="habit-field">
        <span className="habit-field-label">Habit</span>
        <input
          className="injury-note-input"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Morning mobility"
          maxLength={120}
          autoFocus
        />
      </label>
      <div className="habit-field" role="group" aria-label="Days a week">
        <span className="habit-field-label">Days a week</span>
        <div className="habit-target-buttons">
          {[1, 2, 3, 4, 5, 6, 7].map((n) => (
            <button
              key={n}
              type="button"
              className={`injury-pain-btn${target === n ? ' injury-pain-btn--active' : ''}`}
              aria-pressed={target === n}
              onClick={() => setTarget(n)}
            >
              {n}
            </button>
          ))}
        </div>
      </div>
      <label className="habit-field">
        <span className="habit-field-label">Note or link (optional)</span>
        <input
          className="injury-note-input"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="12 min, or paste the video link"
          maxLength={2000}
        />
      </label>
      {tried && error && <p className="habit-form-error">{error}</p>}
      <div className="injury-form-actions">
        <button type="submit" className="injury-btn injury-btn--primary" disabled={pending}>
          {submitLabel}
        </button>
        <button type="button" className="injury-btn" onClick={onCancel} disabled={pending}>
          Cancel
        </button>
      </div>
    </form>
  )
}

// ── card ──────────────────────────────────────────────────────────────────────

function HabitCard({
  habit,
  days,
  weekStart,
  todayYMD,
  onToggle,
  onEdit,
  onArchive
}: {
  habit: RecoveryPlanItem
  days: Set<string> | undefined
  weekStart: string
  todayYMD: string
  onToggle: (dateYMD: string, done: boolean) => void
  onEdit: () => void
  onArchive: () => void
}): ReactElement {
  const target = habit.weekly_target ?? 7
  const count = countInWeek(days, weekStart)
  const reached = count >= target
  const isThisWeek = weekStart === isoWeekStart(todayYMD)
  const streak = targetStreakWeeks(days, habit.weekly_target, todayYMD)
  const lastWeek = countInWeek(days, shiftYMD(isoWeekStart(todayYMD), -7))
  const { text, url } = splitNoteLink(habit.note)
  const pendingSave = isOptimisticHabit(habit)

  // A habit added this week with nothing logged before it has no "last week"
  // to report yet; point at the week browser instead, for backfilling.
  const thisWeekStart = isoWeekStart(todayYMD)
  const isNew =
    (habit.created_at ?? '').slice(0, 10) >= thisWeekStart &&
    ![...(days ?? [])].some((day) => day < thisWeekStart)

  let caption: string
  if (!isThisWeek) caption = reached ? 'Target reached' : `${target - count} short of the target`
  else if (streak >= 2) caption = `${streak} weeks in a row at target`
  else if (isNew) caption = 'New: step back a week to fill in earlier days'
  else caption = `Last week ${lastWeek} of ${target}`

  return (
    <div className="habit-card">
      <div className="habit-card-head">
        <h3 className="habit-name">{habit.name}</h3>
        <div className="habit-card-tools">
          <button type="button" className="habit-icon-btn" aria-label={`Edit ${habit.name}`} onClick={onEdit}>
            <Pencil size={14} strokeWidth={1.75} />
          </button>
          <button
            type="button"
            className="habit-icon-btn"
            aria-label={`Archive ${habit.name}`}
            onClick={onArchive}
          >
            <Archive size={14} strokeWidth={1.75} />
          </button>
        </div>
      </div>

      {(text || url) && (
        <p className="habit-note">
          {text}
          {url && (
            <a className="habit-link" href={url} target="_blank" rel="noreferrer">
              {linkHost(url)}
              <ArrowUpRight size={12} strokeWidth={2} aria-hidden="true" />
            </a>
          )}
        </p>
      )}

      <div className="habit-figure">
        <span className={`habit-count tabular-nums${reached ? ' habit-count--reached' : ''}`}>{count}</span>
        <span className="habit-count-of">
          of {target} · {weekLabel(weekStart, todayYMD).toLowerCase()}
        </span>
      </div>
      <p className="habit-caption">{caption}</p>

      <div className="habit-days" role="group" aria-label={`${habit.name}, days done`}>
        {weekDays(weekStart).map((day) => {
          const done = days?.has(day) ?? false
          const future = day > todayYMD
          const label = shortWeekday(day)
          return (
            <button
              key={day}
              type="button"
              className={`habit-day${done ? ' habit-day--done' : ''}${day === todayYMD ? ' habit-day--today' : ''}`}
              aria-pressed={done}
              aria-label={`${label} ${day}${done ? ', done' : ''}`}
              disabled={future || pendingSave}
              onClick={() => onToggle(day, !done)}
            >
              <span className="habit-day-name">{label.slice(0, 1)}</span>
              <span className="habit-day-mark" aria-hidden="true">
                {done && <Check size={14} strokeWidth={2.25} />}
              </span>
            </button>
          )
        })}
      </div>
    </div>
  )
}

// ── section ───────────────────────────────────────────────────────────────────

export function HabitsSection({ todayYMD }: { todayYMD: string }): ReactElement {
  const { habits, checks, loading } = useHabitData(todayYMD)
  const { add, update, check } = useHabitMutations()
  const thisWeek = isoWeekStart(todayYMD)
  const [weekStart, setWeekStart] = useState(thisWeek)
  const [adding, setAdding] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)

  // Today can move (the user's timezone loads after first paint, or midnight
  // passes with the app open): follow it back to the current week.
  useEffect(() => setWeekStart(thisWeek), [thisWeek])

  const active = habits.filter((habit) => habit.active)
  const daysByHabit = useMemo(() => doneDaysByHabit(checks), [checks])
  const oldestWeek = shiftYMD(thisWeek, -364)

  return (
    <section className="habits">
      <div className="habits-head">
        <div className="injury-section-head">
          <span className="injury-section-eyebrow">Routines</span>
          <h2 className="injury-section-title">Habits</h2>
        </div>
        <div className="habits-head-tools">
          {active.length > 0 && (
            <div className="habit-week-nav" aria-label="Week shown">
              <button
                type="button"
                className="habit-icon-btn"
                aria-label="Previous week"
                disabled={weekStart <= oldestWeek}
                onClick={() => setWeekStart((w) => shiftYMD(w, -7))}
              >
                <ChevronLeft size={16} strokeWidth={1.75} />
              </button>
              <button
                type="button"
                className="habit-week-label"
                disabled={weekStart === thisWeek}
                onClick={() => setWeekStart(thisWeek)}
                aria-label={weekStart === thisWeek ? 'This week' : 'Back to this week'}
              >
                {weekLabel(weekStart, todayYMD)}
              </button>
              <button
                type="button"
                className="habit-icon-btn"
                aria-label="Next week"
                disabled={weekStart >= thisWeek}
                onClick={() => setWeekStart((w) => shiftYMD(w, 7))}
              >
                <ChevronRight size={16} strokeWidth={1.75} />
              </button>
            </div>
          )}
          {!adding && (
            <button type="button" className="injury-btn injury-action-btn" onClick={() => setAdding(true)}>
              <Plus size={14} strokeWidth={2} aria-hidden="true" />
              Add habit
            </button>
          )}
        </div>
      </div>

      {loading ? (
        <p className="injury-log-empty">Loading…</p>
      ) : (
        <div className="habit-grid">
          {active.map((habit) =>
            editingId === habit.id ? (
              <HabitForm
                key={habit.id}
                initial={habit}
                submitLabel="Save"
                pending={update.isPending}
                onCancel={() => setEditingId(null)}
                onSubmit={(next) => {
                  update.mutate({ id: habit.id, patch: { ...next, note: next.note ?? null } })
                  setEditingId(null)
                }}
              />
            ) : (
              <HabitCard
                key={habit.id}
                habit={habit}
                days={daysByHabit.get(habit.id)}
                weekStart={weekStart}
                todayYMD={todayYMD}
                onToggle={(dateYMD, done) => check.mutate({ itemId: habit.id, dateYMD, done })}
                onEdit={() => setEditingId(habit.id)}
                onArchive={() => update.mutate({ id: habit.id, patch: { active: false } })}
              />
            )
          )}
          {adding && (
            <HabitForm
              submitLabel="Add habit"
              pending={add.isPending}
              onCancel={() => setAdding(false)}
              onSubmit={(habit) => {
                add.mutate(habit)
                setAdding(false)
              }}
            />
          )}
          {active.length === 0 && !adding && (
            <div className="habit-card habit-card--empty">
              <p className="habit-empty-text">
                Routines you want to keep up, like a morning mobility video or stretching. Tick each
                day here, or tell the chat when you&rsquo;ve done one.
              </p>
            </div>
          )}
        </div>
      )}
    </section>
  )
}

// ── archived habits (History) ─────────────────────────────────────────────────

export function ArchivedHabits({ todayYMD }: { todayYMD: string }): ReactElement | null {
  const { habits, checks } = useHabitData(todayYMD)
  const { update, remove } = useHabitMutations()
  const [confirmId, setConfirmId] = useState<string | null>(null)
  const archived = habits.filter((habit) => !habit.active)
  const daysByHabit = useMemo(() => doneDaysByHabit(checks), [checks])

  if (archived.length === 0) return null

  return (
    <section className="injury-section">
      <div className="injury-section-head">
        <span className="injury-section-eyebrow">Routines</span>
        <h2 className="injury-section-title">Archived habits</h2>
      </div>
      <ul className="habit-archived-list">
        {archived.map((habit) => (
          <li key={habit.id} className="habit-archived-row">
            <span className="habit-archived-name">{habit.name}</span>
            <span className="habit-archived-meta tabular-nums">
              {daysByHabit.get(habit.id)?.size ?? 0} days logged in the last year
            </span>
            <span className="habit-archived-actions">
              <button
                type="button"
                className="injury-btn"
                onClick={() => update.mutate({ id: habit.id, patch: { active: true } })}
              >
                Restore
              </button>
              {confirmId === habit.id ? (
                <>
                  <button
                    type="button"
                    className="injury-btn habit-btn--danger"
                    onClick={() => {
                      remove.mutate(habit.id)
                      setConfirmId(null)
                    }}
                  >
                    Delete for good
                  </button>
                  <button type="button" className="injury-btn" onClick={() => setConfirmId(null)}>
                    Keep
                  </button>
                </>
              ) : (
                <button type="button" className="injury-btn" onClick={() => setConfirmId(habit.id)}>
                  Delete
                </button>
              )}
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}
