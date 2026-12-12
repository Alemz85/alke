import { describe, expect, it } from 'vitest'
import type { RecoveryPlanItem } from '@shared/types'
import {
  doneDaysByFamily,
  habitFamilies,
  habitVersionState,
  mondayOf,
  unlockProgress,
  weeksAtMinimum
} from '@shared/habitVersions'
import { monthCells, monthStats, yearStats } from '../habits'

function habit(overrides: Partial<RecoveryPlanItem> & { id: string }): RecoveryPlanItem {
  return {
    injury_id: null,
    name: 'Morning mobility',
    kind: 'habit',
    weekly_target: 4,
    green_min: null,
    yellow_min: null,
    start_week: 1,
    phases: null,
    target_sets: null,
    target_reps: null,
    steps: null,
    note: null,
    active: true,
    exercise_id: null,
    created_at: '2026-06-01T08:00:00Z',
    updated_at: null,
    ...overrides
  }
}

const V1 = habit({ id: 'v1', family_id: 'v1', version: 1 })
const V2 = habit({
  id: 'v2',
  family_id: 'v1',
  version: 2,
  active: false,
  unlock_rule: { weeks: 2, min_per_week: 3 }
})

describe('habit versions', () => {
  it('reads an old habit with no version fields as its own current v1', () => {
    const legacy = habit({ id: 'old' })
    expect(habitVersionState(legacy, [legacy])).toBe('current')
    expect([...habitFamilies([legacy]).keys()]).toEqual(['old'])
  })

  it('marks the never-run later version as upcoming, and retires on promotion', () => {
    expect(habitVersionState(V1, [V1, V2])).toBe('current')
    expect(habitVersionState(V2, [V1, V2])).toBe('upcoming')
    const promoted = [{ ...V1, active: false }, { ...V2, active: true, started_on: '2026-07-20' }]
    expect(habitVersionState(promoted[0], promoted)).toBe('retired')
    expect(habitVersionState(promoted[1], promoted)).toBe('current')
  })

  it('sums ticks across the family', () => {
    const days = doneDaysByFamily(
      [
        { item_id: 'v1', done_date: '2026-07-01' },
        { item_id: 'v2', done_date: '2026-07-02' }
      ],
      [V1, V2]
    )
    expect([...(days.get('v1') ?? [])].sort()).toEqual(['2026-07-01', '2026-07-02'])
  })

  it('counts finished weeks in a row at the minimum, plus a reached current week', () => {
    // Wed 15 Jul 2026; weeks of 6 Jul and 29 Jun have three days each.
    const days = new Set(['2026-07-06', '2026-07-07', '2026-07-08', '2026-06-29', '2026-06-30', '2026-07-01'])
    expect(mondayOf('2026-07-15')).toBe('2026-07-13')
    expect(weeksAtMinimum(days, 3, '2026-07-15')).toBe(2)
    expect(unlockProgress({ weeks: 4, min_per_week: 3 }, days, '2026-07-15')).toEqual({
      done: 2,
      needed: 4,
      eligible: false
    })
    expect(unlockProgress({ weeks: 2, min_per_week: 3 }, days, '2026-07-15')?.eligible).toBe(true)
    expect(unlockProgress(null, days, '2026-07-15')).toBeNull()
  })
})

describe('habit detail figures', () => {
  it('lays a month out Monday first', () => {
    const cells = monthCells(2026, 12) // 1 Dec 2026 is a Tuesday
    expect(cells[0]).toBeNull()
    expect(cells[1]).toBe('2026-12-01')
    expect(cells.length % 7).toBe(0)
  })

  it('reports the month so far', () => {
    // Fri 11 Dec 2026: 11 days elapsed, 4 ticked.
    const days = new Set(['2026-12-01', '2026-12-02', '2026-12-08', '2026-12-10', '2026-11-30'])
    const stats = monthStats(days, 2026, 12, '2026-12-11', 3)
    expect(stats.done).toBe(4)
    expect(stats.elapsed).toBe(11)
    expect(stats.perWeek).toBeCloseTo((4 / 11) * 7)
    // Weeks starting in December: 7 Dec (this week, 2 so far, not reached → skipped).
    expect(stats).toMatchObject({ weeksAtTarget: 0, weeksCounted: 0 })
  })

  it('reports an average over finished weeks since the habit began', () => {
    const days = new Set(['2026-11-30', '2026-12-01', '2026-12-02', '2026-11-24'])
    const stats = yearStats(days, '2026-12-09', 3, '2026-11-23')
    expect(stats.weeks).toBe(2) // weeks of 23 Nov and 30 Nov
    expect(stats.perWeek).toBeCloseTo(2)
    expect(stats.atTargetShare).toBeCloseTo(0.5)
    expect(stats.total).toBe(4)
  })
})
