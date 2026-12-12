// Shared shapes for the exercise and stretch glyphs. A glyph is plain data (a
// viewBox and a tree of SVG nodes) so the drawing code stays pure: the React
// component renders it, and tests and previews can serialize it.

export type Pt = readonly [number, number]

export interface GlyphNode {
  tag: 'g' | 'path' | 'circle' | 'ellipse'
  /** SVG attributes in React spelling (strokeWidth, className). */
  attrs: Record<string, string | number>
  children?: GlyphNode[]
}

export interface GlyphSpec {
  viewBox: string
  nodes: GlyphNode[]
}
