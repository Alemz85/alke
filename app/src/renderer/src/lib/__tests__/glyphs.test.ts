import { describe, expect, it } from 'vitest'
import type { Exercise } from '@shared/types'
import { DRAWN_MUSCLES, muscleFrame, muscleGlyph, pickView } from '../glyphs/muscleMap'
import { POSE_IDS, POSES, poseGlyph } from '../glyphs/poses'
import {
  STRETCHES,
  buildExerciseIndex,
  findExerciseByName,
  normalizeMovementName,
  resolveGlyph,
  stretchPoseFor
} from '../glyphs/resolve'

function exercise(name: string, primary: string[], extra: Partial<Exercise> = {}): Exercise {
  return {
    id: `id-${name}`,
    name,
    aliases: [],
    body_part: null,
    primary_muscles: primary,
    secondary_muscles: [],
    equipment: null,
    mechanics: null,
    movement_pattern: null,
    source: 'catalog',
    created_at: null,
    ...extra
  }
}

// The exercises catalog's muscle vocabulary (CHECK constraint, migration
// 20260816120000_rotator_cuff_serratus_muscles.sql).
const MUSCLES = [
  'chest', 'lats', 'upper back', 'traps', 'lower back', 'front delts', 'side delts', 'rear delts',
  'rotator cuff', 'serratus', 'biceps', 'triceps', 'forearms', 'quadriceps', 'hamstrings', 'glutes',
  'calves', 'tibialis', 'adductors', 'abductors', 'hip flexors', 'abs', 'obliques'
]

describe('normalizeMovementName', () => {
  // The same cases are asserted for injuries.py's normalize_movement_name in
  // chatctx/tests/test_injuries.py: the agent and the app must agree.
  it.each([
    ["Child's Pose", 'child pose'],
    ['Doorway stretch (left arm)', 'doorway stretch left arm'],
    ['90/90 switches', '90 90 switche'],
    ['Pigeon pose hold', 'pigeon pose'],
    ['Hip circles', 'hip circle'],
    ['Triceps Press', 'tricep press'],
    ['Thread the needle', 'thread needle'],
    ['Tibialis raises', 'tibialis raise']
  ])('%s → %s', (input, expected) => {
    expect(normalizeMovementName(input)).toBe(expected)
  })
})

describe('stretch catalog', () => {
  it('has a drawn pose for every entry, and every pose is used', () => {
    const used = new Set(STRETCHES.map((s) => s.pose))
    for (const entry of STRETCHES) expect(POSE_IDS, entry.name).toContain(entry.pose)
    for (const id of POSE_IDS) expect(used, id).toContain(id)
  })

  it('never gives one normalized name to two different poses', () => {
    const owner = new Map<string, string>()
    for (const entry of STRETCHES) {
      for (const label of [entry.name, ...entry.aliases]) {
        const key = normalizeMovementName(label)
        const prior = owner.get(key)
        if (prior) expect(prior, `"${label}"`).toBe(entry.pose)
        owner.set(key, entry.pose)
      }
    }
  })

  it('targets only catalog muscles', () => {
    for (const entry of STRETCHES) {
      expect(['stretch', 'mobility']).toContain(entry.kind)
      for (const m of entry.targets) expect(MUSCLES, entry.name).toContain(m)
    }
  })

  // Same cases as chatctx/tests/test_injuries.py (stretch_entry_for).
  it.each([
    ['Psoas lunge', 'hipFlexor'],
    ['BENT-KNEE calf stretch', 'wallCalfBent'],
    ['Calf stretch at the wall, bent knee', 'wallCalfBent'],
    ['Straight-knee calf stretch on the wall', 'wallCalf'],
    ['Downward dog with a calf stretch', 'downDog'],
    ['Seated 90/90 hip stretch', 'ninetyNinety'],
    ['Frog stretch, wide knees', 'frog']
  ])('matches %s to %s', (name, pose) => {
    expect(stretchPoseFor(name)).toBe(pose)
  })

  it('keeps a one-word alias from claiming an exercise', () => {
    expect(stretchPoseFor('Frog jumps')).toBeNull()
    expect(stretchPoseFor('Ankle mobility work')).toBe('ankleCircles')
  })

  it('gives an unknown stretch the generic figure, and a non-stretch nothing', () => {
    expect(stretchPoseFor('Evening stretching routine')).toBe('overheadReach')
    expect(stretchPoseFor('Scorpion stretch')).toBe('overheadReach')
    expect(stretchPoseFor('Bench Press')).toBeNull()
    expect(stretchPoseFor('')).toBeNull()
  })
})

describe('poseGlyph', () => {
  it('draws every pose inside the 24 box', () => {
    for (const id of POSE_IDS) {
      const spec = poseGlyph(id)
      expect(spec.viewBox).toBe('0 0 24 24')
      const head = spec.nodes.find((n) => n.tag === 'circle')
      expect(head, id).toBeDefined()
      const cx = Number(head!.attrs.cx)
      const cy = Number(head!.attrs.cy)
      const r = Number(head!.attrs.r)
      expect(cx - r, id).toBeGreaterThanOrEqual(0)
      expect(cx + r, id).toBeLessThanOrEqual(24)
      expect(cy - r, id).toBeGreaterThanOrEqual(0)
      expect(cy + r, id).toBeLessThanOrEqual(24)
    }
  })

  it('keeps every joint inside the box', () => {
    for (const [id, pose] of Object.entries(POSES)) {
      const limbs = [...('far' in pose ? pose.far : []), ...('near' in pose ? pose.near : []), pose.torso]
      for (const limb of limbs) {
        const points = 'curve' in limb ? limb.curve : limb
        for (const [x, y] of points) {
          expect(x, id).toBeGreaterThanOrEqual(0.5)
          expect(x, id).toBeLessThanOrEqual(23.5)
          expect(y, id).toBeGreaterThanOrEqual(0.5)
          expect(y, id).toBeLessThanOrEqual(23.5)
        }
      }
    }
  })
})

describe('muscle map', () => {
  it('draws every catalog muscle', () => {
    for (const m of MUSCLES) expect(DRAWN_MUSCLES, m).toContain(m)
  })

  it('turns to the back for back muscles, the first muscle breaking a tie', () => {
    expect(pickView(['chest'])).toBe('front')
    expect(pickView(['lats'])).toBe('back')
    expect(pickView(['hamstrings', 'glutes', 'lower back'])).toBe('back')
    expect(pickView(['quadriceps', 'glutes'])).toBe('front')
    expect(pickView(['glutes', 'quadriceps'])).toBe('back')
    expect(pickView(['abductors', 'glutes'])).toBe('back')
    expect(pickView([])).toBe('front')
  })

  it('crops close on one region and wide on a whole-body move', () => {
    const calves = muscleFrame(['calves'], 'back')
    expect(calves.s).toBe(64)
    expect(calves.y).toBeGreaterThan(120)
    expect(muscleFrame(['quadriceps', 'chest'], 'front').s).toBe(140)
    expect(muscleFrame([], 'front').s).toBe(196)
  })

  it('stays centred on the midline, lighting both arms for an arm exercise', () => {
    const frame = muscleFrame(['biceps'], 'front')
    expect(frame.x + frame.s / 2).toBe(50)
  })

  it('lights primary and secondary muscles in separate layers', () => {
    const spec = muscleGlyph({ primary: ['chest'], secondary: ['triceps'] })
    const classes = spec.nodes.map((n) => n.attrs.className)
    expect(classes).toEqual(['glyph-body', 'glyph-lit glyph-lit--secondary', 'glyph-lit'])
  })
})

describe('resolveGlyph', () => {
  const index = buildExerciseIndex([
    exercise('Standing Calf Raise', ['calves']),
    exercise('Romanian Deadlift', ['hamstrings', 'glutes'], { aliases: ['rdl'] }),
    exercise('Wall Sit', ['quadriceps'], { source: 'user' }),
    exercise('Toe Walk', ['calves'], { source: 'user' }),
    exercise('Evening Stretching Routine', ['hamstrings', 'glutes'], { source: 'user' })
  ])

  it('finds the exercise a routine step means', () => {
    expect(findExerciseByName('Slow Romanian deadlift', index)?.name).toBe('Romanian Deadlift')
    expect(findExerciseByName('Weighted calf raise', index)?.name).toBe('Standing Calf Raise')
    expect(findExerciseByName('Paused wall sit', index)?.name).toBe('Wall Sit')
    expect(findExerciseByName('Toe walks', index)?.name).toBe('Toe Walk')
    expect(findExerciseByName('RDL', index)?.name).toBe('Romanian Deadlift')
    expect(findExerciseByName('Cable fly', index)).toBeNull()
  })

  it('prefers a stretch figure, then the linked exercise, then a name match', () => {
    expect(resolveGlyph('Couch stretch', { index })).toEqual({ kind: 'pose', pose: 'couch' })
    const routine = index.byKey.get('evening stretching')!
    expect(resolveGlyph(routine.name, { exerciseId: routine.id, index })).toEqual({ kind: 'pose', pose: 'overheadReach' })
    expect(resolveGlyph('My calf block', { exerciseId: 'id-Standing Calf Raise', index })).toEqual({
      kind: 'muscles',
      primary: ['calves'],
      secondary: []
    })
    expect(resolveGlyph('Toe walks', { index })).toMatchObject({ kind: 'muscles', primary: ['calves'] })
    expect(resolveGlyph('Something new', { index })).toBeNull()
    expect(resolveGlyph('Toe walks')).toBeNull()
  })
})
