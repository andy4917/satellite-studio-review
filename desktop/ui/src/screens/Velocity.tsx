import { Check as Tick, FilterX, Undo2, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { asError, call, isAbort, type EngineError } from '../engine/client'
import type { VelocityReport } from '../engine/contract'
import { component, direction, ends, explain, fileName, num, place, signed, VELOCITY_ORDER, VELOCITY_STATES } from '../engine/text'
import { earthOf, whereIs } from '../map/earth'
import { aspectOf } from '../map/grid'
import type { Hover } from '../map/renderer'
import { useProblem, useScale } from '../map/scale'
import { velocitySource, type GridSource, type VelocityRequest } from '../map/source'
import { useHeld, useRead } from '../map/whole'
import { FILTERS, useOpen } from '../state/open'
import type { Cell, LayerName } from '../state/study'
import { keepThumb, readThumb } from '../state/thumbs'
import { cx, useLayout } from '../ui/env'
import { morph } from '../ui/morph'
import { Button, Card, Fade, Field, NumberInput, PathInput, Popover, Reveal, Said, Trouble } from '../ui/kit'
import { Pane } from './Pane'
import { Height } from './Relief'
import { Missing, Overview, Scale } from './Scale'

const same = (a: VelocityRequest, b: VelocityRequest) => a.path === b.path && (a.maskPath ?? null) === (b.maskPath ?? null) && (a.coherencePath ?? null) === (b.coherencePath ?? null) && (a.coherencePath ? a.coherenceThreshold === b.coherenceThreshold : true)
const conditionOf = (input: VelocityRequest) => [input.maskPath && '마스크 적용', input.coherencePath && `긴밀도 ${num(input.coherenceThreshold!, 2)} 이상`].filter(Boolean).join(', ') || '없음'

export function Velocity() {
  const opened = useOpen((state) => state.velocity)
  return opened && <Sheet key={opened.path} path={opened.path} first={opened.report} />
}

interface Read { input: VelocityRequest; report: VelocityReport }
interface Made extends Read { source: GridSource }

function Sheet({ path, first }: { path: string; first: VelocityReport }) {
  const [read, setRead] = useState<Read>({ input: { path }, report: first })
  const [wanted, setWanted] = useState<VelocityRequest>({ path, coherenceThreshold: 0.7 })
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState<{ input: VelocityRequest; error: EngineError } | null>(null)
  const [made, setMade] = useState<Made | null>(null)
  const cell = useOpen((state) => state.cell), setCell = (next: Cell | null) => { const turn = () => useOpen.setState({ cell: next }); if (cell && next) turn(); else morph(turn) }
  const [hover, setHover] = useState<Hover | null>(null)
  const [layer, setLayer] = useState<LayerName>('value')
  const abort = useRef<AbortController | null>(null)
  const { merged } = useLayout(), key = `file:${path}`, coming = made?.source ?? null, wantedLayer = coming?.layers.includes(layer) ? layer : 'value', reading = useRead(coming, wantedLayer)
  useEffect(() => { const source = velocitySource(read.input, read.report); setMade({ ...read, source }); return () => source.close() }, [read])
  const next = useMemo(() => made && { ...made, layer: wantedLayer }, [made, wantedLayer]), { shown, phase } = useHeld(next, reading.whole, (shown) => !busy && shown.report === read.report && shown.layer === wantedLayer, !!coming?.error)
  const { report, input } = shown ?? read, { grid } = report, names = component(report.component), source = phase === 'failed' ? null : shown?.source ?? null
  useEffect(() => () => abort.current?.abort(), [])
  const active = shown?.layer ?? wantedLayer, kept = useRef(readThumb(key)).current, scaling = useScale(shown?.source ?? null, active, 0, { unit: 'mm/year', limit: kept?.limit ?? 0 }), changed = useProblem(coming)?.code === 'source_changed'
  const summarise = async (input: VelocityRequest) => {
    abort.current?.abort()
    const { signal } = abort.current = new AbortController()
    setBusy(true); setFailed(null)
    try { setRead({ input, report: await call('raster.velocity', { ...input }, { signal }) }) }
    catch (reason) { if (!isAbort(reason)) setFailed({ input, error: asError(reason) }) } finally { if (!signal.aborted) setBusy(false) }
  }
  const asked: VelocityRequest = { path, maskPath: wanted.maskPath || null, coherencePath: wanted.coherencePath || null, coherenceThreshold: wanted.coherencePath ? wanted.coherenceThreshold ?? null : null }
  const applied = same(asked, read.input), refused = failed && same(failed.input, asked) && !applied ? failed.error : null
  const onMask = refused && (refused.code === 'raster_mask_grid' || /^Mask /.test(refused.message)), onCoherence = refused && (refused.code === 'raster_coherence_grid' || /^Coherence /.test(refused.message))
  const aspect = aspectOf(grid)
  const declared = report.declaredReference
  const reference = useMemo(() => declared?.row != null && declared.column != null && declared.row < grid.height && declared.column < grid.width ? { cell: { row: declared.row, column: declared.column }, changed: false } : null, [report])
  const back = () => setWanted({ path, maskPath: read.input.maskPath, coherencePath: read.input.coherencePath, coherenceThreshold: read.input.coherenceThreshold ?? 0.7 })
  return (
    <Pane id={key} grid={grid} aspect={aspect} source={shown?.source ?? null} reading={{ source: coming, ...reading }} phase={phase} renewing={shown?.report !== read.report || busy} basis={JSON.stringify(input)} layer={active} scaling={scaling} selected={cell} reference={reference} name={fileName(path)} describe="연평균 속도 지도"
      onSelect={setCell} onHover={setHover} onEscape={() => setCell(null)} problem={failed && same(failed.input, read.input) ? failed.error : changed ? { code: 'file_changed', message: '' } : null} onRetry={() => { if (failed || changed) void summarise(read.input) }}
      onWhole={(made) => { if (same(input, { path })) keepThumb(key, { ...made, name: fileName(path), measure: 'velocity', component: report.component, start: report.start, end: report.end, example: false, coarse: grid.width < 200, limit: scaling.scale.limit }) }}
      side={<>
        <Card className="controls" label="조절">
          <h2>연평균 속도</h2>
          <Scale cells={grid.height * grid.width} source={source} layer={active} onLayer={(next) => morph(() => setLayer(next))} scaling={scaling} names={ends(report.component)} hover={hover} selected={cell} />
          <div className="lines">
            {!merged && <Missing failed={phase === 'failed'} source={source} layer={active} onLayer={(next) => morph(() => setLayer(next))} />}
            <Popover wide className="line" label="조건" trigger={<><span>조건</span><b>{conditionOf(input)}</b></>}>{() => <>
              <Field label="마스크 파일" error={onMask ? describe(refused) : null}><PathInput value={wanted.maskPath ?? ''} onChange={(next) => setWanted({ ...wanted, maskPath: next })} title="마스크" filter={FILTERS.raster} /></Field>
              <Field label="긴밀도 파일" error={onCoherence ? describe(refused) : null}><PathInput value={wanted.coherencePath ?? ''} onChange={(next) => setWanted({ ...wanted, coherencePath: next })} title="긴밀도 파일" filter={FILTERS.raster} /></Field>
              <Reveal>{wanted.coherencePath && <Field label="최소 긴밀도"><NumberInput value={wanted.coherenceThreshold ?? null} min={0} max={1} onChange={(coherenceThreshold) => setWanted({ ...wanted, coherenceThreshold })} /></Field>}</Reveal>
              <Reveal>{refused && !onMask && !onCoherence && <Trouble error={refused} />}</Reveal>
              <Reveal>{refused && <p className="note">적용된 조건: {conditionOf(read.input)}</p>}</Reveal>
              <div className="save"><Fade>{refused ? <Button label="되돌리기" icon={<Undo2 size={16} />} onClick={back} /> : applied && (read.input.maskPath || read.input.coherencePath) && <Button label="조건 모두 지우기" icon={<FilterX size={16} />} onClick={() => { setWanted({ path, coherenceThreshold: 0.7 }); void summarise({ path }) }} />}</Fade><Button kind="primary" label="적용하기" icon={<Tick size={16} />} busy={busy} blocked={busy ? '읽고 있습니다.' : applied ? '이미 적용한 조건입니다.' : asked.coherencePath && asked.coherenceThreshold === null ? '긴밀도 기준을 0에서 1 사이로 입력하세요.' : null} onClick={() => void summarise(asked)} /></div>
            </>}</Popover>
            {!merged && <Popover className="line" label="파일 정보" trigger={<><span>기간</span><b>{report.start && report.end ? `${report.start} – ${report.end}` : '정보 없음'}</b></>}>{() => <dl className="facts">
              <div><dt>측정 방향</dt><dd>{names.name}, {names.positive}이 +</dd></div>
              <div><dt>기준점</dt><dd>{reference ? place(reference.cell) : '정보 없음'}</dd></div>
              <div><dt>원래 단위</dt><dd>{report.sourceUnit}</dd></div>
              <div><dt>전체 칸 평균</dt><dd>{report.mean === null ? '값 없음' : `${signed(report.mean, 2)} mm/년`}</dd></div>
              <div><dt>최소</dt><dd>{report.minimum === null ? '값 없음' : `${signed(report.minimum, 2)} mm/년`}</dd></div>
              <div><dt>최대</dt><dd>{report.maximum === null ? '값 없음' : `${signed(report.maximum, 2)} mm/년`}</dd></div>
            </dl>}</Popover>}
          </div>
        </Card>
        <Card className="summary" shows={cell ? place(cell) : ''} label={cell ? '고른 칸' : '요약'}>{cell ? <Reading cell={cell} at={whereIs(grid, earthOf(grid), cell.row, cell.column)} source={source} name={report.component} onClose={() => setCell(null)} /> : <Overview source={source} unit="mm/year" waits={phase !== 'failed'} names={ends(report.component)} onSelect={setCell} />}</Card>
      </>} />
  )
}
const describe = (error: EngineError) => error.code.endsWith('_grid') ? '속도 지도와 격자가 다릅니다.' : explain(error).detail

function Reading({ cell, at, source, name, onClose }: { cell: Cell; at: string | null; source: GridSource | null; name: string; onClose: () => void }) {
  const { row, column } = cell, [value = null, status = null, std = null, coherence = null] = (['value', 'status', 'std', 'coherence'] as const).map((name) => source?.at(name, row, column))
  return <>
    <header><h2>{place(cell)}{at && <small>{at}</small>}<Height cell={cell} /></h2><Button kind="quiet" label="고른 칸 닫기" icon={<X size={16} />} onClick={onClose} /></header>
    <Said>{(value !== null || status !== null) && [place(cell), value === null ? VELOCITY_STATES[VELOCITY_ORDER[status!]!].detail : `${signed(value, 1)} mm/년`, value !== null && direction(name, 'velocity', value)]}</Said>
    <div className="reading">
      {value !== null ? <><p className={cx('big', value < 0 ? 'less' : value > 0 && 'more')}><strong>{signed(value, 1)}</strong><span>mm/년</span></p><p>{direction(name, 'velocity', value)}</p></>
        : status === null ? <p className="big"><strong /></p> : <><p className="big void"><strong>값 없음</strong></p><p>{VELOCITY_STATES[VELOCITY_ORDER[status]!].detail}</p></>}
    </div>
    {(std !== null || coherence !== null) && <dl className="facts">{std !== null && <div><dt>표준편차</dt><dd>{num(std, 2)} mm/년</dd></div>}{coherence !== null && <div><dt>긴밀도</dt><dd>{num(coherence, 2)}</dd></div>}</dl>}
  </>
}
