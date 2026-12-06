import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const view = readFileSync(new URL('../InjuriesView.tsx', import.meta.url), 'utf8')
const sidebar = readFileSync(new URL('../../Sidebar.tsx', import.meta.url), 'utf8')

describe('Body care tab', () => {
  it('is named Body care in the sidebar and the page header', () => {
    expect(sidebar).toContain("{ id: 'injuries', label: 'Body care'")
    expect(view).toContain('title="Body care"')
  })

  it('shows habits above the injuries on the current view and archived habits in History', () => {
    const current = view.indexOf('<HabitsSection')
    const injuries = view.indexOf('<ActiveInjuryCard\n')
    expect(current).toBeGreaterThan(-1)
    expect(injuries).toBeGreaterThan(current)
    expect(view).toContain('<ArchivedHabits')
  })

  it('keeps the injury preview card free of stats (they live in the full view)', () => {
    const preview = view.match(/function ActiveInjuryCard\([\s\S]*?\n\/\/ ── full injury view/)?.[0] ?? ''
    const full = view.match(/function InjuryFullView\([\s\S]*?\n\/\/ ── history row/)?.[0] ?? ''
    expect(preview).not.toContain('<StatRow')
    expect(preview).not.toContain('flareStats(')
    expect(preview).not.toContain('adherencePct(')
    expect(full).toContain('<StatRow')
  })
})
