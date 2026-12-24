import { FlaskConical, ArrowRight, ChevronDown, FileUp, FolderOpen, Plus, RotateCw, TriangleAlert, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { component, count, fileName, MEASURES } from '../engine/text'
import { host } from '../engine/host'
import { loadProjects, startEngine, useApp } from '../state/app'
import { middle } from '../state/choose'
import { addSeries, browse, closeOpen, FILTERS, startExample, useOpen, type SeriesInput } from '../state/open'
import { readThumb } from '../state/thumbs'
import { useLate, useScheme, useSize } from '../ui/env'
import { land, unfold, useFolding } from '../ui/flight'
import { Button, Check, Fade, Field, NumberInput, PathInput, Popover, Reveal, Swap, Trouble } from '../ui/kit'
import { morph } from '../ui/morph'
import { useEntries, type Entry } from './Nav'

const GAP = 20, LEAST = { width: 230, height: 232 }, CAPTION = 56, RAIL = 220
/** 그림들이 가장 크게 보이는 줄과 칸의 수. 지도가 적으면 크게, 많으면 작게 놓아 창 바닥까지 채운다. 더 줄일 수 없으면 아래로 넘긴다.
 *  자료 열기는 지도들 뒤에 한 칸이 꼭 남으면 그 칸에, 아니면 오른쪽의 좁은 칸(rail)에 놓여 지도보다 커지지 않는다. shapes는 그림마다의 세로와 가로 비다. */
function layOut(shapes: number[], width: number, height: number) {
  let best = { columns: 1, rows: shapes.length + 1, rail: false, size: 0 }
  for (const rail of [false, true]) {
    const tiles = shapes.length + (rail ? 0 : 1), room = width - (rail ? RAIL + GAP : 0)
    for (let columns = Math.min(tiles, Math.max(1, Math.floor((room + GAP) / (LEAST.width + GAP)))); columns > 0; columns--) {
      const rows = Math.ceil(tiles / columns), tall = Math.max(LEAST.height, (height - GAP * (rows - 1)) / rows), wide = (room - GAP * (columns - 1)) / columns, left = columns * rows - tiles
      // 넘치면 그림이 커도 한눈에 볼 수 없고, 세로로 긴 칸은 위아래가 빈다.
      const over = rows * tall + GAP * (rows - 1) > height + 1
      if (rail ? over || room < LEAST.width : left && !over) continue
      const size = shapes.reduce((sum, shape) => sum + Math.min(wide, (tall - CAPTION) / shape) * Math.sqrt(shape), 0) * (left ? 0.9 : 1) * Math.min(1, wide / tall) ** 0.3 / (over ? 1e3 * rows : 1)
      if (size > best.size) best = { columns, rows, rail, size }
    }
  }
  return best
}

/** 다른 화면으로 넘어가는 순간의 뒷모습. 그 뒤에 바뀐 내용은 떠나는 화면에 비치지 않는다. */
function useStill<T>(value: T, still = false): T {
  const gone = useApp((state) => state.page.name !== 'home'), last = useRef(value)
  if (!gone && !still) last.current = value
  return last.current
}
/** 가상 자료를 여는 단추. 여는 동안 처음 화면은 그대로 있다. */
const Example = ({ busy }: { busy: boolean }) => <Button icon={<FlaskConical size={17} />} busy={busy} blocked={busy ? '가상 자료를 열고 있습니다.' : null} onClick={() => void startExample()}>가상 자료로 해 보기</Button>

/** 작업 폴더에 있지만 목록에 넣지 못한 지도. 말하지 않으면 사용자에게는 지도가 사라진 것으로 보인다. 이름도 그 파일에 있어 폴더로만 가리킨다. */
function Unreadable() {
  const lost = useApp((state) => state.projects?.unreadable), workspace = useApp((state) => state.workspace)
  if (!lost?.length) return null
  return <Popover label="읽지 못한 지도" trigger={<><TriangleAlert size={16} aria-hidden />읽지 못한 지도 {count(lost.length)}개</>}>{() => <>
    <p>지도의 기록 파일이 손상됐거나 다른 프로그램이 쓰고 있습니다. 결과 파일은 그대로 있습니다.</p>
    <div className="icons">{lost.map((id, index) => <Button key={id} label={lost.length === 1 ? '폴더 열기' : `폴더 ${index + 1} 열기`} icon={<FolderOpen size={16} />} onClick={() => void host('file.reveal', { path: `${workspace}\\projects\\${id.replaceAll('-', '')}` })}>{lost.length > 1 && index + 1}</Button>)}
      <Button label="다시 읽기" icon={<RotateCw size={16} />} onClick={() => void loadProjects()} /></div></>}</Popover>
}

export function Home() {
  const engine = useApp((state) => state.engine), failed = useApp((state) => state.projectsError), { stage, error, path, info } = useStill(useOpen()), trying = stage === 'adding' && !info, entries = useStill(useEntries(), trying)
  const slow = useLate(engine.kind === 'starting', 600)
  if (engine.kind === 'missing' || engine.kind === 'stopped') return <main className="pane alone"><div className="ask">
    {engine.kind === 'missing' ? <><h1>계산 엔진을 찾을 수 없습니다</h1><p>SatSonar.exe 옆의 engine 폴더가 필요합니다. 압축을 푼 폴더에서 일부만 옮겼다면 폴더 전체를 함께 옮기세요.</p><div className="row"><Button kind="primary" label="다시 찾기" icon={<RotateCw size={16} />} onClick={() => void startEngine()} /></div></>
      : <Trouble error={engine.error}><Button kind="primary" label="다시 연결" icon={<RotateCw size={16} />} onClick={() => void startEngine()} /></Trouble>}</div></main>
  if (stage === 'series' || stage === 'adding' && info) return <main className="pane alone"><Opened /></main>
  const refused = error && <div className="ask"><p className="which">{fileName(path)}</p><Trouble error={error}><Button label="닫기" icon={<X size={16} />} onClick={closeOpen} /></Trouble></div>
  if (!entries && failed) return <main className="pane alone"><div className="ask"><Trouble error={failed}><Button kind="primary" label="다시 읽기" icon={<RotateCw size={16} />} onClick={() => void loadProjects()} /></Trouble></div></main>
  if (!entries) return <main className="pane alone">{slow && <p role="status">계산 엔진을 연결하고 있습니다</p>}</main>
  if (!entries.length) return <main className="pane alone first"><Echo /><div className="welcome">
    {refused || <><h1>땅이 얼마나 움직였는지 봅니다</h1><p>위성으로 잰 InSAR 시계열이나 속도 지도를 이 창에 놓으세요.</p></>}
    <div className="row"><Button kind="primary" icon={<FileUp size={17} />} busy={stage === 'reading'} blocked={stage === 'reading' ? '파일을 읽고 있습니다.' : null} onClick={() => void browse()}>자료 열기</Button><Example busy={trying} /></div>
    <Unreadable />
  </div></main>
  return <Gallery entries={entries} refused={refused} trying={trying} />
}

function Gallery({ entries, refused, trying }: { entries: Entry[]; refused: ReactNode; trying: boolean }) {
  const [all, setAll] = useState(false), shown = all ? entries : entries.slice(0, 11), more = entries.length - shown.length, [pane, room] = useSize<HTMLElement>(), stage = useOpen((state) => state.stage)
  const next = layOut(shown.map((entry) => readThumb(entry.key)?.shape ?? 0.625), room.width, room.height - 54 - (more ? 56 : 0)), [grid, setGrid] = useState(next), first = useRef(true), { columns, rows, rail } = first.current ? next : grid
  // 창 크기가 바뀌어 줄과 칸의 수가 달라지면 지도마다 새 자리로 옮겨 간다.
  useLayoutEffect(() => {
    if (!room.width) return
    if (first.current) { first.current = false; setGrid(next) } else if (next.columns !== columns || next.rows !== rows || next.rail !== rail) queueMicrotask(() => morph(() => setGrid(next)))
  }, [next.columns, next.rows, next.rail, !room.width])
  return (
    <main ref={pane} className="pane gallery" aria-label="모든 지도">
      <header><h1>모든 지도</h1><Unreadable /><span className="grow" /><Fade className="busy" role="status">{stage === 'reading' && <>파일을 읽고 있습니다<progress /></>}</Fade><Example busy={trying} /></header>
      {refused}
      {room.width > 0 && <div className="cards" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))${rail ? ` ${RAIL}px` : ''}`, gridTemplateRows: `repeat(${rows}, minmax(${LEAST.height}px, 1fr))` }}>{shown.map((entry) => <Tile key={entry.key} entry={entry} />)}
        <button type="button" className="tile add" style={rail ? { gridArea: `1 / ${columns + 1} / -1` } : { gridColumn: `span ${Math.max(1, columns * rows - shown.length)}` }} onClick={() => void browse()}><span className="picture"><span><Plus size={22} aria-hidden /><strong>자료 열기</strong><small>파일을 여기에 놓아도 됩니다</small></span></span></button></div>}
      {more > 0 && <Button label={`이전 지도 ${count(more)}개 더 보기`} icon={<ChevronDown size={16} />} onClick={() => morph(() => setAll(true))} />}
    </main>
  )
}

function Tile({ entry: { key, name, open } }: { entry: Entry }) {
  const thumb = readThumb(key), picture = useRef<HTMLImageElement>(null), src = thumb?.src[useScheme()], folding = useFolding(key)
  useLayoutEffect(() => { if (picture.current) { const { x, y, width, height } = picture.current.getBoundingClientRect(); land(key, { x, y, width, height }) } }, [])
  return (
    <button type="button" className="tile" onClick={() => { if (picture.current) unfold(key, picture.current); open() }}>
      <span className="picture"><span>{thumb ? <img ref={picture} src={src} decoding="sync" alt="" className={thumb.coarse ? 'coarse' : undefined} style={{ aspectRatio: 1 / thumb.shape, width: `min(100cqw, ${100 / thumb.shape}cqh)`, visibility: folding ? 'hidden' : undefined }} /> : <i className="hatch" />}</span></span>
      <strong>{name}</strong>
      <small>{thumb ? <>{component(thumb.component).short} {MEASURES[thumb.measure].name}{thumb.example && ', 가상 자료'}</> : '\u00a0'}</small>
    </button>
  )
}

/** 읽은 파일로 지도를 열기 전에, 자료를 고른 사람만 아는 것만 묻는다. */
function Opened() {
  const { info, path, stage, error, into } = useStill(useOpen()), adding = stage === 'adding', limits = useApp((state) => state.limits), most = limits?.displacementMapCells ?? Infinity, slow = limits?.velocityMapCells ?? Infinity
  const [part, setPart] = useState(false), [box, setBox] = useState<Record<'row' | 'column' | 'height' | 'width', number | null>>(() => middle(info!.grid, most)), ask = useRef(null as HTMLDivElement | null)
  // 대개는 고칠 것이 없으므로 Enter로 바로 열 수 있게 한다.
  useEffect(() => ask.current?.querySelector<HTMLElement>('.primary')?.focus({ preventScroll: true }), [path])
  const [input, setInput] = useState<SeriesInput>({ path, dataset: info?.dataset, coherenceThreshold: 0.7 })
  useEffect(() => { setInput({ path, dataset: info?.dataset, coherenceThreshold: 0.7 }); if (info) setBox(middle(info.grid, most)) }, [path])
  // 실패한 이유는 그때 적은 조건에 대한 말이다. 하나라도 고치면 더는 맞지 않는다.
  useEffect(() => { useOpen.setState({ error: null }) }, [input, part, box])
  const { dates, grid } = info!, ready = input.coherencePath ? input.coherenceThreshold != null : true, large = grid.height * grid.width > most, some = part || large
  const { row, column, height, width } = box, whole = row !== null && column !== null && height !== null && width !== null, window = some && whole ? { row, column, height, width } : null
  const wrong = !some ? null : !window ? '열 영역의 네 값을 적으세요.' : window.row + window.height > grid.height || window.column + window.width > grid.width ? '영역이 자료 밖으로 나갑니다.' : window.height * window.width > most ? `${count(most)}칸까지 열 수 있습니다.` : null
  const cells = window ? window.height * window.width : some ? 0 : grid.height * grid.width
  const side = (label: string, key: keyof typeof box, min: number, max: number) => <Field label={label}><NumberInput step={1} min={min} max={max} value={box[key]} onChange={(value) => setBox({ ...box, [key]: value })} /></Field>
  const area = <div className="pair">{side('시작 행', 'row', 0, grid.height - 1)}{side('시작 열', 'column', 0, grid.width - 1)}{side('행 수', 'height', 1, grid.height)}{side('열 수', 'width', 1, grid.width)}</div>
  return (
    <div ref={ask} className="ask">
      <h1>{fileName(path)}</h1>
      <dl className="facts"><div><dt>측정 방향</dt><dd>{component(info!.component).name}</dd></div><div><dt>관측 {count(dates.length)}일</dt><dd>{dates.length > 1 ? `${dates[0]} – ${dates.at(-1)}` : dates[0]}</dd></div><div><dt>크기</dt><dd>{count(grid.height)}행 {count(grid.width)}열</dd></div></dl>
      {info!.datasets.length > 1 && <Field label="파일 안의 자료"><select value={input.dataset} onChange={(event) => setInput({ ...input, dataset: event.target.value })}>{info!.datasets.map((name) => <option key={name}>{name}</option>)}</select></Field>}
      {into && <p><strong>{into.name}</strong> 지도에 더합니다.</p>}
      <div className="lines"><Popover wide className="line" label="열 조건" trigger={<><span>품질과 영역</span><b>{[input.maskPath && '마스크', input.coherencePath && '일관성', part && !large && '일부 영역'].filter(Boolean).join(', ') || '전체'}</b></>}>{() => <>
      <Field label="마스크 파일 (있으면)"><PathInput value={input.maskPath ?? ''} onChange={(maskPath) => setInput({ ...input, maskPath })} title="마스크" filter={FILTERS.raster} /></Field>
      <Field label="일관성 파일 (있으면)"><PathInput value={input.coherencePath ?? ''} onChange={(coherencePath) => setInput({ ...input, coherencePath })} title="일관성 파일" filter={FILTERS.raster} /></Field>
      <Reveal>{input.coherencePath && <Field label="이 값보다 낮은 칸 빼기"><NumberInput value={input.coherenceThreshold ?? null} min={0} max={1} onChange={(coherenceThreshold) => setInput({ ...input, coherenceThreshold })} /></Field>}</Reveal>
      {!large && <><Check checked={part} onChange={setPart}>일부 영역만 엽니다.</Check><Reveal>{part && area}</Reveal></>}</>}</Popover></div>
      {large && <><p>한 번에 {count(most)}칸까지 열 수 있어 가운데 영역을 잡았습니다.</p>{area}</>}
      {cells > slow && cells <= most && <p>연간 속도 지도는 {count(slow)}칸까지 저장할 수 있습니다.</p>}
      <Reveal>{error && <Trouble error={error} />}</Reveal>
      <Swap id={adding ? 'busy' : 'idle'}>{adding ? <div className="save busy" role="status"><span>원본을 확인하고 있습니다</span><progress /><Button label="취소" icon={<X size={16} />} onClick={closeOpen} /></div> : <div className="row">
        <Button kind="primary" label={into ? '자료 더하기' : '지도 열기'} icon={into ? <Plus size={16} /> : <ArrowRight size={16} />} blocked={!ready ? '일관성 기준을 0에서 1 사이로 적으세요.' : wrong} onClick={() => void addSeries({ path, window, dataset: input.dataset, maskPath: input.maskPath || null, coherencePath: input.coherencePath || null, coherenceThreshold: input.coherencePath ? input.coherenceThreshold : null })} />
        <Button label="닫기" icon={<X size={16} />} onClick={closeOpen} />
      </div>}</Swap>
    </div>
  )
}

/** 위와 아래에서 퍼진 두 파면이 글을 사이에 두고 만난다. 제품 표시를 창 크기로 키운 것이고 자료가 아니다. */
function Echo() {
  return <svg className="echo" width={1} height={1} aria-hidden>{Array.from({ length: 13 }, (_, index) => {
    const r = 44 * 1.26 ** index
    return <g key={index} style={{ '--late': `${index * 40}ms`, '--near': 1 - index / 15 } as CSSProperties}><circle cy={-r - 118} r={r} /><circle cy={r + 118} r={r} /></g>
  })}</svg>
}
