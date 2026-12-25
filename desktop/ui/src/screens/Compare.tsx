import { FileOutput, Play, SlidersHorizontal, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { asError, call, isAbort, type EngineError } from '../engine/client'
import type { Dataset, Methods, StudyRun, SurveyInspection } from '../engine/contract'
import { count, isActive, num, place, signed, unit } from '../engine/text'
import { useApp } from '../state/app'
import { exampleSurvey, FILTERS, saveProduct } from '../state/open'
import { anglesOf, cannotSave, edit, follow, jobConditions, save, sameCell, savedFor, select, setStudy, show, showComparison, useStudy, type Conditions } from '../state/study'
import { Button, Check, Field, NumberInput, PathInput, Popover, Reveal, Segmented, Swap, Trouble, Whole } from '../ui/kit'
import { morph } from '../ui/morph'
import { DatePlot, Readout } from './DatePlot'
import { Saving } from './Saving'
import { Series, TRIANGLE } from './Series'
import { Running, Upright } from './Tools'

const EXCLUDED: Record<string, string> = { missing_or_outside_grid: '위치 정보 없음, 영역 밖', insufficient_observed_readings: '현장 측정값 부족', insufficient_common_observations: '같은 날 측정값 부족' }

export function ComparePanel({ item, conditions }: { item: Dataset; conditions: Conditions }) {
  const comparison = useStudy((state) => state.comparison)
  return <>
    <header><h2>현장 대조</h2><Button kind="quiet" label="현장 대조 닫기" icon={<X size={16} />} onClick={() => morph(() => show(null))} /></header>
    {item.component === 'east' ? <p>동서 방향 자료는 침하량과 대조할 수 없습니다.</p>
      : conditions.measure === 'epoch' ? <><p>누적 이동거리는 대조할 수 없습니다.</p><Button onClick={() => edit({ measure: 'change' })}>기간 이동거리로 바꾸기</Button></>
      : comparison ? <Compared /> : <Setup item={item} conditions={conditions} />}
  </>
}

type Before = Methods['study.compare']['params']
function Setup({ item, conditions }: { item: Dataset; conditions: Conditions }) {
  const surveyPath = useStudy((state) => state.surveyPath), example = useStudy((state) => state.example), saving = useStudy((state) => state.saving), jobs = useStudy((state) => state.jobs), seen = useStudy((state) => state.seen), engine = useApp((state) => state.engine.kind)
  const path = surveyPath, saved = savedFor(jobs, conditions)
  const [coordinates, setCoordinates] = useState('')
  const [survey, setSurvey] = useState<SurveyInspection | null>(null)
  const [trouble, setTrouble] = useState<{ on: 'file' | 'run'; error: EngineError } | null>(null)
  const [reading, setReading] = useState(false)
  const [running, setRunning] = useState(false), active = running && jobs.find((job) => job.process === 'study.compare' && isActive(job))
  const [positive, setPositive] = useState<'up' | 'down' | ''>('')
  const [incidence, setIncidence] = useState<number | null>(() => anglesOf(jobs, item.id).incidence)
  const [vertical, setVertical] = useState(false)
  const [sameReference, setSameReference] = useState(false)
  const [minimum, setMinimum] = useState<number | null>(3)
  const setPath = (next: string) => setStudy({ surveyPath: next })
  useEffect(() => { setPositive(''); setCoordinates('') }, [path])
  const basis = conditions.referencePoint && place(conditions.referencePoint)
  useEffect(() => { setSameReference(false) }, [path, basis])
  useEffect(() => { setSurvey(null) }, [path, coordinates])
  useEffect(() => {
    setTrouble(null)
    if (!path) return
    const abort = new AbortController()
    const timer = setTimeout(async () => {
      setReading(true)
      try {
        setSurvey(await call('survey.inspect', { path, inputPositive: null, coordinatesPath: coordinates || null }, { signal: abort.signal }))
      } catch (reason) { if (!isAbort(reason)) { setSurvey(null); setTrouble({ on: 'file', error: asError(reason) }) } } finally { if (!abort.signal.aborted) setReading(false) }
    }, 200)
    return () => { abort.abort(); clearTimeout(timer) }
  }, [path, coordinates])
  const answered = useRef('')
  useEffect(() => {
    if (!survey || answered.current === path) return
    answered.current = path
    const before = jobs.find((job) => job.process === 'study.compare' && job.status === 'successful' && (job.parameters as Before).sourceSha256 === survey.document.sourceSha256)?.parameters as Before | undefined
    if (!before) return
    const map = jobConditions(jobs.find((job) => job.id === before.sourceJobId)), here = map?.datasetId === item.id
    setPositive(before.surveyPositive); setMinimum(before.minimumPairs ?? 3)
    if (before.survey.coordinatesPath) setCoordinates(before.survey.coordinatesPath)
    if (here && before.assumeZeroHorizontal) setVertical(true)
    if (here && before.sameSpatialReference && conditions.referencePoint && sameCell(map!.referencePoint, conditions.referencePoint)) setSameReference(true)
  }, [survey])
  const los = item.component === 'los', stations = survey?.document.stations ?? []
  const located = stations.filter((station) => station.row !== null || station.longitude !== null || survey!.coordinates.some((entry) => entry.id === station.id)).length
  const readings = stations.flatMap((station) => station.observations), actual = readings.filter((entry) => entry.isActual === true).length, left = readings.length - actual
  const declared = survey?.document.signDeclared ? survey.document.inputPositive === 'up' ? 'up' as const : 'down' as const : null, sign = declared ?? (positive || null)
  const blocked = !path ? '현장 기록 파일을 고르세요.' : reading || !survey ? trouble ? '현장 기록의 문제를 먼저 고치세요.' : '현장 기록을 읽고 있습니다.'
    : !actual ? '실측 표시가 있는 값이 없습니다.' : !located ? '측점 좌표를 고르세요.' : !sign ? '현장값의 + 방향을 고르세요.'
    : los && incidence === null ? '입사각을 입력하세요.' : los && !vertical ? '수평 이동 가정을 확인하세요.'
    : conditions.referencePoint && !sameReference ? '현장 기록의 기준점을 확인하세요.' : minimum === null ? '최소 횟수를 입력하세요.' : saved && engine === 'ready' ? null : cannotSave({ seen, conditions }, engine)
  const run = async () => {
    setRunning(true); setTrouble(null)
    try {
      const source = await save()
      if (!source) { const { saving: left } = useStudy.getState(); if (left?.error) setTrouble({ on: 'run', error: left.error }); return }
      const done = await follow(await call('study.compare', {
        projectId: source.projectId, jobId: crypto.randomUUID(), sourceJobId: source.id, planId: (source.parameters as StudyRun).planId, survey: { path, inputPositive: sign!, coordinatesPath: coordinates || null },
        sourceSha256: survey!.document.sourceSha256, coordinatesSha256: survey!.coordinatesSha256 ?? null, surveyPositive: sign!,
        ...(los ? { incidenceDegrees: incidence, assumeZeroHorizontal: vertical } : {}), sameSpatialReference: sameReference, minimumPairs: minimum!
      }))
      if (done.status === 'successful') await showComparison(done)
      else if (done.error) setTrouble({ on: 'run', error: done.error as EngineError })
    } catch (error) { setTrouble({ on: 'run', error: asError(error) }) } finally { setRunning(false) }
  }
  return <>
    <Field label="현장 기록 (CSV, Excel)"><PathInput value={path} onChange={setPath} title="현장 기록" filter={FILTERS.survey} /></Field>
    <Reveal>{example && !path && <Button onClick={() => void exampleSurvey().then((file) => { setPath(file); setIncidence(60); setVertical(true) }, (reason) => setTrouble({ on: 'file', error: asError(reason) }))}>예제 현장 기록 사용하기</Button>}</Reveal>
    <Reveal>{trouble?.on === 'file' && <Trouble error={trouble.error} />}</Reveal>
    <Reveal>{survey && <>
      <p>측점 {count(stations.length)}곳, 측정값 {count(actual)}건{left > 0 && ` (실측 표시 없는 ${count(left)}건 제외)`}{stations.length > located && `, 위치 정보 없는 측점 ${stations.length - located}곳`}</p>
      <Reveal>{(coordinates || located < stations.length) && <Field label="측점 좌표 (CSV)"><PathInput value={coordinates} onChange={setCoordinates} title="측점 좌표" filter={FILTERS.table} /></Field>}</Reveal>
      {!declared && <div className="field"><span>현장값의 + 방향</span><Segmented label="현장값의 + 방향" value={positive} options={[{ value: 'down', label: '아래쪽' }, { value: 'up', label: '위쪽' }]} onChange={setPositive} /></div>}
      {los && <><Field label="위성 입사각"><NumberInput value={incidence} min={0.1} max={89.9} unit="°" onChange={setIncidence} /></Field>
        <Check checked={vertical} onChange={setVertical}>수평 이동은 없다고 가정</Check></>}
      {conditions.referencePoint && <Check checked={sameReference} onChange={setSameReference}>현장 기록의 기준점도 {place(conditions.referencePoint)}</Check>}
      <div className="lines"><Popover className="line" label="조건" trigger={<><span>같은 날 측정 횟수</span><b>{minimum === null ? '' : `${minimum}번 이상`}</b></>}>{() => <Field label="최소 횟수"><NumberInput value={minimum} min={2} step={1} unit="번" onChange={setMinimum} /></Field>}</Popover></div>
    </>}</Reveal>
    <Reveal>{trouble?.on === 'run' && <Trouble error={trouble.error} />}</Reveal>
    <Swap id={saving && saving.stage !== 'failed' ? 'save' : active ? 'run' : 'idle'}>{saving && saving.stage !== 'failed' ? <Saving /> : active ? <Running job={active} />
      : <div className="save"><Button kind="primary" label={saved ? '대조하기' : '저장하고 대조하기'} busy={running} icon={<Play size={16} />} blocked={blocked ?? (running ? '대조하고 있습니다.' : null)} onClick={() => void run()} /></div>}</Swap>
  </>
}

function Compared() {
  const { comparison, jobs, reading } = useStudy(), { report, jobId, station: chosen } = comparison!, job = jobs.find((entry) => entry.id === jobId)
  const station = report.stations.find((entry) => entry.id === chosen)!, angle = station.incidenceDegrees, bias = station.biasMm
  const choose = (id: string) => { const next = report.stations.find((entry) => entry.id === id)!; setStudy({ comparison: { ...comparison!, station: id } }); select({ row: next.row, column: next.column }) }
  const seen = reading.state === 'ready' && reading.value.cell.row === station.row && reading.value.cell.column === station.column ? reading.value : null
  const left = station.unpairedReadings, interpolated = report.source?.interpolatedSkipped ?? 0
  return <>
    {report.stations.length > 1 && <div className="lines"><Popover className="line" label="측점" trigger={<><span>측점</span><b>{station.id}</b></>}>{(close) => <ul className="maps">{report.stations.map((entry) => <li key={entry.id}><button type="button" aria-pressed={entry.id === station.id} onClick={() => { choose(entry.id); close() }}><strong>{entry.id}</strong><span>{num(entry.rmseMm, 2)} mm</span></button></li>)}</ul>}</Popover></div>}
    <Readout><div className="reading"><p className="big"><strong>{num(station.rmseMm, 2)}</strong><span>mm</span><span data-tip="평균제곱근오차">오차(RMSE)</span></p><p>{bias ? <Whole>{`${station.id}의 위성값이 평균 ${num(Math.abs(bias), 2)} mm ${bias > 0 ? '큽니다' : '작습니다'}`}</Whole> : <>{station.id}의 위성값과 현장값 평균이 같습니다</>}</p></div></Readout>
    <DatePlot taking title="침하량 (mm)" marks={<><span><svg viewBox="-8 -9 16 14" aria-hidden><path className="field-mark" d={TRIANGLE} /></svg>현장</span><span><svg viewBox="-6 -6 12 12" aria-hidden><circle className="sample" r="3.4" /></svg>위성</span></>}>{(frame) => <Series label={`${station.id}의 침하량, 현장과 위성 ${station.pairs.length}쌍, 단위 mm`} pairs={station.pairs.map((pair) => ({ date: pair.date, field: pair.measuredDownMm, satellite: pair.satelliteDownMm }))} down height={148} {...frame} />}</DatePlot>
    <div className="lines">
      {station.sourceComponent === 'los' && <Upright incidence={angle ?? 0}><p>지도의 {seen?.details.value != null && <>{signed(seen.details.value)} {unit(seen.conditions.measure === 'velocity' ? 'mm/year' : 'mm')}</>} 값은 위성 방향 거리입니다.</p></Upright>}
      <Popover wide className="line" label="날짜별 침하량" trigger={<><span>날짜별 값</span><b>{count(station.pairs.length)}일</b></>}>{() => <>
        <table aria-label="날짜별 침하량"><thead><tr><th>날짜</th><th>현장</th><th>위성</th><th>차이</th></tr></thead>
          <tbody>{station.pairs.map((pair) => <tr key={pair.date}><th>{pair.date}</th><td>{num(pair.measuredDownMm)}</td><td>{num(pair.satelliteDownMm)}</td><td>{signed(pair.residualMm)}</td></tr>)}</tbody></table>
        <p className="note">기준일 {station.pairs[0]!.date}</p>
        {(left > 0 || interpolated > 0) && <p className="note">제외한 현장값: {[left > 0 && `위성 관측 없는 날 ${count(left)}건`, interpolated > 0 && `계산으로 채운 값 ${count(interpolated)}건`].filter(Boolean).join(', ')}</p>}</>}</Popover>
      {report.excluded.length > 0 && <Popover className="line" label="제외한 측점" trigger={<><span>제외한 측점</span><b>{count(report.excluded.length)}</b></>}>{() => <ul className="reasons">{report.excluded.map((entry) => <li key={entry.station}><strong>{entry.station}</strong><p>{EXCLUDED[entry.reason] ?? entry.reason}</p></li>)}</ul>}</Popover>}
    </div>
    <div className="save">
      <Button label="조건 바꾸기" icon={<SlidersHorizontal size={16} />} onClick={() => morph(() => setStudy({ comparison: null }))} />
      {job?.outputs.filter((file) => file.name.endsWith('.csv')).slice(0, 1).map((file) => <Button key={file.name} label="CSV로 내보내기" icon={<FileOutput size={16} />} onClick={() => void saveProduct(job, file.name, `현장 대조 ${file.name}`)} />)}
    </div>
  </>
}
