import { create } from 'zustand'
import { asError, call, EngineError } from '../engine/client'
import type { Dataset, GeoRasterInfo, JobRecord, ArtifactList, RasterInfo, VelocityReport } from '../engine/contract'
import { host } from '../engine/host'
import { explain, fileName } from '../engine/text'
import { calm, morph } from '../ui/morph'
import { go, loadProjects, markOpened, toast, useApp } from './app'
import { pathOf } from './report'
import { chooseDataset, openProject, setStudy, show, useStudy, type Box, type Cell } from './study'

export interface SeriesInput { path: string; window?: Box | null; dataset?: string; maskPath?: string | null; coherencePath?: string | null; coherenceThreshold?: number | null }
interface OpenStore {
  path: string
  stage: 'idle' | 'reading' | 'series' | 'adding'
  error: EngineError | null
  info: RasterInfo | null
  velocity: { path: string; report: VelocityReport } | null
  /** 프로젝트에 넣지 않고 읽기만 하는 파일. */
  file: FileView | null
  /** 바로 연 파일에서 고른 칸. */
  cell: Cell | null
  /** 자료를 더할 프로젝트. 없으면 새로 만든다. */
  into: { id: string; name: string } | null
}
export type FileView = { path: string } & ({ kind: 'tiff'; info: GeoRasterInfo } | { kind: 'zip'; files: ArtifactList })
export const useOpen = create<OpenStore>(() => ({ path: '', stage: 'idle', error: null, info: null, velocity: null, file: null, cell: null, into: null }))
const set = useOpen.setState
export const FILTERS = {
  open: '열 수 있는 파일|*.h5;*.he5;*.hdf5;*.tif;*.tiff;*.zip|모든 파일|*.*', tiff: 'GeoTIFF|*.tif;*.tiff|모든 파일|*.*', nisar: 'NISAR 파일|*.h5|모든 파일|*.*', python: '실행 파일|*.exe|모든 파일|*.*',
  raster: '시계열과 속도 지도|*.h5;*.he5;*.hdf5|모든 파일|*.*', survey: '현장 기록|*.csv;*.xlsx;*.xls|모든 파일|*.*', table: '좌표 표|*.csv|모든 파일|*.*'
}
let attempt = 0
/** 화면은 앞 장면을 찍은 다음에 바뀐다. 그 사이에 다른 파일을 열기 시작했으면 앞의 일로 덮지 않는다. */
const turn = (mine: number, next: Partial<OpenStore>) => morph(() => { if (mine === attempt) set(next) })
let adding: AbortController | null = null

export async function browse(into: OpenStore['into'] = null) {
  const paths = await host('dialog.open', { title: into ? '자료 더하기' : '자료 열기', filter: into ? FILTERS.raster : FILTERS.open })
  if (paths?.[0]) await openPath(paths[0], into)
}
/** 확장자는 어떤 검사를 먼저 할지만 정한다. 무엇인지는 엔진이 읽은 내용으로 판단한다. 읽는 요청이 없는 JSON만 바로 돌려보낸다. */
export async function openPath(raw: string, into: OpenStore['into'] = null) {
  const path = raw.trim().replace(/^["']|["']$/g, '')
  if (!path) return
  const mine = ++attempt, extension = path.split('.').pop()!.toLowerCase(), page = useApp.getState().page
  if (['csv', 'xlsx', 'xls'].includes(extension) && page.name === 'project') { show('compare'); return setStudy({ surveyPath: path, comparison: null }) }
  const refuse = (error: EngineError) => { if (page.name === 'home') turn(mine, { path, stage: 'idle', error, info: null }); else { set({ path, stage: 'idle', error, info: null }); go({ name: 'home' }) } }
  if (['csv', 'xlsx', 'xls'].includes(extension)) return refuse(new EngineError('needs_map', ''))
  if (extension === 'json') return refuse(new EngineError('not_a_map', ''))
  set({ path, stage: 'reading', error: null, info: null, into })
  if (page.name !== 'home') go({ name: 'home' })
  try {
    if (['tif', 'tiff', 'zip'].includes(extension)) {
      const file: FileView = extension === 'zip' ? { path, kind: 'zip', files: await call('study.verify', { path }) } : { path, kind: 'tiff', info: await call('geotiff.inspect', { path }) }
      if (mine !== attempt) return
      set({ file, cell: null, stage: 'idle' })
      return go({ name: 'file' })
    }
    let info: RasterInfo
    try { info = await call('raster.inspect', { path }) }
    catch (error) {
      if (['not_found', 'permission_denied', 'io_error', 'engine_lost'].includes(asError(error).code)) throw error
      // 시계열이 아니면 속도 지도 한 장인지 확인한다. 둘 다 아니면 처음 이유를 보여준다. 표준편차와 크기에 대한 말은 속도 지도로 읽었을 때만 맞는 말이다.
      const report = await call('raster.velocity', { path }).catch((reason) => { throw ['raster_deviation_grid', 'raster_memory_limit'].includes(asError(reason).code) ? reason : error })
      if (mine !== attempt) return
      set({ velocity: { path, report }, cell: null, stage: 'idle' })
      markOpened(`file:${path}`)
      return go({ name: 'velocity' })
    }
    await calm()
    turn(mine, { info, stage: 'series' })
  } catch (error) {
    const wrong = asError(error)
    await calm()
    turn(mine, { stage: 'idle', error: extension === 'zip' && wrong.code === 'invalid_data' ? new EngineError('not_bundle', '') : wrong })
  }
}
export function closeOpen() { adding?.abort(); turn(++attempt, { stage: 'idle', error: null, info: null, into: null }) }

/** 자료를 새 프로젝트나 고른 프로젝트에 등록한다. 등록이 실패하면 이유를 남기고 고칠 수 있게 그대로 둔다. 취소하면 closeOpen이 화면을 되돌린다. */
export async function addSeries(input: SeriesInput, name = fileName(input.path).replace(/\.[^.]+$/, '')): Promise<boolean> {
  const { signal } = adding = new AbortController()
  const datasetId = crypto.randomUUID()
  set({ stage: 'adding', error: null })
  try {
    const { into } = useOpen.getState(), project = into ? (await call('project.open', { projectId: into.id })).project : draft && draft.name === name ? draft : await createNamed(name)
    await call('dataset.attach', { projectId: project.id, expectedRevision: project.revision, datasetId, input }, { signal, settle: true })
    draft = null
    void loadProjects()
    if (into) setStudy({ project: null })
    // 취소가 닿기 전에 등록이 끝났으면 모든 지도에 남는다. 그만둔 사람을 그 지도로 데려가지는 않는다.
    if (signal.aborted) return false
    if (await openProject(project.id) && useStudy.getState().datasetId !== datasetId) chooseDataset(datasetId)
    set({ stage: 'idle', info: null, into: null })
    return true
  } catch (error) { if (signal.aborted) void loadProjects(); else set({ stage: 'series', error: asError(error) }); return false }
}
/** 등록에 실패한 프로젝트를 다음 시도에서 다시 써서 빈 프로젝트가 쌓이지 않게 한다. */
let draft: { id: string; name: string; revision: number } | null = null
export async function createNamed(base: string) {
  const taken = new Set((await call('project.list', {})).projects.map((item) => item.name))
  let name = base
  for (let number = 2; taken.has(name); number++) name = `${base} ${number}`
  const id = crypto.randomUUID()
  const project = await call('project.create', { projectId: id, name })
  return draft = { id, name: base, revision: project.revision }
}

/** 배포된 가상 자료로 새 프로젝트를 만든다. 앞서 만든 예제 프로젝트와 파일은 건드리지 않는다. */
export async function startExample() {
  if (useOpen.getState().stage === 'adding') return
  try {
    const folder = await host('examples.prepare', {})
    set({ into: null })
    if (!await addSeries({ path: `${folder}\\network\\timeseries.h5` }, '가상 예제')) set({ stage: 'idle' })
  } catch (error) { const text = explain(asError(error)); toast({ tone: 'bad', title: '예제를 준비하지 못했습니다', detail: text.detail || text.action }) }
}
/** 계산이 남긴 시계열을 그 프로젝트의 자료로 연다. 이미 넣었으면 그 지도로 간다. */
export async function attachResult(job: JobRecord, name: string, known?: string, dataset?: string) {
  try {
    const { project } = useStudy.getState()
    if (known && project?.id === job.projectId) { show(null); return chooseDataset(known) }
    const path = await pathOf(job, name), datasetId = crypto.randomUUID(), { revision } = (await call('project.open', { projectId: job.projectId })).project
    await call('dataset.attach', { projectId: job.projectId, expectedRevision: revision, datasetId, input: { path, ...(dataset ? { dataset } : {}) } }, { settle: true })
    setStudy({ project: null })
    void loadProjects()
    if (await openProject(job.projectId) && useStudy.getState().datasetId !== datasetId) chooseDataset(datasetId)
  } catch (error) { const text = explain(asError(error)); toast({ tone: 'bad', title: text.title, detail: text.detail || text.action }) }
}
/** 원본이 등록할 때와 같은지 엔진이 내용까지 대조한다. */
export async function verifySource(item: Dataset) {
  try { await call('dataset.verify', { projectId: useStudy.getState().project!.id, datasetId: item.id }); toast({ tone: 'good', title: '원본이 처음 열었을 때와 같습니다' }) }
  catch (error) { const text = explain(asError(error)); toast({ tone: 'bad', title: text.title, detail: text.action }) }
}
export const exampleSurvey = async () => `${await host('examples.prepare', {})}\\field.csv`

export async function saveProduct(job: JobRecord, name: string, suggested = name) {
  try {
    const results = await call('job.results', { projectId: job.projectId, jobId: job.id })
    const found = results.products.find((entry) => entry.artifact.name === name)
    if (!found) throw new Error(`${name} 파일이 결과에 없습니다.`)
    const saved = await host('file.save', { source: found.path, suggested: suggested.replace(/[\\/:*?"<>|]/g, '_'), sha256: found.artifact.sha256 })
    if (saved) toast({ tone: 'good', title: `${fileName(saved)} 파일로 내보냈습니다`, action: { label: '폴더 열기', folder: true, run: () => void host('file.reveal', { path: saved }) } })
  } catch (error) { const text = explain(asError(error)); toast({ tone: 'bad', title: text.title, detail: text.detail || text.action }) }
}
