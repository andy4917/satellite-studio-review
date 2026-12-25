import { useEffect, useState } from 'react'
import { asError, call, type EngineError } from '../engine/client'
import type { JobRecord, Methods } from '../engine/contract'
import { readPlane } from '../map/source'
import { calm, morph } from '../ui/morph'
import { useApp } from './app'
import type { Loadable } from './study'

export type Reports = 'result.slope' | 'result.regions' | 'result.plates' | 'result.analysis' | 'result.engine'
type Result<M extends Reports> = Methods[M]['result']
type Plane = Int32Array | null
/** 결과와 함께 지도에 그리는 파일. 둘을 다 읽어야 결과를 읽은 것이다. */
const PLANE: { [M in Reports]?: (value: Result<M>) => string | null } = {
  'result.regions': (value) => value.selected ? 'regions.tif' : null,
  'result.plates': (value) => value.layouts[0]?.coverageMask ?? null
}
const KEPT = 2
const known = new Map<string, unknown>(), planes = new Map<string, Plane>()
function keep(id: string, plane: Plane) { planes.delete(id); planes.set(id, plane); if (planes.size > KEPT) planes.delete(planes.keys().next().value!) }

export interface Read<M extends Reports> { report: Loadable<Result<M>>; plane: Plane }
export function useReport<M extends Reports>(method: M, job: JobRecord | null | undefined, grid?: { height: number; width: number }): Read<M> {
  const id = job?.status === 'successful' ? job.id : null, ready = useApp((state) => state.engine.kind === 'ready')
  const [state, setState] = useState<{ id: string | null; plane?: Plane; error?: EngineError }>({ id: null }), mine = state.id === id ? state : null
  const nameOf = (value: Result<M>) => grid ? PLANE[method]?.(value) ?? null : null
  const value = id ? known.get(id) as Result<M> | undefined : undefined, plane = !value ? undefined : !nameOf(value) ? null : mine?.plane === undefined ? planes.get(id!) : mine.plane
  useEffect(() => {
    if (!id || !ready) return
    if (plane !== undefined) { setState({ id, plane }); return }
    const abort = new AbortController(), { signal } = abort
    const show = async (change: () => void) => { await calm(); if (signal.aborted) change(); else morph(change) }
    const read = async () => {
      const value = known.get(id) as Result<M> | undefined ?? await call(method, { projectId: job!.projectId, jobId: id } as never) as Result<M>, name = nameOf(value)
      const plane = name && !signal.aborted ? await pathOf(job!, name).then((path) => readPlane(path, grid!.height, grid!.width, signal)).catch((error) => { if (asError(error).code === 'engine_lost') throw error; return null }) : null
      if (signal.aborted) return
      await show(() => { known.set(id, value); if (name) keep(id, plane); setState({ id, plane }) })
    }
    read().catch((error) => { if (!signal.aborted && asError(error).code !== 'engine_lost') void show(() => setState({ id, error: asError(error) })) })
    return () => abort.abort()
  }, [id, ready])
  return { plane: plane ?? null, report: !id ? { state: 'idle' } : value && plane !== undefined ? { state: 'ready', value } : mine?.error ? { state: 'error', error: mine.error } : { state: 'loading' } }
}

export async function pathOf(job: JobRecord, name: string): Promise<string> {
  const found = (await call('job.results', { projectId: job.projectId, jobId: job.id })).products.find((entry) => entry.artifact.name === name)
  if (!found) throw new Error(`${name} 파일이 결과에 없습니다.`)
  return found.path
}
