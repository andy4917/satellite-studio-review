import { FileUp, Plus, TriangleAlert, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { component, count, fileName, MEASURES } from '../engine/text'
import { host } from '../engine/host'
import { loadProjects, startEngine, useApp } from '../state/app'
import { addSeries, browse, closeOpen, FILTERS, startExample, useOpen, type SeriesInput } from '../state/open'
import { readThumb } from '../state/thumbs'
import { useLate, useScheme, useSize } from '../ui/env'
import { land, unfold, useFolding } from '../ui/flight'
import { Button, Check, Field, NumberInput, PathInput, Popover, Trouble } from '../ui/kit'
import { morph } from '../ui/morph'
import { useEntries, type Entry } from './Nav'

const GAP = 20, LEAST = { width: 230, height: 232 }, CAPTION = 56
/** 그림이 가장 크게 보이는 줄과 칸의 수. 지도가 적으면 크게, 많으면 작게 놓아 창 바닥까지 채운다. 더 줄일 수 없으면 아래로 넘긴다. */
function layOut(tiles: number, width: number, height: number) {
  let best = { columns: 1, rows: tiles, size: 0 }
  for (let columns = Math.min(tiles, Math.max(1, Math.floor((width + GAP) / (LEAST.width + GAP)))); columns > 0; columns--) {
    const rows = Math.ceil(tiles / columns), tall = Math.max(LEAST.height, (height - GAP * (rows - 1)) / rows), wide = (width - GAP * (columns - 1)) / columns
    // 넘치면 그림이 커도 한눈에 볼 수 없다.
    const over = rows * tall + GAP * (rows - 1) > height + 1, size = Math.min(wide, (tall - CAPTION) * 1.6) / (over ? 1e3 * rows : 1)
    if (size > best.size) best = { columns, rows, size }
  }
  return best
}

/** 다른 화면으로 넘어가는 순간의 뒷모습. 그 뒤에 바뀐 내용은 떠나는 화면에 비치지 않는다. */
function useStill<T>(value: T, still = false): T {
  const gone = useApp((state) => state.page.name !== 'home'), last = useRef(value)
  if (!gone && !still) last.current = value
  return last.current
}
/** 합성 자료를 여는 단추. 여는 동안 처음 화면은 그대로 있다. */
const Example = ({ busy }: { busy: boolean }) => <Button blocked={busy ? '합성 자료를 여는 중입니다.' : null} onClick={() => void startExample()}>{busy ? '합성 자료 여는 중' : '합성 자료로 해 보기'}</Button>

/** 작업 폴더에 있지만 목록에 넣지 못한 지도. 말하지 않으면 사용자에게는 지도가 사라진 것으로 보인다. 이름도 그 파일에 있어 폴더로만 가리킨다. */
function Unreadable() {
  const lost = useApp((state) => state.projects?.unreadable), workspace = useApp((state) => state.workspace)
  if (!lost?.length) return null
  return <Popover label="읽지 못한 지도" trigger={<><TriangleAlert size={16} aria-hidden />읽지 못한 지도 {count(lost.length)}개</>}>{() => <>
    <p>지도의 이름과 조건을 적은 파일이 손상됐거나 다른 프로그램이 쓰고 있습니다. 그 지도의 폴더와 결과 파일은 그대로 있습니다.</p>
    <div className="stack">{lost.map((id, index) => <Button key={id} onClick={() => void host('file.reveal', { path: `${workspace}\\projects\\${id.replaceAll('-', '')}` })}>{lost.length === 1 ? '폴더 열기' : `폴더 ${index + 1} 열기`}</Button>)}
      <Button onClick={() => void loadProjects()}>다시 읽기</Button></div></>}</Popover>
}

export function Home() {
  const engine = useApp((state) => state.engine), failed = useApp((state) => state.projectsError), { stage, error, path, info } = useStill(useOpen()), trying = stage === 'adding' && !info, entries = useStill(useEntries(), trying)
  const slow = useLate(engine.kind === 'starting', 600)
  if (engine.kind === 'missing' || engine.kind === 'stopped') return <main className="pane alone"><div className="ask">
    {engine.kind === 'missing' ? <><h1>계산 엔진을 찾을 수 없습니다</h1><p>SatSonar.exe 옆의 engine 폴더가 필요합니다. 압축을 푼 폴더에서 일부만 옮겼다면 폴더 전체를 함께 옮기세요.</p><div className="row"><Button kind="primary" onClick={() => void startEngine()}>다시 찾기</Button></div></>
      : <Trouble error={engine.error}><Button kind="primary" onClick={() => void startEngine()}>다시 연결</Button></Trouble>}</div></main>
  if (stage === 'series' || stage === 'adding' && info) return <main className="pane alone"><Opened /></main>
  const refused = error && <div className="ask"><p className="which">{fileName(path)}</p><Trouble error={error}><Button onClick={closeOpen}>닫기</Button></Trouble></div>
  if (!entries && failed) return <main className="pane alone"><div className="ask"><Trouble error={failed}><Button kind="primary" onClick={() => void loadProjects()}>다시 읽기</Button></Trouble></div></main>
  if (!entries) return <main className="pane alone">{slow && <p role="status">계산 엔진을 연결하는 중</p>}</main>
  if (!entries.length) return <main className="pane alone first"><Echo /><div className="welcome">
    {refused || <><h1>땅이 얼마나 움직였는지 봅니다</h1><p>위성으로 잰 InSAR 시계열이나 속도 지도를 이 창에 놓으세요.</p></>}
    <div className="row"><Button kind="primary" icon={<FileUp size={17} />} blocked={stage === 'reading' ? '파일을 읽는 중입니다.' : null} onClick={() => void browse()}>{stage === 'reading' ? '파일 읽는 중' : '자료 열기'}</Button><Example busy={trying} /></div>
    <Unreadable />
  </div></main>
  return <Gallery entries={entries} refused={refused} trying={trying} />
}

function Gallery({ entries, refused, trying }: { entries: Entry[]; refused: ReactNode; trying: boolean }) {
  const [all, setAll] = useState(false), shown = all ? entries : entries.slice(0, 11), more = entries.length - shown.length, [pane, room] = useSize<HTMLElement>(), stage = useOpen((state) => state.stage)
  const next = layOut(shown.length + 1, room.width, room.height - 54 - (more ? 56 : 0)), [grid, setGrid] = useState(next), first = useRef(true), { columns, rows } = first.current ? next : grid
  // 창 크기가 바뀌어 줄과 칸의 수가 달라지면 지도마다 새 자리로 옮겨 간다.
  useLayoutEffect(() => {
    if (!room.width) return
    if (first.current) { first.current = false; setGrid(next) } else if (next.columns !== columns || next.rows !== rows) queueMicrotask(() => morph(() => setGrid(next)))
  }, [next.columns, next.rows, !room.width])
  return (
    <main ref={pane} className="pane gallery" aria-label="모든 지도">
      <header><h1>모든 지도</h1><Unreadable /><span className="grow" />{stage === 'reading' && <span className="busy" role="status">파일 읽는 중<progress /></span>}<Example busy={trying} /></header>
      {refused}
      {room.width > 0 && <div className="cards" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`, gridTemplateRows: `repeat(${rows}, minmax(${LEAST.height}px, 1fr))` }}>{shown.map((entry) => <Tile key={entry.key} entry={entry} />)}
        <button type="button" className="tile add" style={{ gridColumn: `span ${Math.max(1, columns * rows - shown.length)}` }} onClick={() => void browse()}><span className="picture"><span><Plus size={22} aria-hidden /><strong>자료 열기</strong><small>파일을 여기에 놓아도 됩니다</small></span></span></button></div>}
      {more > 0 && <Button onClick={() => morph(() => setAll(true))}>{`이전 지도 ${count(more)}개 더 보기`}</Button>}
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
      <small>{thumb ? <>{component(thumb.component).short} {MEASURES[thumb.measure].name}{thumb.example && ', 합성 자료'}</> : '\u00a0'}</small>
    </button>
  )
}

/** 읽은 파일로 지도를 열기 전에, 자료를 고른 사람만 아는 것만 묻는다. */
function Opened() {
  const { info, path, stage, error, into } = useStill(useOpen()), adding = stage === 'adding', limits = useApp((state) => state.limits), most = limits?.displacementMapCells ?? Infinity, slow = limits?.velocityMapCells ?? Infinity
  const [part, setPart] = useState(false), [box, setBox] = useState<Record<'row' | 'column' | 'height' | 'width', number | null>>({ row: 0, column: 0, height: null, width: null })
  const [input, setInput] = useState<SeriesInput>({ path, dataset: info?.dataset, coherenceThreshold: 0.7 })
  useEffect(() => { setInput({ path, dataset: info?.dataset, coherenceThreshold: 0.7 }) }, [path])
  // 실패한 이유는 그때 적은 조건에 대한 말이다. 하나라도 고치면 더는 맞지 않는다.
  useEffect(() => { useOpen.setState({ error: null }) }, [input, part, box])
  const { dates, grid } = info!, ready = input.coherencePath ? input.coherenceThreshold != null : true, large = grid.height * grid.width > most, some = part || large
  const { row, column, height, width } = box, whole = row !== null && column !== null && height !== null && width !== null, window = some && whole ? { row, column, height, width } : null
  const wrong = !some ? null : !window ? '열 영역의 네 값을 적으세요.' : window.row + window.height > grid.height || window.column + window.width > grid.width ? '영역이 자료 밖으로 나갑니다.' : window.height * window.width > most ? `${count(most)}칸까지 열 수 있습니다.` : null
  const cells = window ? window.height * window.width : some ? 0 : grid.height * grid.width
  const side = (label: string, key: keyof typeof box, min: number, max: number) => <Field label={label}><NumberInput step={1} min={min} max={max} value={box[key]} onChange={(value) => setBox({ ...box, [key]: value })} /></Field>
  return (
    <div className="ask">
      <h1>{fileName(path)}</h1>
      <p>{dates[0]}부터 {dates.at(-1)}까지 {count(dates.length)}번 관측한 {component(info!.component).name} 자료입니다. {count(grid.height)}행 {count(grid.width)}열.</p>
      {info!.datasets.length > 1 && <Field label="파일 안의 자료"><select value={input.dataset} onChange={(event) => setInput({ ...input, dataset: event.target.value })}>{info!.datasets.map((name) => <option key={name}>{name}</option>)}</select></Field>}
      {into && <p><strong>{into.name}</strong> 지도에 더합니다.</p>}
      <Field label="마스크 파일 (있으면)"><PathInput value={input.maskPath ?? ''} onChange={(maskPath) => setInput({ ...input, maskPath })} title="마스크" filter={FILTERS.raster} /></Field>
      <Field label="일관성 파일 (있으면)"><PathInput value={input.coherencePath ?? ''} onChange={(coherencePath) => setInput({ ...input, coherencePath })} title="일관성 파일" filter={FILTERS.raster} /></Field>
      {input.coherencePath && <Field label="이 값보다 낮은 칸 빼기"><NumberInput value={input.coherenceThreshold ?? null} min={0} max={1} onChange={(coherenceThreshold) => setInput({ ...input, coherenceThreshold })} /></Field>}
      {large ? <p>한 번에 {count(most)}칸까지 열 수 있습니다. 볼 영역을 정하세요.</p> : <Check checked={part} onChange={setPart}>일부 영역만 엽니다.</Check>}
      {some && <div className="pair">{side('시작 행', 'row', 0, grid.height - 1)}{side('시작 열', 'column', 0, grid.width - 1)}{side('행 수', 'height', 1, grid.height)}{side('열 수', 'width', 1, grid.width)}</div>}
      {cells > slow && cells <= most && <p>연간 속도 지도는 {count(slow)}칸까지 저장할 수 있습니다. 이 크기로는 볼 수만 있습니다.</p>}
      {error && <Trouble error={error} />}
      <div className="row">
        <Button kind="primary" blocked={adding ? '원본을 확인하는 중입니다.' : !ready ? '일관성 기준을 0에서 1 사이로 적으세요.' : wrong} onClick={() => void addSeries({ path, window, dataset: input.dataset, maskPath: input.maskPath || null, coherencePath: input.coherencePath || null, coherenceThreshold: input.coherencePath ? input.coherenceThreshold : null })}>{adding ? '원본 확인하는 중' : into ? '자료 더하기' : '지도 열기'}</Button>
        <Button icon={adding ? undefined : <X size={16} />} onClick={closeOpen}>{adding ? '취소' : '닫기'}</Button>
      </div>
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
