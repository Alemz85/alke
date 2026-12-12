// Which glyph a row gets, from its name and (when it has one) its catalog
// exercise.
//
// 1. A name in the stretch catalog (chatctx/stretches.json, names and aliases)
//    gets that stretch's figure: an exact match, or else the catalog label
//    whose words the name all contains ("Calf stretch at the wall, bent knee"
//    holds every word of "Wall calf stretch (bent knee)"). The chat agent
//    names stretch steps from the same file, so what it prescribes is drawn.
// 2. Any other name that says it is a stretch or mobility work gets the
//    generic stretch figure.
// 3. A catalog exercise gets its muscles lit: the linked exercise, or for a
//    routine step (which has no link) an exercise found by name.
// 4. Otherwise no glyph; callers keep an empty slot so names stay aligned.

import catalog from '@chatctx/stretches.json'
import type { Exercise } from '@shared/types'
import { POSES, type PoseId } from './poses'

export type GlyphTarget =
  | { kind: 'pose'; pose: PoseId }
  | { kind: 'muscles'; primary: string[]; secondary: string[] }

export interface StretchEntry {
  name: string
  pose: string
  kind: 'stretch' | 'mobility'
  targets: string[]
  aliases: string[]
}

export const STRETCHES = catalog.stretches as StretchEntry[]

// Words that never change which movement a name means. Mirrored in
// chatctx/injuries.py (normalize_movement_name) — keep the two in step.
const FILLER = new Set(['hold', 'timed', 'routine', 'drill', 'exercise', 'the', 'a', 'an'])

/** "Child's Pose (hold)" → "childs pose"; "90/90 switches" → "90 90 switche".
 *  Lowercase, accents and apostrophes dropped, punctuation to spaces, filler
 *  words out, and each word loses a plural s (not in -ss, -us, -is: "press",
 *  "lotus", "tibialis"), so "triceps" and "tricep" or "heel walks" and
 *  "heel walk" meet. */
export function normalizeMovementName(name: string): string {
  return name
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .replace(/['’]/g, '')
    .replace(/[^a-z0-9]+/g, ' ')
    .split(' ')
    .filter((w) => w && !FILLER.has(w))
    .map((w) => (w.length > 3 && /[^sui]s$/.test(w) ? w.slice(0, -1) : w))
    .join(' ')
}

interface StretchLabel { key: string; words: string[]; pose: PoseId }

/** Every catalog name and alias, normalized, in catalog order. */
const STRETCH_LABELS: readonly StretchLabel[] = STRETCHES.flatMap((entry) =>
  entry.pose in POSES
    ? [entry.name, ...entry.aliases].map((label) => {
        const key = normalizeMovementName(label)
        return { key, words: [...new Set(key.split(' '))], pose: entry.pose as PoseId }
      })
    : []
)
const STRETCH_BY_KEY: ReadonlyMap<string, PoseId> = new Map(STRETCH_LABELS.map((l) => [l.key, l.pose]))

const STRETCH_WORDS = /\b(stretch|stretching|mobility|yoga|pose)\b/

/** The figure for a stretch or mobility name: exact catalog match, else the
 *  label whose words the name all contains (most words wins, then the one
 *  starting earliest in the name), else the generic figure if the name says
 *  stretch or mobility, else null. A one-word label ("frog") only counts
 *  inside such a name, so "Frog jumps" stays an exercise. Mirrored by
 *  stretch_entry_for in chatctx/injuries.py. */
export function stretchPoseFor(name: string): PoseId | null {
  const key = normalizeMovementName(name)
  if (!key) return null
  const exact = STRETCH_BY_KEY.get(key)
  if (exact) return exact
  const words = key.split(' ')
  const present = new Set(words)
  const stretchy = STRETCH_WORDS.test(key)
  let best: { label: StretchLabel; at: number } | null = null
  for (const label of STRETCH_LABELS) {
    if (label.words.length < 2 && !stretchy) continue
    if (!label.words.every((w) => present.has(w))) continue
    const at = words.indexOf(label.words[0])
    if (!best || label.words.length > best.label.words.length || (label.words.length === best.label.words.length && at < best.at)) {
      best = { label, at }
    }
  }
  if (best) return best.label.pose
  return stretchy ? 'overheadReach' : null
}

// Words that qualify a movement without changing what it trains: "Light
// Romanian deadlift" is still a Romanian deadlift.
const MODIFIERS = new Set(['light', 'heavy', 'deficit', 'weighted', 'slow', 'tempo', 'paused', 'assisted', 'easy'])

export interface ExerciseIndex {
  byId: ReadonlyMap<string, Exercise>
  byKey: ReadonlyMap<string, Exercise>
}

export function buildExerciseIndex(exercises: readonly Exercise[]): ExerciseIndex {
  const byId = new Map<string, Exercise>()
  const byKey = new Map<string, Exercise>()
  for (const exercise of exercises) {
    byId.set(exercise.id, exercise)
    for (const label of [exercise.name, ...exercise.aliases]) {
      const key = normalizeMovementName(label)
      if (key && !byKey.has(key)) byKey.set(key, exercise)
    }
  }
  return { byId, byKey }
}

/** The catalog exercise a free-text movement name means: exact name or alias,
 *  then without qualifiers ("deficit calf raise" → "calf raise"), then the
 *  shortest catalog name ending in it ("calf raise" → "standing calf raise"). */
export function findExerciseByName(name: string, index: ExerciseIndex): Exercise | null {
  const key = normalizeMovementName(name)
  if (!key) return null
  const exact = index.byKey.get(key)
  if (exact) return exact
  const bare = key.split(' ').filter((w) => !MODIFIERS.has(w)).join(' ')
  if (!bare) return null
  const plain = index.byKey.get(bare)
  if (plain) return plain
  let best: { key: string; exercise: Exercise } | null = null
  for (const [candidate, exercise] of index.byKey) {
    if (candidate.endsWith(` ${bare}`) && (!best || candidate.length < best.key.length)) best = { key: candidate, exercise }
  }
  return best?.exercise ?? null
}

function musclesOf(exercise: Exercise | null | undefined): GlyphTarget | null {
  if (!exercise || exercise.primary_muscles.length === 0) return null
  return { kind: 'muscles', primary: exercise.primary_muscles, secondary: exercise.secondary_muscles }
}

export function resolveGlyph(name: string, options: { exerciseId?: string | null; index?: ExerciseIndex | null } = {}): GlyphTarget | null {
  const linked = options.exerciseId ? options.index?.byId.get(options.exerciseId) ?? null : null
  const pose = stretchPoseFor(name) ?? (linked ? stretchPoseFor(linked.name) : null)
  if (pose) return { kind: 'pose', pose }
  if (linked) return musclesOf(linked)
  return options.index ? musclesOf(findExerciseByName(name, options.index)) : null
}
