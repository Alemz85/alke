import { describe, expect, it } from 'vitest'
import type { PlanItemCheck } from '@shared/types'
import {
  countInWeek,
  doneDaysByHabit,
  habitFormError,
  isOptimisticHabit,
  linkHost,
  makeOptimisticHabit,
  splitNoteLink,
  targetStreakWeeks,
  weekDays,
  weekLabel
} from '../habits'

function checks(itemId: string, days: string[]): PlanItemCheck[] {
  return days.map((done_date, i) => ({ id: i + 1, item_id: itemId, done_date, source: 'user' }))
}

describe('habit weeks', () => {
  it('lists Monday to Sunday', () => {
    expect(weekDays('2026-11-30')).toEqual([
      '2026-11-30',
      '2026-12-01',
      '2026-12-02',
      '2026-12-03',
      '2026-12-04',
      '2026-12-05',
      '2026-12-06'
    ])
  })

  it('counts only the days inside the week', () => {
    const days = doneDaysByHabit(checks('h', ['2026-11-29', '2026-11-30', '2026-12-02', '2026-12-07']))
    expect(countInWeek(days.get('h'), '2026-11-30')).toBe(2)
    expect(countInWeek(undefined, '2026-11-30')).toBe(0)
  })

  it('keys checks by habit and trims timestamps to the day', () => {
    const days = doneDaysByHabit([
      ...checks('a', ['2026-12-01T00:00:00+00:00']),
      ...checks('b', ['2026-12-02'])
    ])
    expect([...(days.get('a') ?? [])]).toEqual(['2026-12-01'])
    expect([...(days.get('b') ?? [])]).toEqual(['2026-12-02'])
  })

  it('labels this week, last week and older weeks', () => {
    expect(weekLabel('2026-11-30', '2026-12-06')).toBe('This week')
    expect(weekLabel('2026-11-23', '2026-12-06')).toBe('Last week')
    expect(weekLabel('2026-11-16', '2026-12-06')).toBe('16 Nov – 22 Nov')
  })
})

describe('targetStreakWeeks', () => {
  // Today is Wednesday 2 Dec; target 2 days a week.
  const today = '2026-12-02'
  const done = (list: string[]) => doneDaysByHabit(checks('h', list)).get('h')

  it('counts finished weeks at target and does not let the current week break it', () => {
    const days = done(['2026-11-16', '2026-11-17', '2026-11-23', '2026-11-25'])
    expect(targetStreakWeeks(days, 2, today)).toBe(2)
  })

  it('adds the current week once it reaches the target', () => {
    const days = done(['2026-11-23', '2026-11-25', '2026-11-30', '2026-12-01'])
    expect(targetStreakWeeks(days, 2, today)).toBe(2)
  })

  it('stops at the first short week', () => {
    const days = done(['2026-11-09', '2026-11-10', '2026-11-16', '2026-11-23', '2026-11-25'])
    expect(targetStreakWeeks(days, 2, today)).toBe(1)
  })

  it('is zero without a target or days', () => {
    expect(targetStreakWeeks(undefined, 2, today)).toBe(0)
    expect(targetStreakWeeks(done(['2026-11-23']), null, today)).toBe(0)
  })
})

describe('habit notes', () => {
  it('splits a link out of the note text', () => {
    expect(splitNoteLink('12 min https://www.youtube.com/watch?v=abc morning')).toEqual({
      text: '12 min morning',
      url: 'https://www.youtube.com/watch?v=abc'
    })
    expect(splitNoteLink('Hold each stretch 30 s')).toEqual({ text: 'Hold each stretch 30 s', url: null })
    expect(splitNoteLink(null)).toEqual({ text: '', url: null })
  })

  it('shows a link by its host', () => {
    expect(linkHost('https://www.youtube.com/watch?v=abc')).toBe('youtube.com')
    expect(linkHost('not a url')).toBe('not a url')
  })
})

describe('habit form and optimistic rows', () => {
  it('validates the name and the days a week', () => {
    expect(habitFormError('  ', 5)).toMatch(/name/)
    expect(habitFormError('Stretching', 0)).toMatch(/1 to 7/)
    expect(habitFormError('Stretching', 8)).toMatch(/1 to 7/)
    expect(habitFormError('Stretching', 3)).toBeNull()
  })

  it('builds a standalone optimistic habit that cannot be ticked yet', () => {
    const habit = makeOptimisticHabit(
      { name: ' Stretching ', weekly_target: 3, note: '  ' },
      'optimistic:1',
      '2026-12-06T08:00:00.000Z'
    )
    expect(habit).toMatchObject({
      injury_id: null,
      kind: 'habit',
      name: 'Stretching',
      weekly_target: 3,
      note: null,
      active: true
    })
    expect(isOptimisticHabit(habit)).toBe(true)
    expect(isOptimisticHabit({ id: '3f0c2a52-8f0e-4a8f-9c55-0d2f3b1a7e11' })).toBe(false)
  })
})
