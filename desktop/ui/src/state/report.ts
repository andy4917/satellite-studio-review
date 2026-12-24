import { useEffect, useState } from 'react'
import { asError, call } from '../engine/client'
import type { JobRecord, Methods } from '../engine/contract'
import { readPlane } from '../map/source'
import { calm, morph } from '../ui/morph'
import { useApp } from './app'
import type { Loadable } from './study'

export type Reports = 'result.slope' | 'result.regions' | 'result.plates' | 'result.analysis' | 'result.engine'
const known = new Map<string, unknown>()
/** 끝난 작업의 보고서. 결과는 바뀌지 않으므로 한 번만 읽는다. */
export function useReport<M extends Reports>(method: M, job: JobRecord | null | undefined): Loadable<Methods[M]['result']> {
  const id = job?.status === 'successful' ? job.id : null, ready = useApp((state) => state.engine.kind === 'ready')
  const [state, setState] = useState<{ id: string | null; value: Loadable<Methods[M]['result']> }>({ id: null, value: { state: 'idle' } })
  useEffect(() => {
    if (!id || !ready || known.has(id)) return
    let gone = false
    const show = async (change: () => void) => { await calm(); if (gone) change(); else morph(change) }
    call(method, { projectId: job!.projectId, jobId: id } as never).then((value) => show(() => { known.set(id, value); setState({ id, value: { state: 'ready', value: value as Methods[M]['result'] } }) }),
      (error) => { if (asError(error).code !== 'engine_lost') void show(() => setState({ id, value: { state: 'error', error: asError(error) } })) })
    return () => { gone = true }
  }, [id, ready])
  if (!id) return { state: 'idle' }
  const value = known.get(id) as Methods[M]['result'] | undefined
  return value ? { state: 'ready', value } : state.id === id && state.value.state === 'error' ? state.value : { state: 'loading' }
}
export async function pathOf(job: JobRecord, name: string): Promise<string> {
  const found = (await call('job.results', { projectId: job.projectId, jobId: job.id })).products.find((entry) => entry.artifact.name === name)
  if (!found) throw new Error(`${name} 파일이 결과에 없습니다.`)
  return found.path
}
/** 결과로 남은 작은 격자. 구역 번호와 침하판이 덮는 칸을 읽는다. 읽는 중이면 undefined, 없거나 읽지 못했으면 null이다. */
export function useGridFile(job: JobRecord | null | undefined, name: string | null, grid: { height: number; width: number }): Int32Array | null | undefined {
  const [found, setFound] = useState<{ key: string; plane: Int32Array | null } | null>(null), key = job && name ? `${job.id}/${name}` : ''
  useEffect(() => {
    if (!key) return
    const abort = new AbortController()
    pathOf(job!, name!).then((path) => readPlane(path, grid.height, grid.width, abort.signal)).then((plane) => { if (!abort.signal.aborted) setFound({ key, plane }) }, () => { if (!abort.signal.aborted) setFound({ key, plane: null }) })
    return () => abort.abort()
  }, [key])
  return !key ? null : found?.key === key ? found.plane : undefined
}
