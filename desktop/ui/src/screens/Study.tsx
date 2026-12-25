import { ArrowLeft, Check as Tick, Crosshair, FileCheck2, FileOutput, FolderOpen, MapPin, Plus, RotateCcw, RotateCw, Save as Disk, Undo2, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { EngineError } from '../engine/client'
import type { Dataset, Project, ReadingDetails } from '../engine/contract'
import { host } from '../engine/host'
import { absence, bytes, component, count, dayUse, direction, ends, fileName, MEASURES, missingReference, NOTES, num, place, signed, SUPPORTS, type Measure } from '../engine/text'
import type { Scheme } from '../map/colour'
import { earthOf, whereIs } from '../map/earth'
import { aspectOf } from '../map/grid'
import { hold } from '../map/hold'
import type { History, Hover } from '../map/renderer'
import { useMissing, useScale } from '../map/scale'
import { previewSource, readHistory, resultSource, type GridSource } from '../map/source'
import { useHeld, useRead } from '../map/whole'
import { go, useApp } from '../state/app'
import { browse, saveProduct, verifySource } from '../state/open'
import { addPin, cannotSave, chooseDataset, dataset, edit, exportZip, zipOf, includedDates, jobConditions, loadReview, nativeOf, pin, recalculate, relativeOf, reloadProject, sameCell, sameConditions, save, savedFor, select, setStudy, show, undo, useStudy, type Cell, type Conditions, type LayerName, type PointReading } from '../state/study'
import { keepThumb, readThumb } from '../state/thumbs'
import { cx, useLayout } from '../ui/env'
import { fold, spot } from '../ui/flight'
import { Guard } from '../ui/Guard'
import { morph } from '../ui/morph'
import { Button, Card, Choices, Field, Popover, Reveal, Rows, Said, Segmented, Swap, Trouble, Whole } from '../ui/kit'
import { Loading } from '../ui/Tide'
import { ComparePanel } from './Compare'
import { Readout, useDock } from './DatePlot'
import { PointPlot, TopPlot, useTops, Waits, type Tops } from './Focus'
import { JobsPanel, Records } from './Jobs'
import { Pane } from './Pane'
import { Height } from './Relief'
import { Period } from './Period'
import { ms } from './plot'
import { Saving } from './Saving'
import { Missing, Overview, Scale } from './Scale'
import { Compared, DecomposePanel, RegionsPanel, SlopePanel } from './Tools'
import { NOT_DRAWN } from './Undrawn'

export function goHome(key: string) {
  const thumb = readThumb(key), from = spot.read?.()
  if (thumb && from) fold(key, thumb.src[document.documentElement.dataset.theme as Scheme], from, !!thumb.relief)
  go({ name: 'home' })
}

export function Study() {
  const { project, openError } = useStudy(), item = useStudy((state) => dataset(state))
  if (openError) return <main className="pane alone"><Trouble error={openError}><Button kind="primary" label="모든 지도로" icon={<ArrowLeft size={16} />} onClick={() => go({ name: 'home' })} /></Trouble></main>
  if (project && !project.datasets.length) return <Bare project={project} />
  if (!project || !item) return <Loading>지도를 열고 있습니다</Loading>
  return <Sheet key={item.id} item={item} />
}

function Bare({ project: { id, name } }: { project: Project }) {
  const jobs = useStudy((state) => state.jobs.length)
  return <main className="pane alone"><div className="ask"><h1>{name}</h1><p>이 지도에는 아직 자료가 없습니다.</p><div className="row"><Button kind={jobs ? 'plain' : 'primary'} label="자료 추가" icon={<Plus size={16} />} onClick={() => void browse({ id, name })} /></div>{jobs > 0 && <Records />}</div></main>
}

interface Made { source: GridSource; conditions: Conditions }
/** 화면에 함께 나타나는 한 벌. 지도, 오른쪽 숫자, 그래프가 모두 여기서 나온다. */
interface Drawn extends Made { layer: LayerName; tops: Tops; past: History | null }

function Sheet({ item }: { item: Dataset }) {
  const state = useStudy(), { project, jobs, layer, point, pins, panel, comparison, picking, example } = state, conditions = state.conditions!
  const saved = savedFor(jobs, conditions)
  const [made, setMade] = useState<Made | null>(null)
  const [failure, setFailure] = useState<{ code: string; message: string } | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [hover, setHover] = useState<Hover | null>(null)
  const wanted = saved ? `result:${saved.id}` : `preview:${JSON.stringify(conditions)}`
  useEffect(() => {
    const abort = new AbortController()
    let next: GridSource | null = null
    setFailure(null)
    const timer = setTimeout(async () => {
      try {
        next = saved ? await resultSource(project!.id, saved.id, item, jobConditions(saved)!, abort.signal) : previewSource(project!.id, item, conditions)
        if (abort.signal.aborted) return next.close()
        setMade({ source: next, conditions })
      } catch (error) { if (!abort.signal.aborted) setFailure(error as { code: string; message: string }) }
    }, made && !saved ? 90 : 0)
    return () => { abort.abort(); clearTimeout(timer); setTimeout(() => next?.close(), 0) }
  }, [wanted, attempt])
  const source = made?.source ?? null, broken = !!saved && (failure ?? source?.error)?.code === 'output_changed'
  const active = source?.layers.includes(layer) ? layer : 'value', aimed = !!made && sameConditions(made.conditions, conditions), read = useRead(source, active)
  const { grid } = item, names = component(item.component), tops = useTops(item, read.whole ? source : null, made?.conditions ?? conditions), past = usePast(project!.id, item, conditions)
  const reading = useStudy(({ reading }) => reading.state === 'ready' ? reading.value : null), unread = useStudy(({ reading }) => reading.state === 'error' ? reading.error : null)
  const told = !point || !!unread || !!reading && sameCell(reading.cell, point) && sameConditions(reading.conditions, conditions)
  const next = useMemo((): Drawn | null => made && tops && past && { ...made, layer: active, tops, past: past.values && historyOf(past.values, item.dates, includedDates(made.conditions, item.dates)) }, [made, active, tops, past])
  const drawn = useRef<Drawn | null>(null), { shown, phase } = useHeld(next, aimed && read.whole && (told || drawn.current?.source === source), (shown) => sameConditions(shown.conditions, conditions) && shown.layer === active, !!failure || !!source?.error)
  drawn.current = shown
  const seen = phase === 'failed' ? null : shown, waits = !told || phase === 'first' || phase === 'next', answer = useRef<PointReading | null>(null), lit = answer.current = point ? hold(answer.current, reading, !waits) : null
  const kept = useRef(readThumb(project!.id)), before = kept.current?.measure === conditions.measure && kept.current.component === item.component ? kept.current : null
  const scaling = useScale(shown?.source ?? null, shown?.layer ?? active, shown ? includedDates(shown.conditions, item.dates).length : 0, { unit: conditions.measure === 'velocity' ? 'mm/year' : 'mm', limit: before?.limit ?? 0 }), missing = useMissing(seen?.source ?? null)
  useEffect(() => { if (phase === 'whole') setStudy({ seen: shown!.conditions }) }, [shown, phase])

  const aspect = aspectOf(grid)
  const native = useMemo(() => nativeOf(item), [item])
  const reference = state.overlay.reference ? { cell: state.overlay.reference, changed: true } : conditions.referencePoint ? { cell: conditions.referencePoint, changed: true } : native && native !== 'outside' ? { cell: native, changed: false } : null
  const surveyed = useMemo(() => panel === 'compare' && comparison ? { survey: comparison.report.stations.map((entry) => ({ id: entry.id, cell: entry })) } : null, [panel, comparison?.jobId])
  const several = project!.datasets.length > 1, { merged, plot, dock } = useLayout(), taken = useDock((state) => state.taken), dated = item.dates.length > 1
  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || (event.target as Element).closest?.('input')) return
      if (event.key.toLowerCase() === 'z') morph(undo); else if (event.key.toLowerCase() === 's') void save(); else return
      event.preventDefault()
    }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  }, [])
  return (
    <Pane id={project!.id} unreal={state.example === true} grid={grid} aspect={aspect} source={shown?.source ?? null} reading={{ source, ...read }} phase={phase} renewing={!shown || !sameConditions(shown.conditions, conditions)} basis={JSON.stringify(shown?.conditions)} layer={shown?.layer ?? active} scaling={scaling} selected={point} pins={pins} reference={reference} overlay={surveyed ?? state.overlay} labels={state.labels} history={shown?.past ?? null} name={project!.name} title={<Title item={item} />} describe={`${names.name} ${MEASURES[conditions.measure].name} 지도`}
      marks={<>{several && <span className="which-file">{fileName(item.input.path)}</span>}{example && <span className="chip">가상 자료</span>}</>}
      picking={picking} onUnpick={() => morph(() => setStudy({ picking: null }))}
      onSelect={(cell, additive) => { const turn = () => additive ? pin(cell) : select(cell); if (!point || additive) morph(turn); else turn() }} onMove={select} onHover={setHover} onEscape={() => morph(() => select(null))} problem={failure} remedy={broken ? { label: '다시 계산하기', run: recalculate } : null} onRetry={() => setAttempt(attempt + 1)}
      onWhole={(made) => keepThumb(project!.id, { ...made, name: project!.name, measure: conditions.measure, component: item.component, start: conditions.start, end: conditions.end, example: example === true, coarse: grid.width < 200, limit: scaling.scale.limit })}
      bottom={(still) => <Period item={item} conditions={conditions} still={still} />} rise={dated ? dock : 60}
      side={<>
        <Card className={cx('controls', panel && 'brief')} label="조절">
          {!(merged && panel) && <Segmented label="표시할 값" value={conditions.measure} options={(item.dates.length > 1 ? ['velocity', 'change', 'epoch'] as const : ['epoch'] as const).map((value) => ({ value, label: MEASURES[value].short, name: MEASURES[value].name, tip: MEANINGS[value] }))} onChange={(measure) => morph(() => edit({ measure }))} />}
          <Scale cells={grid.height * grid.width} source={seen?.source ?? null} layer={shown?.layer ?? active} onLayer={(next) => morph(() => setStudy({ layer: next }))} scaling={scaling} names={ends(item.component)} hover={hover} selected={point} />
          {!panel && <>{!merged && <div className="lines">
            <Missing source={seen?.source ?? null} layer={shown?.layer ?? active} failed={phase === 'failed'} onLayer={(next) => morph(() => setStudy({ layer: next }))} />
            <Reference item={item} conditions={conditions} native={native} point={point} />
            <Direction item={item} />
          </div>}
          <Save conditions={conditions} broken={broken} hollow={phase === 'whole' && missing === grid.height * grid.width} /></>}
        </Card>
        <Card className="summary" shows={panel ? `${panel} ${comparison?.jobId ?? ''}` : pins.length ? `비교 ${pins.map(place).join()}` : point ? place(point) : ''} label={panel ? TOOLS[panel] : pins.length ? '칸 비교' : point ? '고른 칸' : '요약'}>
          <Guard key={panel ?? 'map'} instead={(again) => <Trouble error={NOT_DRAWN}><Button label="닫기" icon={<X size={16} />} onClick={() => { show(null); select(null); again() }} /></Trouble>}>{panel === 'compare' ? <ComparePanel item={item} conditions={conditions} /> : panel === 'slope' ? <SlopePanel item={item} conditions={conditions} /> : panel === 'regions' ? <RegionsPanel item={item} conditions={conditions} drawn={shown} /> : panel === 'decompose' ? <DecomposePanel item={item} conditions={conditions} /> : panel === 'jobs' ? <JobsPanel />
            : pins.length ? <Compared item={item} conditions={conditions} /> : point ? <Point item={item} point={point} reading={lit} error={unread} waits={waits} /> : <><Overview source={seen?.source ?? null} unit={scaling.unit} waits={phase !== 'failed'} names={ends(item.component)} onSelect={(cell) => morph(() => select(cell))} />{!plot && dated && phase !== 'failed' && <TopPlot item={item} tops={seen?.tops ?? null} />}</>}</Guard>
        </Card>
        {plot > 0 && dated && !taken && !pins.length && (point ? panel && !unread && <PointPlot item={item} reading={lit} waits={waits} /> : phase !== 'failed' && <TopPlot item={item} tops={seen?.tops ?? null} />)}
      </>} />
  )
}

/** 몇 칸뿐인 지도는 칸마다 날짜별 선을 그린다. 그리지 않는 지도는 읽을 것이 없으므로 바로 빈 답을 준다. */
function usePast(projectId: string, item: Dataset, conditions: Conditions) {
  const { grid, dates } = item, few = grid.height * grid.width <= 48 && dates.length > 1 && dates.length <= 60, basis = JSON.stringify(relativeOf(conditions)), [found, setFound] = useState<{ basis: string; values: Array<ArrayLike<number | null>> | null } | null>(null)
  useEffect(() => {
    if (!few) return
    const abort = new AbortController(), put = (values: Array<ArrayLike<number | null>> | null) => { if (!abort.signal.aborted) setFound({ basis, values }) }
    readHistory(projectId, item, relativeOf(conditions), abort.signal).then(put, () => put(null))
    return () => abort.abort()
  }, [basis])
  return !few ? NO_PAST : found?.basis === basis ? found : null
}
const NO_PAST = { values: null }
function historyOf(values: Array<ArrayLike<number | null>>, dates: string[], included: string[]): History {
  const all = values.flatMap((plane) => Array.from(plane).filter((value) => value !== null)), first = ms(dates[0]!), span = ms(dates.at(-1)!) - first
  return { at: dates.map((date) => (ms(date) - first) / span), values, low: Math.min(0, ...all), high: Math.max(0, ...all), used: dates.map((date) => included.includes(date)) }
}

export const TOOLS = { compare: '현장 대조', slope: '비탈면', regions: '구역', decompose: '방향별 이동거리', jobs: '기록' }

function Title({ item }: { item: Dataset }) {
  const { project } = useStudy(), { id, name, datasets } = project!, { grid, input, sources } = item, whole = sources.find((entry) => entry.path === input.path)
  return <Popover className="title" label="이 지도의 자료" trigger={<h1>{name}</h1>}>{(close) => <>
    {datasets.length > 1 && <Choices value={item.id} options={datasets.map((entry) => ({ value: entry.id, label: fileName(entry.input.path), note: component(entry.component).name }))} onChange={(next) => { close(); if (next !== item.id) chooseDataset(next) }} />}
    <dl className="facts">
      {datasets.length === 1 && <div><dt>파일</dt><dd>{fileName(input.path)}</dd></div>}
      <div><dt>관측</dt><dd>{count(item.dates.length)}일</dd></div>
      <div><dt>크기</dt><dd>{count(grid.height)}행 {count(grid.width)}열</dd></div>
      {input.window && <div><dt>불러온 영역</dt><dd>{place(input.window)}부터</dd></div>}
      <div><dt>좌표계</dt><dd>EPSG {grid.epsg}</dd></div>
      {whole?.size != null && <div><dt>원본 크기</dt><dd>{bytes(whole.size)}</dd></div>}
      {input.maskPath && <div><dt>마스크</dt><dd>{fileName(input.maskPath)}</dd></div>}
      {input.coherencePath && <div><dt>긴밀도</dt><dd>{num(input.coherenceThreshold ?? 0, 2)} 이상</dd></div>}
    </dl>
    <div className="icons"><Button label="원본 폴더 열기" icon={<FolderOpen size={16} />} onClick={() => void host('file.reveal', { path: input.path }).catch(() => verifySource(item))} /><Button label="원본 확인" icon={<FileCheck2 size={16} />} onClick={() => { close(); void verifySource(item) }} />
      <Button label="자료 추가" icon={<Plus size={16} />} onClick={() => { close(); void browse({ id, name }) }} /></div>
  </>}</Popover>
}

const MEANINGS: Record<Measure, string> = { velocity: '1년에 움직이는 거리', change: '시작일부터 종료일까지 움직인 거리', epoch: '기준일부터 고른 날까지 움직인 거리' }

function Point({ item, point, reading, error, waits }: { item: Dataset; point: Cell; reading: PointReading | null; error: EngineError | null; waits: boolean }) {
  if (error) return <Readout><Head item={item} point={point} /><Trouble error={error} /></Readout>
  const details = reading?.details, measure = reading?.conditions.measure ?? 'velocity', value = details?.value ?? null, unit = measure === 'velocity' ? 'mm/년' : 'mm', why = details && value === null ? absence(details) : null
  return <>
    <Readout><Head item={item} point={point} />
    <Said>{!waits && !!details && [place(point), why ?? `${signed(value!, 1)} ${unit}`, value !== null && direction(item.component, measure, value)]}</Said>
    <Waits on={waits}>
      <div className="reading">{why ? <><p className="big void"><strong>값 없음</strong></p><p>{why}</p></> : <><p className={cx('big', value === null || value === 0 ? null : value < 0 ? 'less' : 'more')}><strong>{value !== null && signed(value, 1)}</strong><span>{unit}</span></p><p>{value !== null && direction(item.component, measure, value)}</p></>}</div>
      {measure === 'velocity' && value !== null && <p className="note">{details!.availableCount === 2 ? '추세선 오차 확인 불가 (관측 2일)' : details!.fitRmseMm === null ? null : <Whole>{`추세선 오차 ${num(details!.fitRmseMm, 2)} mm`}</Whole>}</p>}
      {item.dates.length > 1 && <Used details={details ?? null} />}
    </Waits></Readout>
    <PointPlot item={item} reading={reading} waits={waits} />
  </>
}
const RULES: Record<Measure, string> = { velocity: '추세선 기울기', change: '종료일 − 시작일', epoch: '고른 날의 값' }
function Used({ details }: { details: ReadingDetails | null }) {
  return <div className="lines"><Popover wide className="line" label="계산에 사용한 날" trigger={<><span>계산에 사용한 날</span><b>{details && `${details.observations.length}일 중 ${details.usedCount}일`}</b></>}>{() => details && <><dl className="facts"><div><dt>계산 방법</dt><dd>{RULES[details.period.measure]}</dd></div></dl>
    <table aria-label="날짜별 값과 사용 여부"><thead><tr><th>날짜</th><th>이동거리 (mm)</th><th>계산</th></tr></thead>
      <tbody>{details.observations.map((day) => <tr key={day.date} className={cx(!day.used && 'unused')}><th>{day.date}</th><td>{day.millimetres === null ? SUPPORTS[day.support].name : signed(day.millimetres)}</td><td>{dayUse(day)}</td></tr>)}</tbody></table></>}</Popover></div>
}
const Head = ({ item: { grid }, point }: { item: Dataset; point: Cell }) => { const at = whereIs(grid, earthOf(grid), point.row, point.column); return <header><h2>{place(point)}{at && <small data-tip="칸 중심의 위치">{at}</small>}<Height cell={point} /></h2>
  <Button kind="quiet" label="다른 칸과 비교" icon={<Plus size={16} />} onClick={() => morph(addPin)} /><Button kind="quiet" label="고른 칸 닫기" icon={<X size={16} />} onClick={() => morph(() => select(null))} /></header> }

function Reference({ item, conditions: c, native, point }: { item: Dataset; conditions: Conditions; native: ReturnType<typeof nativeOf>; point: Cell | null }) {
  const own = native === 'outside' ? null : native, now = c.referencePoint ?? own
  return <Popover className="line" label="기준" {...useAsked('reference')} trigger={<><span>기준점</span><b>{now ? place(now) : native ? '불러온 영역 밖' : '정보 없음'}{c.referenceDate && `, ${c.referenceDate}`}</b></>}>{(close) => <>
    <p>{c.referencePoint ? '직접 고른 기준점' : native ? '원본의 기준점' : '기준점 정보 없음'}</p>
    <div className="icons">
      <Button label="지도에서 기준점 고르기" icon={<Crosshair size={16} />} onClick={() => { close(); morph(() => setStudy({ picking: { prompt: '기준점 고르기', mode: 'cell', pick: (cell) => morph(() => { setStudy({ picking: null }); edit({ referencePoint: own && sameCell(cell, own) ? null : cell }) }) } })) }} />
      {point && !sameCell(now, point) && <Button label={`고른 칸 ${place(point)}을 기준점으로`} icon={<MapPin size={16} />} onClick={() => { edit({ referencePoint: own && sameCell(point, own) ? null : point }); close() }} />}
      {c.referencePoint && <Button label={own ? `원래 기준점 ${place(own)}로` : '원래 기준으로'} icon={<RotateCcw size={16} />} onClick={() => { edit({ referencePoint: null }); close() }} />}
    </div>
    <Field label="기준일"><select value={c.referenceDate ?? ''} onChange={(event) => edit({ referenceDate: event.target.value || null })}><option value="">원본 그대로{item.reference?.date ? ` (${item.reference.date})` : ''}</option>{item.dates.map((date) => <option key={date}>{date}</option>)}</select></Field>
  </>}</Popover>
}

const useAsked = (what: 'reference' | 'direction') => ({ begin: useStudy((state) => state.asking === what), onOpen: () => setStudy({ asking: null }) })
function Direction({ item }: { item: Dataset }) {
  const { name, positive } = component(item.component)
  return <Popover className="line" label="측정 방향" {...useAsked('direction')} trigger={<><span>측정 방향</span><b>{name}</b></>}>{() => <div className="prose">{item.component === 'los' ? <><p>위성과 땅 사이의 거리 변화(LOS)입니다.</p><dl className="facts"><div><dt>침하 방향 (−)</dt><dd>위성에서 멀어지는 방향</dd></div><div><dt>융기 방향 (+)</dt><dd>위성에 가까워지는 방향</dd></div></dl><p>수평 이동도 포함되어 침하량과 다릅니다.</p></> : <p>{positive}으로 움직이면 +입니다.</p>}</div>}</Popover>
}

function Save({ conditions, broken, hollow }: { conditions: Conditions; broken: boolean; hollow: boolean }) {
  const { saving, jobs, past, seen, zipping } = useStudy(), engine = useApp((state) => state.engine.kind), saved = savedFor(jobs, conditions)
  const failed = saving?.stage === 'failed' && sameConditions(saving.conditions, conditions) ? saving.error : null
  const row = useRef<HTMLDivElement>(null), pressed = useRef(0), busy = saving !== null && saving.stage !== 'failed' || zipping, [asked, setAsked] = useState(false)
  const kept = !!saved && !broken, blocked = (broken ? '먼저 다시 계산하세요.' : cannotSave({ seen, conditions }, engine)) ?? (hollow ? '저장할 값이 없습니다.' : null)
  useEffect(() => {
    if (busy || !pressed.current) return
    const at = pressed.current
    pressed.current = 0
    if (document.activeElement === document.body || document.activeElement?.matches('.card')) [...row.current!.querySelectorAll<HTMLElement>(':scope > button')].at(at)?.focus({ preventScroll: true })
  }, [busy])
  useEffect(() => { if (!busy) setAsked(false) }, [busy])
  return <>
    <Reveal>{!busy && failed && <Trouble error={failed} />}</Reveal>
    <Swap id={busy ? 'busy' : 'idle'}>{busy ? <Saving /> : <div ref={row} className="save">
      <Button label="조건 되돌리기 (Ctrl+Z)" blocked={past.length ? null : "되돌릴 조건이 없습니다."} icon={<Undo2 size={17} />} onClick={() => morph(undo)} />
      {kept ? <Popover key="files" label="내보내기" begin={asked} icon={<FileOutput size={16} />}>{() => <Saved jobId={saved.id} onZip={() => { pressed.current = -2 }} />}</Popover>
        : <Button key="export" label="내보내기" tip="저장하고 내보내기" blocked={blocked} icon={<FileOutput size={16} />} onClick={() => { setAsked(true); void save().then((done) => { if (!done) setAsked(false) }) }} />}
      <Button kind={kept ? 'plain' : 'primary'} label={kept ? '저장 완료' : failed ? '다시 저장' : '지도 저장'} blocked={kept ? '저장한 지도입니다' : blocked} icon={kept ? <Tick size={16} /> : <Disk size={16} />} onClick={() => { pressed.current = -1; void save() }} />
    </div>}</Swap>
  </>
}

function Saved({ jobId, onZip }: { jobId: string; onZip: () => void }) {
  const job = useStudy((state) => state.jobs.find((entry) => entry.id === jobId))!, review = useStudy((state) => state.reviews[jobId])
  useEffect(() => { void loadReview(job) }, [jobId])
  if (review?.state === 'error') return <Trouble error={review.error}><Button label="다시 확인" icon={<RotateCw size={16} />} onClick={() => void loadReview(job)} /></Trouble>
  if (review?.state !== 'ready') return <p className="note" role="status">원본과 비교하고 있습니다</p>
  const { plan, source, canExport } = review.value, notes = plan.notes.filter((note) => NOTES[note].weight === 'caution' && !['lineOfSight', 'partialCoverage', 'focusUnavailable'].includes(note))
  const name = `${useStudy.getState().project!.name} ${MEASURES[plan.period.measure].name} ${plan.period.end}`, pack = () => { onZip(); void exportZip().then((made) => { if (made) void saveProduct(made.job, zipOf(made.job), made.name) }) }
  return <div className="result">
    {source !== 'current' && <Trouble error={{ code: source === 'changed' ? 'source_changed' : 'source_unavailable', message: '' }}><Button label="다시 확인" icon={<RotateCw size={16} />} onClick={() => void reloadProject().then(() => loadReview(job))} /></Trouble>}
    {notes.length > 0 && <ul className="reasons">{notes.map((note) => { const { title, detail } = note === 'referenceUndeclared' ? missingReference(plan) : NOTES[note]; return <li key={note}><strong><Whole>{title}</Whole></strong><p><Whole>{detail}</Whole></p></li> })}</ul>}
    <Rows items={[{ name: 'GeoTIFF', note: '지도', run: () => void saveProduct(job, 'map.tif', `${name}.tif`) },
      { name: 'ZIP', note: '지도, 조건, 근거', blocked: canExport ? null : source === 'current' ? 'ZIP을 지원하지 않는 지도입니다.' : '원본이 바뀌었습니다.', run: pack }]} />
  </div>
}
