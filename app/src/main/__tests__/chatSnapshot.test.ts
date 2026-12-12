import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import {
  CATCHUP_MIN_GAP_MS,
  decideSnapshot,
  gapText,
  lastMessageTs,
  newDayNotice,
  promptWithSnapshot,
  wrapContext
} from '../chatSnapshot'

const ZONE = 'Europe/Paris'
// Wednesday 10 June 2026, 09:30 in Paris.
const NOW = new Date('2026-06-10T07:30:00Z')

function decide(previousMessageTs: string | null, isNewSession = false, timeZone: string | null = ZONE) {
  return decideSnapshot({ isNewSession, previousMessageTs, now: NOW, timeZone })
}

describe('decideSnapshot', () => {
  it('gives a new conversation the full snapshot', () => {
    expect(decide(null, true)).toEqual({ kind: 'full' })
  })

  it('stays silent for a same-day follow-up, however long the pause', () => {
    expect(decide('2026-06-09T22:30:00Z')).toBeNull() // 00:30 local, same day
  })

  it('marks a new calendar day in the user timezone', () => {
    expect(decide('2026-06-09T18:00:00Z')).toEqual({
      kind: 'new-day',
      since: '2026-06-09T18:00:00.000Z'
    })
  })

  it('ignores a midnight crossing shorter than the minimum gap', () => {
    const justBefore = new Date(NOW.getTime() - CATCHUP_MIN_GAP_MS + 60_000).toISOString()
    expect(decide(justBefore, false, 'Pacific/Kiritimati')).toBeNull()
  })

  it('reads the day in the user calendar, not UTC', () => {
    // 21:00 UTC on the 9th is already the 10th in Tokyo, the same day as NOW there.
    expect(decide('2026-06-09T21:00:00Z', false, 'Asia/Tokyo')).toBeNull()
    expect(decide('2026-06-09T21:00:00Z', false, 'UTC')).toEqual({
      kind: 'new-day',
      since: '2026-06-09T21:00:00.000Z'
    })
  })

  it('does nothing without a usable previous timestamp', () => {
    expect(decide(null)).toBeNull()
    expect(decide('not a date')).toBeNull()
  })
})

describe('context text', () => {
  it('finds the newest message timestamp', () => {
    expect(
      lastMessageTs([
        { role: 'user', content: 'a', ts: '2026-06-01T10:00:00Z' },
        { role: 'assistant', content: 'b', ts: '2026-06-01T10:01:00Z' }
      ])
    ).toBe('2026-06-01T10:01:00Z')
    expect(lastMessageTs([])).toBeNull()
  })

  it('writes the new-day note with the date, the gap and the catch-up command', () => {
    const note = newDayNotice('2026-06-08T16:00:00.000Z', NOW, ZONE)
    expect(note).toContain('It is now Wednesday 10 June 2026 at 09:30 (Europe/Paris).')
    expect(note).toContain('was Monday 8 June at 18:00, 1 day, 15 h ago.')
    expect(note).toContain('`python3 snapshot.py --since 2026-06-08T16:00:00.000Z`')
    expect(note).toContain("you probably don't need it")
  })

  it('formats gaps', () => {
    expect(gapText(5 * 3_600_000)).toBe('5 h')
    expect(gapText(48 * 3_600_000)).toBe('2 days')
    expect(gapText(25 * 3_600_000)).toBe('1 day, 1 h')
  })

  it('puts the tagged block ahead of the message', () => {
    const block = wrapContext('snapshot', '# Snapshot\n')
    expect(block).toBe('<alke-context kind="snapshot">\n# Snapshot\n</alke-context>')
    expect(promptWithSnapshot('hello', block)).toBe(`${block}\n\nhello`)
    expect(promptWithSnapshot('hello', null)).toBe('hello')
  })
})

describe('chat.ts wiring', () => {
  const chatSource = readFileSync(resolve(import.meta.dirname, '../chat.ts'), 'utf8')

  it('reads the previous timestamp before the new message is stored', () => {
    expect(chatSource).toMatch(
      /const previousMessageTs = lastMessageTs\(messages\)\s*\n\s*messages\.push\(/
    )
  })

  it('builds the context before assembling the prompt', () => {
    expect(chatSource).toMatch(
      /const context = await contextBlock\([\s\S]*?promptWithSnapshot\([\s\S]*?\/health \$\{mode\}/
    )
  })
})
