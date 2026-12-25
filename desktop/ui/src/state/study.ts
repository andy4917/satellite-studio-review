import { create } from 'zustand'
import { asError, call, isAbort, type EngineError } from '../engine/client'
import { calm, morph } from '../ui/morph'
import type { Dataset, FieldReport, GeoBounds, JobIndex, JobRecord, Methods, PlateReport, Project, ReadingDetails, StudyDraft, StudyExport, StudyPlan, StudyReview, StudyRun } from '../engine/contract'
import type { Labels } from '../map/renderer'
import { count, explain, isActive, MEASURES, place, PROCESSES, type Measure } from '../engine/text'
import { go, markOpened, onConnected, toast, updateSettings, useApp } from './app'

export interface Cell { row: number; column: number }
export const sameCell = (a: Cell | null | undefined, b: Cell | null | undefined) => a?.row === b?.row && a?.column === b?.column

export interface Conditions {
  datasetId: string
  measure: Measure
  start: string
  end: string
  minimumSamples: number
  exclude: string[]
  chosen?: { exclude: string[]; minimumSamples: number }
  referencePoint: Cell | null
  referenceDate: string | null
}
export type LayerName = 'value' | 'support' | 'samples' | 'rmse' | 'network' | 'status' | 'std' | 'coherence'
export type Loadable<T> = { state: 'idle' } | { state: 'loading' } | { state: 'ready'; value: T } | { state: 'error'; error: EngineError }

export interface PointReading {
  cell: Cell
  conditions: Conditions
  details: ReadingDetails
}
export interface Box { row: number; column: number; height: number; width: number }
export interface Overlay {
  plates?: PlateReport['layouts'][number]['stations']
  ends?: [Cell, Cell]
  survey?: Array<{ id: string; cell: Cell }>
  bounds?: Box | null
  reference?: Cell | null
}
export type Tool = 'compare' | 'slope' | 'regions' | 'decompose' | 'jobs'
export interface Picking { prompt: string; mode: 'cell' | 'box'; pick: (cell: Cell, box?: Box) => void }
export interface Saving { conditions: Conditions; stage: 'checking' | 'stopping' | 'running' | 'failed'; job: JobRecord | null; error: EngineError | null }

interface StudyStore {
  project: Project | null
  opening: string | null
  openError: EngineError | null
  jobs: JobRecord[]
  opened: string | null
  unreadable: JobIndex['unreadableJobs']
  datasetId: string | null
  bounds: GeoBounds | null
  conditions: Conditions | null
  past: Conditions[]
  point: Cell | null
  pins: Cell[]
  reading: Loadable<PointReading>
  reviews: Record<string, Loadable<StudyReview>>
  saving: Saving | null
  layer: LayerName
  example: boolean | null
  panel: Tool | null
  overlay: Overlay
  labels: Labels
  comparison: { jobId: string; report: FieldReport; station: string } | null
  surveyPath: string
  picking: Picking | null
  refused: { process: string; error: EngineError } | null
  seen: Conditions | null
  damaged: string[]
  zipping: boolean
  asking: 'reference' | 'direction' | null
}
const empty: StudyStore = {
  project: null, opening: null, openError: null, jobs: [], unreadable: [], datasetId: null, bounds: null, conditions: null, past: [], point: null, pins: [], reading: { state: 'idle' },
  reviews: {}, saving: null, layer: 'value', example: null, panel: null, overlay: {}, labels: {}, comparison: null, surveyPath: '', picking: null, refused: null, opened: null, seen: null, damaged: [], zipping: false, asking: null
}
export const useStudy = create<StudyStore>(() => empty)
const { getState: get, setState: set } = useStudy
export const setStudy = set
export const ask = (asking: StudyStore['asking']) => { if (useApp.getState().settings.merged) updateSettings({ merged: false }); set({ asking }) }
export const dataset = (state = get()): Dataset | null => state.project?.datasets.find((item) => item.id === state.datasetId) ?? null

/** 원본이 등록한 뒤 바뀌었으면 읽기 오류의 내용보다 그 사실이 진짜 이유다. 엔진에 원본을 확인시켜 가려낸다. */
export async function trueCause(reason: unknown, key: { projectId: string; datasetId: string }): Promise<unknown> {
  if (isAbort(reason) || !/^(raster_.*|invalid_data|io_error|not_found|permission_denied)$/.test(asError(reason).code)) return reason
  try { await call('dataset.verify', { projectId: key.projectId, datasetId: key.datasetId }, { background: true }) } catch (found) { if (['source_changed', 'source_unavailable'].includes(asError(found).code)) return found }
  return reason
}
const complain = (error: unknown) => {
  if (isAbort(error) || asError(error).code === 'engine_lost') return
  const text = explain(asError(error))
  toast({ tone: 'bad', title: text.title, detail: text.detail || text.action })
}

export function defaults(item: Dataset): Conditions {
  return {
    datasetId: item.id, measure: item.dates.length > 2 ? 'velocity' : item.dates.length === 2 ? 'change' : 'epoch',
    start: item.dates[0]!, end: item.dates.at(-1)!, minimumSamples: Math.min(3, Math.max(2, item.dates.length)), exclude: [], referencePoint: null, referenceDate: null
  }
}
export function sameConditions(a: Conditions, b: Conditions): boolean {
  return a.datasetId === b.datasetId && a.measure === b.measure && a.end === b.end && (a.measure === 'epoch' || a.start === b.start) &&
    (a.measure !== 'velocity' || (a.minimumSamples === b.minimumSamples && a.exclude.length === b.exclude.length && a.exclude.every((date) => b.exclude.includes(date)))) &&
    sameCell(a.referencePoint, b.referencePoint) && a.referenceDate === b.referenceDate
}
export const periodOf = (c: Conditions) => c.measure === 'epoch' ? { measure: c.measure, start: null, end: c.end }
  : c.measure === 'change' ? { measure: c.measure, start: c.start, end: c.end }
  : { measure: c.measure, start: c.start, end: c.end, minimumSamples: c.minimumSamples, exclude: c.exclude.length ? [...c.exclude].sort() : null }
/** 원본에 적힌 기준점을 연 영역의 칸 번호로 바꾼 것. 파일에는 늘 원본 격자의 번호로 적혀 있다. 영역 밖이면 'outside', 적혀 있지 않으면 null이다. */
export function nativeOf({ reference, grid, input }: Dataset): Cell | 'outside' | null {
  if (reference?.row == null || reference.column == null) return null
  const row = reference.row - (input.window?.row ?? 0), column = reference.column - (input.window?.column ?? 0)
  return row >= 0 && column >= 0 && row < grid.height && column < grid.width ? { row, column } : 'outside'
}
export const relativeOf = (c: Conditions) => c.referencePoint || c.referenceDate ? { point: c.referencePoint, date: c.referenceDate } : null
const draftOf = (c: Conditions, focus: Cell | null): StudyDraft => ({ projectId: get().project!.id, datasetId: c.datasetId, period: periodOf(c), focus, relativeTo: relativeOf(c) })

export const jobConditions = (job: JobRecord | undefined): Conditions | null => {
  if (job?.process !== 'study.run') return null
  const { period, relativeTo, datasetId } = (job.parameters as StudyRun).draft
  const item = get().project?.datasets.find((entry) => entry.id === datasetId)
  return item ? {
    datasetId, measure: period.measure, start: period.start ?? item.dates[0]!, end: period.end ?? item.dates.at(-1)!, minimumSamples: period.minimumSamples ?? 3,
    exclude: period.exclude ?? [], referencePoint: relativeTo?.point ?? null, referenceDate: relativeTo?.date ?? null
  } : null
}
const savedMaps = (jobs: JobRecord[]) => jobs.filter((job) => job.process === 'study.run' && job.status === 'successful' && !get().damaged.includes(job.id))
const savedAs = (jobs: JobRecord[], c: Conditions) => savedMaps(jobs).filter((job) => { const saved = jobConditions(job); return saved !== null && sameConditions(saved, c) })
export const savedFor = (jobs: JobRecord[], c: Conditions | null, focus?: Cell | null) => c ? savedAs(jobs, c).find((job) => focus === undefined || sameCell(focusOf(job), focus)) ?? null : null
export const recalculate = () => set({ damaged: [...get().damaged, ...savedAs(get().jobs, get().conditions!).map(({ id }) => id)] })
export const focusOf = (job: JobRecord): Cell | null => (job.parameters as StudyRun).draft.focus ?? null

export const includedDates = (c: Conditions, dates: string[]) => c.measure === 'epoch' ? [c.end]
  : c.measure === 'change' ? [c.start, c.end] : dates.filter((date) => date >= c.start && date <= c.end && !c.exclude.includes(date))

export function edit(patch: Partial<Conditions>, merge = false) {
  const before = get().conditions, item = dataset()
  if (!before || !item) return
  const next = { ...before, ...patch }
  if (next.start >= next.end && next.measure !== 'epoch') {
    const index = item.dates.indexOf(patch.end ?? next.start)
    if (patch.end) next.start = item.dates[Math.max(0, index - 1)]!
    else next.end = item.dates[Math.min(item.dates.length - 1, index + 1)]!
    if (next.start >= next.end) return
  }
  const had = before.chosen ?? before, whole = !!patch.exclude && !!patch.start
  const chosen = {
    minimumSamples: patch.minimumSamples ?? had.minimumSamples,
    exclude: whole ? patch.exclude! : patch.exclude ? [...had.exclude.filter((date) => !before.exclude.includes(date)), ...patch.exclude] : had.exclude
  }
  next.exclude = chosen.exclude.filter((date) => date > next.start && date < next.end)
  const available = item.dates.filter((date) => date >= next.start && date <= next.end).length
  next.minimumSamples = Math.max(2, Math.min(chosen.minimumSamples, available - next.exclude.length))
  next.chosen = next.minimumSamples === chosen.minimumSamples && next.exclude.length === chosen.exclude.length ? undefined : chosen
  if (!sameConditions(before, next)) apply(next, merge ? get().past : [...get().past.slice(-49), before])
}
function apply(conditions: Conditions, past = [...get().past, get().conditions!], point = get().point) {
  set({ conditions, past, point, saving: get().saving?.stage === 'failed' ? null : get().saving, comparison: null })
  keep()
  refreshReading()
}
export function undo() {
  const { past } = get()
  if (past.length) apply(past.at(-1)!, past.slice(0, -1))
}
const keep = () => {
  const { project, conditions, point } = get()
  if (project && conditions) updateSettings({ left: { ...useApp.getState().settings.left, [project.id]: { conditions, point } } })
}

export const show = (panel: Tool | null) => { if (panel !== get().panel) set({ panel, overlay: {}, labels: {}, picking: null, refused: null, opened: null, pins: [] }) }

export function pin(cell: Cell) {
  const { pins, point } = get(), now = pins.length ? pins : point ? [point] : []
  const next = now.some((entry) => sameCell(entry, cell)) ? now.filter((entry) => !sameCell(entry, cell)) : [...now, cell]
  if (next.length > 3) return toast({ tone: 'plain', title: '세 칸까지 비교할 수 있습니다' })
  if (next.length < 2) { set({ pins: [] }); return select(next[0] ?? null) }
  set({ pins: next })
}

let readingAbort: AbortController | null = null
let readingTimer: ReturnType<typeof setTimeout> | undefined
export function select(cell: Cell | null) {
  if (cell && sameCell(cell, get().point) && get().reading.state !== 'error') return set({ pins: [] })
  set({ point: cell, pins: [] })
  keep()
  refreshReading()
}
function refreshReading() {
  readingAbort?.abort()
  clearTimeout(readingTimer)
  const { point, conditions, project } = get()
  if (!point || !conditions || !project) return set({ reading: { state: 'idle' } })
  const { signal } = readingAbort = new AbortController()
  readingTimer = setTimeout(async () => {
    set({ reading: { state: 'loading' } })
    const key = { projectId: project.id, datasetId: conditions.datasetId }
    try {
      const details = await call('analysis.reading', { ...key, point, period: periodOf(conditions), relativeTo: relativeOf(conditions) }, { signal })
      if (!signal.aborted) set({ reading: { state: 'ready', value: { cell: point, conditions, details } } })
    } catch (reason) {
      const error = await trueCause(reason, key)
      if (!isAbort(error) && !signal.aborted) set({ reading: { state: 'error', error: asError(error) } })
    }
  }, 50)
}

const PATIENCE = 250, POLL = 250
let opens = 0
export async function openProject(id: string, panel: Tool | null = null): Promise<boolean> {
  if (get().project?.id === id && useApp.getState().engine.kind === 'ready') { go({ name: 'project', id }); show(panel); void reloadProject(); return true }
  const mine = ++opens, page = useApp.getState().page
  const wait = () => { set({ ...empty, opening: id }); go({ name: 'project', id }) }
  const late = setTimeout(wait, PATIENCE)
  try {
    const detail = await call('project.open', { projectId: id })
    if (mine !== opens) return false
    const now = useApp.getState().page
    if (now !== page && !(now.name === 'project' && now.id === id)) return false
    set({ ...empty, project: detail.project, jobs: detail.jobs, unreadable: detail.unreadableJobs })
    go({ name: 'project', id })
    markOpened(id)
    const left = useApp.getState().settings.left[id], last = jobConditions(savedMaps(detail.jobs)[0])
    const conditions = [left?.conditions, last].find((entry) => entry && detail.project.datasets.some((item) => item.id === entry.datasetId))
    const newest = detail.project.datasets.at(-1)
    if (conditions) chooseDataset(conditions.datasetId, conditions, left?.point ?? null)
    else if (newest) chooseDataset(newest.id)
    show(panel)
    detail.jobs.filter(isActive).forEach((job) => void follow(job))
    return true
  } catch (error) {
    if (mine === opens) { set({ ...empty, openError: asError(error) }); go({ name: 'project', id }) }
    return false
  } finally { clearTimeout(late) }
}

export function chooseDataset(id: string, conditions?: Conditions, point: Cell | null = null) {
  const project = get().project!, item = project.datasets.find((entry) => entry.id === id)
  if (!item) return
  set({ datasetId: id, conditions: conditions ?? defaults(item), past: [], point, pins: [], reading: { state: 'idle' }, bounds: null, comparison: null, layer: 'value', overlay: {}, labels: {}, picking: null, example: null, seen: null })
  const current = () => get().datasetId === id
  call('analysis.preview', { projectId: project.id, datasetId: id, period: { measure: 'epoch', end: item.dates.at(-1)! }, window: { row: 0, column: 0, height: 1, width: 1 } })
    .then(({ isExample }) => { if (current()) set({ example: isExample }) }, () => {})
  call('dataset.bounds', { projectId: project.id, datasetId: id }).then((bounds) => { if (current()) set({ bounds }) }, () => {})
  refreshReading()
}

export async function reloadProject() {
  const id = get().project?.id
  if (!id) return
  try {
    const detail = await call('project.open', { projectId: id })
    if (get().project?.id !== id) return
    set({ project: detail.project, jobs: detail.jobs, unreadable: detail.unreadableJobs })
    detail.jobs.filter(isActive).forEach((job) => void follow(job))
  } catch (error) { complain(error) }
}
onConnected(() => {
  const { page } = useApp.getState()
  if (page.name !== 'project') return
  if (get().project) { set({ reviews: {} }); void reloadProject().then(refreshReading) }
  else void openProject(page.id)
})

const watching = new Map<string, Promise<JobRecord>>()
const live = new Map<string, JobRecord>(), listeners = new Set<(job: JobRecord) => void>()
export const onRecord = (listener: (job: JobRecord) => void) => void listeners.add(listener)
const record = (job: JobRecord) => {
  if (isActive(job)) live.set(job.id, job); else live.delete(job.id)
  listeners.forEach((listener) => listener(job))
  if (get().project?.id === job.projectId) set({ jobs: get().jobs.some((other) => other.id === job.id) ? get().jobs.map((other) => other.id === job.id ? job : other) : [job, ...get().jobs] })
  const { saving } = get()
  if (saving?.job?.id === job.id) set({ saving: { ...saving, job } })
}
export function follow(job: JobRecord): Promise<JobRecord> {
  const known = watching.get(job.id)
  if (known) return known
  const watch = (async () => {
    let now = job
    record(now)
    while (isActive(now)) {
      await new Promise((resolve) => setTimeout(resolve, POLL))
      now = await call('job.status', { projectId: job.projectId, jobId: job.id })
      record(now)
    }
    return now
  })().finally(() => { watching.delete(job.id); live.delete(job.id) })
  watching.set(job.id, watch)
  watch.catch(() => {})
  return watch
}
export const addPin = () => set({ picking: { prompt: '비교할 칸을 누르세요', mode: 'cell', pick: (cell) => { set({ picking: null }); pin(cell) } } })
type Submission = 'analysis.regions' | 'analysis.plates' | 'analysis.slope' | 'analysis.decompose' | 'study.compare'
export async function submit<M extends Submission>(method: M, params: Omit<Methods[M]['params'], 'jobId' | 'projectId'>, from: Tool, name: string): Promise<JobRecord | null> {
  set({ refused: null, opened: null })
  const project = get().project?.id
  try {
    const done = await follow(await call(method, { ...params, projectId: get().project!.id, jobId: crypto.randomUUID() } as unknown as Methods[M]['params']) as JobRecord)
    if (get().project?.id !== done.projectId || get().panel !== from) {
      if (done.status === 'successful') toast({ tone: 'good', title: `${name} 계산이 끝났습니다`, action: { label: '결과 보기', run: () => void openProject(done.projectId, from) } })
      else if (done.status === 'failed') toast({ tone: 'bad', title: `${name} 계산을 마치지 못했습니다`, detail: explain(asError(done.error)).title })
    }
    return done
  } catch (error) {
    if (get().project?.id !== project || get().panel !== from) complain(error)
    else if (!isAbort(error) && asError(error).code !== 'engine_lost') set({ refused: { process: method, error: asError(error) } })
    return null
  }
}
export async function retry(job: JobRecord) {
  if (job.process === 'study.run') { const conditions = jobConditions(job); if (!conditions) return; show(null); if (get().datasetId !== conditions.datasetId) chooseDataset(conditions.datasetId, conditions); else apply(conditions); return }
  const { jobId: _job, projectId: _project, ...params } = job.parameters as { jobId: string; projectId: string }
  onDatasetOf(job)
  const from = ({ 'analysis.slope': 'slope', 'analysis.regions': 'regions', 'analysis.plates': 'regions', 'analysis.decompose': 'decompose', 'study.compare': 'compare' } as const)[job.process as Submission]
  if (from) { show(from); const done = await submit(job.process as Submission, params as never, from, PROCESSES[job.process]!); if (done?.status === 'successful' && from === 'compare') await showComparison(done) }
}
function onDatasetOf(job: JobRecord) {
  const { regionJobId } = job.parameters as { regionJobId?: string }, { datasetId } = (get().jobs.find((entry) => entry.id === regionJobId) ?? job).parameters as { datasetId?: string }
  if (datasetId && datasetId !== get().datasetId) chooseDataset(datasetId)
}
export function platesOf(jobs: JobRecord[], datasetId: string): JobRecord | null {
  const regions = new Set(jobs.filter((job) => job.process === 'analysis.regions' && (job.parameters as { datasetId: string }).datasetId === datasetId).map(({ id }) => id))
  return jobs.find((job) => job.process === 'analysis.plates' && job.status === 'successful' && regions.has((job.parameters as { regionJobId: string }).regionJobId)) ?? null
}
export function openJob(job: JobRecord) {
  const conditions = jobConditions(job)
  if (conditions) {
    const point = focusOf(job)
    show(null)
    if (get().datasetId !== conditions.datasetId) {
      chooseDataset(conditions.datasetId, conditions, point)
      keep()
    } else apply(conditions, undefined, point)
    return
  }
  if (job.process.endsWith('.compare')) return void showComparison(job)
  onDatasetOf(job)
  show(job.process === 'analysis.slope' ? 'slope' : job.process === 'analysis.decompose' ? 'decompose' : 'regions')
  set({ opened: job.id })
}
const activeJobs = () => [...live.values()]
export async function dismiss(job: JobRecord) {
  try { record(await call('job.dismiss', { projectId: job.projectId, jobId: job.id })) } catch (error) { complain(error) }
}
const planning = (state = get()) => state.saving?.stage === 'checking' || state.saving?.stage === 'stopping'
export const working = () => planning() || get().zipping || activeJobs().length > 0
const until = (test: (state: StudyStore) => boolean) => new Promise<void>((done) => {
  if (test(get())) return done()
  const stop = useStudy.subscribe((state) => { if (test(state)) { stop(); done() } })
})
export async function cancelAll() {
  checking?.abort()
  packing?.abort()
  await until((state) => !planning(state))
  const active = activeJobs()
  await Promise.all(active.map(dismiss))
  await Promise.all(active.map((job) => call('job.wait', { projectId: job.projectId, jobId: job.id }).catch(() => null)))
  await until((state) => !state.zipping)
}

let checking: AbortController | null = null
const tooMany = ({ datasetId, measure }: Conditions) => {
  const { height, width } = get().project!.datasets.find(({ id }) => id === datasetId)!.grid, { velocityMapCells, displacementMapCells } = useApp.getState().limits!, most = measure === 'velocity' ? velocityMapCells : displacementMapCells
  return height * width > most ? `${MEASURES[measure].name}는 ${count(most)}칸까지 저장할 수 있습니다. 영역을 정해 자료를 다시 여세요.` : null
}
export const cannotSave = ({ seen, conditions }: Pick<StudyStore, 'seen' | 'conditions'>, engine: string) => engine !== 'ready' ? '계산 엔진이 연결되면 저장할 수 있습니다.'
  : (conditions && tooMany(conditions)) ?? (!seen || !conditions || !sameConditions(seen, conditions) ? '지도를 다 읽은 뒤에 저장할 수 있습니다.' : null)
export async function save(focused = false): Promise<JobRecord | null> {
  const { conditions, point, jobs, saving } = get()
  if (!conditions || (saving && saving.stage !== 'failed')) return null
  const already = savedFor(jobs, conditions, focused ? point : undefined)
  if (already) return already
  const why = cannotSave(get(), useApp.getState().engine.kind)
  if (why) { toast({ tone: 'plain', title: why }); return null }
  const { signal } = checking = new AbortController()
  const away = () => !!get().panel && get().panel !== 'compare'
  const failed = (error: unknown) => { set({ saving: { conditions, stage: 'failed', job: null, error: asError(error) } }); if (away()) complain(error); return null }
  set({ saving: { conditions, stage: 'checking', job: null, error: null } })
  try {
    const draft = draftOf(conditions, point)
    const plan: StudyPlan = await call('study.plan', draft, { signal, settle: true })
    if (signal.aborted) { set({ saving: null }); return null }
    if (!plan.canRun) return failed({ code: 'no_observations', message: '' })
    const job = await call('study.run', { jobId: crypto.randomUUID(), draft, planId: plan.planId })
    set({ saving: { conditions, stage: 'running', job, error: null } })
    if (signal.aborted) void dismiss(job)
    const done = await follow(job)
    if (done.status === 'failed') return failed(done.error)
    set({ saving: null })
    if (done.status !== 'successful') return null
    const now = get().conditions
    if (now && !sameConditions(now, conditions)) toast({ tone: 'good', title: '지도를 저장했습니다', action: { label: '저장한 지도 보기', run: () => apply(conditions) } })
    else if (away()) toast({ tone: 'good', title: '지도를 저장했습니다' })
    return done
  } catch (reason) {
    if (isAbort(reason)) { set({ saving: null }); return null }
    return failed(await trueCause(reason, { projectId: draftOf(conditions, null).projectId, datasetId: conditions.datasetId }))
  }
}
export function cancelSaving() {
  const { saving } = get()
  packing?.abort()
  if (saving?.stage === 'checking') { set({ saving: { ...saving, stage: 'stopping' } }); checking?.abort() }
  else if (saving?.job) void dismiss(saving.job)
}

export async function loadReview(job: JobRecord): Promise<StudyReview | null> {
  const put = (value: Loadable<StudyReview>) => set({ reviews: { ...get().reviews, [job.id]: value } })
  if (get().reviews[job.id]?.state !== 'ready') put({ state: 'loading' })
  try {
    const value = await call('study.review', { projectId: job.projectId, jobId: job.id, selectedPlanId: (job.parameters as StudyRun).planId })
    put({ state: 'ready', value })
    return value
  } catch (error) { put({ state: 'error', error: asError(error) }); return null }
}
export function zipName(map: JobRecord) {
  const { period } = (map.parameters as StudyRun).draft, focus = focusOf(map)
  return `${get().project!.name} ${MEASURES[period.measure].name} ${period.end}${focus ? ` ${place(focus)}` : ''}.zip`
}
export const zipOf = (job: JobRecord) => job.outputs.find((file) => file.name.endsWith('.zip'))!.name
let packing: AbortController | null = null
/** 지금 보는 지도와 고른 칸을 담은 ZIP. 엔진은 저장할 때 고른 칸을 적으므로, 그 뒤에 다른 칸을 골랐으면 지금 칸으로 다시 저장한 다음 묶는다. 이미 만든 것이 있으면 다시 만들지 않는다. */
export async function exportZip(): Promise<{ job: JobRecord; name: string } | null> {
  if (get().zipping) return null
  const { signal } = packing = new AbortController(), key = { projectId: get().project!.id, datasetId: get().datasetId! }
  set({ zipping: true })
  try {
    const source = await save(true)
    if (!source || signal.aborted) return null
    const name = zipName(source), made = get().jobs.find((job) => job.process === 'study.export' && job.status === 'successful' && (job.parameters as StudyExport).sourceJobId === source.id)
    if (made) return { job: made, name }
    const job = await call('study.export', { projectId: source.projectId, jobId: crypto.randomUUID(), sourceJobId: source.id, planId: (source.parameters as StudyRun).planId })
    const stop = () => void dismiss(job)
    if (signal.aborted) stop(); else signal.addEventListener('abort', stop)
    const done = await follow(job)
    if (done.status === 'successful') return { job: done, name }
    if (done.error) complain(done.error)
  } catch (error) { complain(await trueCause(error, key)) } finally { set({ zipping: false }) }
  return null
}

export function anglesOf(jobs: JobRecord[], datasetId: string): { incidence: number | null; azimuth: number | null } {
  let incidence: number | null = null
  for (const job of jobs) {
    if (job.status !== 'successful') continue
    if (job.process === 'analysis.decompose') {
      const { ascendingId, descendingId, options } = job.parameters as Methods['analysis.decompose']['params'], side = ascendingId === datasetId ? options.ascending : descendingId === datasetId ? options.descending : null
      if (side) return { incidence: incidence ?? side.incidenceDegrees, azimuth: side.azimuthDegrees }
    } else if (incidence === null && job.process === 'analysis.slope') {
      const { datasetId: id, options } = job.parameters as Methods['analysis.slope']['params']
      if (id === datasetId) incidence = options?.incidenceDegrees ?? null
    } else if (incidence === null && job.process === 'study.compare') {
      const { sourceJobId, incidenceDegrees } = job.parameters as Methods['study.compare']['params']
      if (jobConditions(jobs.find((entry) => entry.id === sourceJobId))?.datasetId === datasetId) incidence = incidenceDegrees ?? null
    }
  }
  return { incidence, azimuth: null }
}

export async function showComparison(job: JobRecord) {
  try {
    const report = await call('result.comparison', { projectId: job.projectId, jobId: job.id })
    await calm()
    if (get().project?.id !== job.projectId) return
    const first = report.stations[0]!
    morph(() => {
      if (get().datasetId !== report.dataset.id) chooseDataset(report.dataset.id)
      const map = jobConditions(get().jobs.find((entry) => entry.id === (job.parameters as { sourceJobId?: string }).sourceJobId))
      if (map && !sameConditions(map, get().conditions!)) apply(map)
      show('compare')
      set({ comparison: { jobId: job.id, report, station: first.id }, point: { row: first.row, column: first.column } })
      refreshReading()
    })
  } catch (error) { complain(error) }
}
