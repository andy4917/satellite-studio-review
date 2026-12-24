import { useState } from 'react'
import type { JobRecord, StudyExport } from '../engine/contract'
import { explain, isActive, MEASURES, phase, PHASES, place, PROCESSES, time } from '../engine/text'
import { attachResult, saveProduct } from '../state/open'
import { focusOf, jobConditions, openJob, retry, useStudy, zipName, zipOf, type Box, type Cell } from '../state/study'
import { Button } from '../ui/kit'
import { morph } from '../ui/morph'
import { Files, Running, ToolHead } from './Tools'

/** ZIP으로 묶은 지도. */
const mapOf = (job: JobRecord, jobs: JobRecord[]) => jobs.find((entry) => entry.id === (job.parameters as StudyExport).sourceJobId)
/** 무엇을 한 작업인지 한 줄로. 지도는 조건이 곧 이름이다. */
function what(job: JobRecord, jobs: JobRecord[]): string {
  const c = jobConditions(job)
  if (job.process === 'study.export') { const map = mapOf(job, jobs), focus = map && focusOf(map); return `ZIP${map ? ` ${what(map, jobs)}` : ''}${focus ? `, ${place(focus)}` : ''}` }
  if (c) return `${MEASURES[c.measure].name} ${c.measure === 'epoch' ? c.end : `${c.start} – ${c.end}`}`
  if (job.process === 'analysis.regions') { const { k } = job.parameters as { k?: number | null }; return k ? `구역 ${k}개` : '구역 수 비교' }
  if (job.process === 'analysis.slope') { const { a, b, bounds } = job.parameters as { a?: Cell | null; b?: Cell | null; bounds?: Box | null }; return a && b ? `사면 ${place(a)}에서 ${place(b)}` : `사면 ${bounds!.height} × ${bounds!.width}칸` }
  if (job.process === 'analysis.plates') return `침하판 자리 ${(job.parameters as { options: { radiiMeters: number[] } }).options.radiiMeters.join(', ')} m`
  return PROCESSES[job.process] ?? '작업'
}
export const JobsPanel = () => <><ToolHead title="기록" /><Records /></>
export function Records() {
  const { jobs, unreadable } = useStudy(), [shown, setShown] = useState(12)
  return <>
    {!jobs.length && <p>저장한 지도와 계산이 여기에 모입니다.</p>}
    <ul className="records">{jobs.slice(0, shown).map((job) => {
      const now = phase(job), engine = job.process.startsWith('engine.'), series = job.outputs.find((file) => /\.h5$/i.test(file.name))
      if (isActive(job)) return <li key={job.id}><strong>{what(job, jobs)}</strong><Running job={job} /></li>
      if (now !== 'done') return <li key={job.id}><strong>{what(job, jobs)}</strong><p><b>{PHASES[now]}</b>{job.error && now === 'failed' ? `, ${explain(job.error).title}` : ''}</p>{!engine && job.process !== 'study.export' && <Button onClick={() => morph(() => void retry(job))}>{job.process === 'study.run' ? '이 조건의 지도 보기' : '같은 조건으로 다시'}</Button>}</li>
      if (job.process === 'engine.sme2.run') return <li key={job.id}><strong>{what(job, jobs)}</strong><Files job={job} /></li>
      return <li key={job.id}><button type="button" onClick={() => { if (job.process === 'study.export') { const map = mapOf(job, jobs); void saveProduct(job, zipOf(job), map && zipName(map)) } else if (engine) { if (series) void attachResult(job, series.name) } else morph(() => openJob(job)) }}><strong>{what(job, jobs)}</strong><span>{time(job.finishedUtc ?? job.createdUtc)}</span></button></li>
    })}</ul>
    {jobs.length > shown && <Button onClick={() => morph(() => setShown(shown + 24))}>이전 기록 더 보기</Button>}
    {unreadable.length > 0 && <div className="trouble"><strong>읽지 못한 기록 {unreadable.length}개</strong><p>기록 파일이 손상됐습니다. 다른 기록과 지도는 그대로 쓸 수 있습니다.</p></div>}
  </>
}
