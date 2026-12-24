import { Check as Tick, Crosshair, Download, Plus, Undo2, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { Dataset, Project } from '../engine/contract'
import { host } from '../engine/host'
import { bytes, component, count, direction, explain, fileName, MEASURES, missingReference, NOTES, num, place, signed, SUPPORTS, type Measure } from '../engine/text'
import { aspectOf, coordinates, isGeographic } from '../map/grid'
import type { Hover } from '../map/renderer'
import { useMissing, useScale } from '../map/scale'
import { previewSource, readHistory, resultSource, type GridSource } from '../map/source'
import { go, useApp } from '../state/app'
import { browse, saveProduct, verifySource } from '../state/open'
import { addPin, cannotSave, chooseDataset, dataset, edit, exportZip, zipOf, includedDates, jobConditions, loadReview, nativeOf, pin, recalculate, relativeOf, reloadProject, sameCell, sameConditions, save, savedFor, select, setStudy, show, undo, useStudy, type Cell, type Conditions } from '../state/study'
import { keepThumb, readThumb } from '../state/thumbs'
import { cx, useLate, useLayout } from '../ui/env'
import { fold, spot } from '../ui/flight'
import { Guard } from '../ui/Guard'
import { morph } from '../ui/morph'
import { Button, Card, Choices, Field, Popover, Said, Segmented, Trouble } from '../ui/kit'
import { ComparePanel } from './Compare'
import { Readout, useDock } from './DatePlot'
import { PointPlot, TopPlot, usePoint } from './Focus'
import { JobsPanel, Records } from './Jobs'
import { Pane } from './Pane'
import { Period } from './Period'
import { ms } from './plot'
import { Saving } from './Saving'
import { Missing, Overview, Scale } from './Scale'
import { Compared, DecomposePanel, RegionsPanel, SlopePanel } from './Tools'
import { NOT_DRAWN } from './Undrawn'

/** 보고 있던 지도를 접어 처음 화면의 제자리로 돌려보낸다. */
export function goHome(key: string) {
  const thumb = readThumb(key), from = spot.read?.()
  if (thumb && from) fold(key, thumb.src[document.documentElement.dataset.theme as 'light' | 'dark'], from)
  go({ name: 'home' })
}

export function Study() {
  const { project, opening, openError } = useStudy(), item = useStudy((state) => dataset(state))
  if (openError) return <main className="pane alone"><Trouble error={openError}><Button kind="primary" onClick={() => go({ name: 'home' })}>모든 지도로</Button></Trouble></main>
  if (project && !project.datasets.length) return <Bare project={project} />
  if (!project || !item) return <main className="pane alone" aria-busy={!!opening}><p role="status">지도를 여는 중</p></main>
  return <Sheet key={item.id} item={item} />
}

/** 자료를 넣기 전에 멈췄거나 원자료 처리만 한 지도. 처리한 시계열은 기록에서 연다. */
function Bare({ project: { id, name } }: { project: Project }) {
  const jobs = useStudy((state) => state.jobs.length)
  return <main className="pane alone"><div className="ask"><h1>{name}</h1><p>이 지도에는 아직 자료가 없습니다.</p><div className="row"><Button kind={jobs ? 'plain' : 'primary'} onClick={() => void browse({ id, name })}>자료 더하기</Button></div>{jobs > 0 && <Records />}</div></main>
}

function Sheet({ item }: { item: Dataset }) {
  const state = useStudy(), { project, jobs, layer, point, pins, panel, comparison, picking, example } = state, conditions = state.conditions!
  const saved = savedFor(jobs, conditions)
  const [made, setMade] = useState<{ source: GridSource; conditions: Conditions; same: boolean } | null>(null)
  const [failure, setFailure] = useState<{ code: string; message: string } | null>(null)
  const [attempt, setAttempt] = useState(0)
  const [hover, setHover] = useState<Hover | null>(null)
  const last = useRef(made)
  last.current = made
  const wanted = saved ? `result:${saved.id}` : `preview:${JSON.stringify(conditions)}`
  useEffect(() => {
    const abort = new AbortController()
    let next: GridSource | null = null
    setFailure(null)
    // 손잡이를 끄는 동안 지나간 조건은 계산하지 않는다. 앞의 지도는 새 값이 올 때까지 남는다.
    const timer = setTimeout(async () => {
      try {
        next = saved ? await resultSource(project!.id, saved.id, item, jobConditions(saved)!, abort.signal) : previewSource(project!.id, item, conditions)
        if (abort.signal.aborted) return next.close()
        const before = last.current
        setMade({ source: next, conditions, same: !!before && sameConditions(before.conditions, conditions) && before.source.count('value') === before.source.tiles })
      } catch (error) { if (!abort.signal.aborted) setFailure(error as { code: string; message: string }) }
    }, last.current && !saved ? 90 : 0)
    return () => { abort.abort(); clearTimeout(timer); setTimeout(() => next?.close(), 0) }
  }, [wanted, attempt])
  const source = made?.source ?? null, broken = !!saved && (failure ?? source?.error)?.code === 'output_changed'
  const active = source?.layers.includes(layer) ? layer : 'value'
  const kept = useRef(readThumb(project!.id)), before = kept.current?.measure === conditions.measure && kept.current.component === item.component ? kept.current : null
  const included = includedDates(conditions, item.dates), scaling = useScale(source, active, included.length, { unit: conditions.measure === 'velocity' ? 'mm/year' : 'mm', limit: before?.limit ?? 0 })
  const current = !!made && sameConditions(made.conditions, conditions) && (made.same || scaling.progress.read > 0), { read, total } = scaling.progress, missing = useMissing(source)
  useEffect(() => { if (current && total && read === total) setStudy({ seen: made!.conditions }) }, [made, current, read, total])
  const drawn = useRef(false)
  if (current) drawn.current = true
  const behind = useLate(drawn.current && !current && !failure && !source?.error, 160)

  const { grid } = item, names = component(item.component)
  const [past, setPast] = useState<Array<ArrayLike<number | null>> | null>(null), basis = JSON.stringify(relativeOf(conditions))
  useEffect(() => {
    setPast(null)
    if (grid.height * grid.width > 48 || item.dates.length < 2 || item.dates.length > 60) return
    const abort = new AbortController()
    readHistory(project!.id, item, relativeOf(conditions), abort.signal).then(setPast, () => {})
    return () => abort.abort()
  }, [basis])
  const history = useMemo(() => {
    if (!past) return null
    const all = past.flatMap((values) => Array.from(values).filter((value) => value !== null)), first = ms(item.dates[0]!), span = ms(item.dates.at(-1)!) - first
    return { at: item.dates.map((date) => (ms(date) - first) / span), values: past, low: Math.min(0, ...all), high: Math.max(0, ...all), used: item.dates.map((date) => included.includes(date)) }
  }, [past, included.join()])
  const aspect = aspectOf(grid)
  const native = useMemo(() => nativeOf(item), [item])
  const reference = conditions.referencePoint ? { cell: conditions.referencePoint, changed: true } : native && native !== 'outside' ? { cell: native, changed: false } : null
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
    <Pane id={project!.id} grid={grid} aspect={aspect} source={source} same={made?.same} behind={behind} layer={active} scaling={scaling} selected={point} pins={pins} reference={reference} overlay={surveyed ?? state.overlay} labels={state.labels} history={history} name={project!.name} title={<Title item={item} />} describe={`${names.name} ${MEASURES[conditions.measure].name} 지도`}
      marks={<>{several && <span className="which-file">{fileName(item.input.path)}</span>}{example && <span className="chip">합성 자료</span>}</>}
      picking={picking} onUnpick={() => morph(() => setStudy({ picking: null }))}
      onSelect={(cell, additive) => { const turn = () => additive ? pin(cell) : select(cell); if (!point || additive) morph(turn); else turn() }} onMove={select} onHover={setHover} onEscape={() => morph(() => select(null))} problem={failure} remedy={broken ? { label: '다시 계산하기', run: recalculate } : null} onRetry={() => setAttempt(attempt + 1)}
      onWhole={(src) => keepThumb(project!.id, { src, shape: grid.height * aspect / grid.width, name: project!.name, measure: conditions.measure, component: item.component, start: conditions.start, end: conditions.end, example: example === true, coarse: grid.width < 200, limit: scaling.scale.limit, missing: missing! })}
      bottom={<Period item={item} conditions={conditions} />} rise={dated ? dock : 60}
      side={<>
        <Card className={cx('controls', panel && 'brief')} label="조절">
          {!(merged && panel) && <Segmented label="무엇을 볼지" value={conditions.measure} options={(item.dates.length > 1 ? ['velocity', 'change', 'epoch'] as const : ['epoch'] as const).map((value) => ({ value, label: MEASURES[value].name, tip: MEANINGS[value] }))} onChange={(measure) => morph(() => edit({ measure }))} />}
          <Scale source={source} layer={active} onLayer={(next) => morph(() => setStudy({ layer: next }))} scaling={scaling} names={names} hover={hover} selected={point} />
          {!panel && <>{!merged && <div className="lines">
            <Missing source={source} layer={active} onLayer={(next) => morph(() => setStudy({ layer: next }))} before={before?.missing} />
            <Reference item={item} conditions={conditions} native={native} point={point} />
            <Popover className="line" label="측정 방향" trigger={<><span>측정 방향</span><b>{names.name}</b></>}>{() => <div className="prose">{item.component === 'los' ? <LineOfSight split={several} /> : <p>{names.positive}쪽으로 움직이면 +입니다.</p>}</div>}</Popover>
          </div>}
          <Save conditions={conditions} broken={broken} hollow={current && missing === grid.height * grid.width} /></>}
        </Card>
        <Card className="summary" shows={panel ? `${panel} ${comparison?.jobId ?? ''}` : pins.length ? `비교 ${pins.map(place).join()}` : point ? place(point) : ''} label={panel ? TOOLS[panel] : pins.length ? '칸 비교' : point ? '고른 칸' : '요약'}>
          <Guard key={panel ?? 'map'} instead={(again) => <Trouble error={NOT_DRAWN}><Button onClick={() => { show(null); select(null); again() }}>닫기</Button></Trouble>}>{panel === 'compare' ? <ComparePanel item={item} conditions={conditions} /> : panel === 'slope' ? <SlopePanel item={item} conditions={conditions} /> : panel === 'regions' ? <RegionsPanel item={item} conditions={conditions} drawn={made} /> : panel === 'decompose' ? <DecomposePanel item={item} conditions={conditions} /> : panel === 'jobs' ? <JobsPanel />
            : pins.length ? <Compared item={item} conditions={conditions} /> : point ? <Point item={item} conditions={conditions} point={point} source={current ? source : null} /> : <Overview source={source} names={names} invite="칸을 누르면 움직임을 읽습니다." onSelect={(cell) => morph(() => select(cell))} />}</Guard>
        </Card>
        {plot > 0 && dated && !taken && !pins.length && (point ? panel && <PointPlot item={item} conditions={conditions} point={point} source={current ? source : null} /> : <TopPlot item={item} drawn={made} />)}
      </>} />
  )
}

export const TOOLS = { compare: '현장 대조', slope: '사면', regions: '구역', decompose: '방향 분해', jobs: '기록' }

/** 지도의 이름. 누르면 이 지도에 든 자료와 그 원본이 보인다. */
function Title({ item }: { item: Dataset }) {
  const { project } = useStudy(), { id, name, datasets } = project!, { grid, input, sources } = item, whole = sources.find((entry) => entry.path === input.path)
  return <Popover className="title" label="이 지도의 자료" trigger={<h1>{name}</h1>}>{(close) => <>
    {datasets.length > 1 && <Choices value={item.id} options={datasets.map((entry) => ({ value: entry.id, label: fileName(entry.input.path), note: component(entry.component).name }))} onChange={(next) => { close(); if (next !== item.id) chooseDataset(next) }} />}
    <dl className="facts">
      {datasets.length === 1 && <div><dt>파일</dt><dd>{fileName(input.path)}</dd></div>}
      <div><dt>관측</dt><dd>{count(item.dates.length)}일</dd></div>
      <div><dt>크기</dt><dd>{count(grid.height)}행 {count(grid.width)}열</dd></div>
      {input.window && <div><dt>연 영역</dt><dd>{place(input.window)}부터</dd></div>}
      <div><dt>좌표계</dt><dd>EPSG {grid.epsg}</dd></div>
      {whole?.size != null && <div><dt>원본 크기</dt><dd>{bytes(whole.size)}</dd></div>}
      {input.maskPath && <div><dt>마스크</dt><dd>{fileName(input.maskPath)}</dd></div>}
      {input.coherencePath && <div><dt>일관성</dt><dd>{num(input.coherenceThreshold ?? 0, 2)} 이상</dd></div>}
    </dl>
    <div className="stack"><Button onClick={() => void host('file.reveal', { path: input.path }).catch(() => verifySource(item))}>원본이 있는 폴더 열기</Button><Button onClick={() => { close(); void verifySource(item) }}>원본이 그대로인지 확인</Button>
      <Button icon={<Plus size={16} />} onClick={() => { close(); void browse({ id, name }) }}>이 지도에 자료 더하기</Button></div>
  </>}</Popover>
}

const MEANINGS: Record<Measure, string> = { velocity: '기간 안의 관측에 맞춘 직선의 기울기. 1년에 얼마나 움직이는 추세인지 봅니다', change: '종료일의 값에서 시작일의 값을 뺀 것', epoch: '고른 날까지 쌓인 움직임' }

/** 고른 칸 하나의 값과 그 값이 나온 관측. */
function Point(props: { item: Dataset; conditions: Conditions; point: Cell; source: GridSource | null }) {
  const { item, conditions, point } = props, { shown, stale, series, error } = usePoint(props)
  if (error) return <Readout><Head point={point} /><Trouble error={error} /></Readout>
  return <>
    <Readout><Head point={point} at={series && coordinates(series.x, series.y, isGeographic(item.grid))} epsg={item.grid.epsg} />
    <Said>{shown && !stale && [place(point), shown.value === null ? SUPPORTS[shown.support].detail : `${signed(shown.value, 1)} ${shown.conditions.measure === 'velocity' ? 'mm/년' : 'mm'}`, shown.value !== null && direction(item.component, shown.conditions.measure, shown.value)]}</Said>
    <div className={cx('reading', stale && 'stale')}>
      {!shown ? <p className="big void" aria-busy><strong>&nbsp;</strong></p> : shown.value !== null ? <>
        <p className={cx('big', shown.value < 0 ? 'less' : shown.value > 0 && 'more')}><strong>{signed(shown.value, 1)}</strong><span>{shown.conditions.measure === 'velocity' ? 'mm/년' : 'mm'}</span></p>
        <p>{direction(item.component, shown.conditions.measure, shown.value)}</p>
      </> : <><p className="big void"><strong>값 없음</strong></p><p>{SUPPORTS[shown.support].detail}</p></>}
    </div>
    {conditions.measure === 'velocity' && shown && shown.value !== null && <p className="note">{shown.samples === 2 ? '관측일 2개를 이은 기울기라 잔차로 확인할 수 없습니다.' : <>관측일 {shown.samples}개에 맞춘 직선, 잔차 {shown.fitRmseMm === null ? '없음' : `${num(shown.fitRmseMm, 2)} mm`}</>}</p>}</Readout>
    <PointPlot {...props} />
  </>
}
const Head = ({ point, at, epsg }: { point: Cell; at?: string | null; epsg?: number }) => <header><h2>{place(point)}{at && <small data-tip={`칸 가운데의 좌표, EPSG ${epsg}`}>{at}</small>}</h2>
  <Button kind="quiet" label="다른 칸과 비교" icon={<Plus size={16} />} onClick={() => morph(addPin)} /><Button kind="quiet" label="고른 칸 닫기" icon={<X size={16} />} onClick={() => morph(() => select(null))} /></header>

function Reference({ item, conditions: c, native, point }: { item: Dataset; conditions: Conditions; native: ReturnType<typeof nativeOf>; point: Cell | null }) {
  const own = native === 'outside' ? null : native, now = c.referencePoint ?? own
  return <Popover className="line" label="기준" trigger={<><span>기준점</span><b>{now ? place(now) : native ? '연 영역 밖' : '원본에 없음'}{c.referenceDate && `, ${c.referenceDate}`}</b></>}>{(close) => <>
    <p>멈춰 있다고 보고 나머지를 잰 곳입니다. 바꾸면 모든 칸의 값이 달라집니다.{c.referencePoint ? ' 지금은 직접 고른 기준점입니다.' : native ? ' 지금은 원본에 적힌 기준점입니다.' : ''}</p>
    <div className="stack">
      <Button icon={<Crosshair size={16} />} onClick={() => { close(); morph(() => setStudy({ picking: { prompt: '기준점으로 삼을 칸을 누르세요', mode: 'cell', pick: (cell) => morph(() => { setStudy({ picking: null }); edit({ referencePoint: own && sameCell(cell, own) ? null : cell }) }) } })) }}>지도에서 기준점 고르기</Button>
      {point && !sameCell(now, point) && <Button onClick={() => { edit({ referencePoint: own && sameCell(point, own) ? null : point }); close() }}>고른 칸 {place(point)}을 기준점으로</Button>}
      {c.referencePoint && <Button onClick={() => { edit({ referencePoint: null }); close() }}>{own ? `원래 기준점 ${place(own)}로` : '원래 기준으로'}</Button>}
    </div>
    <Field label="0으로 볼 날짜"><select value={c.referenceDate ?? ''} onChange={(event) => edit({ referenceDate: event.target.value || null })}><option value="">원본 그대로{item.reference?.date ? ` (${item.reference.date})` : ''}</option>{item.dates.map((date) => <option key={date}>{date}</option>)}</select></Field>
  </>}</Popover>
}

function LineOfSight({ split }: { split: boolean }) {
  return <><p>위성은 비스듬히 내려다보며 땅까지의 거리를 잽니다. 값은 그 거리가 변한 만큼이고 <strong>위성에 가까워지면 +</strong>입니다.</p><p>땅이 옆으로 움직여도 값이 생기므로 이 값만으로 수직 침하량을 알 수 없습니다.</p>{!split && <p>다른 궤도에서 잰 자료를 이 지도에 더하면 동서와 수직 움직임으로 나눌 수 있습니다.</p>}</>
}

/** 저장, 저장 중, 저장한 지도. 한 줄이 지금 조건의 상태를 그대로 말한다. */
function Save({ conditions, broken, hollow }: { conditions: Conditions; /** 저장한 파일이 저장할 때와 다르다. */ broken: boolean; /** 다 읽었지만 값이 있는 칸이 하나도 없다. */ hollow: boolean }) {
  const { saving, jobs, past, seen, zipping } = useStudy(), engine = useApp((state) => state.engine.kind), saved = savedFor(jobs, conditions)
  const failed = saving?.stage === 'failed' && sameConditions(saving.conditions, conditions) ? saving.error : null
  const row = useRef<HTMLDivElement>(null), pressed = useRef(false), busy = saving !== null && saving.stage !== 'failed' || zipping
  // 키보드로 저장했다면 끝난 뒤 초점을 같은 자리의 단추로 돌려준다.
  useEffect(() => {
    if (busy || !pressed.current) return
    pressed.current = false
    if (document.activeElement === document.body || document.activeElement?.matches('.card')) [...row.current!.querySelectorAll<HTMLElement>(':scope > button')].at(-1)?.focus({ preventScroll: true })
  }, [busy])
  if (busy) return <Saving key="busy" />
  return <>
    {failed && <div className="trouble" role="alert"><strong>{explain(failed).title}</strong><p>{explain(failed).detail || explain(failed).action}</p></div>}
    <div key="idle" ref={row} className="save">
      <Button label="조건 되돌리기 (Ctrl+Z)" blocked={past.length ? null : "되돌릴 조건이 없습니다."} icon={<Undo2 size={17} />} onClick={() => morph(undo)} />
      {saved && !broken ? <Popover className="saved" label="저장한 지도 내보내기" trigger={<><Tick size={16} aria-hidden />저장됨, 내보내기</>}>{() => <Saved jobId={saved.id} onZip={() => { pressed.current = true }} />}</Popover>
        : <Button kind="primary" blocked={(broken ? '다시 계산한 뒤에 저장할 수 있습니다.' : cannotSave({ seen, conditions }, engine)) ?? (hollow ? '값이 있는 칸이 없어 저장할 수 없습니다.' : null)} icon={<Download size={16} />} onClick={() => { pressed.current = true; void save() }}>{failed ? '다시 저장' : '지도 저장'}</Button>}
    </div>
  </>
}

function Saved({ jobId, onZip }: { jobId: string; onZip: () => void }) {
  const job = useStudy((state) => state.jobs.find((entry) => entry.id === jobId))!, review = useStudy((state) => state.reviews[jobId])
  useEffect(() => { void loadReview(job) }, [jobId])
  if (review?.state === 'error') return <Trouble error={review.error}><Button onClick={() => void loadReview(job)}>다시 확인</Button></Trouble>
  if (review?.state !== 'ready') return <p className="note" role="status">원본과 맞는지 확인하는 중</p>
  const { plan, source, canExport } = review.value, notes = plan.notes.filter((note) => NOTES[note].weight === 'caution' && !['lineOfSight', 'partialCoverage', 'focusUnavailable'].includes(note))
  const name = `${useStudy.getState().project!.name} ${MEASURES[plan.period.measure].name} ${plan.period.end}`, pack = () => { onZip(); void exportZip().then((made) => { if (made) void saveProduct(made.job, zipOf(made.job), made.name) }) }
  return <div className="result">
    {source !== 'current' && <Trouble error={{ code: source === 'changed' ? 'source_changed' : 'source_unavailable', message: '' }}><Button onClick={() => void reloadProject().then(() => loadReview(job))}>다시 확인</Button></Trouble>}
    {notes.length > 0 && <ul className="reasons">{notes.map((note) => { const { title, detail } = note === 'referenceUndeclared' ? missingReference(plan) : NOTES[note]; return <li key={note}><strong>{title}</strong><p>{detail}</p></li> })}</ul>}
    <div className="stack">
      <Button kind="primary" onClick={() => void saveProduct(job, 'map.tif', `${name}.tif`)}>GeoTIFF로 내보내기</Button>
      <Button blocked={canExport ? null : source === 'current' ? '이 지도는 묶어 내보낼 수 없습니다.' : '원본이 등록할 때와 달라 묶어 내보낼 수 없습니다.'} onClick={pack}>조건과 근거까지 ZIP으로</Button>
    </div>
  </div>
}
