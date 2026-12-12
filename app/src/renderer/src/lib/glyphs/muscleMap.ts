// Exercise glyph: a body with the worked muscles lit, cropped to where they are.
//
// Figure space: x 0–100 (midline 50), y 0–200. Each muscle is drawn for the
// viewer's left half and mirrored. The untargeted body is one dim silhouette
// (a thick stroke closes the small gaps between shapes); primary muscles are
// lit in the accent, secondary ones in a fainter accent. The view (front or
// back) follows the primary muscles, and the crop is the smallest square from
// a fixed set of sizes that holds them, so icons of one region look alike.
//
// Muscle names are the exercises catalog vocabulary (see the CHECK constraint
// in supabase/migrations/20260816120000_rotator_cuff_serratus_muscles.sql).

import type { GlyphNode, GlyphSpec } from './types'

const HEAD = 'M50 6.5 C54.6 6.5 58.2 10.8 58.2 16.5 C58.2 22.2 54.6 26.5 50 26.5 C45.4 26.5 41.8 22.2 41.8 16.5 C41.8 10.8 45.4 6.5 50 6.5 Z'
const NECK = 'M45.5 25 L54.5 25 L55.5 33 L44.5 33 Z'

// Never a muscle: drawn as body in both views (left half, mirrored).
const HAND = 'M18.2 111.7 C20 111.7 21.3 113.8 21.3 116.5 C21.3 119.2 20 121.3 18.2 121.3 C16.4 121.3 15.1 119.2 15.1 116.5 C15.1 113.8 16.4 111.7 18.2 111.7 Z'
const KNEE = 'M41.5 147.1 C43.5 147.1 45.1 148.5 45.1 150.2 C45.1 151.9 43.5 153.3 41.5 153.3 C39.5 153.3 37.9 151.9 37.9 150.2 C37.9 148.5 39.5 147.1 41.5 147.1 Z'
const FOOT = 'M38.6 186.5 L44.6 186.5 L46.2 193 C43.5 194.8 39.3 194.8 37.2 193 Z'
const BASE = [HAND, KNEE, FOOT]

// Shared geometry where the front and back views overlap.
const DELT_INNER = 'M37.5 36.6 C33.5 36.2 30.4 37.8 28.8 40.6 L31.2 51.8 C33 47 35.4 42.4 37.8 39.6 Z'
const DELT_OUTER = 'M27.7 39.8 C24.9 41.6 23.4 45.2 23.4 49.8 L24.4 55.2 C26.4 54.2 28.6 53 30.3 52 L27.9 41 Z'
const UPPER_ARM = 'M30.8 55.2 C31.2 62 30.1 70.4 28.2 78 L22.6 78 C21.6 70.4 22.4 62.4 24.9 56.4 Z'
const ARM_SLIVER = 'M24 57.4 C22 62.6 21 70.2 21.4 77.6 L19.8 77 C19.3 70 20.2 62.6 22.6 57 Z'
const FOREARM = 'M28 81.2 C28.4 88.6 26 99 22 110.2 L16.6 110.2 C15.8 100.2 17 90.2 20.6 81.2 Z'

type MuscleShapes = Record<string, readonly string[]>

const FRONT: MuscleShapes = {
  traps: ['M44 30.5 C40.5 33.2 36 35 31.6 35.6 L43.8 35.8 Z'],
  'front delts': [DELT_INNER],
  'side delts': [DELT_OUTER],
  chest: ['M39 37.6 L48.8 38.6 L48.8 55 C44.8 57.2 39.2 56.6 34.8 53.4 C33.7 51.4 33.2 49.2 33.3 47.2 C34.3 43.4 36.4 40.2 39 37.6 Z'],
  serratus: ['M33.4 53.6 C34.8 55.6 37.2 57 40 57.6 L35 62 C34 59.4 33.4 56.6 33.4 53.6 Z'],
  biceps: [UPPER_ARM],
  triceps: [ARM_SLIVER],
  forearms: [FOREARM],
  abs: [
    'M42.8 58.6 L48.6 58.6 L48.6 65.6 L42.8 65.6 Z',
    'M42.8 68.2 L48.6 68.2 L48.6 75.6 L42.8 75.6 Z',
    'M42.9 78.2 L48.6 78.2 L48.6 86.4 L43.2 86.4 Z',
    'M43.4 89 L48.6 89 L48.6 98.4 C46.2 97.6 44.4 94.4 43.4 89 Z'
  ],
  obliques: ['M40.6 59.4 C38 60 36.2 61.2 35.4 63 C35.6 72 36 80 37.4 87.6 C38.8 89.4 39.8 90 40.8 90.2 Z'],
  'hip flexors': ['M37 92 C40.2 93.4 43.6 96.8 46.4 101 L44.6 103.2 C42 100 39.2 97.4 36.2 95.6 Z'],
  abductors: ['M34.6 94.6 C33.4 98.6 33 103.8 33.4 109.6 L35.2 104 C35.4 100.6 35.5 97.6 36 95.6 Z'],
  quadriceps: ['M35.8 101.4 C37.4 99.6 39.6 100 41.2 101.6 C45 108 47 118 47 128 C47 136 46.2 141.6 44.8 146 L38.4 146 C36.4 138 35 126 34.6 116 C34.4 110 34.8 104.6 35.8 101.4 Z'],
  adductors: ['M46.4 105.6 C47.8 107 48.8 108.6 48.8 111.4 L48.4 127.4 C47.8 122.2 46.8 113.6 44.4 107.4 Z'],
  tibialis: ['M38.2 154.4 C37.2 162 38 174 39.6 184.2 L44 184.2 C44.6 178 44.8 168 44.6 160 C44.4 157.6 44.2 155.6 43.6 154.4 Z'],
  calves: ['M45.4 155.2 C47.6 160 48 166 47 172 L45.4 172 C45.8 166 45.8 160.4 45 156 Z']
}

const BACK: MuscleShapes = {
  traps: ['M48.8 25.4 L48.8 62 C47.6 57.6 46.4 52 45 47.6 C42.6 43.8 38 40.2 30.4 37.4 C35.6 35.6 41.2 32.4 44.4 28.4 Z'],
  'rear delts': [DELT_INNER],
  'side delts': [DELT_OUTER],
  'rotator cuff': ['M36.8 45 C39.6 46.4 42 48.2 43.4 50.4 C41.6 54 40 57.4 38.6 60.2 C36.6 60.4 35.4 59.6 34.8 58.4 C34 54 34.6 49.4 36.8 45 Z'],
  'upper back': ['M44.8 49.6 C46.2 53.4 47.2 57.4 47.6 61.6 C44.6 62.6 41.6 62.2 39.6 60.8 C40.8 56.6 42.4 52.8 44.8 49.6 Z'],
  lats: ['M33.6 62.4 C37.6 64.4 42.8 63.6 46.8 61.4 C46.4 66.6 45.6 72 45 77.6 C44.4 82 42.4 86.6 39.6 89.8 C37.2 83 35.2 74.4 33.6 66.4 Z'],
  'lower back': ['M47 68 L48.8 68 L48.8 95.2 L44.4 95.2 C44 90 43.8 84.4 44.8 79 C45.6 75 46.4 71.2 47 68 Z'],
  // glute medius, on the outer hip above the glutes
  abductors: ['M34.4 92.2 C37.4 89.8 41.4 89.6 44 91.4 L44 95.8 C41 95.4 38 95.8 35.4 97 C34.6 95.6 34.3 94 34.4 92.2 Z'],
  glutes: ['M48.8 98 C48.8 106.4 48.4 112 47 116 C42 118.2 37.2 117.4 34.6 113.4 C33.6 107.4 34.6 101.4 37 98 C41 96.6 45 96.8 48.8 98 Z'],
  hamstrings: ['M35 119.6 C38.6 121.4 43 121.4 47 119.6 C47.4 128.4 46.4 138.2 45 146.6 L38.6 146.6 C36.6 138 35 128.4 35 119.6 Z'],
  triceps: [UPPER_ARM],
  biceps: [ARM_SLIVER],
  forearms: [FOREARM],
  calves: ['M38.6 153.4 C36.2 160 36.6 168 39.2 174 C40.6 176 43 176 44.4 174 C47 168 47.4 160 45 153.4 Z'],
  obliques: ['M33.4 67 C34.8 75 36.6 83 38.8 90.6 C37.4 91.4 36.4 91.6 35.6 91.2 C34.4 83.6 33.6 75 33.4 67 Z']
}
// Lower shin from behind, below the calf: body, not a muscle.
const BACK_SHIN = 'M39.6 176.6 L44 176.6 L43.6 185.6 L40 185.6 Z'

// Muscles that only exist on one side of the figure's own midline vote for
// a view; the rest (side delts, forearms, obliques, abductors) are visible
// either way.
const FRONT_VOTE = new Set(['chest', 'abs', 'hip flexors', 'adductors', 'quadriceps', 'front delts', 'biceps', 'serratus', 'tibialis'])
const BACK_VOTE = new Set(['upper back', 'lats', 'lower back', 'glutes', 'hamstrings', 'rear delts', 'triceps', 'calves', 'traps', 'rotator cuff'])

// Crop sizes in figure units, smallest first. 196 is the whole body.
const FRAME_SIZES = [64, 80, 100, 140, 196]
const FRAME_PAD = 8
const WHOLE_BODY = { x: -48, y: 2, s: 196 }

export type BodyView = 'front' | 'back'

/** The side with more of the primary muscles; on a tie, the side of the first
 *  one that picks a side (the catalog lists the main muscle first). */
export function pickView(primary: readonly string[]): BodyView {
  let front = 0
  let back = 0
  let first: BodyView | null = null
  for (const m of primary) {
    if (FRONT_VOTE.has(m)) {
      front++
      first ??= 'front'
    } else if (BACK_VOTE.has(m)) {
      back++
      first ??= 'back'
    }
  }
  if (front !== back) return back > front ? 'back' : 'front'
  return first ?? 'front'
}

interface Box { x0: number; y0: number; x1: number; y1: number }

/** Bounding box of path data: every number pair is a point (all these paths
 *  use absolute M/L/C/Z only, so that holds). */
function boxOf(paths: readonly string[]): Box {
  const box = { x0: Infinity, y0: Infinity, x1: -Infinity, y1: -Infinity }
  for (const d of paths) {
    const nums = (d.match(/-?\d+(\.\d+)?/g) ?? []).map(Number)
    for (let i = 0; i + 1 < nums.length; i += 2) {
      box.x0 = Math.min(box.x0, nums[i])
      box.x1 = Math.max(box.x1, nums[i])
      box.y0 = Math.min(box.y0, nums[i + 1])
      box.y1 = Math.max(box.y1, nums[i + 1])
    }
  }
  return box
}

export interface MuscleFrame { x: number; y: number; s: number }

/** The square crop (figure units) that holds every primary muscle shown in this
 *  view, mirrored to both sides so the icon stays symmetric. */
export function muscleFrame(primary: readonly string[], view: BodyView): MuscleFrame {
  const shapes = view === 'back' ? BACK : FRONT
  const shown = primary.filter((m) => shapes[m])
  if (shown.length === 0) return WHOLE_BODY
  const box = boxOf(shown.flatMap((m) => shapes[m]))
  box.x1 = Math.max(box.x1, 100 - box.x0)
  box.x0 = Math.min(box.x0, 100 - box.x1)
  const need = Math.max(box.x1 - box.x0, box.y1 - box.y0) + FRAME_PAD * 2
  const s = FRAME_SIZES.find((size) => size >= need)
  if (s == null) return WHOLE_BODY
  const y = Math.max(1, Math.min((box.y0 + box.y1) / 2 - s / 2, 197 - s))
  return { x: 50 - s / 2, y, s }
}

const path = (d: string): GlyphNode => ({ tag: 'path', attrs: { d } })

/** Left-half shapes plus their mirror image. */
function bothSides(paths: readonly string[]): GlyphNode[] {
  const nodes = paths.map(path)
  return [...nodes, { tag: 'g', attrs: { transform: 'matrix(-1 0 0 1 100 0)' }, children: paths.map(path) }]
}

export interface MuscleGlyphInput {
  primary: readonly string[]
  secondary?: readonly string[]
}

export function muscleGlyph({ primary, secondary = [] }: MuscleGlyphInput): GlyphSpec {
  const view = pickView(primary)
  const shapes = view === 'back' ? BACK : FRONT
  const frame = muscleFrame(primary, view)
  const lit = new Set(primary)
  const faint = new Set(secondary.filter((m) => !lit.has(m)))
  const all = Object.values(shapes).flat()
  const base = view === 'back' ? [...BASE, BACK_SHIN] : BASE
  // Rounding stroke for lit shapes, in figure units: thin enough to keep the
  // gaps between muscles, so the zoom does not blur neighbours together.
  const round = Math.max(0.6, frame.s / 110)
  const lift = (names: Set<string>): string[] => Object.entries(shapes).filter(([m]) => names.has(m)).flatMap(([, d]) => d)

  const nodes: GlyphNode[] = [
    {
      tag: 'g',
      attrs: { className: 'glyph-body', strokeWidth: 3.4, strokeLinejoin: 'round' },
      children: [path(HEAD), path(NECK), ...bothSides([...base, ...all])]
    }
  ]
  if (faint.size > 0) {
    nodes.push({ tag: 'g', attrs: { className: 'glyph-lit glyph-lit--secondary', strokeWidth: round, strokeLinejoin: 'round' }, children: bothSides(lift(faint)) })
  }
  if (lit.size > 0) {
    nodes.push({ tag: 'g', attrs: { className: 'glyph-lit', strokeWidth: round, strokeLinejoin: 'round' }, children: bothSides(lift(lit)) })
  }
  return { viewBox: `${frame.x} ${frame.y} ${frame.s} ${frame.s}`, nodes }
}

/** Every muscle name the map can draw, in either view. */
export const DRAWN_MUSCLES: ReadonlySet<string> = new Set([...Object.keys(FRONT), ...Object.keys(BACK)])
