import { createContext, createElement, useContext, useMemo, type ReactElement, type ReactNode } from 'react'
import { useExercises } from '../hooks/useGymData'
import { muscleGlyph } from '../lib/glyphs/muscleMap'
import { poseGlyph } from '../lib/glyphs/poses'
import { buildExerciseIndex, resolveGlyph, type ExerciseIndex } from '../lib/glyphs/resolve'
import type { GlyphNode } from '../lib/glyphs/types'
import './ExerciseGlyph.css'

const ExerciseIndexContext = createContext<ExerciseIndex | null>(null)

/** Loads the exercise catalog once and indexes it for every glyph below. Without
 *  it (or before it loads) glyphs still draw stretches, which need only a name;
 *  exercises draw once their muscles are known. */
export function ExerciseIndexProvider({ children }: { children: ReactNode }): ReactElement {
  const { data } = useExercises()
  const index = useMemo(() => (data ? buildExerciseIndex(data) : null), [data])
  return <ExerciseIndexContext.Provider value={index}>{children}</ExerciseIndexContext.Provider>
}

function renderNode(node: GlyphNode, key: number): ReactNode {
  return createElement(node.tag, { key, ...node.attrs }, node.children?.map(renderNode))
}

/**
 * A small square icon for an exercise or stretch row: a stick figure in the
 * stretch's pose, or a body with the exercise's muscles lit (lib/glyphs).
 * Decorative: the row's name carries the meaning. With nothing to draw it
 * still takes its space, so names in a list stay aligned.
 */
export function ExerciseGlyph({
  name,
  exerciseId,
  size,
  className
}: {
  name: string
  exerciseId?: string | null
  size: number
  className?: string
}): ReactElement {
  const index = useContext(ExerciseIndexContext)
  const spec = useMemo(() => {
    const target = resolveGlyph(name, { exerciseId, index })
    if (!target) return null
    return target.kind === 'pose' ? poseGlyph(target.pose) : muscleGlyph(target)
  }, [name, exerciseId, index])
  const classes = ['exercise-glyph', spec ? null : 'exercise-glyph--empty', className].filter(Boolean).join(' ')
  if (!spec) return <span className={classes} style={{ width: size, height: size }} aria-hidden="true" />
  return (
    <svg className={classes} width={size} height={size} viewBox={spec.viewBox} aria-hidden="true" focusable="false">
      {spec.nodes.map(renderNode)}
    </svg>
  )
}
