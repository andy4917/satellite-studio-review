import { ArrowLeft, ChevronDown, Crosshair, FileOutput, Map as MapIcon, Play, Plus, RotateCw, SlidersHorizontal, X } from 'lucide-react'
import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactElement, type ReactNode } from 'react'
import type { Dataset, JobRecord, Methods, PlateReport, RegionReport } from '../engine/contract'
import { component, count, explain, fileName, isActive, MEASURES, num, place, remark, signed, stage } from '../engine/text'
import { isGeographic } from '../map/grid'
import { call } from '../engine/client'
import type { GridSource } from '../map/source'
import { attachResult, saveProduct } from '../state/open'
import { useGridFile, useReport, type Reports } from '../state/report'
import { useApp } from '../state/app'
import { elbow } from '../state/choose'
import { usePins } from '../state/pins'
import { useTerrain } from '../state/terrain'
import { addPin, anglesOf, dismiss, edit, nativeOf, sameCell, sameConditions, select, setStudy, show, submit, useStudy, type Box, type Cell, type Conditions } from '../state/study'
import { cx, useLayout } from '../ui/env'
import { morph } from '../ui/morph'
import { Button, Check, Field, NumberInput, Popover, Reveal, Rows, Segmented, Swap, Trouble } from '../ui/kit'
import { DatePlot, Readout } from './DatePlot'
import { Lines } from './Lines'
import { dayOf, ms } from './plot'

export const ToolHead = ({ title, back }: { title: string; back?: ReactNode }) => <header>{back}<h2>{title}</h2><Button kind="quiet" label={`${title} 닫기`} icon={<X size={16} />} onClick={() => morph(() => show(null))} /></header>

export const Upright = ({ incidence, children }: { incidence: number; children?: ReactNode }) => <Popover className="line" label="수직으로 바꾼 방법" trigger={<><span>수직으로 바꿈</span><b>입사각 {num(incidence, 0)}°</b></>}>{() => <div className="prose">{children}<p>땅이 옆으로 움직이지 않았다고 보고 입사각의 코사인으로 나눴습니다. 옆으로도 움직였다면 실제 높이 변화와 다릅니다.</p></div>}</Popover>

export function Running({ job }: { job: JobRecord }) {
  if (!isActive(job)) return <div className="save busy" role="status"><span>결과를 읽고 있습니다</span></div>
  return <div className="save busy" role="status"><span>{stage(job)}</span><progress max={100} value={job.progress.percent ?? undefined} />{!job.cancellationRequested && <Button label="취소" icon={<X size={16} />} onClick={() => void dismiss(job)} />}</div>
}
export function Files({ job, schema = 2 }: { job: JobRecord; schema?: number }) {
  // 앞선 엔진이 남긴 보고서(1판)에는 원본 파일의 전체 경로가 들어 있다. 남에게 건네기 전에 알 수 있어야 한다.
  const says = (name: string) => schema < 2 && name.endsWith('.json') ? '이 PC에 있는 원본 파일의 위치가 적혀 있습니다' : undefined
  const [only] = job.outputs, warns = only && says(only.name)
  if (only && job.outputs.length === 1) return <Button label="내보내기" tip={warns && `내보내기. ${warns}`} icon={<FileOutput size={16} />} onClick={() => void saveProduct(job, only.name)} />
  return <Popover label="내보내기" icon={<FileOutput size={16} />}>{() => <Rows items={job.outputs.map(({ name }) => ({ name, note: says(name), run: () => void saveProduct(job, name) }))} />}</Popover>
}
const Basis = ({ list }: { list: string[] }) => <Popover wide className="line" label="계산에 쓴 가정" trigger={<><span>계산에 쓴 가정</span><b>{list.length}</b></>}>{() => <ul className="reasons">{list.map((text) => <li key={text}>{remark(text)}</li>)}</ul>}</Popover>

function useFailure(process: string, newest: JobRecord | undefined): [JobRecord['error'], () => void] {
  const refused = useStudy((state) => state.refused?.process === process ? state.refused.error : null), [passed, setPassed] = useState<string | null>(null), failed = newest?.status === 'failed' && newest.id !== passed ? newest.error : null
  return [(refused as JobRecord['error']) ?? failed, () => { if (refused) setStudy({ refused: null }); if (failed) setPassed(newest!.id) }]
}
const Edited = createContext(() => {})

interface FormProps { item: Dataset; conditions: Conditions; before?: JobRecord; job: JobRecord | null; failure: JobRecord['error']; onDone: () => void; onHold: (held: boolean) => void; back: ReactNode }
const AGAIN = '조건 바꾸기'
type Again = () => ReactNode
interface Drawn { source: GridSource; conditions: Conditions }
interface ResultProps { item: Dataset; job: JobRecord; active: JobRecord | null; again: Again; drawn?: Drawn | null }
function Tool({ item, conditions, title, process, method, form: Form, result: Result, drawn, whole }: { item: Dataset; conditions: Conditions; title: string; process: string; method: Reports; form: (props: FormProps) => ReactNode; result: (props: ResultProps) => ReactNode; drawn?: Drawn | null; whole?: boolean }) {
  const jobs = useStudy((state) => state.jobs), opened = useStudy((state) => state.opened), [editing, setEditing] = useState(false), [held, setHeld] = useState(false)
  const from = jobs.find((job) => job.id === opened), base = (from?.parameters as { regionJobId?: string } | undefined)?.regionJobId ?? opened
  const mine = jobs.filter((job) => job.process === process && [undefined, item.id].includes((job.parameters as { datasetId?: string }).datasetId)), active = mine.find(isActive) ?? null, chosen = mine.find((job) => job.id === base && job.status === 'successful'), done = chosen ?? mine.find((job) => job.status === 'successful')
  const slight = !!(active?.parameters as { k?: number | null } | undefined)?.k
  const [failure, forget] = useFailure(process, mine[0]), edited = () => { if (failure) { setEditing(true); forget() } }
  const report = useReport(method, held ? null : done), asking = useRef(false), reading = asking.current && report.state === 'loading'
  const settled = done && !editing && !held && !reading && (!active || slight) && (chosen || !failure)
  useEffect(() => { asking.current = !settled })
  return <>{!(settled && whole) && <ToolHead title={title} />}
    <div key={settled ? 'result' : 'form'} className="turn">{settled ? <Result item={item} job={done} active={active} drawn={drawn} again={() => <Button label={AGAIN} icon={<SlidersHorizontal size={16} />} onClick={() => morph(() => { setStudy({ overlay: {}, labels: {} }); setEditing(true) })} />} />
      : <Edited value={edited}><div className="form" onChange={edited}><Form item={item} conditions={conditions} before={done} job={active ?? (held || reading && !editing ? done! : null)} failure={failure} onDone={() => setEditing(false)} onHold={setHeld} back={done && !active && !held && <Button label="이전 결과로" icon={<ArrowLeft size={16} />} onClick={() => morph(() => { forget(); setEditing(false) })} />} /></div></Edited>}</div>
  </>
}
function Go({ kind = 'primary', icon = <Play size={16} />, words, job, failure, blocked, back, children, onClick }: { kind?: 'primary' | 'plain'; icon?: ReactElement; words?: boolean; job: JobRecord | null; failure: JobRecord['error']; blocked: string | null; back: ReactNode; children: string; onClick: () => void }) {
  const row = useRef<HTMLDivElement>(null)
  useEffect(() => { if (!failure) return; const timer = setTimeout(() => row.current?.scrollIntoView({ block: 'nearest' }), 260); return () => clearTimeout(timer) }, [failure])
  return <><Reveal>{failure && <Trouble error={failure} />}</Reveal><Swap id={job ? 'busy' : 'idle'}>{job ? <Running job={job} /> : <div ref={row} className="save">{back}<Button kind={kind} label={words ? undefined : children} icon={words ? undefined : icon} blocked={blocked} onClick={onClick}>{words && children}</Button></div>}</Swap></>
}
const aim = (prompt: string, take: (cell: Cell, box?: Box) => void, box?: boolean) => setStudy({ picking: { prompt, mode: box ? 'box' : 'cell', pick: (cell, found) => morph(() => { setStudy({ picking: null }); take(cell, found) }) } })
export function Pick({ label, value, prompt, onPick, box }: { label: string; value: string | null; prompt: string; onPick: (cell: Cell, box?: Box) => void; box?: boolean }) {
  const edited = useContext(Edited)
  return <div className="pick"><span>{label}</span><Button label={`${label} ${value && !box ? `${value}, 다시 고르기` : value ?? '지도에서 고르기'}`} icon={<Crosshair size={16} />} onClick={() => morph(() => aim(prompt, (cell, found) => { edited(); onPick(cell, found) }, box))}>{value}</Button></div>
}

type Way = 'columns' | 'columnsReverse' | 'rows' | 'rowsReverse'
export const SlopePanel = (props: { item: Dataset; conditions: Conditions }) => props.item.component === 'east' ? <><ToolHead title="비탈면" /><p>동서 방향 자료만으로는 높이 변화를 볼 수 없습니다.</p></> : <Tool {...props} title="비탈면" process="analysis.slope" method="result.slope" form={SlopeForm} result={SlopeResult} />

const FOOT = '비탈면의 아래쪽 끝 B를 누르세요'
function SlopeForm({ item, before, job, failure, onDone, back }: FormProps) {
  const point = useStudy((state) => state.point), datasets = useStudy((state) => state.project!.datasets), edited = useContext(Edited), last = before?.parameters as Methods['analysis.slope']['params'] | undefined, was = last?.options
  const [mode, setMode] = useState<'pair' | 'area'>(last?.bounds ? 'area' : 'pair'), [a, setA] = useState<Cell | null>(last ? last.a ?? null : point), [b, setB] = useState<Cell | null>(last?.b ?? null), [bounds, setBounds] = useState<Box | null>(last?.bounds ?? null), [way, setWay] = useState<Way>(last?.direction as Way ?? 'columns')
  const [reference, setReference] = useState(was?.referenceDate ?? (item.dates.includes(item.reference?.date ?? '') ? item.reference!.date! : item.dates[0]!)), [ratio, setRatio] = useState<number | null>(was?.verticalOverHorizontal ?? 0.5), [far, setFar] = useState<number | null>(was?.distanceMeters ?? null), [height, setHeight] = useState<number | null>(was?.heightMeters ?? null)
  const [incidence, setIncidence] = useState<number | null>(() => was?.incidenceDegrees ?? anglesOf(useStudy.getState().jobs, item.id).incidence), [vertical, setVertical] = useState(was?.assumeVertical ?? false), [east, setEast] = useState(last?.eastDatasetId ?? '')
  const los = item.component === 'los', easts = datasets.filter((entry) => entry.component === 'east' && entry.grid.height === item.grid.height && entry.grid.width === item.grid.width)
  useEffect(() => { setStudy({ overlay: mode === 'pair' ? a && b ? { ends: [a, b] } : {} : { bounds } }) }, [mode, a, b, bounds])
  const blocked = mode === 'pair' && (!a || !b) ? 'A와 B를 지도에서 고르세요.' : mode === 'pair' && sameCell(a, b) ? 'A와 B는 서로 다른 칸이어야 합니다.' : mode === 'area' && !bounds ? '범위를 지도에서 고르세요.'
    : mode === 'pair' && (far === null) !== (height === null) ? '직접 잰 거리와 높이차는 함께 적으세요.' : ratio === null ? '경사비를 적으세요.' : los && incidence === null ? '위성 입사각을 적으세요.' : los && !vertical ? '땅이 옆으로 움직이지 않았는지 확인하세요.' : null
  const run = async () => {
    const done = await submit('analysis.slope', { datasetId: item.id, ...(mode === 'pair' ? { a, b } : { bounds, direction: way }), eastDatasetId: east || null,
      options: { referenceDate: reference, verticalOverHorizontal: ratio!, ...(mode === 'pair' && far !== null ? { distanceMeters: far, heightMeters: height } : {}), ...(los ? { assumeVertical: vertical, incidenceDegrees: incidence } : {}) } }, 'slope', '비탈면')
    if (done?.status === 'successful') onDone()
  }
  const land = useTerrain((state) => state.land), high = (cell: Cell | null) => cell && land ? land.at(cell.column + 0.5, cell.row + 0.5) : null, [top, foot] = [high(a), high(b)]
  const part = (label: string, key: keyof Box, min: number, max: number) => <Field label={label}><NumberInput step={1} min={min} max={max} value={bounds?.[key] ?? null} onChange={(next) => { if (next !== null) setBounds({ row: 0, column: 0, height: 1, width: 1, ...bounds, [key]: next }) }} /></Field>
  return <>
    <Segmented label="단면을 정하는 방법" value={mode} options={[{ value: 'pair', label: '두 칸' }, { value: 'area', label: '범위' }]} onChange={(next) => morph(() => setMode(next))} />
    {mode === 'pair' ? <><div className="pickers"><Pick label="위쪽 A" value={a && place(a)} prompt="비탈면의 위쪽 끝 A를 누르세요" onPick={(cell) => { setA(cell); if (!b) aim(FOOT, (next) => { edited(); setB(next) }) }} /><Pick label="아래쪽 B" value={b && place(b)} prompt={FOOT} onPick={setB} /></div>
      <Reveal>{top !== null && foot !== null && top < foot && <p className="note">높이 파일에서는 A가 B보다 {num(foot - top, 1)} m 낮습니다. <button type="button" className="inline" onClick={() => { edited(); setA(b); setB(a) }}>서로 바꾸기</button></p>}</Reveal></> : <>
      <Pick box label="범위" value={bounds && '다시 고르기'} prompt="볼 범위를 끌어서 고르세요" onPick={(_, box) => setBounds(box!)} />
      <div className="pair">{part('시작 행', 'row', 0, item.grid.height - 1)}{part('시작 열', 'column', 0, item.grid.width - 1)}{part('행 수', 'height', 1, item.grid.height)}{part('열 수', 'width', 1, item.grid.width)}</div>
      <Field label="내려가는 방향"><select value={way} onChange={(event) => setWay(event.target.value as Way)}><option value="columns">왼쪽에서 오른쪽</option><option value="columnsReverse">오른쪽에서 왼쪽</option><option value="rows">위에서 아래</option><option value="rowsReverse">아래에서 위</option></select></Field></>}
    {los && <><Field label="위성 입사각"><NumberInput value={incidence} min={0.1} max={89.9} unit="°" onChange={setIncidence} /></Field>
      <Check checked={vertical} onChange={setVertical}>땅이 옆으로는 움직이지 않았습니다.</Check></>}
    <div className="lines"><Popover className="line" label="조건" trigger={<><span>0으로 볼 날짜</span><b>{reference}</b></>}>{() => <>
      <Field label="0으로 볼 날짜"><select value={reference} onChange={(event) => setReference(event.target.value)}>{item.dates.map((date) => <option key={date}>{date}</option>)}</select></Field>
      {mode === 'pair' && <div className="pair"><Field label="직접 잰 수평거리"><NumberInput value={far} min={0.001} unit="m" onChange={setFar} /></Field><Field label="직접 잰 높이차"><NumberInput value={height} unit="m" onChange={setHeight} /></Field></div>}
      <Field label="잰 값이 없으면 경사비 (높이 ÷ 거리)"><NumberInput value={ratio} onChange={setRatio} /></Field>
      {easts.length > 0 && <Field label="동서 방향 자료"><select value={east} onChange={(event) => setEast(event.target.value)}><option value="">쓰지 않음</option>{easts.map((entry) => <option key={entry.id} value={entry.id}>{fileName(entry.input.path)}</option>)}</select></Field>}
    </>}</Popover></div>
    <Go job={job} failure={failure} back={back} blocked={blocked} onClick={() => void run()}>비탈면 계산하기</Go>
  </>
}

type Sample = Methods['result.slope']['result']['result']['strips'][number]['epochs'][number]['samples'][number]
function SlopeResult({ job, again }: { job: JobRecord; again: Again }) {
  const report = useReport('result.slope', job), [index, setIndex] = useState(0), [view, setView] = useState<'date' | 'profile'>('date'), { plot } = useLayout(), found = report.state === 'ready' ? report.value : null, strip = found?.result.strips[index]
  useEffect(() => {
    if (!strip) return
    const cells = strip.centerline.map(({ cell }) => ({ row: cell.row ?? 0, column: cell.column ?? 0 }))
    setStudy({ overlay: { ends: [cells[0]!, cells.at(-1)!], bounds: found!.request.bounds ?? null } })
  }, [strip])
  if (report.state === 'error') return <Trouble error={report.error}>{again()}</Trouble>
  if (!strip) return <p role="status">결과를 읽고 있습니다</p>
  const { result, assumptions, limitations } = found!, { assumeVertical, incidenceDegrees } = (job.parameters as Methods['analysis.slope']['params']).options ?? {}, up = (sample: Sample) => sample?.displacement.upMeters ?? null, last = strip.epochs.filter((epoch) => epoch.metrics).at(-1), change = last ? last.metrics!.heightChangeMeters * 1000 : null, long = strip.centerline.length > 2, none = last?.samples.filter((sample) => up(sample) === null).length ?? 0
  return <>
    {result.strips.length > 1 && <Field label="단면"><select value={index} onChange={(event) => setIndex(Number(event.target.value))}>{result.strips.map((entry, at) => <option key={entry.index} value={at}>{at + 1} / {result.strips.length}</option>)}</select></Field>}
    <Readout><div className="reading">{last ? <><p className="big"><strong>{signed(change!)}</strong><span>mm</span></p><p>{last.date}까지 B와 비교해 A가 {change ? change < 0 ? '내려갔습니다' : '올라갔습니다' : '움직이지 않았습니다'}</p></>
      : <><p className="big void"><strong>값 없음</strong></p><p>A와 B가 같은 날 함께 관측한 적이 없습니다.</p></>}</div></Readout>
    {last && <>{long && !plot && <Segmented label="그래프" value={view} options={[{ value: 'date', label: '날짜별' }, { value: 'profile', label: '위치별' }]} onChange={(next) => morph(() => setView(next))} />}
      {(plot > 0 || !long || view === 'date') && <DatePlot taking title="B를 기준으로 본 A의 높이 변화 (mm)">{(frame) => <Lines {...frame} label={`B를 기준으로 본 A의 날짜별 높이 변화 ${strip.epochs.length}개`} axis={[strip.epochs[0]!.date, strip.epochs.at(-1)!.date]} says={(x) => dayOf(x)} tracks={[{ name: '높이 변화', points: strip.epochs.map((epoch) => ({ x: ms(epoch.date), y: epoch.metrics ? epoch.metrics.heightChangeMeters * 1000 : null })) }]} />}</DatePlot>}
      {long && (plot > 0 || view === 'profile') && <div className="plot"><p className="axis-name"><strong>{last.date}의 수직 변위 (mm)</strong></p><Lines label={`A에서 B까지 ${strip.centerline.length}칸의 수직 변위${none ? `, 그날 값이 없는 칸 ${none}` : ''}`} axis={['A', 'B']} says={(x) => `A에서 ${num(x, 0)} m`} tracks={[{ name: '수직 변위', points: last.samples.map((sample, at) => ({ x: strip.centerline[at]!.baseline.alongMeters ?? 0, y: up(sample) === null ? null : up(sample)! * 1000 })) }]} />{none > 0 && <p className="note">{none}칸은 그날 값이 없어 비워 둡니다.</p>}</div>}</>}
    <div className="lines">
      {assumeVertical && incidenceDegrees != null && <Upright incidence={incidenceDegrees} />}
      <p className="line"><span>수평거리</span><b>{num(strip.initialDistanceMeters)} m</b></p>
      <Popover className="line" label="경사각" trigger={<><span>경사각</span><b>{num(strip.initialAngleDegrees, 2)}°</b></>}>{() => <div className="prose"><p>{result.distanceOverridden ? '적어 준 거리와 높이차로 구한 각입니다.' : '적어 준 경사비로 정한 각입니다. 직접 잰 값이 아닙니다.'}</p>{last && <p>{last.date}까지 {last.metrics!.angleChangeDegrees ? `${num(Math.abs(last.metrics!.angleChangeDegrees), 4)}° ${last.metrics!.angleChangeDegrees < 0 ? '완만해졌습니다' : '가팔라졌습니다'}` : '달라지지 않았습니다'}.</p>}</div>}</Popover>
      <Basis list={['높이차가 얼마나 달라졌는지만 알려줍니다. 비탈면이 안전한지는 판단하지 않습니다.', ...assumptions, ...limitations]} />
    </div>
    <div className="save">{again()}<Files job={job} schema={found!.schema} /></div>
  </>
}

type Quantity = 'change' | 'cumulative' | 'rate' | 'ols'
export const RegionsPanel = (props: { item: Dataset; conditions: Conditions; drawn: Drawn | null }) => props.item.dates.length < 2 ? <><ToolHead title="구역" /><p>이틀 이상 관측한 자료만 나눌 수 있습니다.</p></> : <Tool {...props} whole title="구역" process="analysis.regions" method="result.regions" form={RegionsForm} result={RegionsResult} />

function RegionsForm({ item, conditions, before, job, failure, onDone, onHold, back }: FormProps) {
  const start = conditions.measure === 'epoch' ? item.dates[0]! : conditions.start, end = conditions.measure === 'epoch' ? item.dates.at(-1)! : conditions.end
  const was = (before?.parameters as Methods['analysis.regions']['params'] | undefined)?.options
  const [quantity, setQuantity] = useState((was?.network ?? 'change') as Quantity), [period, setPeriod] = useState((was?.period ?? 'total') as 'total' | 'annual' | 'quarterly' | 'monthly' | 'observed'), limit = useApp((state) => state.limits!.regionMaxK), [most, setMost] = useState<number | null>(Math.min(was?.maxK ?? 7, limit)), [corners, setCorners] = useState(was?.adjacency === 'queen'), [gap, setGap] = useState<number | null>(was?.maxGapDays ?? 0)
  // 직선은 구간마다 관측이 세 번 이상 있어야 맞춘다. 관측 간격 하나에는 두 번뿐이다.
  const few = quantity === 'ols' && (period === 'observed' || item.dates.filter((date) => date >= start && date <= end).length < 3)
  const run = async () => {
    const done = await submit('analysis.regions', { datasetId: item.id, options: { start, end, period, network: quantity, cut: quantity, maxK: most!, adjacency: corners ? 'queen' : 'rook', includePartial: true, maxGapDays: gap! } }, 'regions', '구역')
    if (done?.status !== 'successful') return
    onHold(true)
    const found = await call('result.regions', { projectId: done.projectId, jobId: done.id }).catch(() => null), now = useStudy.getState()
    if (found?.scores.length && now.project?.id === done.projectId && now.panel === 'regions' && now.datasetId === item.id) await submit('analysis.regions', { datasetId: item.id, options: found.options, sectors: null, k: elbow(found.scores) }, 'regions', '구역')
    onHold(false); onDone()
  }
  return <>
    <p>비슷하게 움직인 이웃 칸끼리 묶습니다.</p>
    <div className="lines"><p className="line"><span>기간</span><b>{start} – {end}</b></p>
      <Popover className="line" label="조건" trigger={<><span>조건</span><b>{most ?? ''}구역까지</b></>}>{() => <>
        <Field label="최대 구역 수"><NumberInput value={most} min={2} max={limit} step={1} unit="개" onChange={setMost} /></Field>
        <Field label="비교할 값"><select value={quantity} onChange={(event) => setQuantity(event.target.value as Quantity)}><option value="change">구간마다 변한 양</option><option value="cumulative">쌓인 변위</option><option value="rate">구간마다의 속도</option><option value="ols">직선의 기울기</option></select></Field>
        <Field label="나누는 단위"><select value={period} onChange={(event) => setPeriod(event.target.value as typeof period)}><option value="total">나누지 않음</option><option value="annual">1년</option><option value="quarterly">3개월</option><option value="monthly">1개월</option><option value="observed">관측 간격</option></select></Field>
        <Field label="최대 관측 간격"><NumberInput value={gap} min={0} step={1} unit="일" onChange={setGap} /></Field>
        <Check checked={corners} onChange={setCorners}>모서리만 닿은 칸도 이웃으로 봅니다.</Check></>}</Popover></div>
    {conditions.measure === 'velocity' && conditions.exclude.length > 0 && (quantity === 'ols' || period !== 'total') && <p className="note">지도에서 뺀 관측일도 이 계산에는 들어갑니다.</p>}
    <Go job={job} failure={failure} back={back} blocked={most === null ? `구역 수를 2에서 ${limit} 사이로 적으세요.` : gap === null ? '간격을 적으세요.' : few ? '직선을 맞추려면 구간마다 관측이 세 번 이상 필요합니다. 기간이나 나누는 단위를 바꾸세요.' : null} onClick={() => void run()}>구역 나누기</Go>
  </>
}

function useApart(drawn: Drawn | null | undefined, regions: Int32Array | null | undefined) {
  const source = drawn?.source ?? null, read = source?.count('value') ?? 0, last = useRef<{ extra: number; left: number; whole: boolean; conditions: Conditions } | null>(null)
  return useMemo(() => {
    if (!source || !regions || !read) return last.current
    const values = source.planes.value!
    let extra = 0, left = 0
    for (let index = 0; index < source.tiles; index++) {
      if (!source.isLoaded('value', index)) continue
      const tile = source.tile(index)
      for (let row = 0; row < tile.height; row++) for (let at = (tile.row + row) * source.width + tile.column, end = at + tile.width; at < end; at++) {
        if (Number.isNaN(values.get(tile.row + row, at % source.width))) { if (regions[at]) extra++ } else if (!regions[at]) left++
      }
    }
    return last.current = { extra, left, whole: read === source.tiles, conditions: drawn!.conditions }
  }, [source, regions, read])
}
function Apart({ options, regions, drawn, after }: { options: RegionReport['options']; regions: Int32Array | null | undefined; drawn?: Drawn | null; after?: boolean }) {
  const found = useApart(drawn, regions), now = useStudy((state) => state.conditions!)
  if (!found || !(found.extra || found.left)) return null
  const { start, end, minimumSamples = 3 } = options, whole = options.period === 'total', slope = options.network === 'ols', days = whole && !slope
  const map = `${MEASURES[found.conditions.measure].name} 지도에 값이`, when = after ? '두 날' : '구역을 나눈 두 날', rule = after ? '이 조건' : '구역의 조건', cells = (n: number) => found.whole ? `${count(n)}칸` : '칸'
  const same: Partial<Conditions> | null = !whole ? null : slope ? { measure: 'velocity', start, end, minimumSamples, exclude: [] } : { measure: 'change', start, end }
  return <p className="note">
    {found.extra > 0 && `${map} 없는 ${cells(found.extra)}도 ${days ? `${when}에는 관측이 있어` : `${rule}에 맞아`} 들어 있습니다. `}
    {found.left > 0 && `${map} 있는 ${cells(found.left)}은 ${days ? `${when} 가운데 관측이 없는 날이 있어` : `${rule}에 맞지 않아`} 빠졌습니다. `}
    {same && !sameConditions({ ...now, ...same }, now) && <button type="button" className="inline" onClick={() => edit(same)}>{now.measure === same.measure ? '같은 기간으로 보기' : `${MEASURES[same.measure!].name}로 보기`}</button>}
  </p>
}

const basisOf = ({ start, end, period, network, minimumSamples = 3 }: RegionReport['options']) => network === 'ols' ? `${start}부터 ${end}까지 ${period === 'total' ? '' : '나눈 기간마다 '}${minimumSamples}번 이상 관측한`
  : period === 'total' ? `${start}과 ${end}에 모두 관측한` : `${start}부터 ${end}까지 나눈 기간마다 값이 모두 있는`

function RegionsResult({ item, job, active, again, drawn }: ResultProps) {
  const report = useReport('result.regions', job), last = useRef<RegionReport | null>(null)
  if (report.state === 'ready') last.current = report.value
  const found = report.state === 'error' ? null : last.current, regions = useGridFile(report.state === 'ready' && report.value.selected ? job : null, 'regions.tif', item.grid)
  const plates = usePlates(item, job), { layout } = plates, [second, setSecond] = useState(() => plates.opened ? job.id : null), inside = second === job.id && !!layout
  useEffect(() => { if (!inside && regions !== undefined && report.state !== 'loading') setStudy({ labels: regions ? { regions } : {}, overlay: {} }) }, [regions, inside, report.state])
  if (report.state === 'error') return <><ToolHead title="구역" /><Trouble error={report.error}>{again()}</Trouble></>
  if (!found) return <><ToolHead title="구역" /><p role="status">결과를 읽고 있습니다</p></>
  const { scores, selected, options } = found, most = scores[0]!.sse, asked = (active?.parameters as { k?: number } | undefined)?.k ?? selected?.k ?? null
  const choose = (k: number) => { if (k !== asked) void submit('analysis.regions', { datasetId: item.id, options, sectors: null, k }, 'regions', '구역') }
  if (inside) return <PlatesResult item={item} regions={regions} options={options} drawn={drawn} plates={plates} onBack={() => morph(() => setSecond(null))} />
  const next = !!selected && !layout && !isGeographic(item.grid)
  const groups = selected?.blocks.flatMap((block) => block.groupSizes) ?? [], [least, largest] = [Math.min(...groups), Math.max(...groups)]
  return <><ToolHead title="구역" />
    <Readout><p>{selected ? `${basisOf(options)} ${count(found.validCells)}칸을 ${selected.k}구역으로 나눴습니다` : '나눌 구역 수를 고르세요.'}</p>
    {selected && <Apart after options={options} regions={regions} drawn={drawn} />}</Readout>
    <div className="plot"><p className="axis-name"><strong>구역 안 차이 (%)</strong></p>
      <Lines height={selected ? 112 : 152} label={`구역 수에 따라 남는 차이 ${scores.length}개`} axis={[`${scores[0]!.k}구역`, `${scores.at(-1)!.k}구역`]} says={(k) => `${k}구역`} marked={asked} onPick={choose} tracks={[{ name: '남은 차이', points: scores.map((score) => ({ x: score.k, y: most ? score.sse / most * 100 : 0 })) }]} />
      <div className="counts" role="radiogroup" aria-label="구역 수">{scores.map(({ k }) => <button key={k} type="button" role="radio" aria-checked={k === asked} aria-label={`${k}구역`} data-tip={k === elbow(scores) ? '그래프가 꺾이는 곳' : undefined} onClick={() => choose(k)}>{k}</button>)}</div></div>
    {selected && <div className="lines" onChange={plates.forget}>
      <Popover className="line" label="구역별 칸 수" trigger={<><span>구역별 칸 수</span><b>{least === largest ? `모두 ${count(least)}` : `최소 ${count(least)}, 최대 ${count(largest)}`}</b></>}>{() => <dl className="facts">{groups.map((size, index) => <div key={index}><dt>{index + 1}구역</dt><dd>{count(size)}</dd></div>)}</dl>}</Popover>
      {layout && <button type="button" className="line" onClick={() => morph(() => setSecond(job.id))}><span>침하판 자리</span><b>{count(layout.stations.length)}곳</b><ChevronDown size={15} aria-hidden /></button>}
      {next && plates.form}
    </div>}
    {selected && isGeographic(item.grid) && <p className="note">침하판 자리는 미터 단위 좌표계의 자료에서만 찾을 수 있습니다.</p>}
    <Swap id={active || next && plates.reading ? 'busy' : next ? 'next' : 'done'}>{active ? <Running job={active} /> : next && plates.reading ? <div className="save busy" role="status"><span>결과를 읽고 있습니다</span></div>
      : next ? <Go words job={plates.active} failure={plates.failure} blocked={plates.blocked} back={<>{again()}<Files job={job} schema={found.schema} /></>} onClick={() => void plates.run().then((done) => { if (done?.status === 'successful') setSecond(job.id) })}>침하판 자리 찾기</Go>
      : <div className="save">{again()}{selected && <Files job={job} schema={found.schema} />}</div>}</Swap>
  </>
}

function usePlates(item: Dataset, region: JobRecord) {
  const jobs = useStudy((state) => state.jobs), wanted = useStudy((state) => state.opened), mine = jobs.filter((job) => job.process === 'analysis.plates' && (job.parameters as { regionJobId: string }).regionJobId === region.id)
  const active = mine.find(isActive) ?? null, opened = mine.find((job) => job.id === wanted && job.status === 'successful'), done = opened ?? mine.find((job) => job.status === 'successful')
  const [failure, forget] = useFailure('analysis.plates', mine[0]), report = useReport('result.plates', done), last = useRef<{ region: string; done: JobRecord; schema: number; layout: PlateReport['layouts'][number] } | null>(null)
  if (report.state === 'ready') last.current = { region: region.id, done: done!, schema: report.value.schema, layout: report.value.layouts[0]! }
  const shown = report.state !== 'error' && last.current?.region === region.id ? last.current : null
  const asked = (done?.parameters as { options: { radiiMeters: number[]; coverage?: string; timeLimitSeconds?: number } } | undefined)?.options
  const [radius, setRadius] = useState<number | null>(asked?.radiiMeters[0] ?? Math.round(Math.abs(item.grid.xStep) * 2)), [whole, setWhole] = useState(asked?.coverage !== 'center'), [seconds, setSeconds] = useState<number | null>(asked?.timeLimitSeconds ?? 20)
  const { start, end } = (region.parameters as { options: { start: string; end: string } }).options
  const run = () => submit('analysis.plates', { regionJobId: region.id, options: { start, end, radiiMeters: [radius!], coverage: whole ? 'cell' : 'center', timeLimitSeconds: seconds! } }, 'regions', '침하판 자리')
  const form = <Popover className="line" label="조건" trigger={<><span>침하판 반경</span><b>{radius === null ? '' : `${count(radius)} m`}</b></>}>{() => <>
    <Field label="침하판 반경"><NumberInput value={radius} min={0.001} unit="m" onChange={setRadius} /></Field>
    <Check checked={whole} onChange={setWhole}>칸 전체가 반경 안에 들어야 합니다.</Check>
    <Field label="찾는 시간"><NumberInput value={seconds} min={1} max={3600} unit="초" onChange={setSeconds} /></Field></>}</Popover>
  return { active, done: shown?.done, schema: shown?.schema ?? 0, layout: shown?.layout ?? null, reading: report.state === 'loading', opened: !!opened, failure: failure ?? (report.state === 'error' ? report.error as JobRecord['error'] : null), forget, form, run, blocked: !radius ? '반경을 적으세요.' : !seconds ? '시간을 적으세요.' : null }
}

function PlatesResult({ item, regions, options, drawn, plates, onBack }: { item: Dataset; regions: Int32Array | null | undefined; options: RegionReport['options']; drawn?: Drawn | null; plates: ReturnType<typeof usePlates>; onBack: () => void }) {
  const { done, schema, active, failure, forget, form, run, blocked } = plates, layout = plates.layout!, covered = useGridFile(done, layout.coverageMask, item.grid)
  useEffect(() => { setStudy({ labels: regions ? covered ? { regions, covered } : { regions } : {}, overlay: { plates: layout.stations } }) }, [layout, covered, regions])
  const cellOf = (index: number): Cell => ({ row: Math.floor(index / item.grid.width), column: index % item.grid.width })
  return <><ToolHead title="침하판 자리" back={<Button kind="quiet" label="구역으로 돌아가기" icon={<ArrowLeft size={16} />} onClick={onBack} />} />
    <Readout><div className="reading"><p className="big"><strong>{count(layout.stations.length)}</strong><span>곳</span></p><p>{layout.coverageComplete ? `${count(layout.cells)}칸을 모두` : `${count(layout.cells)}칸 가운데 ${count(layout.coveredCount)}칸을`} {count(layout.radiusMeters)} m 안에 담습니다.{!layout.coverageComplete && ' ×는 닿지 않는 칸입니다.'}</p></div>
    <Apart options={options} regions={regions} drawn={drawn} />
    {!layout.minimumProven && <p className="note">더 줄일 수 있는지는 확인하지 못했습니다. 필요한 수는 {layout.lowerBound}곳에서 {layout.upperBound}곳 사이입니다.</p>}</Readout>
    <div className="lines" onChange={forget}>
      <Popover wide className="line" label="침하판을 둘 칸" trigger={<><span>둘 칸</span><b>{place(cellOf(layout.stations[0]!.cell))}{layout.stations.length > 1 && ` 외 ${layout.stations.length - 1}`}</b></>}>{() => <ul className="maps">{layout.stations.map((station) => <li key={station.cell}><button type="button" onClick={() => select(cellOf(station.cell))}><strong>{place(cellOf(station.cell))}</strong><span>X {num(station.eastingMeters, 1)} Y {num(station.northingMeters, 1)}</span></button></li>)}</ul>}</Popover>
      {form}</div>
    <Go kind="plain" icon={<RotateCw size={16} />} job={active} failure={failure} blocked={blocked} back={<Files job={done!} schema={schema} />} onClick={() => void run()}>다시 찾기</Go>
  </>
}

const sameGrid = (a: Dataset, b: Dataset) => (['height', 'width', 'epsg', 'xFirst', 'yFirst', 'xStep', 'yStep'] as const).every((key) => a.grid[key] === b.grid[key])
const orbitOf = (item: Dataset) => { const way = item.reference?.orbitDirection?.toLowerCase() ?? ''; return way.startsWith('a') ? 'up' as const : way.startsWith('d') ? 'down' as const : null }
export const DecomposePanel = (props: { item: Dataset; conditions: Conditions }) => <Tool {...props} title="방향 나누기" process="analysis.decompose" method="result.analysis" form={DecomposeForm} result={DecomposeResult} />

function DecomposeForm({ item, conditions, before, job, failure, onDone, back }: FormProps) {
  const datasets = useStudy((state) => state.project!.datasets), los = datasets.filter((entry) => entry.component === 'los'), last = before?.parameters as Methods['analysis.decompose']['params'] | undefined, was = last?.options
  const [ids, setIds] = useState(() => {
    if (last) return { up: last.ascendingId, down: last.descendingId }
    const up = los.find((entry) => orbitOf(entry) === 'up')?.id, down = los.find((entry) => orbitOf(entry) === 'down')?.id, other = (id: string) => los.length === 2 ? los.find((entry) => entry.id !== id && !orbitOf(entry))?.id : undefined
    return { up: up ?? (down && other(down)) ?? '', down: down ?? (up && other(up)) ?? '' }
  })
  const known = (id: string) => anglesOf(useStudy.getState().jobs, id), [angles, setAngles] = useState<Record<'upIn' | 'upAz' | 'downIn' | 'downAz', number | null>>(() => { const [up, down] = [known(ids.up), known(ids.down)]; return { upIn: up.incidence, upAz: up.azimuth, downIn: down.incidence, downAz: down.azimuth } })
  const [cell, setCell] = useState<Cell | null>(() => { if (was) return { row: was.referenceRow, column: was.referenceColumn }; const native = nativeOf(item); return conditions.referencePoint ?? (native === 'outside' ? null : native) }), [picked, setPicked] = useState(was?.referenceDate ?? ''), [north, setNorth] = useState(was?.assumeZeroNorth ?? false), [margin, setMargin] = useState<number | null>(was?.margin ?? 1), [condition, setCondition] = useState<number | null>(was?.maximumCondition ?? 100)
  const [up, down] = [los.find((entry) => entry.id === ids.up), los.find((entry) => entry.id === ids.down)], common = up && down ? up.dates.filter((date) => down.dates.includes(date)) : [], date = common.includes(picked) ? picked : common[0]
  const apart = up && down && !sameGrid(up, down), here = !up || sameGrid(item, up), edge = up && cell && margin !== null && Math.min(cell.row, cell.column, up.grid.height - 1 - cell.row, up.grid.width - 1 - cell.column) < margin
  useEffect(() => { setStudy({ overlay: here && cell ? { reference: cell } : {} }) }, [here, cell])
  const blocked = !up || !down ? '상행과 하행 자료를 고르세요.' : up === down ? '서로 다른 자료를 고르세요.' : apart ? '두 자료의 격자가 다릅니다.' : common.length < 2 ? '두 자료를 함께 관측한 날이 이틀 이상 있어야 합니다.'
    : Object.values(angles).includes(null) ? '입사각과 방위각을 모두 적으세요.' : !here ? '지금 보는 지도는 두 자료와 격자가 다릅니다. 둘 중 하나를 연 다음 기준점을 고르세요.' : !cell ? '기준점을 고르세요.' : edge ? '기준점이 가장자리에서 뺄 부분에 있습니다. 안쪽 칸을 고르세요.' : !north ? '땅이 남북으로 움직이지 않았는지 확인하세요.' : margin === null || condition === null ? '조건을 확인하세요.' : null
  const run = async () => {
    const done = await submit('analysis.decompose', { ascendingId: ids.up, descendingId: ids.down, period: { measure: common.length > 2 ? 'velocity' : 'change', start: common[0]!, end: common.at(-1)!, minimumSamples: Math.min(3, common.length) },
      options: { ascending: { incidenceDegrees: angles.upIn!, azimuthDegrees: angles.upAz! }, descending: { incidenceDegrees: angles.downIn!, azimuthDegrees: angles.downAz! }, referenceRow: cell!.row, referenceColumn: cell!.column, referenceDate: date!, assumeZeroNorth: north, maximumCondition: condition!, margin: margin! } }, 'decompose', '방향 나누기')
    if (done?.status === 'successful') onDone()
  }
  const side = (key: 'up' | 'down', label: string) => <>
    <label className="pick"><span>{label}</span><select aria-label={`${label} 자료`} value={ids[key]} onChange={(event) => { const id = event.target.value, found = known(id); setIds({ ...ids, [key]: id }); setAngles({ ...angles, [`${key}In`]: found.incidence, [`${key}Az`]: found.azimuth }) }}><option value="">고르세요</option>{los.map((entry) => <option key={entry.id} value={entry.id}>{fileName(entry.input.path)}</option>)}</select></label>
    <div className="pair"><Field label={`${label} 입사각`}><NumberInput value={angles[`${key}In`]} min={0.1} max={89.9} unit="°" onChange={(value) => setAngles({ ...angles, [`${key}In`]: value })} /></Field><Field label={`${label} 방위각`}><NumberInput value={angles[`${key}Az`]} min={-360} max={360} unit="°" onChange={(value) => setAngles({ ...angles, [`${key}Az`]: value })} /></Field></div></>
  return <>
    {side('up', '상행')}{side('down', '하행')}
    <p className="note">위성이 보는 방향을 북쪽에서 시계 방향으로 잰 각도입니다.</p>
    <Pick label="기준점" value={cell && place(cell)} prompt="두 자료를 함께 맞출 칸을 누르세요" onPick={setCell} />
    <Check checked={north} onChange={setNorth}>땅이 남북으로는 움직이지 않았습니다.</Check>
    <div className="lines">{common.length > 1 && <p className="line"><span>함께 관측한 기간</span><b>{common[0]} – {common.at(-1)}</b></p>}
      <Popover className="line" label="조건" trigger={<><span>0으로 볼 날짜</span><b>{date ?? '자료를 고르세요'}</b></>}>{() => <>
      <Field label="0으로 볼 날짜"><select value={date ?? ''} onChange={(event) => setPicked(event.target.value)}>{common.map((entry) => <option key={entry}>{entry}</option>)}</select></Field>
      <Field label="가장자리에서 뺄 폭"><NumberInput value={margin} min={0} step={1} unit="칸" onChange={setMargin} /></Field>
      <Field label="최대 조건수"><NumberInput value={condition} min={1} onChange={setCondition} /></Field></>}</Popover></div>
    <Go job={job} failure={failure} back={back} blocked={blocked} onClick={() => void run()}>동서와 수직으로 나누기</Go>
  </>
}

function DecomposeResult({ item, job, again }: { item: Dataset; job: JobRecord; again: Again }) {
  const report = useReport('result.analysis', job), datasets = useStudy((state) => state.project!.datasets), [busy, setBusy] = useState<string | null>(null)
  const { referenceRow: row, referenceColumn: column, referenceDate } = (job.parameters as Methods['analysis.decompose']['params']).options, first = report.state === 'ready' ? report.value.inputs[0]! : null, here = !!first && sameGrid(item, first)
  useEffect(() => { setStudy({ overlay: here ? { reference: { row, column } } : {} }) }, [here, job.id])
  if (report.state === 'error') return <Trouble error={report.error}>{again()}</Trouble>
  if (report.state !== 'ready') return <p role="status">결과를 읽고 있습니다</p>
  const { schema, maps, assumptions, limitations, conditionNumber } = report.value
  return <>
    <div className="stack">{maps.map((map) => {
      const file = `${map.component}.h5`, open = datasets.find((entry) => entry.input.path.includes(job.id) && entry.input.path.endsWith(file))
      return <Button key={map.component} label={`${component(map.component).name} 지도 열기`} icon={<MapIcon size={16} />} busy={busy === file} blocked={busy ? '지도를 열고 있습니다.' : null} onClick={() => { setBusy(file); void attachResult(job, file, open?.id).finally(() => setBusy(null)) }}>{component(map.component).name}</Button>
    })}</div>
    <div className="lines"><p className="line"><span>기준점</span><b>{place({ row, column })}, {referenceDate}</b></p>{conditionNumber != null && <Popover className="line" label="조건수" trigger={<><span>조건수</span><b>{num(conditionNumber, 2)}</b></>}>{() => <p>두 위성이 본 방향이 비슷할수록 커집니다. 값이 클수록 작은 오차도 결과를 크게 바꿉니다.</p>}</Popover>}<Basis list={[...assumptions, ...limitations]} /></div>
    <div className="save">{again()}<Files job={job} schema={schema} /></div>
  </>
}

export function Compared({ item, conditions }: { item: Dataset; conditions: Conditions }) {
  const { pins, project } = useStudy(), found = usePins(project!.id, item, conditions, pins)
  return <>
    <Readout><header><h2>칸 비교</h2><Button kind="quiet" label="칸 비교 닫기" icon={<X size={16} />} onClick={() => morph(() => select(pins[0]!))} /></header>
    <table aria-label="비교하는 칸"><tbody>{pins.map((cell, index) => { const value = found.values?.[index]; return <tr key={place(cell)}><th><i className={cx('pin', `p${index + 1}`)}>{'ABC'[index]}</i>{place(cell)}</th><td className={cx(value == null || value === 0 ? null : value < 0 ? 'less' : 'more')}>{found.values ? value == null ? '값 없음' : `${value > 0 ? '+' : ''}${num(value)} ${conditions.measure === 'velocity' ? 'mm/년' : 'mm'}` : ' '}</td>
      <td className="act"><Button kind="quiet" label={`${place(cell)} 빼기`} icon={<X size={14} />} onClick={() => morph(() => { const rest = pins.filter((_, at) => at !== index); if (rest.length > 1) setStudy({ pins: rest }); else select(rest[0]!) })} /></td></tr> })}</tbody></table>
    {pins.length < 3 && <Button label="칸 더하기" icon={<Plus size={16} />} onClick={() => morph(addPin)} />}</Readout>
    <DatePlot title="날짜별 변위 (mm)">{(frame) => found.series ? <Lines {...frame} label={`${pins.map(place).join(', ')}의 날짜별 변위`} axis={[item.dates[0]!, item.dates.at(-1)!]} says={(x) => dayOf(x)} tracks={found.series.map((values, index) => ({ name: 'ABC'[index]!, tone: `p${index + 1}`, points: item.dates.map((date, at) => ({ x: ms(date), y: values[at] ?? null })) }))} />
      : <div className="series" style={{ height: frame.height ?? 152 }} role="status">{found.error ? explain(found.error).title : null}</div>}</DatePlot>
  </>
}
