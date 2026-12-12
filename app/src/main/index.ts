import { config as loadEnv } from 'dotenv'
import { randomUUID } from 'crypto'
import { execFileSync } from 'child_process'
import { existsSync } from 'fs'
import { join } from 'path'
import { app, shell, screen, BrowserWindow, ipcMain } from 'electron'

// Load .env before anything else touches process.env.SUPABASE_URL / SUPABASE_SERVICE_KEY.
// `app.getPath('userData')` is safe to call before app.ready(), so we can resolve the
// packaged-app credentials location without waiting for the app lifecycle.
// Candidates, in priority order:
//   1. app/.env (dev — out/main -> app, unchanged behavior)
//   2. <userData>/.env (packaged — e.g. ~/Library/Application Support/health-analytics-app/.env,
//      the documented place users drop credentials for a packaged build)
const envCandidates = [join(__dirname, '../../.env'), join(app.getPath('userData'), '.env')]
const envPath = envCandidates.find((candidate) => existsSync(candidate))
if (envPath) {
  loadEnv({ path: envPath })
  console.log(`[env] loaded credentials from ${envPath}`)
} else {
  console.log(`[env] no .env found in any candidate location: ${envCandidates.join(', ')}`)
}

// A packaged app launched from Finder/Dock (LaunchServices) does not inherit the user's
// shell PATH the way a terminal-launched `npm run dev` does — so a `claude` CLI installed
// via Homebrew/nvm (added to PATH by .zprofile/.zshrc) is invisible to chat.ts's spawn/execFile
// calls, which read process.env.PATH. Rebuild a usable PATH at startup, two ways:
//   1. Import the real PATH from a login + interactive shell (sources both .zprofile and
//      .zshrc, where Homebrew/nvm/etc. add their bin dirs).
//   2. Union in well-known CLI install dirs, so detection still works if the shell import
//      is blocked or the user's shell config is unusual.
if (app.isPackaged && process.platform !== 'win32') {
  hydratePackagedAppPath()
}

function hydratePackagedAppPath(): void {
  const dirs = (process.env.PATH ?? '').split(':').filter(Boolean)
  const add = (dir: string): void => {
    if (dir && !dirs.includes(dir)) dirs.push(dir)
  }

  try {
    const loginShell = process.env.SHELL || '/bin/zsh'
    // The delimiter MUST brace ${PATH}: a bare `$PATH__END__` is parsed as the (unset)
    // variable `PATH__END__` — the bug in the previous version that left PATH empty.
    // Distinct begin/end markers let us ignore any interactive-shell banner noise.
    const output = execFileSync(
      loginShell,
      ['-ilc', 'printf %s "__CLAUDE_PATH_BEGIN__${PATH}__CLAUDE_PATH_END__"'],
      { encoding: 'utf8', timeout: 10_000 }
    )
    const match = output.match(/__CLAUDE_PATH_BEGIN__([\s\S]*?)__CLAUDE_PATH_END__/)
    if (match) {
      for (const dir of match[1].split(':')) add(dir)
      console.log('[path] imported PATH from login shell for packaged app')
    } else {
      console.log('[path] login-shell PATH marker not found; using fallback dirs only')
    }
  } catch (error) {
    console.log(`[path] could not import PATH from login shell: ${(error as Error).message}`)
  }

  // Fallback CLI locations: Apple-silicon & Intel Homebrew, pipx/user installs, Bun, Volta.
  // Nonexistent dirs are harmless — the OS just skips them during binary resolution.
  const home = process.env.HOME ?? ''
  for (const dir of [
    '/opt/homebrew/bin',
    '/usr/local/bin',
    home && `${home}/.local/bin`,
    home && `${home}/.bun/bin`,
    home && `${home}/.volta/bin`
  ]) {
    add(dir)
  }

  process.env.PATH = dirs.join(':')
}

import { electronApp, optimizer, is } from '@electron-toolkit/utils'
import icon from '../../resources/icon.png?asset'
import {
  IPC_CHANNELS,
  type ChatMode,
  type UserConfigPatch,
  type Flag,
  type GoalPatch,
  type GymBodyPart,
  type GymSessionPatch,
  type GymTemplatePatch,
  type HabitPatch,
  type Injury,
  type NewGoal,
  type NewGymSession,
  type NewGymTemplate,
  type NewHabit,
  type NewInjuryLog,
  type WorkoutManualInputsPatch
} from '@shared/types'
import * as db from './db'
import * as chat from './chat'
// Registers chat:applyProposal / chat:setBlockDecision at module scope —
// same side-effect-import pattern as chat.ts's own chatStop/chatRename/chatDelete.
import './chatProposals'
import { runMetricsJob } from './metricsJob'
import { executeOfflineWrite } from './offlineWriteHandlers'
import { OfflineWriteService } from './offlineWriteService'
import { registerTileScheme, setupTileProtocol } from './tiles'

// Privileged-scheme registration must happen before app.whenReady().
registerTileScheme()

const offlineWrites = new OfflineWriteService(
  join(app.getPath('userData'), 'offline-write-queue.json'),
  (operation) => executeOfflineWrite(db, operation),
  (status) => {
    for (const window of BrowserWindow.getAllWindows()) {
      window.webContents.send(IPC_CHANNELS.offlineQueueStatus, status)
    }
  },
  randomUUID
)

// HEALTH_APP_DISPLAY=external places the window on a non-primary display
// (used by automated test launches so they stay off the main monitor).
function externalDisplayBounds(): { x: number; y: number } | null {
  if (process.env.HEALTH_APP_DISPLAY !== 'external') return null
  const primary = screen.getPrimaryDisplay()
  const external = screen.getAllDisplays().find((d) => d.id !== primary.id)
  if (!external) return null
  const { x, y, width, height } = external.workArea
  return { x: x + Math.max(0, (width - 1440) / 2), y: y + Math.max(0, (height - 900) / 2) }
}

function openExternalHttp(url: string): void {
  try {
    const parsed = new URL(url)
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      void shell.openExternal(parsed.toString())
    }
  } catch {
    // Malformed and non-http(s) targets stay blocked.
  }
}

function createWindow(): void {
  const position = externalDisplayBounds()
  const mainWindow = new BrowserWindow({
    ...(position ?? {}),
    width: 1440,
    height: 900,
    minWidth: 900,
    minHeight: 600,
    show: false,
    backgroundColor: '#000000',
    titleBarStyle: 'hiddenInset',
    autoHideMenuBar: true,
    ...(process.platform === 'linux' ? { icon } : {}),
    webPreferences: {
      preload: join(__dirname, '../preload/index.mjs'),
      contextIsolation: true,
      nodeIntegration: false,
      // sandbox:true would be preferable defense-in-depth, but Electron does
      // not load ESM preloads (.mjs) in a sandboxed renderer — window.api
      // silently vanishes and the whole app breaks (verified via CDP smoke
      // test). Revisit if the preload build ever switches to CJS.
      sandbox: false
    }
  })

  // Default to a maximized window (fills the display's work area — not
  // fullscreen, so the menu bar and margins stay). Skipped for the external
  // test-launch path, which pins a fixed 1440×900 on the secondary monitor.
  if (!position) mainWindow.maximize()

  mainWindow.on('ready-to-show', () => {
    // ALKE_SHOW_INACTIVE=1: a test instance (driven over CDP) appears without
    // taking focus from whatever the owner is working in.
    if (process.env.ALKE_SHOW_INACTIVE === '1') mainWindow.showInactive()
    else mainWindow.show()
  })

  mainWindow.webContents.setWindowOpenHandler((details) => {
    // Only ever hand off plain http(s) links to the OS browser — refuse
    // file:/javascript:/data: etc. so a malicious or malformed link can't
    // trigger a local file open or script execution via shell.openExternal.
    openExternalHttp(details.url)
    return { action: 'deny' }
  })

  // A same-window navigation would retain this BrowserWindow's preload bridge.
  // Keep every untrusted page out of the privileged renderer and hand safe web
  // links to the user's browser instead.
  mainWindow.webContents.on('will-navigate', (event, url) => {
    event.preventDefault()
    openExternalHttp(url)
  })

  // The app does not require camera, microphone, geolocation, USB, notifications,
  // or other Chromium-granted permissions. Default-deny any future page request.
  mainWindow.webContents.session.setPermissionRequestHandler(
    (_webContents, _permission, callback) => callback(false)
  )

  if (is.dev && process.env['ELECTRON_RENDERER_URL']) {
    mainWindow.loadURL(process.env['ELECTRON_RENDERER_URL'])
  } else {
    mainWindow.loadFile(join(__dirname, '../renderer/index.html'))
  }
}

const DOCK_BADGE_REFRESH_MS = 30 * 60 * 1000

// Single source of truth for the dock badge: count of 'warn' severity flags only.
// Info flags never badge — the product reserves alarm affordances for genuine warnings.
function updateDockBadge(flags: Flag[]): void {
  const warnCount = flags.filter((flag) => flag.severity === 'warn').length
  app.dock?.setBadge(warnCount > 0 ? String(warnCount) : '')
}

async function refreshDockBadge(): Promise<void> {
  try {
    const flags = await db.getTodayFlags()
    updateDockBadge(flags)
  } catch (err) {
    app.dock?.setBadge('')
    console.error('[dock-badge] failed to refresh:', err instanceof Error ? err.message : err)
  }
}

function registerIpcHandlers(): void {
  ipcMain.handle(IPC_CHANNELS.getWorkouts, (_event, fromIso: string, toIso: string) =>
    db.getWorkouts(fromIso, toIso)
  )
  ipcMain.handle(IPC_CHANNELS.getWorkoutDetail, (_event, id: string) => db.getWorkoutDetail(id))
  // Deliberately NOT routed through offlineWrites: these values only matter to
  // the next nightly metrics run, so surfacing a failed write immediately beats
  // replaying it silently hours later.
  ipcMain.handle(
    IPC_CHANNELS.updateWorkoutManualInputs,
    (_event, id: string, patch: WorkoutManualInputsPatch) =>
      db.updateWorkoutManualInputs(id, patch)
  )
  ipcMain.handle(IPC_CHANNELS.getSwimSets, (_event, fromIso: string, toIso: string) =>
    db.getSwimSets(fromIso, toIso)
  )
  ipcMain.handle(IPC_CHANNELS.getDailyMetrics, (_event, fromDate: string, toDate: string) =>
    db.getDailyMetrics(fromDate, toDate)
  )
  ipcMain.handle(IPC_CHANNELS.getComputedDaily, (_event, fromDate: string, toDate: string) =>
    db.getComputedDaily(fromDate, toDate)
  )
  ipcMain.handle(IPC_CHANNELS.getZone2Fitness, (_event, fromDate: string, toDate: string) =>
    db.getZone2Fitness(fromDate, toDate)
  )
  ipcMain.handle(IPC_CHANNELS.getUserConfig, () => db.getUserConfig())
  ipcMain.handle(IPC_CHANNELS.updateUserConfig, (_event, patch: UserConfigPatch) =>
    offlineWrites.run('updateUserConfig', [patch])
  )
  ipcMain.handle(IPC_CHANNELS.getTodayFlags, async () => {
    const flags = await db.getTodayFlags()
    updateDockBadge(flags)
    return flags
  })
  ipcMain.handle(IPC_CHANNELS.getBloodPanels, () => db.getBloodPanels())
  ipcMain.handle(IPC_CHANNELS.getInjuries, () => db.getInjuries())
  ipcMain.handle(IPC_CHANNELS.getInjuryLog, (_event, injuryId: string) => db.getInjuryLog(injuryId))
  ipcMain.handle(IPC_CHANNELS.addInjuryLog, (_event, entry: NewInjuryLog) =>
    offlineWrites.run('addInjuryLog', [entry])
  )
  ipcMain.handle(IPC_CHANNELS.deleteInjuryLog, (_event, id: number) =>
    offlineWrites.run('deleteInjuryLog', [id])
  )
  ipcMain.handle(
    IPC_CHANNELS.updateInjuryStatus,
    (_event, injuryId: string, status: Injury['status']) =>
      offlineWrites.run('updateInjuryStatus', [injuryId, status])
  )
  ipcMain.handle(IPC_CHANNELS.deleteInjury, (_event, id: string) =>
    offlineWrites.run('deleteInjury', [id])
  )
  ipcMain.handle(IPC_CHANNELS.getInjuryPlan, (_event, injuryId: string) =>
    db.getInjuryPlan(injuryId)
  )
  ipcMain.handle(
    IPC_CHANNELS.updateInjuryPlanStart,
    (_event, injuryId: string, planStartedAt: string) =>
      offlineWrites.run('updateInjuryPlanStart', [injuryId, planStartedAt])
  )
  ipcMain.handle(
    IPC_CHANNELS.updateInjuryStartedAt,
    (_event, injuryId: string, startedAt: string) =>
      offlineWrites.run('updateInjuryStartedAt', [injuryId, startedAt])
  )
  ipcMain.handle(IPC_CHANNELS.getInjuryPlanChecks, (_event, injuryId: string, fromDate: string) =>
    db.getInjuryPlanChecks(injuryId, fromDate)
  )
  ipcMain.handle(
    IPC_CHANNELS.setPlanItemCheck,
    (_event, itemId: string, doneDate: string, done: boolean) =>
      offlineWrites.run('setPlanItemCheck', [itemId, doneDate, done])
  )
  ipcMain.handle(IPC_CHANNELS.getHabits, () => db.getHabits())
  ipcMain.handle(IPC_CHANNELS.getHabitChecks, (_event, fromDate: string) =>
    db.getHabitChecks(fromDate)
  )
  ipcMain.handle(IPC_CHANNELS.addHabit, (_event, habit: NewHabit) =>
    offlineWrites.run('addHabit', [habit])
  )
  ipcMain.handle(IPC_CHANNELS.updateHabit, (_event, id: string, patch: HabitPatch) =>
    offlineWrites.run('updateHabit', [id, patch])
  )
  ipcMain.handle(IPC_CHANNELS.deleteHabit, (_event, id: string) =>
    offlineWrites.run('deleteHabit', [id])
  )
  ipcMain.handle(IPC_CHANNELS.promoteHabitVersion, (_event, id: string) =>
    db.promoteHabitVersion(id)
  )
  ipcMain.handle(IPC_CHANNELS.getExercises, () => db.getExercises())
  ipcMain.handle(IPC_CHANNELS.addExercise, (_event, name: string, bodyPart: GymBodyPart | null) =>
    offlineWrites.run('addExercise', [name, bodyPart])
  )
  ipcMain.handle(IPC_CHANNELS.getGymTemplates, () => db.getGymTemplates())
  ipcMain.handle(IPC_CHANNELS.addGymTemplate, (_event, template: NewGymTemplate) =>
    offlineWrites.run('addGymTemplate', [template])
  )
  ipcMain.handle(IPC_CHANNELS.updateGymTemplate, (_event, id: string, patch: GymTemplatePatch) =>
    offlineWrites.run('updateGymTemplate', [id, patch])
  )
  ipcMain.handle(IPC_CHANNELS.deleteGymTemplate, (_event, id: string) =>
    offlineWrites.run('deleteGymTemplate', [id])
  )
  ipcMain.handle(
    IPC_CHANNELS.createGymTemplateVersion,
    (_event, baseTemplateId: string, template: NewGymTemplate) =>
      offlineWrites.run('createGymTemplateVersion', [baseTemplateId, template])
  )
  ipcMain.handle(IPC_CHANNELS.getGymTemplateVersions, (_event, familyId: string) =>
    db.getGymTemplateVersions(familyId)
  )
  ipcMain.handle(IPC_CHANNELS.startGymTemplateRun, (_event, templateId: string) =>
    offlineWrites.run('startGymTemplateRun', [templateId])
  )
  ipcMain.handle(IPC_CHANNELS.completeGymTemplateRun, (_event, templateId: string) =>
    offlineWrites.run('completeGymTemplateRun', [templateId])
  )
  ipcMain.handle(IPC_CHANNELS.getGymSessions, (_event, fromIso: string, toIso: string) =>
    db.getGymSessions(fromIso, toIso)
  )
  ipcMain.handle(IPC_CHANNELS.addGymSession, (_event, session: NewGymSession) =>
    offlineWrites.run('addGymSession', [session])
  )
  ipcMain.handle(IPC_CHANNELS.updateGymSession, (_event, id: string, patch: GymSessionPatch) =>
    offlineWrites.run('updateGymSession', [id, patch])
  )
  ipcMain.handle(IPC_CHANNELS.deleteGymSession, (_event, id: string) =>
    offlineWrites.run('deleteGymSession', [id])
  )
  ipcMain.handle(IPC_CHANNELS.getGoals, () => db.getGoals())
  ipcMain.handle(IPC_CHANNELS.getGoalProgress, (_event, goalId: string) =>
    db.getGoalProgress(goalId)
  )
  ipcMain.handle(IPC_CHANNELS.addGoal, (_event, goal: NewGoal) => offlineWrites.run('addGoal', [goal]))
  ipcMain.handle(IPC_CHANNELS.updateGoal, (_event, id: string, patch: GoalPatch) =>
    offlineWrites.run('updateGoal', [id, patch])
  )
  ipcMain.handle(IPC_CHANNELS.deleteGoal, (_event, id: string) =>
    offlineWrites.run('deleteGoal', [id])
  )
  ipcMain.handle(IPC_CHANNELS.buildGoalMetric, (_event, goalId: string) =>
    chat.buildGoalMetric(goalId)
  )
  ipcMain.handle(IPC_CHANNELS.getProteinLog, (_event, fromDate: string, toDate: string) =>
    db.getProteinLog(fromDate, toDate)
  )
  ipcMain.handle(IPC_CHANNELS.addProtein, (_event, date: string, grams: number) =>
    offlineWrites.run('addProtein', [date, grams])
  )
  ipcMain.handle(IPC_CHANNELS.setProtein, (_event, date: string, grams: number) =>
    offlineWrites.run('setProtein', [date, grams])
  )
  ipcMain.handle(IPC_CHANNELS.getOfflineQueueStatus, () => offlineWrites.status())
  ipcMain.handle(IPC_CHANNELS.retryOfflineQueue, async () => {
    await offlineWrites.retryFailed()
    await offlineWrites.flush()
    return offlineWrites.status()
  })
  ipcMain.handle(IPC_CHANNELS.getDbStatus, () => db.getDbStatus())
  ipcMain.handle(IPC_CHANNELS.getLastIngestAt, () => db.getLastIngestAt())
  // The token never enters the renderer except inside this URL, and the URL
  // exists to leave the machine anyway (QR → the owner's phone).
  // GYMCARD_URL is the Vercel deployment (gymcard-web/), not the Supabase
  // function: Supabase rewrites text/html to text/plain on *.supabase.co
  // (anti-phishing), so the phone showed raw source. No Supabase fallback on
  // purpose — a missing var should hide the button, not QR a broken page.
  ipcMain.handle(IPC_CHANNELS.getGymCardUrl, () => {
    const base = process.env.GYMCARD_URL?.replace(/\/+$/, '')
    const token = process.env.GYMCARD_TOKEN
    if (!base || !token) return null
    return `${base}/?key=${token}`
  })
  ipcMain.handle(IPC_CHANNELS.getInsightCorrelations, () => db.getInsightCorrelations())
  ipcMain.handle(IPC_CHANNELS.getInsightModels, () => db.getInsightModels())
  ipcMain.handle(IPC_CHANNELS.runMetricsJob, () => runMetricsJob())
  ipcMain.handle(IPC_CHANNELS.chatStatus, () => chat.checkClaude())
  ipcMain.handle(IPC_CHANNELS.chatListSessions, () => db.listChatSessions())
  ipcMain.handle(IPC_CHANNELS.chatGetSession, (_event, id: string) => db.getChatSession(id))
  ipcMain.handle(IPC_CHANNELS.chatGetRuntime, () => chat.getChatRuntime())
  ipcMain.handle(IPC_CHANNELS.chatPickAttachments, async (event) => {
    const win = BrowserWindow.fromWebContents(event.sender)
    if (!win) throw new Error('no window for attachment picker')
    return chat.pickChatAttachments(win)
  })
  ipcMain.handle(IPC_CHANNELS.chatValidateAttachments, (_event, paths: unknown) =>
    chat.validateChatAttachments(paths)
  )
  ipcMain.handle(
    IPC_CHANNELS.chatSend,
    (
      event,
      sessionId: string | null,
      message: string,
      attachmentPaths: unknown,
      mode?: ChatMode
    ) => {
      const win = BrowserWindow.fromWebContents(event.sender)
      if (!win) throw new Error('no window for chat send')
      return chat.sendMessage(win, sessionId, message, attachmentPaths, mode)
    }
  )
  ipcMain.handle(IPC_CHANNELS.chatContinue, (event, sessionId: string) => {
    const win = BrowserWindow.fromWebContents(event.sender)
    if (!win) throw new Error('no window for chat continuation')
    return chat.continueMessage(win, sessionId)
  })
}

app.whenReady().then(async () => {
  electronApp.setAppUserModelId('com.healthanalytics.app')

  app.on('browser-window-created', (_, window) => {
    optimizer.watchWindowShortcuts(window)
  })

  setupTileProtocol()
  registerIpcHandlers()
  await chat.initializeChatRuntime()
  createWindow()

  void offlineWrites.flush()
  setInterval(() => { void offlineWrites.flush() }, 30_000)

  void refreshDockBadge()
  setInterval(refreshDockBadge, DOCK_BADGE_REFRESH_MS)

  app.on('activate', function () {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
  })
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit()
  }
})
