import type { Failure, Methods } from './contract'
import { engineLines } from './host'

export type Method = keyof Methods
export type Params<M extends Method> = Methods[M]['params']
export type Result<M extends Method> = Methods[M]['result']

export class EngineError extends Error {
  constructor(readonly code: string, message: string, readonly retryable = false, readonly exitCode: number | null = null) { super(message) }
  static from(error: Failure) { return new EngineError(error.code, error.message, error.retryable, error.exitCode ?? null) }
}

export const isAbort = (error: unknown) => error instanceof DOMException && error.name === 'AbortError'
export const asError = (error: unknown): EngineError =>
  error instanceof EngineError ? error
    : new EngineError((error as { code?: string }).code ?? 'client_error', error instanceof Error ? error.message : String(error))

export interface CallOptions {
  signal?: AbortSignal
  /** 지도 조각처럼 양이 많은 조회. 사용자가 방금 요청한 조회보다 뒤에 보낸다. */
  background?: boolean
  /** true면 취소 신호를 보낸 뒤 엔진의 실제 응답이 올 때까지 기다린다. */
  settle?: boolean
}

interface Entry {
  id: string
  method: Method
  line: string
  background: boolean
  settle: boolean
  signal?: AbortSignal
  resolve: (value: never) => void
  reject: (error: unknown) => void
}

// 엔진은 동시 요청을 16개까지 받는다. 취소와 중지는 이 한도 밖에서 처리된다.
const SLOTS = 12
const BACKGROUND_SLOTS = 2
const CONTROL: ReadonlySet<Method> = new Set(['request.cancel', 'job.dismiss'])

let epoch = -1
let sequence = 0
let queue: Entry[] = []
const active = new Map<string, Entry>()

engineLines.listen((from, line) => {
  if (from !== epoch) return
  let message: { id: string | null; ok: boolean; result: never; error: Failure }
  try { message = JSON.parse(line) } catch { return }
  const entry = message.id === null ? undefined : active.get(message.id)
  if (!entry) return
  active.delete(entry.id)
  if (message.ok) entry.resolve(message.result)
  else entry.reject(entry.signal?.aborted && message.error.code === 'cancelled' ? new DOMException('', 'AbortError') : EngineError.from(message.error))
  pump()
})

function transmit(entry: Entry) {
  active.set(entry.id, entry)
  engineLines.send(epoch, entry.line)
}

function pump() {
  if (epoch < 0) return
  let background = 0
  for (const entry of active.values()) if (entry.background) background++
  while (active.size < SLOTS) {
    let index = queue.findIndex((entry) => !entry.background)
    if (index < 0 && background < BACKGROUND_SLOTS) index = queue.length ? 0 : -1
    if (index < 0) return
    const [entry] = queue.splice(index, 1)
    if (entry!.background) background++
    transmit(entry!)
  }
}

export function connect(next: number) { epoch = next; pump() }

/** 엔진이 끝나면 답을 받을 수 없는 요청을 모두 실패로 돌려준다. */
export function disconnect(reason = '엔진 연결이 끊겼습니다.') {
  epoch = -1
  const lost = [...active.values(), ...queue]
  active.clear()
  queue = []
  for (const entry of lost) entry.reject(new EngineError('engine_lost', reason, true))
}

export function call<M extends Method>(method: M, params: Params<M>, options: CallOptions = {}): Promise<Result<M>> {
  const { signal, background = false, settle = false } = options
  if (epoch < 0) return Promise.reject(new EngineError('engine_lost', '엔진이 연결되어 있지 않습니다.', true))
  if (signal?.aborted) return Promise.reject(new DOMException('', 'AbortError'))
  return new Promise<Result<M>>((resolve, reject) => {
    const id = `ui-${++sequence}`
    const entry: Entry = {
      id, method, background, settle, signal, line: JSON.stringify({ version: 1, id, method, params }),
      resolve: resolve as (value: never) => void, reject
    }
    signal?.addEventListener('abort', () => {
      if (queue.includes(entry)) {
        queue = queue.filter((other) => other !== entry)
        reject(new DOMException('', 'AbortError'))
      } else if (active.has(id)) {
        void call('request.cancel', { requestId: id }).catch(() => {})
        if (!settle) reject(new DOMException('', 'AbortError'))
      }
    }, { once: true })
    if (CONTROL.has(method)) transmit(entry)
    else { queue.push(entry); pump() }
  })
}
