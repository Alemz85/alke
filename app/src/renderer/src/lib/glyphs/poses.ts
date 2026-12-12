// Stretch glyphs: chunky stick figures (pictogram style) in a 24×24 box.
//
// A pose is a torso (shoulders → hips, optionally curved), limbs as joint
// chains and an automatic head that floats just past the top of the torso.
// `far` limbs are drawn first in a darker ink, which gives a side view its
// depth; `near` limbs and the head are drawn on top. Props (floor, wall,
// strap) are thin and faint; `motion` props (the arrows of a mobility drill)
// take the accent colour. Figures face right unless the pose says otherwise.
//
// Pose ids are referenced by chatctx/stretches.json, the catalog the chat
// agent names stretch steps from; a test keeps the two in step.

import type { GlyphNode, GlyphSpec, Pt } from './types'

export type Limb = readonly Pt[] | { readonly curve: readonly [Pt, Pt, Pt] }
export type Prop = Limb | { readonly d: string; readonly motion?: boolean }

export interface Pose {
  torso: readonly [Pt, Pt]
  torsoCurve?: Pt
  head?: Pt
  /** Degrees to turn the head off the torso's line (clockwise on screen). */
  headTilt?: number
  far?: readonly Limb[]
  near?: readonly Limb[]
  props?: readonly Prop[]
  /** Floor line x range, or false for no floor (a view from above). */
  ground?: readonly [number, number] | false
}

const LIMB = 2.5
const TRUNK = 3.2
const HEAD_R = 2.4
const HEAD_GAP = 0.5
const GROUND_Y = 21.9

export const POSES = {
  // ── standing ──────────────────────────────────────────────────────────────
  standingQuad: {
    torso: [[12.2, 7.8], [12, 13.4]],
    far: [
      [[12.2, 8.6], [15, 9.6], [18, 9.2]],
      [[12, 13.4], [12.2, 17.6], [12.2, 21.3], [14, 21.3]]
    ],
    near: [
      [[12, 13.4], [12.8, 17.6], [9, 14.6], [8.2, 13]],
      [[12.2, 8.6], [10.4, 11.4], [9.2, 14.2]]
    ]
  },
  wallCalf: {
    torso: [[14.4, 8.2], [10.4, 13.2]],
    far: [[[10.4, 13.2], [14.2, 15.8], [15.4, 20.8], [17, 20.8]]],
    near: [
      [[10.4, 13.2], [7.8, 17.2], [5.6, 21], [7.6, 21]],
      [[14.4, 8.6], [17.2, 9.2], [19.6, 7.8]]
    ],
    props: [[[21.2, 2.5], [21.2, GROUND_Y]]],
    ground: [2.5, 21.2]
  },
  wallCalfBent: {
    torso: [[14.6, 8.6], [10.8, 13.8]],
    far: [[[10.8, 13.8], [14.6, 15.8], [15.6, 20.8], [17.2, 20.8]]],
    near: [
      [[10.8, 13.8], [10.6, 17.4], [7.4, 21], [9.2, 21]],
      [[14.6, 9.2], [17.4, 9.6], [19.6, 8.2]]
    ],
    props: [[[21.2, 2.5], [21.2, GROUND_Y]]],
    ground: [2.5, 21.2]
  },
  forwardFold: {
    torso: [[15, 14.6], [10.4, 10.2]],
    far: [[[14.8, 14.8], [15.4, 17.6], [14.6, 20.4]]],
    near: [[[10.4, 10.2], [10.6, 15.8], [10.6, 21.3], [12.4, 21.3]]]
  },
  standingHamstring: {
    torso: [[12.6, 7.2], [8.6, 12]],
    far: [[[8.6, 12], [8.6, 16.6], [8.6, 21.3], [10.4, 21.3]]],
    near: [
      [[8.6, 12], [12.6, 13.6], [16.8, 15], [17.4, 13.2]],
      [[12.6, 7.9], [14.4, 10.6], [15.8, 13.2]]
    ],
    props: [[[15.2, 16.4], [21.6, 16.4]], [[16, 16.4], [16, GROUND_Y]], [[21, 16.4], [21, GROUND_Y]]]
  },
  doorway: {
    torso: [[12.6, 8.2], [11, 13.8]],
    far: [[[11, 13.8], [9.6, 17.6], [8.6, 21.3], [10.2, 21.3]]],
    near: [
      [[11, 13.8], [14.4, 16.6], [15.2, 21.3], [16.8, 21.3]],
      [[12.4, 9], [8.4, 9], [8, 4.8]]
    ],
    props: [[[6.2, 2.2], [6.2, GROUND_Y]]]
  },
  wallLat: {
    torso: [[14.6, 11.6], [8.4, 11.8]],
    headTilt: 25,
    far: [[[14.2, 11.2], [17.6, 10.6], [20.2, 10.2]]],
    near: [[[8.4, 11.8], [8.6, 16.6], [8.6, 21.3], [10.4, 21.3]]],
    props: [[[21.6, 2.5], [21.6, GROUND_Y]]],
    ground: [2.5, 21.6]
  },
  wristFlexor: {
    torso: [[11, 7.8], [11, 13.8]],
    far: [
      [[11, 8.6], [13.8, 10.6], [17.4, 8.8]],
      [[11, 13.8], [10, 17.6], [9.6, 21.3]]
    ],
    near: [
      [[11, 8.6], [14.6, 8.8], [18.2, 8.8], [18.8, 6.6]],
      [[11, 13.8], [12.2, 17.6], [12.6, 21.3]]
    ]
  },
  legSwings: {
    torso: [[11.4, 7.6], [11.4, 13.4]],
    far: [[[11.4, 8.4], [13.6, 10.6], [16.2, 10.6]]],
    near: [
      [[11.4, 13.4], [11.4, 17.6], [11.4, 21.3], [13.2, 21.3]],
      [[11.4, 13.4], [14.6, 16.2], [17.6, 18.6]]
    ],
    props: [{ d: 'M15.6 20.6 A6.6 6.6 0 0 0 19.8 15.2 M19.8 15.2 l-1.5 0.6 M19.8 15.2 l0.3 1.6', motion: true }]
  },
  worldsGreatest: {
    torso: [[14.2, 11.6], [9.4, 16.2]],
    headTilt: -40,
    far: [[[14.2, 12.4], [15.4, 16.4], [16.4, 20.4]]],
    near: [
      [[9.4, 16.2], [14.4, 15.6], [15.6, 21], [17.2, 21]],
      [[9.4, 16.2], [5.8, 18.4], [2.4, 20.4]],
      [[13.8, 12], [13.4, 7.4], [13, 2.8]]
    ]
  },
  deepSquat: {
    torso: [[12.4, 11], [10, 17.2]],
    far: [[[12.6, 11.8], [15.4, 14.2], [15.6, 11.2]]],
    near: [[[10, 17.2], [15.4, 15.6], [12.8, 21.2], [14.6, 21.2]]]
  },
  cossack: {
    torso: [[9.8, 8.6], [9.4, 15]],
    far: [[[10.8, 9.6], [12.2, 12.2], [10.2, 13.4]]],
    near: [
      [[8.6, 9.6], [7.4, 12.4], [9.8, 13.4]],
      [[9.4, 15], [5, 16], [5.8, 21.3]],
      [[9.4, 15], [14.6, 18], [19.6, 20.8], [20.4, 19]]
    ]
  },
  sideBend: {
    torso: [[13.4, 8.4], [11, 14.2]],
    torsoCurve: [11, 10.6],
    far: [[[14, 9.4], [16.2, 12.2], [16.6, 15.4]]],
    near: [
      { curve: [[12.4, 9.2], [9.4, 1.8], [16, 1.2]] },
      [[11, 14.2], [9.2, 18], [8.4, 21.6]],
      [[11, 14.2], [12.8, 18], [13.6, 21.6]]
    ]
  },
  overheadReach: {
    torso: [[12, 8.8], [12, 14.6]],
    near: [
      [[11.2, 9.4], [8.8, 5.6], [7.2, 2]],
      [[12.8, 9.4], [15.2, 5.6], [16.8, 2]],
      [[12, 14.6], [10.6, 18], [10, 21.4]],
      [[12, 14.6], [13.4, 18], [14, 21.4]]
    ]
  },
  overheadTriceps: {
    torso: [[12, 8.8], [12, 14.8]],
    far: [[[15, 2.8], [12.8, 5.2]]],
    near: [
      [[13.4, 9.2], [15, 2.8]],
      [[10.6, 9.4], [9.6, 12.6], [9.4, 15.6]],
      [[12, 14.8], [10.6, 18.2], [10, 21.4]],
      [[12, 14.8], [13.4, 18.2], [14, 21.4]]
    ]
  },
  crossBody: {
    torso: [[12, 8.8], [12, 14.8]],
    far: [[[10.6, 9.6], [9.4, 12.8], [7.6, 10.8]]],
    near: [
      [[13.4, 9.4], [9.6, 9.8], [5.8, 10]],
      [[12, 14.8], [10.6, 18.2], [10, 21.4]],
      [[12, 14.8], [13.4, 18.2], [14, 21.4]]
    ]
  },
  neckSide: {
    torso: [[12, 9.2], [12, 15]],
    headTilt: -32,
    far: [[[10.6, 9.8], [9.8, 12.8], [9.6, 15.8]]],
    near: [
      [[13.4, 9.8], [14.8, 4.4], [11.2, 2.8]],
      [[12, 15], [10.6, 18.2], [10, 21.4]],
      [[12, 15], [13.4, 18.2], [14, 21.4]]
    ]
  },
  armCircles: {
    torso: [[12, 8.8], [12, 14.8]],
    near: [
      [[10.6, 9.4], [7, 9.4], [3.6, 9.4]],
      [[13.4, 9.4], [17, 9.4], [20.4, 9.4]],
      [[12, 14.8], [10.6, 18.2], [10, 21.4]],
      [[12, 14.8], [13.4, 18.2], [14, 21.4]]
    ],
    props: [
      { d: 'M1.6 6.2 A3.2 3.2 0 0 1 6.2 5.6 M6.2 5.6 l-1.6 -0.6 M6.2 5.6 l-0.4 -1.6', motion: true },
      { d: 'M22.4 6.2 A3.2 3.2 0 0 0 17.8 5.6 M17.8 5.6 l1.6 -0.6 M17.8 5.6 l0.4 -1.6', motion: true }
    ]
  },
  // ── kneeling and lunging ─────────────────────────────────────────────────
  hipFlexor: {
    torso: [[9.6, 9], [9.2, 15.4]],
    far: [
      [[9.2, 15.4], [14, 15.6], [14.2, 20.8], [16, 20.8]],
      [[9.6, 9.8], [12, 12.6], [13.8, 15]]
    ],
    near: [
      [[9.2, 15.4], [7, 20.4], [2.8, 20.8]],
      [[9.8, 9.8], [12.6, 7.4], [13.6, 3.4]]
    ]
  },
  couch: {
    torso: [[8.8, 10], [8.4, 16.2]],
    far: [[[8.4, 16.2], [13.2, 16.4], [13.6, 21], [15.2, 21]]],
    near: [
      [[8.4, 16.2], [5.2, 20.2], [4.8, 14.6], [4.8, 13]],
      [[8.8, 10.8], [11.2, 13], [12.8, 15.6]]
    ],
    props: [[[3, 9.6], [3, GROUND_Y]]],
    ground: [3, 21.5]
  },
  kneelingShin: {
    torso: [[10, 10.8], [10.8, 17]],
    near: [
      [[10.8, 17], [15.6, 20.4], [9.6, 20.4], [7.8, 20.6]],
      [[10, 11.6], [8, 15.2], [6.2, 20]]
    ]
  },
  childsPose: {
    torso: [[8.8, 17.6], [17.4, 17]],
    torsoCurve: [13.4, 12.4],
    headTilt: 30,
    far: [[[9.4, 17.4], [5.6, 20.6], [1.6, 20.6]]],
    near: [[[17.4, 17], [11.6, 20.4], [18.6, 20.6]]],
    ground: [1, 23]
  },
  catCow: {
    torso: [[16.4, 13.6], [8.2, 13.6]],
    torsoCurve: [12.4, 9.4],
    near: [
      [[16.4, 14.2], [16.6, 17.4], [16.8, 20.4]],
      [[8.2, 13.6], [7.8, 20.4], [3, 20.6]]
    ],
    props: [{ d: 'M9 6.4 Q12.4 3.2 15.8 6.4 M15.8 6.4 l-0.2 -1.7 M15.8 6.4 l-1.7 0.3 M9 6.4 l0.2 -1.7 M9 6.4 l1.7 0.3', motion: true }]
  },
  downDog: {
    torso: [[7.4, 16.6], [12.4, 12.4]],
    headTilt: 8,
    far: [[[7.4, 16.6], [4.6, 18.8], [1.9, 20.9]]],
    near: [[[12.4, 12.4], [14.4, 16.6], [16.4, 21], [18, 21]]],
    ground: [1, 21.5]
  },
  // ── seated ────────────────────────────────────────────────────────────────
  seatedHamstring: {
    torso: [[11.8, 14.8], [6.6, 19.2]],
    near: [
      [[6.6, 19.2], [11.4, 19.6], [16.4, 19.6], [17, 17.8]],
      [[11.8, 15.4], [14.6, 16.6], [17.4, 17.6]]
    ]
  },
  ninetyNinety: {
    torso: [[12, 11.6], [12.4, 18.2]],
    far: [
      [[12.4, 18.2], [18.4, 20.2], [20.6, 17.6]],
      [[13.4, 12.4], [15.6, 15.4], [17.8, 18.4]]
    ],
    near: [
      [[12.4, 18.2], [5.8, 20.2], [11.6, 20.6]],
      [[10.6, 12.4], [8.6, 15.4], [6.8, 18.4]]
    ]
  },
  butterfly: {
    torso: [[12, 11.4], [12, 17.6]],
    near: [
      [[12, 17.6], [6.2, 16.8], [11.2, 20.6]],
      [[12, 17.6], [17.8, 16.8], [12.8, 20.6]],
      [[11, 12.2], [9.4, 15.4], [11.2, 19.4]],
      [[13, 12.2], [14.6, 15.4], [12.8, 19.4]]
    ]
  },
  crossLegged: {
    torso: [[12, 11.2], [12, 17.4]],
    far: [[[12, 17.4], [18.2, 19.8], [10.6, 20.6]]],
    near: [
      [[12, 17.4], [5.8, 19.8], [13.6, 18.6]],
      [[10.8, 12], [8.2, 15.2], [6.4, 18.2]],
      [[13.2, 12], [15.8, 15.2], [17.6, 18.2]]
    ]
  },
  ankleCircles: {
    torso: [[8.4, 13.4], [7, 19.6]],
    far: [[[7, 19.6], [10.6, 15.6], [12.6, 20.6]]],
    near: [
      [[7, 19.6], [11.8, 19.6], [16.4, 18.8], [17.4, 17.2]],
      [[8.2, 14.2], [6, 16.8], [4.2, 20.2]]
    ],
    props: [{ d: 'M20.6 15.4 A2.8 2.8 0 1 0 19.2 19.6 M20.6 15.4 l-1.4 -0.3 M20.6 15.4 l0.4 1.3', motion: true }]
  },
  pigeon: {
    torso: [[12.6, 12], [11.8, 18.4]],
    near: [
      [[11.8, 18.4], [6.8, 20.2], [2.6, 20.4]],
      [[11.8, 18.4], [16.4, 19.2], [13.4, 20.6]],
      [[12.6, 12.8], [13.8, 16.2], [14.8, 19.6]]
    ]
  },
  frog: {
    torso: [[12, 12.6], [12, 16.2]],
    near: [
      [[12, 16.2], [4.6, 20.2], [2.6, 17.4]],
      [[12, 16.2], [19.4, 20.2], [21.4, 17.4]],
      [[10.8, 13.2], [8.6, 16.4], [9.6, 20.4]],
      [[13.2, 13.2], [15.4, 16.4], [14.4, 20.4]]
    ]
  },
  // ── lying ─────────────────────────────────────────────────────────────────
  cobra: {
    torso: [[15.6, 13.4], [11, 20]],
    torsoCurve: [14.2, 18.6],
    headTilt: -30,
    near: [
      [[11, 20], [6.4, 20.4], [2, 20.6]],
      [[15.4, 14], [16, 17.2], [16.6, 20.4]]
    ]
  },
  sphinx: {
    torso: [[15.8, 15.8], [11.4, 20]],
    torsoCurve: [14.6, 19.4],
    headTilt: -40,
    near: [
      [[11.4, 20], [6.6, 20.4], [2, 20.6]],
      [[15.6, 16.4], [15.8, 20.2], [20, 20.4]]
    ]
  },
  figureFour: {
    torso: [[7, 19.8], [13, 19.8]],
    headTilt: 8,
    far: [
      [[13, 19.8], [16.8, 14.6], [19.6, 20.4]],
      [[7.6, 19.4], [11.4, 17.4], [15.6, 17.2]]
    ],
    near: [[[13, 19.8], [12.4, 13.6], [17.4, 13.8]]]
  },
  supineHamstring: {
    torso: [[7, 19.8], [13, 19.8]],
    headTilt: 8,
    far: [[[13, 19.8], [17.4, 20.2], [21.4, 20.2]]],
    near: [
      [[13, 19.8], [14.6, 15.2], [16.2, 10.8], [17.6, 10.2]],
      [[7.6, 19.4], [10, 15.8], [12, 14.2]]
    ],
    props: [[[12, 14.2], [16.6, 9.6]]]
  },
  kneesToChest: {
    torso: [[7.4, 19.8], [13.4, 19.8]],
    headTilt: 8,
    far: [[[8, 19.4], [10.2, 16.8], [13.6, 16]]],
    near: [[[13.4, 19.8], [12, 13.6], [17, 14.8]]]
  },
  supineTwist: {
    torso: [[12, 7.6], [12, 13.6]],
    ground: false,
    far: [[[12, 13.6], [17.6, 13.8], [17.6, 19.4]]],
    near: [
      [[11.2, 8.2], [7.4, 8.2], [3.6, 8.2]],
      [[12.8, 8.2], [16.6, 8.2], [20.4, 8.2]],
      [[12, 13.6], [17, 16.2], [15.6, 21]]
    ]
  }
} satisfies Record<string, Pose>

export type PoseId = keyof typeof POSES
export const POSE_IDS = Object.keys(POSES) as PoseId[]

/** The head sits past the top of the torso, along its direction (turned by
 *  headTilt), with a small gap: the pictogram's floating head. */
function headFor(pose: Pose): Pt {
  if (pose.head) return pose.head
  const [top, bottom] = pose.torso
  const from = pose.torsoCurve ?? bottom
  const len = Math.hypot(top[0] - from[0], top[1] - from[1])
  const dx = (top[0] - from[0]) / len
  const dy = (top[1] - from[1]) / len
  const t = ((pose.headTilt ?? 0) * Math.PI) / 180
  const dist = HEAD_R + TRUNK / 2 + HEAD_GAP
  return [top[0] + (dx * Math.cos(t) - dy * Math.sin(t)) * dist, top[1] + (dx * Math.sin(t) + dy * Math.cos(t)) * dist]
}

const r2 = (n: number): number => Math.round(n * 100) / 100

function limbPath(limb: Limb): string {
  if ('curve' in limb) {
    const [[x0, y0], [cx, cy], [x1, y1]] = limb.curve
    return `M${x0} ${y0} Q${cx} ${cy} ${x1} ${y1}`
  }
  return limb.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x} ${y}`).join(' ')
}

export function poseGlyph(id: PoseId): GlyphSpec {
  const pose: Pose = POSES[id]
  const [top, bottom] = pose.torso
  const torsoD = pose.torsoCurve
    ? `M${top[0]} ${top[1]} Q${pose.torsoCurve[0]} ${pose.torsoCurve[1]} ${bottom[0]} ${bottom[1]}`
    : limbPath(pose.torso)
  const head = headFor(pose)
  const props: GlyphNode[] = []
  const ground = pose.ground ?? [2.5, 21.5]
  if (ground) props.push({ tag: 'path', attrs: { d: `M${ground[0]} ${GROUND_Y} L${ground[1]} ${GROUND_Y}` } })
  const motion: GlyphNode[] = []
  for (const prop of pose.props ?? []) {
    if ('d' in prop) (prop.motion ? motion : props).push({ tag: 'path', attrs: { d: prop.d } })
    else props.push({ tag: 'path', attrs: { d: limbPath(prop) } })
  }
  const limb = (l: Limb): GlyphNode => ({ tag: 'path', attrs: { d: limbPath(l) } })
  const nodes: GlyphNode[] = [
    { tag: 'g', attrs: { className: 'glyph-prop', strokeWidth: 1 }, children: props },
    { tag: 'g', attrs: { className: 'glyph-ink-far', strokeWidth: LIMB }, children: (pose.far ?? []).map(limb) },
    { tag: 'g', attrs: { className: 'glyph-ink', strokeWidth: TRUNK }, children: [{ tag: 'path', attrs: { d: torsoD } }] },
    { tag: 'g', attrs: { className: 'glyph-ink', strokeWidth: LIMB }, children: (pose.near ?? []).map(limb) },
    { tag: 'circle', attrs: { className: 'glyph-head', cx: r2(head[0]), cy: r2(head[1]), r: HEAD_R } }
  ]
  if (motion.length > 0) nodes.push({ tag: 'g', attrs: { className: 'glyph-motion', strokeWidth: 1 }, children: motion })
  return { viewBox: '0 0 24 24', nodes: nodes.filter((n) => n.tag !== 'g' || (n.children?.length ?? 0) > 0) }
}
