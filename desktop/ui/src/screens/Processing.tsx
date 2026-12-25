import { ArrowRight, FolderOpen, Map as MapIcon, Play, RotateCw, Settings as Gear } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { asError, call, type EngineError } from '../engine/client'
import type { DemInspection, GeoBounds, HyP3Inspection, NisarInspection } from '../engine/contract'
import { host } from '../engine/host'
import { count, fileName, isActive, PROCESSES } from '../engine/text'
import { go, useApp } from '../state/app'
import { attachResult, FILTERS } from '../state/open'
import { process, useProcess } from '../state/process'
import { useReport } from '../state/report'
import { useStudy } from '../state/study'
import { Button, Card, Check, Field, NumberInput, PathInput, Popover, Reveal, Swap, Trouble } from '../ui/kit'
import { Files, Running } from './Tools'

export type Kind = 'hyp3' | 'gunw' | 'sme2'
const KINDS: Record<Kind, { name: string; takes: string; makes: string; picture: ReactNode }> = {
  hyp3: { name: 'HyP3 간섭쌍', takes: 'HyP3 결과 폴더', makes: '날짜별 변위', picture: <><path d="M20 62 Q42 22 64 62 M64 62 Q86 22 108 62 M108 62 Q130 22 152 62 M20 62 Q64 -14 108 62 M64 62 Q108 -14 152 62" />{[20, 64, 108, 152].map((x) => <circle key={x} cx={x} cy={62} r={4} />)}</> },
  gunw: { name: 'NISAR 변위 (GUNW)', takes: 'NISAR 파일, 표고', makes: '날짜별 변위', picture: <><path d="M20 20 L53 28 L86 42 L119 48 L152 66" />{[[20, 20], [53, 28], [86, 42], [119, 48], [152, 66]].map(([x, y]) => <circle key={x} cx={x} cy={y} r={4} />)}</> },
  sme2: { name: 'NISAR 토양수분 (SME2)', takes: 'NISAR 파일', makes: '토양수분 지도', picture: <>{[2, 4, 3, 1, 3, 5, 4, 2, 1, 3, 4, 3].map((level, index) => <rect key={index} x={38 + index % 4 * 25} y={6 + Math.floor(index / 4) * 25} width={22} height={22} rx={5} style={{ opacity: level / 6 }} />)}</> }
}
export function Processing({ tabs, kind, onKind }: { tabs: ReactNode; kind: Kind; onKind: (kind: Kind) => void }) {
  const configured = useApp((state) => state.capabilities?.engineConfigured ?? false), { job, starting } = useProcess(), busy = starting || !!job && isActive(job)
  return <><Card className="controls" label="조절">{tabs}
      {configured ? <Field label="원자료"><select value={kind} onChange={(event) => onKind(event.target.value as Kind)}>{Object.entries(KINDS).map(([value, { name }]) => <option key={value} value={value}>{name}</option>)}</select></Field>
        : <div className="needs"><p>HyP3나 NISAR 원자료를 시계열로 만들려면 MintPy가 설치된 Python이 필요합니다.</p><Button kind="primary" label="설정에서 연결하기" icon={<Gear size={16} />} onClick={() => go({ name: 'settings' })} /></div>}</Card>
    <Card label={configured ? '넣을 자료' : '표고 확인'}>{!configured ? <Dem /> : kind === 'hyp3' ? <HyP3 busy={busy} /> : <Nisar key={kind} kind={kind} busy={busy} />}</Card></>
}
function Sources({ kind, onKind, blocked }: { kind: Kind; onKind: (kind: Kind) => void; blocked: string | null }) {
  return <ul className="sources">{(Object.keys(KINDS) as Kind[]).map((value) => { const { name, takes, makes, picture } = KINDS[value]; return <li key={value}><button type="button" aria-pressed={!blocked && kind === value} aria-disabled={!!blocked || undefined} data-tip={blocked ?? undefined} data-now={blocked ? '' : undefined} onClick={() => { if (!blocked) onKind(value) }}>
    <span className="picture"><svg viewBox="0 0 172 84" aria-hidden>{picture}</svg></span><strong>{name}</strong><span className="turns"><span>{takes}</span><ArrowRight size={14} aria-label="에서" /><span>{makes}</span></span></button></li> })}</ul>
}
export function ProcessState({ kind, onKind }: { kind: Kind; onKind: (kind: Kind) => void }) {
  const configured = useApp((state) => state.capabilities?.engineConfigured ?? false), { job, error, starting } = useProcess(), report = useReport('result.engine', job), series = job?.outputs.find((file) => /\.h5$/i.test(file.name)), [opening, setOpening] = useState(false)
  if (!error && !starting && !job) return <div className="found"><Sources kind={kind} onKind={onKind} blocked={configured ? null : '설정에서 처리 프로그램을 먼저 연결하세요.'} /></div>
  return <div className="found"><div className="middle"><Swap id={error ? 'error' : starting ? 'starting' : job?.status ?? 'none'}>
    {error ? <Trouble error={error} /> : starting ? <p role="status">작업을 맡기고 있습니다</p> : !job ? null
      : isActive(job) ? <><h2>{PROCESSES[job.process]}</h2><Running job={job} /></>
      : job.status === 'failed' ? <Trouble error={job.error!} /> : job.status === 'dismissed' ? <p>취소했습니다. 저장된 결과가 없습니다.</p>
      : <><h2>{PROCESSES[job.process]} 완료</h2>{report.state === 'error' && <Trouble error={report.error} />}{series && report.state === 'ready' && report.value.displacement && <div><Button kind="primary" label="시계열을 지도로 열기" icon={<MapIcon size={16} />} busy={opening} blocked={opening ? '지도를 열고 있습니다.' : null} onClick={() => { setOpening(true); void attachResult(job, series.name, undefined, report.value.displacement!.dataset).finally(() => setOpening(false)) }} /></div>}{job.process === 'engine.sme2.run' && <Files job={job} />}</>}
  </Swap></div></div>
}

function useInspect<T>() {
  const [state, setState] = useState<{ busy: boolean; value: T | null; error: EngineError | null }>({ busy: false, value: null, error: null }), turn = useRef(0)
  const run = async (work: () => Promise<T>) => {
    const mine = ++turn.current, put: typeof setState = (next) => { if (mine === turn.current) setState(next) }
    setState({ busy: true, value: null, error: null })
    try { put({ busy: false, value: await work(), error: null }) } catch (error) { put({ busy: false, value: null, error: asError(error) }) }
  }
  return { ...state, run, clear: () => { turn.current++; setState({ busy: false, value: null, error: null }) } }
}
const Checking = ({ busy, again }: { busy: boolean; again: (() => void) | null }) => busy ? <p role="status">파일을 확인하고 있습니다</p> : again && <div className="save"><Button label="다시 확인하기" icon={<RotateCw size={16} />} onClick={again} /></div>
const BUSY = '앞의 작업이 끝난 뒤에 시작할 수 있습니다.'

function HyP3({ busy }: { busy: boolean }) {
  const [folder, setFolder] = useState(''), [cell, setCell] = useState<{ row: number | null; column: number | null }>({ row: null, column: null }), [date, setDate] = useState(''), check = useInspect<HyP3Inspection>(), found = check.value, half = (cell.row === null) !== (cell.column === null)
  const inspect = (path: string) => void check.run(() => call('engine.hyp3.inspect', { path }))
  const pick = async () => { const paths = await host('dialog.open', { title: 'HyP3 결과 폴더', folder: true }); if (paths?.[0]) { setFolder(paths[0]); inspect(paths[0]) } }
  return <>
    <div className="pick"><span>HyP3 결과 폴더</span><Button label={`HyP3 결과 폴더 ${folder ? `${fileName(folder)}, 다시 고르기` : '고르기'}`} icon={<FolderOpen size={16} />} onClick={() => void pick()}>{folder && fileName(folder)}</Button></div>
    <Reveal>{check.error && <Trouble error={check.error} />}</Reveal>
    <Swap id={found ? 'found' : check.busy ? 'busy' : 'idle'}>{found ? <><dl className="facts"><div><dt>간섭쌍</dt><dd>{count(found.pairCount)}개</dd></div><div><dt>관측</dt><dd>{found.dates.length}일</dd></div><div><dt>크기</dt><dd>{count(found.height)}행 {count(found.width)}열</dd></div></dl>
      {found.issues.length > 0 && <ul className="reasons">{found.issues.map((issue) => <li key={issue}>{issue}</li>)}</ul>}
      <div className="lines"><Popover className="line" label="기준" trigger={<><span>기준점과 기준일</span><b>{cell.row !== null && cell.column !== null ? `${cell.row}행 ${cell.column}열` : '자동'}{date && `, ${date}`}</b></>}>{() => <><div className="pair"><Field label="기준 행"><NumberInput value={cell.row} min={0} max={found.height - 1} step={1} onChange={(row) => setCell({ ...cell, row })} /></Field><Field label="기준 열"><NumberInput value={cell.column} min={0} max={found.width - 1} step={1} onChange={(column) => setCell({ ...cell, column })} /></Field></div>
        <Field label="기준일"><select value={date} onChange={(event) => setDate(event.target.value)}><option value="">자동</option>{found.dates.map((value) => <option key={value}>{value}</option>)}</select></Field></>}</Popover></div>
      <div className="save"><Button kind="primary" label="시계열 만들기" icon={<Play size={16} />} blocked={busy ? BUSY : !found.ready ? '위에 적힌 문제를 먼저 고치세요.' : half ? '기준 행과 열은 함께 적으세요.' : null} onClick={() => void process('engine.hyp3.run', { inputDirectory: folder, fingerprint: found.fingerprint, referencePixel: cell.row !== null && cell.column !== null ? { row: cell.row, column: cell.column } : null, referenceDate: date || null }, fileName(folder))} /></div></>
      : <Checking busy={check.busy} again={check.error && (() => inspect(folder))} />}</Swap>
  </>
}

type Area = Record<'west' | 'south' | 'east' | 'north', number | null>
const NOWHERE: Area = { west: null, south: null, east: null, north: null }
const within = ({ west, south, east, north, crossesAntimeridian }: GeoBounds): Area => crossesAntimeridian ? NOWHERE
  : { west: Math.ceil(west * 1e5) / 1e5, south: Math.ceil(south * 1e5) / 1e5, east: Math.floor(east * 1e5) / 1e5, north: Math.floor(north * 1e5) / 1e5 }
function Nisar({ kind, busy }: { kind: 'gunw' | 'sme2'; busy: boolean }) {
  const [files, setFiles] = useState<string[]>([]), [typed, setTyped] = useState<Area>(NOWHERE), [mode, setMode] = useState<'all' | 'map' | 'type'>('all'), bounds = useStudy((state) => state.example ? null : state.bounds), [dem, setDem] = useState<DemInspection | null>(null), [ellipsoid, setEllipsoid] = useState(false)
  const [fixes, setFixes] = useState({ ionosphere: false, troposphere: false, tides: false, demError: false }), [quality, setQuality] = useState(true), check = useInspect<NisarInspection>(), found = check.value
  const area = mode === 'type' ? typed : mode === 'map' && bounds ? within(bounds) : kind === 'gunw' && dem ? within(dem.raster.bounds) : NOWHERE
  const values = Object.values(area), whole = !values.includes(null), empty = values.every((value) => value === null), box = whole ? area as { west: number; south: number; east: number; north: number } : null, wrong = box && (box.south >= box.north || box.west >= box.east) ? '서쪽은 동쪽보다, 남쪽은 북쪽보다 작아야 합니다.' : null
  const blocked = busy ? BUSY : kind === 'gunw' ? !found?.timeSeriesReady ? '이 파일들은 날짜가 이어지지 않아 시계열로 만들 수 없습니다.' : !dem ? '표고 파일을 고르세요.' : !box ? '영역의 네 값을 적으세요.' : wrong ?? (!ellipsoid ? '표고가 타원체 높이인지 확인하세요.' : null) : !empty && !whole ? '영역은 네 값을 모두 적거나 비워 두세요.' : wrong
  const edge = (label: string, key: keyof typeof area) => <Field label={label}><NumberInput value={area[key]} min={-180} max={180} unit="°" onChange={(value) => setTyped({ ...typed, [key]: value })} /></Field>
  const inspect = (paths: string[]) => void check.run(() => call('engine.nisar.inspect', { files: paths }))
  const pick = async () => { const paths = await host('dialog.open', { title: 'NISAR 파일', filter: FILTERS.nisar, multiple: true }); if (paths?.length) { setFiles(paths); inspect(paths) } }
  const run = () => void (kind === 'gunw' ? process('engine.gunw.run', { files, fingerprint: found!.fingerprint, demFile: dem!.path, demSha256: dem!.sha256, area: box!, ellipsoidConfirmed: ellipsoid, ...fixes }, 'NISAR 변위') : process('engine.sme2.run', { files, fingerprint: found!.fingerprint, area: box, qualityOnly: quality }, 'NISAR 토양수분'))
  return <>
    <div className="pick"><span>NISAR 파일</span><Button label={`NISAR 파일 ${files.length ? `${files.length}개, 다시 고르기` : '고르기'}`} icon={<FolderOpen size={16} />} onClick={() => void pick()}>{files.length > 0 && `${files.length}개`}</Button></div>
    <Reveal>{check.error && <Trouble error={check.error} />}</Reveal>
    <Swap id={found ? 'found' : check.busy ? 'busy' : 'idle'}>{found ? <><dl className="facts"><div><dt>관측</dt><dd>{found.dates.length}일</dd></div><div><dt>크기</dt><dd>{count(found.height)}행 {count(found.width)}열</dd></div></dl>
      {kind === 'gunw' && <Dem onFound={(next) => { setDem(next); setEllipsoid(false) }} />}
      <Field label="영역"><select value={mode} onChange={(event) => { const next = event.target.value as typeof mode; if (next === 'type') setTyped(area); setMode(next) }}><option value="all">{kind === 'gunw' ? '표고가 있는 곳 전체' : '파일 전체'}</option>{bounds && !bounds.crossesAntimeridian && <option value="map">지금 지도의 영역</option>}<option value="type">직접 적기</option></select></Field>
      <Reveal>{mode === 'type' && <div className="pair">{edge('서쪽', 'west')}{edge('동쪽', 'east')}{edge('남쪽', 'south')}{edge('북쪽', 'north')}</div>}</Reveal>
      {kind === 'gunw' ? <><Check checked={ellipsoid} onChange={setEllipsoid}>표고가 해발고도가 아닌 WGS 84 타원체 높이입니다.</Check>
        <div className="lines"><Popover className="line" label="보정" trigger={<><span>보정</span><b>{Object.values(fixes).filter(Boolean).length || '없음'}</b></>}>{() => <>{([['ionosphere', '전리층'], ['troposphere', '대류권'], ['tides', '고체지구 조석'], ['demError', '표고 오차']] as const).map(([key, label]) => <Check key={key} checked={fixes[key]} onChange={(on) => setFixes({ ...fixes, [key]: on })}>{label}</Check>)}</>}</Popover></div></>
        : <Check checked={quality} onChange={setQuality}>검사를 통과한 값만 씁니다.</Check>}
      <div className="save"><Button kind="primary" label={kind === 'gunw' ? '시계열 만들기' : '토양수분 지도 만들기'} icon={<Play size={16} />} blocked={blocked} onClick={run} /></div></>
      : <Checking busy={check.busy} again={check.error && (() => inspect(files))} />}</Swap>
  </>
}

function Dem({ onFound }: { onFound?: (dem: DemInspection | null) => void }) {
  const [path, setPath] = useState(''), check = useInspect<DemInspection>(), found = check.value
  const inspect = () => void check.run(() => call('engine.dem.inspect', { path }))
  useEffect(() => { onFound?.(found) }, [found])
  useEffect(() => { if (!path) return; const timer = setTimeout(inspect, 200); return () => clearTimeout(timer) }, [path])
  return <section className="sub"><Field label="표고 GeoTIFF"><PathInput value={path} title="표고 GeoTIFF" filter={FILTERS.tiff} onChange={(next) => { setPath(next); check.clear() }} /></Field>
    <Reveal>{check.error && <Trouble error={check.error} />}</Reveal><Reveal>{found && <dl className="facts"><div><dt>크기</dt><dd>{count(found.raster.grid.height)}행 {count(found.raster.grid.width)}열</dd></div><div><dt>좌표계</dt><dd>EPSG {found.raster.grid.epsg}</dd></div><div><dt>단위</dt><dd>{found.raster.unit || '적혀 있지 않음'}</dd></div></dl>}</Reveal>
    {!found && <Checking busy={check.busy} again={check.error && inspect} />}</section>
}
