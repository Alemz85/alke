// Context handed to the chat agent with the user's message, so it starts a turn
// knowing where things stand instead of spending a dozen tool calls rebuilding
// the picture (chatctx/snapshot.py does the reading).
//
//   full     — the first message of a conversation: the app runs snapshot.py and
//              attaches the whole current picture.
//   new-day  — a resumed conversation whose previous message was on an earlier
//              day (user's calendar) and at least CATCHUP_MIN_GAP_MS ago: a short
//              note with the date, the time since the last message and the
//              command for a catch-up. The agent decides whether to run it: a
//              conversation resumed to continue the same topic doesn't need a
//              list of what changed, and forcing one on it would only slow the
//              turn and pull it off topic.
//   nothing  — any other follow-up.
import { execFile } from 'node:child_process'
import { dateKeyInTimeZone } from '@shared/localDate'
import type { ChatMessage } from '@shared/types'

/** Below this gap a new calendar day does not count (a 23:50 → 00:10 exchange). */
export const CATCHUP_MIN_GAP_MS = 4 * 60 * 60 * 1000
export const SNAPSHOT_TIMEOUT_MS = 20_000
const SNAPSHOT_MAX_BUFFER = 4 * 1024 * 1024

export type SnapshotDecision = { kind: 'full' } | { kind: 'new-day'; since: string }

export interface SnapshotInput {
  /** True when the conversation has no Claude session yet (its first message). */
  isNewSession: boolean
  /** Timestamp of the last message stored BEFORE the one being sent. */
  previousMessageTs: string | null
  now: Date
  timeZone: string | null
}

export function decideSnapshot(input: SnapshotInput): SnapshotDecision | null {
  if (input.isNewSession) return { kind: 'full' }
  if (!input.previousMessageTs) return null
  const previous = new Date(input.previousMessageTs)
  if (Number.isNaN(previous.getTime())) return null
  if (input.now.getTime() - previous.getTime() < CATCHUP_MIN_GAP_MS) return null
  const sameDay =
    dateKeyInTimeZone(previous, input.timeZone) === dateKeyInTimeZone(input.now, input.timeZone)
  return sameDay ? null : { kind: 'new-day', since: previous.toISOString() }
}

/** The timestamp of the newest stored message, if any carries one. */
export function lastMessageTs(messages: ChatMessage[] | null | undefined): string | null {
  for (let i = (messages?.length ?? 0) - 1; i >= 0; i--) {
    const ts = messages?.[i]?.ts
    if (ts) return ts
  }
  return null
}

/** A tagged block the agent's instructions describe, ahead of the user's words. */
export function wrapContext(kind: 'snapshot' | 'new-day', text: string): string {
  return `<alke-context kind="${kind}">\n${text.trim()}\n</alke-context>`
}

export function promptWithSnapshot(message: string, block: string | null): string {
  return block ? `${block}\n\n${message}` : message
}

/** "Wednesday 10 June 2026 at 09:30" in the given zone, built from parts so the
 *  wording doesn't shift with the ICU version's punctuation. */
export function formatInZone(date: Date, timeZone: string | null, withYear: boolean): string {
  const format = (zone: string): Intl.DateTimeFormatPart[] =>
    new Intl.DateTimeFormat('en-GB', {
      timeZone: zone,
      weekday: 'long',
      day: 'numeric',
      month: 'long',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23'
    }).formatToParts(date)
  let parts: Intl.DateTimeFormatPart[]
  try {
    parts = format(timeZone || 'UTC')
  } catch {
    parts = format('UTC')
  }
  const part = (type: Intl.DateTimeFormatPartTypes): string =>
    parts.find((candidate) => candidate.type === type)?.value ?? ''
  const day = `${part('weekday')} ${part('day')} ${part('month')}${withYear ? ` ${part('year')}` : ''}`
  return `${day} at ${part('hour')}:${part('minute')}`
}

export function gapText(ms: number): string {
  const hours = Math.floor(ms / 3_600_000)
  const days = Math.floor(hours / 24)
  const rest = hours % 24
  const dayText = `${days} day${days === 1 ? '' : 's'}`
  if (days && rest) return `${dayText}, ${rest} h`
  return days ? dayText : `${hours} h`
}

/** The new-day note: built here, no database read, so it costs the turn nothing. */
export function newDayNotice(since: string, now: Date, timeZone: string | null): string {
  const previous = new Date(since)
  const zone = timeZone || 'UTC'
  return [
    `It is now ${formatInZone(now, timeZone, true)} (${zone}). The previous message in this ` +
      `conversation was ${formatInZone(previous, timeZone, false)}, ` +
      `${gapText(now.getTime() - previous.getTime())} ago.`,
    `If the user's message depends on what happened in between (training, sleep, pain, ` +
      `logs, how the week went), run \`python3 snapshot.py --since ${since}\` for a catch-up ` +
      `of what the database recorded since then. If they are carrying on with the earlier ` +
      `topic, you probably don't need it.`
  ].join('\n\n')
}

export function snapshotStatusLabel(decision: SnapshotDecision): string {
  return decision.kind === 'full' ? 'Reading a snapshot of your data' : 'New day since the last message'
}

/** Runs chatctx/snapshot.py (full mode). Resolves to its output, or to an
 *  error the caller reports as a status line; the message is sent either way,
 *  because the agent can still query everything itself. */
export function runSnapshot(
  cwd: string,
  env: NodeJS.ProcessEnv
): Promise<{ ok: true; text: string } | { ok: false; error: string }> {
  return new Promise((resolve) => {
    execFile(
      'python3',
      ['snapshot.py'],
      { cwd, env, timeout: SNAPSHOT_TIMEOUT_MS, maxBuffer: SNAPSHOT_MAX_BUFFER },
      (error, stdout, stderr) => {
        if (!error && stdout.trim()) {
          resolve({ ok: true, text: stdout })
          return
        }
        const detail = (stderr || '').trim().split('\n').pop() || error?.message || 'empty output'
        resolve({ ok: false, error: detail })
      }
    )
  })
}
