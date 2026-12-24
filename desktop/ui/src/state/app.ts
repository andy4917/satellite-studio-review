import { create } from 'zustand'
import { asError, call, connect, disconnect, EngineError } from '../engine/client'
import { METHODS, type Capabilities, type ProjectIndex, type ResourceLimits } from '../engine/contract'
import { host, onHost, type AppInfo } from '../engine/host'
import type { Cell, Conditions } from './study'

export type Theme = 'system' | 'light' | 'dark'
export type Motion = 'system' | 'reduced'
export interface Settings {
  theme: Theme
  motion: Motion
  workspace: string | null
  python: string | null
  timeoutSeconds: number | null
  /** 왼쪽 메뉴를 접어 두었는지. */
  folded: boolean
  /** 오른쪽을 작게 줄이고 가운데를 넓게 보는지. */
  merged: boolean
  /** 마지막에 연 시각. 프로젝트 번호나 'file:경로'로 적는다. 저장소가 아니라 이 앱의 기록이다. */
  opened: Record<string, string>
  /** 프로젝트를 다시 열 때 이어서 볼 조건과 칸. */
  left: Record<string, { conditions: Conditions; point: Cell | null }>
}

export type EngineState =
  | { kind: 'starting' }
  | { kind: 'ready' }
  | { kind: 'missing' }
  | { kind: 'stopped'; error: EngineError }

export type Page = { name: 'home' } | { name: 'project'; id: string } | { name: 'velocity' } | { name: 'file' } | { name: 'catalog' } | { name: 'settings' }

export interface Toast {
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
  /** 작업 표시줄까지 덮은 전체 화면. */
  full: boolean
  toasts: Toast[]
}

/** 설정을 다 읽기 전에도 색이 맞도록 네이티브 창이 저장된 주제를 주소에 붙여 준다. */
const defaults: Settings = {
  theme: (/^#(light|dark)$/.exec(location.hash)?.[1] as Theme | undefined) ?? 'system', motion: 'system', workspace: null, python: null, timeoutSeconds: null, folded: false, merged: false, opened: {}, left: {}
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
  // 잘 끝났다는 알림은 마지막 것 하나면 된다. 문제를 알리는 것은 스스로 사라질 때까지 남긴다.
  set({ toasts: [...get().toasts.filter((item) => item.tone === 'bad').slice(-2), { ...content, id }] })
  setTimeout(() => dismissToast(id), seconds * 1000)
}
export const dismissToast = (id: number) => set({ toasts: get().toasts.filter((item) => item.id !== id) })

/** 지도 한 조각의 칸 수. 엔진의 한도가 이보다 작으면 지도를 읽을 수 없다. 구역 수의 한도를 말하지 않는 엔진도 이 화면과 맞지 않는다. */
const PREVIEW_CELLS = 256 * 256
const connected = new Set<() => void>()
/** 엔진이 새로 연결될 때마다 다시 읽어야 하는 화면이 등록한다. */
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
    if (capabilities.version !== 1 || missing.length || limits.previewCells < PREVIEW_CELLS || !(limits.regionMaxK > 1))
      return set({ engine: { kind: 'stopped', error: new EngineError('engine_incompatible', `계약 버전 ${capabilities.version}, 없는 기능 ${missing.length}개`) } })
    set({ engine: { kind: 'ready' }, capabilities, limits, workspace: started.workspace, offline: capabilities.offline })
    void loadProjects()
    connected.forEach((listener) => listener())
  } catch (error) {
    // 엔진이 먼저 끝났다면 그 이유가 더 정확하다.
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
    } catch { /* 진단 문장은 JSON이 아닐 수 있다. */ }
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
