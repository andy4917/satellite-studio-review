import { ChevronDown, Map as MapIcon, RotateCw } from 'lucide-react'
import { useMemo, useState } from 'react'
import type { JobRecord, Methods, Project, StudyExport } from '../engine/contract'
import { explain, fileName, isActive, MEASURES, phase, PHASES, place, PROCESSES, time } from '../engine/text'
import { attachResult, saveProduct } from '../state/open'
import { focusOf, jobConditions, openJob, retry, useStudy, zipName, zipOf, type Box, type Cell } from '../state/study'
import { Button, Swap, Whole } from '../ui/kit'
import { morph } from '../ui/morph'
import { distinguish, type Traits } from './names'
import { Files, Running, ToolHead } from './Tools'

const mapOf = (job: JobRecord, jobs: JobRecord[]) => jobs.find((entry) => entry.id === (job.parameters as StudyExport).sourceJobId)
function what(job: JobRecord, jobs: JobRecord[]): string {
  const c = jobConditions(job)
  if (job.process === 'study.export') { const map = mapOf(job, jobs), focus = map && focusOf(map); return `ZIP${map ? ` ${what(map, jobs)}` : ''}${focus ? `, ${place(focus)}` : ''}` }
  if (c) return `${MEASURES[c.measure].name} ${c.measure === 'epoch' ? c.end : `${c.start} – ${c.end}`}`
  if (job.process === 'analysis.regions') { const { k } = job.parameters as { k?: number | null }; return k ? `구역 ${k}개` : '구역 수 비교' }
  if (job.process === 'analysis.slope') { const { a, b, bounds } = job.parameters as { a?: Cell | null; b?: Cell | null; bounds?: Box | null }; return a && b ? `비탈면 ${place(a)}에서 ${place(b)}` : `비탈면 ${bounds!.height} × ${bounds!.width}칸` }
  if (job.process === 'analysis.plates') return `침하판 위치 ${(job.parameters as { options: { radiiMeters: number[] } }).options.radiiMeters.join(', ')} m`
  return PROCESSES[job.process] ?? '작업'
}
const WORTH: Record<string, string> = { change: '구간별 이동거리', cumulative: '누적 이동거리', rate: '구간별 속도', ols: '추세선 기울기' }
function traits(job: JobRecord, jobs: JobRecord[], project: Project | null): Traits {
  if (job.process === 'study.export') { const map = mapOf(job, jobs); return map ? traits(map, jobs, project) : {} }
  const given = job.parameters as { datasetId?: string }, c = jobConditions(job), item = project?.datasets.find(({ id }) => id === (c ?? given).datasetId), file: Traits = item ? { file: fileName(item.input.path) } : {}
  if (c) {
    const days = c.exclude.length
    return { ...file, point: c.referencePoint ? `기준점 ${place(c.referencePoint)}` : '원래 기준점', zero: c.referenceDate ? `기준일 ${c.referenceDate}` : '원래 기준일', ...(c.measure === 'velocity' ? { exclude: days ? `${days > 2 ? `${c.exclude[0]} 등 ${days}일` : c.exclude.join(', ')} 제외` : '제외한 날 없음', least: `관측 ${c.minimumSamples}일 이상` } : {}) }
  }
  if (job.process === 'analysis.regions') { const { options } = given as Methods['analysis.regions']['params']; return { ...file, period: `${options.start} – ${options.end}`, worth: WORTH[options.network!] ?? '', most: `${options.maxK}구역까지` } }
  if (job.process === 'analysis.slope') { const options = (given as Methods['analysis.slope']['params']).options ?? {}; return { ...file, zero: `기준일 ${options.referenceDate}`, first: options.distanceMeters ? '실측 거리와 높이차' : `경사비 ${options.verticalOverHorizontal}`, angle: options.incidenceDegrees ? `입사각 ${options.incidenceDegrees}°` : '' } }
  if (job.process === 'analysis.plates') { const { options, regionJobId } = given as Methods['analysis.plates']['params'], from = jobs.find(({ id }) => id === regionJobId), { k } = (from?.parameters ?? {}) as { k?: number | null }; return { ...(from ? traits(from, jobs, project) : {}), k: k ? `${k}구역` : '', whole: options.coverage === 'center' ? '칸 중심만 포함' : '칸 전체 포함' } }
  if (job.process === 'analysis.decompose') { const { options } = given as Methods['analysis.decompose']['params']; return { point: `기준점 ${place({ row: options.referenceRow, column: options.referenceColumn })}`, zero: `기준일 ${options.referenceDate}` } }
  if (job.process === 'study.compare') { const { survey, sourceJobId, minimumPairs, incidenceDegrees } = given as Methods['study.compare']['params'], from = jobs.find(({ id }) => id === sourceJobId); return { survey: fileName(survey.path), ...(from ? { map: what(from, jobs), ...traits(from, jobs, project) } : {}), angle: incidenceDegrees ? `입사각 ${incidenceDegrees}°` : '', least: `${minimumPairs}번 이상` } }
  return {}
}
const spare = (job: JobRecord) => { if (job.process !== 'study.run') return; const focus = focusOf(job); return focus ? `고른 칸 ${place(focus)}` : '고른 칸 없음' }
export const JobsPanel = () => <><ToolHead title="기록" /><Records /></>
export function Records() {
  const { jobs, unreadable, project } = useStudy(), [shown, setShown] = useState(12)
  const apart = useMemo(() => distinguish(jobs.map((job) => ({ id: job.id, name: what(job, jobs), traits: traits(job, jobs, project), spare: spare(job) }))), [jobs, project])
  return <>
    {!jobs.length && <p>기록이 없습니다</p>}
    <ul className="records">{jobs.slice(0, shown).map((job) => <li key={job.id}><Swap id={isActive(job) ? 'busy' : phase(job)}>{(() => {
      const now = phase(job), engine = job.process.startsWith('engine.'), series = job.outputs.find((file) => /\.h5$/i.test(file.name)), unlike = apart.get(job.id) ?? [], name = <><strong><Whole>{what(job, jobs)}</Whole></strong>{unlike.length > 0 && <span className="unlike"><Whole>{unlike.join(', ')}</Whole></span>}</>
      if (isActive(job)) return <>{name}<Running job={job} /></>
      if (now !== 'done') return <>{name}<p><b>{PHASES[now]}</b>{job.error && now === 'failed' ? `, ${explain(job.error).title}` : ''}</p>{!engine && job.process !== 'study.export' && <Button label={job.process === 'study.run' ? '지도 보기' : '같은 조건으로 다시'} icon={job.process === 'study.run' ? <MapIcon size={16} /> : <RotateCw size={16} />} onClick={() => morph(() => void retry(job))} />}</>
      if (job.process === 'engine.sme2.run') return <>{name}<Files job={job} /></>
      return <button type="button" onClick={() => { if (job.process === 'study.export') { const map = mapOf(job, jobs); void saveProduct(job, zipOf(job), map && zipName(map)) } else if (engine) { if (series) void attachResult(job, series.name) } else morph(() => openJob(job)) }}>{name}<span>{time(job.finishedUtc ?? job.createdUtc)}</span></button>
    })()}</Swap></li>)}</ul>
    {jobs.length > shown && <Button label="이전 기록 더 보기" icon={<ChevronDown size={16} />} onClick={() => morph(() => setShown(shown + 24))} />}
    {unreadable.length > 0 && <div className="trouble"><strong>읽지 못한 기록 {unreadable.length}개</strong><p>기록 파일이 손상됐습니다.</p></div>}
  </>
}
