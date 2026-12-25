import { create } from 'zustand'
import { asError, call, connect, disconnect, EngineError } from '../engine/client'
import { answered, asked, exited, lost, NONE } from '../engine/epoch'
import { METHODS, type Capabilities, type ProjectIndex, type ResourceLimits } from '../engine/contract'
import { host, onHost, type AppInfo } from '../engine/host'
import { TILE_CELLS } from '../map/atlas'
import type { Cell, Conditions } from './study'
import type { TerrainSettings } from './terrain'

export type Theme = 'system' | 'light' | 'dark'
type Motion = 'system' | 'reduced'
export interface Settings {
  theme: Theme
  motion: Motion
  workspace: string | null
  python: string | null
  timeoutSeconds: number | null
  folded: boolean
  merged: boolean
  opened: Record<string, string>
  left: Record<string, { conditions: Conditions; point: Cell | null }>
  terrain: TerrainSettings
  /** 배경 지도를 받을지. 아직 묻지 않았으면 null이다. */
  ground: boolean | null
}

type EngineState =
  | { kind: 'starting' }
  | { kind: 'ready' }
  | { kind: 'missing' }
  | { kind: 'stopped'; error: EngineError }

type Page = { name: 'home' } | { name: 'project'; id: string } | { name: 'velocity' } | { name: 'file' } | { name: 'catalog' } | { name: 'settings' }

interface Toast {
  id: number
  tone: 'good' | 'caution' | 'bad' | 'plain'
  title: string
  detail?: string
  action?: { label: string; folder?: boolean; run: () => void }
}

interface AppStore {
  /** 첫 장면이 끝나고 메뉴와 본문이 나왔는지. */
  begun: boolean
  info: AppInfo | null
  settings: Settings
  engine: EngineState
  offline: boolean
  capabilities: Capabilities | null
  limits: ResourceLimits | null
  workspace: string
  projects: ProjectIndex | null
  projectsError: EngineError | null
  page: Page
  full: boolean
  toasts: Toast[]
}

const defaults: Settings = {
  theme: (/^#(light|dark)$/.exec(location.hash)?.[1] as Theme | undefined) ?? 'system', motion: 'system', workspace: null, python: null, timeoutSeconds: null, folded: false, merged: false, opened: {}, left: {},
  terrain: { files: [], emphasis: 0, raised: {} }, ground: null
}

export const useApp = create<AppStore>(() => ({
  begun: false, info: null, settings: defaults, engine: { kind: 'starting' }, offline: true, capabilities: null, limits: null, workspace: '',
  projects: null, projectsError: null, page: { name: 'home' }, full: false, toasts: []
}))
const { getState: get, setState: set } = useApp

let saving: ReturnType<typeof setTimeout> | undefined
let pendingGround: symbol | null = null
const saveFailed = () => toast({ tone: 'bad', title: '설정을 저장하지 못했습니다', detail: '저장 공간과 권한을 확인하세요.' })
const persist = () => host('settings.save', { ...get().settings })
const save = () => persist().catch(saveFailed)
export function updateSettings(patch: Partial<Settings>) {
  set({ settings: { ...get().settings, ...patch } })
  clearTimeout(saving)
  if (patch.ground === false) {
    pendingGround = null
    void save()
  } else saving = setTimeout(() => void save(), 300)
}
export async function layGround(on: boolean) {
  if (!on) return updateSettings({ ground: false })
  clearTimeout(saving)
  const request = pendingGround = Symbol()
  const before = get().settings
  try {
    await host('settings.save', { ...before, ground: true })
  } catch {
    if (pendingGround !== request) return
    pendingGround = null
    // 호스트는 파일을 기록하기 전에 통신 허용 여부부터 바꾸므로 실패하면 기존 설정을 다시 보낸다.
    saveFailed()
    await persist().catch(() => {})
    return
  }
  if (pendingGround !== request) return
  pendingGround = null
  const current = get().settings
  set({ settings: { ...current, ground: true } })
  if (current !== before) void save()
}

let toastId = 0
export function toast(content: Omit<Toast, 'id'>, seconds = content.tone === 'bad' ? 12 : 6) {
  const id = ++toastId
  set({ toasts: [...get().toasts.filter((item) => item.tone === 'bad').slice(-2), { ...content, id }] })
  setTimeout(() => dismissToast(id), seconds * 1000)
}
export const dismissToast = (id: number) => set({ toasts: get().toasts.filter((item) => item.id !== id) })

const connected = new Set<() => void>()
export function onConnected(listener: () => void) { connected.add(listener); return () => void connected.delete(listener) }

let epochs = NONE, fault: EngineError | null = null
function stopIfLost() {
  if (!lost(epochs)) return false
  set({ engine: { kind: 'stopped', error: fault! } })
  disconnect()
  return true
}
export async function startEngine(patch: { offline?: boolean } = {}) {
  const { settings } = get()
  const offline = patch.offline ?? get().offline
  disconnect('엔진을 다시 연결하고 있습니다.')
  set({ engine: { kind: 'starting' }, offline })
  epochs = asked(epochs)
  try {
    const started = await host('engine.start', {
      offline, workspace: settings.workspace ?? undefined, python: settings.python ?? undefined,
      timeoutSeconds: settings.python ? settings.timeoutSeconds ?? undefined : undefined
    })
    if (started.state === 'missing') return set({ engine: { kind: 'missing' } })
    if (started.state === 'blocked') return set({ engine: { kind: 'stopped', error: new EngineError('engine_blocked', started.detail) } })
    epochs = answered(epochs, started.epoch)
    if (stopIfLost()) return
    connect(started.epoch)
    const [capabilities, limits] = await Promise.all([call('system.describe', {}), call('system.limits', {})])
    const missing = METHODS.filter((method) => !capabilities.methods.includes(method))
    if (capabilities.version !== 1 || missing.length || limits.previewCells < TILE_CELLS || !(limits.regionMaxK > 1))
      return set({ engine: { kind: 'stopped', error: new EngineError('engine_incompatible', `계약 버전 ${capabilities.version}, 없는 기능 ${missing.length}개`) } })
    set({ engine: { kind: 'ready' }, capabilities, limits, workspace: started.workspace, offline: capabilities.offline })
    connected.forEach((listener) => listener())
    await loadProjects()
  } catch (error) {
    if (get().engine.kind === 'starting') set({ engine: { kind: 'stopped', error: asError(error) } })
  }
}

onHost('engine.exit', ({ epoch, code, detail }) => {
  let error = new EngineError('engine_exit', detail || `종료 코드 ${code}`)
  for (const line of detail.split('\n').reverse()) {
    try {
      const parsed = JSON.parse(line) as { code?: string; message?: string }
      if (parsed.code) { error = new EngineError(parsed.code, parsed.message ?? ''); break }
    } catch { }
  }
  epochs = exited(epochs, epoch)
  if (epoch === epochs.ended) fault = error
  stopIfLost()
})

export async function loadProjects() {
  try { set({ projects: await call('project.list', {}), projectsError: null }) }
  catch (error) { if (asError(error).code !== 'engine_lost') set({ projectsError: asError(error) }) }
}

export async function boot() {
  const info = await host('app.ready', {})
  set({ info, full: info.full, settings: { ...defaults, ...info.settings } as Settings })
  await startEngine()
  return info
}

export const fill = async (on: boolean) => { await host('window.full', { on }); set({ full: on }) }
export const go = (page: Page) => set({ page })
export const markOpened = (key: string) => updateSettings({ opened: { ...get().settings.opened, [key]: new Date().toISOString() } })
