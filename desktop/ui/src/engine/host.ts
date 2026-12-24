/** 네이티브 창과의 연결. 엔진이 보낸 줄은 해석하지 않고 그대로 넘겨받는다. */

interface WebView {
  postMessage(message: string): void
  postMessageWithAdditionalObjects(message: string, objects: ArrayLike<unknown>): void
  addEventListener(type: 'message', listener: (event: MessageEvent<string>) => void): void
}

declare global {
  interface Window { chrome?: { webview?: WebView } }
}

export interface HostEvents {
  'engine.exit': { epoch: number; code: number; detail: string }
  drop: { paths: string[] }
  closing: Record<string, never>
}

export interface AppInfo {
  version: string
  data: string
  defaultWorkspace: string
  engine: string | null
  examples: boolean
  contract: string | null
  webview: string
  settings: Record<string, unknown>
  full: boolean
  open: string | null
}

export type EngineStart =
  | { state: 'started'; epoch: number; workspace: string; pid: number }
  | { state: 'missing'; epoch: number }
  | { state: 'blocked'; epoch: number; detail: string }

interface HostCalls {
  'app.ready': { args: Record<string, never>; result: AppInfo }
  'app.exit': { args: Record<string, never>; result: null }
  /** 닫으라는 말을 들었다. 이 답이 없으면 창이 스스로 닫을지 묻는다. */
  'app.closing': { args: Record<string, never>; result: null }
  'settings.save': { args: Record<string, unknown>; result: null }
  'engine.start': { args: { workspace?: string; offline: boolean; python?: string; timeoutSeconds?: number }; result: EngineStart }
  'engine.stop': { args: Record<string, never>; result: null }
  'dialog.open': { args: { title: string; filter?: string; multiple?: boolean; folder?: boolean }; result: string[] | null }
  'file.save': { args: { source: string; suggested: string; sha256: string }; result: string | null }
  'file.reveal': { args: { path: string }; result: null }
  'examples.prepare': { args: Record<string, never>; result: string }
  'window.style': { args: { dark: boolean; caption: string; ink: string }; result: null }
  'window.full': { args: { on: boolean }; result: null }
  'window.title': { args: { title: string }; result: null }
}

export class HostError extends Error {
  constructor(readonly code: string, message: string) { super(message) }
}

const view = window.chrome?.webview
const pending = new Map<number, { resolve: (value: never) => void; reject: (error: HostError) => void }>()
const listeners = new Map<string, Set<(data: never) => void>>()
let sequence = 0
let onLine: (epoch: number, line: string) => void = () => {}


view?.addEventListener('message', ({ data }) => {
  if (data[0] === 'L') {
    const split = data.indexOf('\t')
    onLine(Number(data.slice(1, split)), data.slice(split + 1))
    return
  }
  const message = JSON.parse(data.slice(1)) as
    | { event: string; data: never }
    | { id: number; ok: true; result: never }
    | { id: number; ok: false; error: { code: string; message: string } }
  if ('event' in message) {
    listeners.get(message.event)?.forEach((listener) => listener(message.data))
    return
  }
  const entry = pending.get(message.id)
  pending.delete(message.id)
  if (message.ok) entry?.resolve(message.result)
  else entry?.reject(new HostError(message.error.code, message.error.message))
})

export function host<K extends keyof HostCalls>(name: K, args: HostCalls[K]['args']): Promise<HostCalls[K]['result']> {
  if (!view) return Promise.reject(new HostError('host_unavailable', 'SatSonar 창에서만 사용할 수 있습니다.'))
  return new Promise((resolve, reject) => {
    const id = ++sequence
    pending.set(id, { resolve, reject })
    view.postMessage(JSON.stringify({ id, name, args }))
  })
}

export function onHost<K extends keyof HostEvents>(name: K, listener: (data: HostEvents[K]) => void): () => void {
  const set = listeners.get(name) ?? new Set()
  listeners.set(name, set)
  set.add(listener as (data: never) => void)
  return () => void set.delete(listener as (data: never) => void)
}

export const engineLines = {
  listen(listener: (epoch: number, line: string) => void) { onLine = listener },
  send(epoch: number, line: string) { view?.postMessage(`L${epoch}\t${line}`) }
}

/** 웹 화면은 끌어다 놓은 파일의 실제 경로를 볼 수 없다. 창이 경로를 돌려준다. */
export function resolveDrop(files: FileList) {
  if (files.length) view?.postMessageWithAdditionalObjects('drop', files)
}
