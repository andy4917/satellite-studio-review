import { create } from 'zustand'
import { asError, call, isAbort, type EngineError } from '../engine/client'
import { calm, morph } from '../ui/morph'
import type { Dataset, FieldReport, GeoBounds, JobIndex, JobRecord, Methods, PixelSeries, PlateReport, Project, StudyDraft, StudyExport, StudyPlan, StudyReview, StudyRun } from '../engine/contract'
import type { Labels } from '../map/renderer'
import { count, explain, isActive, MEASURES, place, PROCESSES, type Measure, type Support } from '../engine/text'
import { go, markOpened, onConnected, toast, updateSettings, useApp } from './app'

export interface Cell { row: number; column: number }
export const sameCell = (a: Cell | null | undefined, b: Cell | null | undefined) => a?.row === b?.row && a?.column === b?.column

/** 지도 한 장을 정하는 조건. 고른 칸은 조건이 아니다. */
export interface Conditions {
  datasetId: string
  measure: Measure
  start: string
  end: string
  minimumSamples: number
  exclude: string[]
  /** 기간을 좁혀 지금은 쓸 수 없는 선택까지 담은, 사용자가 고른 그대로. 기간을 다시 넓히면 되살린다. */
  chosen?: { exclude: string[]; minimumSamples: number }
  referencePoint: Cell | null
  referenceDate: string | null
}
export type LayerName = 'value' | 'support' | 'samples' | 'rmse' | 'network' | 'status' | 'std' | 'coherence'
export type Loadable<T> = { state: 'idle' } | { state: 'loading' } | { state: 'ready'; value: T } | { state: 'error'; error: EngineError }

export interface PointReading {
  cell: Cell
  conditions: Conditions
  /** 값보다 늦게 온다. */
  series: PixelSeries | null
  value: number | null
  samples: number
  fitRmseMm: number | null
  support: Support
}
export interface Box { row: number; column: number; height: number; width: number }
/** 지도 위에 얹는 표시. 어느 도구가 그렸는지는 도구가 안다. */
export interface Overlay {
  plates?: PlateReport['layouts'][number]['stations']
  ends?: [Cell, Cell]
  survey?: Array<{ id: string; cell: Cell }>
  bounds?: Box | null
}
export type Tool = 'compare' | 'slope' | 'regions' | 'decompose' | 'jobs'
/** 지도에서 칸이나 범위를 고르는 중. 고르면 끝난다. */
export interface Picking { prompt: string; mode: 'cell' | 'box'; pick: (cell: Cell, box?: Box) => void }
/** 지도를 저장하는 동안의 일. 실패는 어느 조건에서 났는지와 함께 남긴다. */
export interface Saving { conditions: Conditions; stage: 'checking' | 'stopping' | 'running' | 'failed'; job: JobRecord | null; error: EngineError | null }

interface StudyStore {
  project: Project | null
  opening: string | null
  openError: EngineError | null
  jobs: JobRecord[]
  /** 기록에서 골라 연 작업. 비어 있으면 가장 최근 결과를 보인다. */
  opened: string | null
  /** 기록 파일이 손상돼 읽지 못한 작업. */
  unreadable: JobIndex['unreadableJobs']
  datasetId: string | null
  bounds: GeoBounds | null
  conditions: Conditions | null
  /** 되돌릴 조건. 가장 최근 것이 끝에 있다. */
  past: Conditions[]
  point: Cell | null
  /** 나란히 비교하는 칸. 둘 이상일 때만 비교 화면이 된다. */
  pins: Cell[]
  reading: Loadable<PointReading>
  reviews: Record<string, Loadable<StudyReview>>
  saving: Saving | null
  layer: LayerName
  /** 엔진이 자료 내용으로 판단한, 배포된 가상 자료인지. 모르면 null. */
  example: boolean | null
  panel: Tool | null
  overlay: Overlay
  labels: Labels
  comparison: { jobId: string; report: FieldReport; station: string } | null
  surveyPath: string
  picking: Picking | null
  /** 엔진이 작업으로 받아들이지 않은 요청의 이유. 그 조건을 적은 자리에 보인다. */
  refused: { process: string; error: EngineError } | null
  /** 화면에 끝까지 읽어 보여준 조건. 보지 못한 지도는 저장하지 않는다. */
  seen: Conditions | null
  /** 파일이 달라져 더는 쓰지 않기로 한, 저장한 지도. */
  damaged: string[]
  /** 지금 보는 지도를 ZIP으로 묶는 중. */
  zipping: boolean
}
const empty: StudyStore = {
  project: null, opening: null, openError: null, jobs: [], unreadable: [], datasetId: null, bounds: null, conditions: null, past: [], point: null, pins: [], reading: { state: 'idle' },
  reviews: {}, saving: null, layer: 'value', example: null, panel: null, overlay: {}, labels: {}, comparison: null, surveyPath: '', picking: null, refused: null, opened: null, seen: null, damaged: [], zipping: false
}
export const useStudy = create<StudyStore>(() => empty)
const { getState: get, setState: set } = useStudy
export const setStudy = set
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
/** 지금 조건과 똑같이 저장한 지도. 있으면 화면은 그 파일을 읽는다. focus를 주면 그 칸을 적어 저장한 것만 찾는다. */
export const savedFor = (jobs: JobRecord[], c: Conditions | null, focus?: Cell | null) => c ? savedAs(jobs, c).find((job) => focus === undefined || sameCell(focusOf(job), focus)) ?? null : null
/** 저장한 파일이 달라졌을 때, 같은 조건으로 저장한 지도를 모두 버려 두고 원본에서 다시 계산하게 한다. */
export const recalculate = () => set({ damaged: [...get().damaged, ...savedAs(get().jobs, get().conditions!).map(({ id }) => id)] })
/** 저장할 때 고른 칸. 그 칸의 값이 ZIP에 근거로 적힌다. */
export const focusOf = (job: JobRecord): Cell | null => (job.parameters as StudyRun).draft.focus ?? null

/** 포함되는 관측일. 엔진과 같은 규칙으로 화면에 표시만 한다. */
export const includedDates = (c: Conditions, dates: string[]) => c.measure === 'epoch' ? [c.end]
  : c.measure === 'change' ? [c.start, c.end] : dates.filter((date) => date >= c.start && date <= c.end && !c.exclude.includes(date))

/** merge: 손잡이를 끄는 동안처럼 이어지는 변경을 되돌리기 한 번으로 묶는다. */
export function edit(patch: Partial<Conditions>, merge = false) {
  const before = get().conditions, item = dataset()
  if (!before || !item) return
  const next = { ...before, ...patch }
  if (next.start >= next.end && next.measure !== 'epoch') {
    // 고친 쪽을 존중하고 반대쪽을 이웃 관측일로 옮긴다.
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
function apply(conditions: Conditions, past = [...get().past, get().conditions!]) {
  set({ conditions, past, saving: get().saving?.stage === 'failed' ? null : get().saving, comparison: null })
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

/** 왼쪽 메뉴에서 고른 화면. 앞의 도구가 지도에 그린 것은 함께 걷는다. */
export const show = (panel: Tool | null) => { if (panel !== get().panel) set({ panel, overlay: {}, labels: {}, picking: null, refused: null, opened: null, pins: [] }) }


/** 비교할 칸을 더하거나 뺀다. 처음에는 보고 있던 칸이 A가 된다. */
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
  // 방향키로 빠르게 지나가는 칸은 읽지 않는다. 이전 값은 새 값이 올 때까지 화면이 유지한다.
  readingTimer = setTimeout(async () => {
    set({ reading: { state: 'loading' } })
    const key = { projectId: project.id, datasetId: conditions.datasetId }
    try {
      const relativeTo = relativeOf(conditions)
      const history = call('dataset.profiles', { ...key, points: [point], relativeTo }, { signal }).then(([series]) => series)
      history.catch(() => {})
      const cell = await call('analysis.preview', { ...key, period: periodOf(conditions), window: { ...point, height: 1, width: 1 }, relativeTo }, { signal })
      const value: PointReading = { cell: point, conditions, series: null, value: cell.values[0] ?? null, samples: cell.samples[0] ?? 0, fitRmseMm: cell.fitRmseMm?.[0] ?? null, support: cell.support[0]! }
      if (!signal.aborted) set({ reading: { state: 'ready', value } })
      const series = await history
      if (!series) throw new Error('고른 칸의 날짜별 값을 읽지 못했습니다.')
      if (!signal.aborted) set({ reading: { state: 'ready', value: { ...value, series } } })
    } catch (reason) {
      const error = await trueCause(reason, key)
      if (!isAbort(error) && !signal.aborted) set({ reading: { state: 'error', error: asError(error) } })
    }
  }, 50)
}


let opens = 0
/** 보던 화면은 다음 지도의 내용을 읽을 때까지 남긴다. 오래 걸릴 때만 먼저 넘어가 기다린다고 알린다. */
export async function openProject(id: string, panel: Tool | null = null): Promise<boolean> {
  if (get().project?.id === id && useApp.getState().engine.kind === 'ready') { go({ name: 'project', id }); show(panel); void reloadProject(); return true }
  const mine = ++opens, page = useApp.getState().page
  const wait = () => { set({ ...empty, opening: id }); go({ name: 'project', id }) }
  const late = setTimeout(wait, 250)
  try {
    const detail = await call('project.open', { projectId: id })
    if (mine !== opens) return false
    // 기다리는 사이에 사용자가 다른 화면으로 갔으면 끌어오지 않는다.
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
  // 저장된 지도만 열 때는 미리보기가 없다. 가상 자료인지 한 칸만 물어 표시가 사라지지 않게 한다.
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
/** 아직 도는 작업. 다른 지도로 옮겨 가도 창을 닫을 때까지 여기 남는다. */
const live = new Map<string, JobRecord>(), listeners = new Set<(job: JobRecord) => void>()
export const onRecord = (listener: (job: JobRecord) => void) => void listeners.add(listener)
const record = (job: JobRecord) => {
  if (isActive(job)) live.set(job.id, job); else live.delete(job.id)
  listeners.forEach((listener) => listener(job))
  if (get().project?.id === job.projectId) set({ jobs: get().jobs.some((other) => other.id === job.id) ? get().jobs.map((other) => other.id === job.id ? job : other) : [job, ...get().jobs] })
  const { saving } = get()
  if (saving?.job?.id === job.id) set({ saving: { ...saving, job } })
}
/** 끝날 때까지 엔진의 기록을 다시 읽는다. 최종 상태는 엔진이 정한다. */
export function follow(job: JobRecord): Promise<JobRecord> {
  const known = watching.get(job.id)
  if (known) return known
  const watch = (async () => {
    let now = job
    record(now)
    while (isActive(now)) {
      await new Promise((resolve) => setTimeout(resolve, 250))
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
/** 작업을 맡기고 끝까지 기다린다. 다른 화면을 보고 있었다면 끝났다고 알린다. */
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
/** 같은 조건으로 새 작업을 만든다. 지도는 원본 상태를 다시 확인해야 하므로 저장 과정을 처음부터 밟는다. */
export async function retry(job: JobRecord) {
  if (job.process === 'study.run') { const conditions = jobConditions(job); if (!conditions) return; show(null); if (get().datasetId !== conditions.datasetId) chooseDataset(conditions.datasetId, conditions); else apply(conditions); return }
  const { jobId: _job, projectId: _project, ...params } = job.parameters as { jobId: string; projectId: string }
  onDatasetOf(job)
  const from = ({ 'analysis.slope': 'slope', 'analysis.regions': 'regions', 'analysis.plates': 'regions', 'analysis.decompose': 'decompose', 'study.compare': 'compare' } as const)[job.process as Submission]
  if (from) { show(from); const done = await submit(job.process as Submission, params as never, from, PROCESSES[job.process]!); if (done?.status === 'successful' && from === 'compare') await showComparison(done) }
}
/** 작업이 쓴 자료로 옮겨 간다. 침하판 자리는 그것을 찾은 구역의 자료를 쓴다. */
function onDatasetOf(job: JobRecord) {
  const { regionJobId } = job.parameters as { regionJobId?: string }, { datasetId } = (get().jobs.find((entry) => entry.id === regionJobId) ?? job).parameters as { datasetId?: string }
  if (datasetId && datasetId !== get().datasetId) chooseDataset(datasetId)
}
/** 끝난 작업을 그 결과가 보이는 화면으로 연다. */
export function openJob(job: JobRecord) {
  const conditions = jobConditions(job)
  if (conditions) { show(null); if (get().datasetId !== conditions.datasetId) chooseDataset(conditions.datasetId, conditions); else apply(conditions); return }
  if (job.process.endsWith('.compare')) return void showComparison(job)
  onDatasetOf(job)
  show(job.process === 'analysis.slope' ? 'slope' : job.process === 'analysis.decompose' ? 'decompose' : 'regions')
  set({ opened: job.id })
}
const activeJobs = () => [...live.values()]
export async function dismiss(job: JobRecord) {
  try { record(await call('job.dismiss', { projectId: job.projectId, jobId: job.id })) } catch (error) { complain(error) }
}
/** 저장은 작업이 생기기 전에 원본을 확인하는 동안에도 진행 중이다. */
const planning = (state = get()) => state.saving?.stage === 'checking' || state.saving?.stage === 'stopping'
export const working = () => planning() || get().zipping || activeJobs().length > 0
const until = (test: (state: StudyStore) => boolean) => new Promise<void>((done) => {
  if (test(get())) return done()
  const stop = useStudy.subscribe((state) => { if (test(state)) { stop(); done() } })
})
/** 진행 중인 작업을 모두 멈추고, 엔진이 끝났다고 알릴 때까지 기다린다. */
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
/** 한 번에 저장할 수 있는 칸을 넘었으면 그 이유. 연간 속도는 변위보다 적은 칸까지만 저장된다. */
const tooMany = ({ datasetId, measure }: Conditions) => {
  const { height, width } = get().project!.datasets.find(({ id }) => id === datasetId)!.grid, { velocityMapCells, displacementMapCells } = useApp.getState().limits!, most = measure === 'velocity' ? velocityMapCells : displacementMapCells
  return height * width > most ? `${MEASURES[measure].name}는 ${count(most)}칸까지 저장할 수 있습니다. 영역을 정해 자료를 다시 여세요.` : null
}
/** 지금 저장할 수 없는 이유. */
export const cannotSave = ({ seen, conditions }: Pick<StudyStore, 'seen' | 'conditions'>, engine: string) => engine !== 'ready' ? '계산 엔진이 연결되면 저장할 수 있습니다.'
  : (conditions && tooMany(conditions)) ?? (!seen || !conditions || !sameConditions(seen, conditions) ? '지도를 다 읽은 뒤에 저장할 수 있습니다.' : null)
/** 지금 조건을 엔진에 확인시키고 지도 파일로 남긴다. 이미 저장돼 있으면 그 지도를 돌려준다. focused이면 지금 고른 칸을 적은 것만 이미 저장된 것으로 본다. */
export async function save(focused = false): Promise<JobRecord | null> {
  const { conditions, point, jobs, saving } = get()
  if (!conditions || (saving && saving.stage !== 'failed')) return null
  const already = savedFor(jobs, conditions, focused ? point : undefined)
  if (already) return already
  const why = cannotSave(get(), useApp.getState().engine.kind)
  if (why) { toast({ tone: 'plain', title: why }); return null }
  const { signal } = checking = new AbortController()
  // 도구를 펼친 동안에는 저장 단추 자리가 보이지 않는다. 현장 대조는 저장하는 모습과 실패한 까닭을 제 카드에서 말한다.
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
    // 엔진이 작업을 받아들이는 사이에 취소를 눌렀다.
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
/** ZIP 안에 적힌 칸까지 담은 파일 이름. 다른 칸으로 다시 내보내도 앞의 파일과 헷갈리지 않는다. */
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


/** 같은 자료에 앞서 적은 위성의 각도. 어느 도구에서 적었든 같은 값이므로 다시 묻지 않는다. */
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
      // 대조한 지도의 조건으로 맞춰야 지도와 대조 결과가 같은 값을 말한다.
      const map = jobConditions(get().jobs.find((entry) => entry.id === (job.parameters as { sourceJobId?: string }).sourceJobId))
      if (map && !sameConditions(map, get().conditions!)) apply(map)
      show('compare')
      set({ comparison: { jobId: job.id, report, station: first.id }, point: { row: first.row, column: first.column } })
      refreshReading()
    })
  } catch (error) { complain(error) }
}
