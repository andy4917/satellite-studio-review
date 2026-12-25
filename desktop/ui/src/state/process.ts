import { create } from 'zustand'
import { asError, call, type EngineError } from '../engine/client'
import type { JobRecord, Methods } from '../engine/contract'
import { loadProjects } from './app'
import { createNamed } from './open'
import { follow, onRecord } from './study'

type Kind = 'engine.hyp3.run' | 'engine.gunw.run' | 'engine.sme2.run'
export const useProcess = create<{ job: JobRecord | null; error: EngineError | null; starting: boolean }>(() => ({ job: null, error: null, starting: false }))
onRecord((job) => { if (useProcess.getState().job?.id === job.id) useProcess.setState({ job }) })
export async function process<M extends Kind>(method: M, params: Omit<Methods[M]['params'], 'projectId' | 'jobId'>, name: string) {
  useProcess.setState({ job: null, error: null, starting: true })
  try {
    const project = await createNamed(name), job = await call(method, { ...params, projectId: project.id, jobId: crypto.randomUUID() } as unknown as Methods[M]['params']) as JobRecord
    useProcess.setState({ job, starting: false })
    void loadProjects()
    await follow(job)
  } catch (error) { useProcess.setState({ error: asError(error), starting: false }) }
}
