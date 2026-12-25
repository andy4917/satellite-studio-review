import { create } from 'zustand'
import { asError, call, connect, disconnect, EngineError } from '../engine/client'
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
  terrain: { files: [], emphasis: 0, raised: {} }
}

export const useApp = create<AppStore>(() => ({
  info: null, settings: defaults, engine: { kind: 'starting' }, offline: true, capabilities: null, limits: null, workspace: '',
  projects: null, projectsError: null, page: { name: 'home' }, full: false, toasts: []
}))
const { getState: get, setState: set } = useApp

let saving: ReturnType<typeof setTimeout> | undefined
export function updateSettings(patch: Partial<Settings>) {
  set({ settings: { ...get().settings, ...patch } })
  clearTimeout(saving)
  saving = setTimeout(() => void host('settings.save', { ...get().settings }).catch(() =>
    toast({ tone: 'bad', title: '설정을 저장하지 못했습니다', detail: '앱 자료 폴더의 권한과 남은 공간을 확인하세요.' })), 300)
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

let currentEpoch = -1
export async function startEngine(patch: { offline?: boolean } = {}) {
  const { settings } = get()
  const offline = patch.offline ?? get().offline
  disconnect('엔진을 다시 연결하고 있습니다.')
  set({ engine: { kind: 'starting' }, offline })
  try {
    const started = await host('engine.start', {
      offline, workspace: settings.workspace ?? undefined, python: settings.python ?? undefined,
      timeoutSeconds: settings.python ? settings.timeoutSeconds ?? undefined : undefined
    })
    if (started.state === 'missing') return set({ engine: { kind: 'missing' } })
    if (started.state === 'blocked') return set({ engine: { kind: 'stopped', error: new EngineError('engine_blocked', started.detail) } })
    currentEpoch = started.epoch
    connect(started.epoch)
    const [capabilities, limits] = await Promise.all([call('system.describe', {}), call('system.limits', {})])
    const missing = METHODS.filter((method) => !capabilities.methods.includes(method))
    if (capabilities.version !== 1 || missing.length || limits.previewCells < TILE_CELLS || !(limits.regionMaxK > 1))
      return set({ engine: { kind: 'stopped', error: new EngineError('engine_incompatible', `계약 버전 ${capabilities.version}, 없는 기능 ${missing.length}개`) } })
    set({ engine: { kind: 'ready' }, capabilities, limits, workspace: started.workspace, offline: capabilities.offline })
    void loadProjects()
    connected.forEach((listener) => listener())
  } catch (error) {
    if (get().engine.kind === 'starting') set({ engine: { kind: 'stopped', error: asError(error) } })
  }
}

onHost('engine.exit', ({ epoch, code, detail }) => {
  if (epoch !== currentEpoch && get().engine.kind === 'ready') return
  let error = new EngineError('engine_exit', detail || `종료 코드 ${code}`)
  for (const line of detail.split('\n').reverse()) {
    try {
      const parsed = JSON.parse(line) as { code?: string; message?: string }
      if (parsed.code) { error = new EngineError(parsed.code, parsed.message ?? ''); break }
    } catch { }
  }
  set({ engine: { kind: 'stopped', error } })
  disconnect()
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
