import { Check as Tick, FilterX, Undo2, X } from 'lucide-react'
import { useEffect, useMemo, useRef, useState } from 'react'
import { asError, call, isAbort, type EngineError } from '../engine/client'
import type { VelocityReport } from '../engine/contract'
import { component, direction, explain, fileName, num, place, signed, VELOCITY_ORDER, VELOCITY_STATES } from '../engine/text'
import { aspectOf, centre } from '../map/grid'
import type { Hover } from '../map/renderer'
import { useMissing, useProblem, useScale } from '../map/scale'
import { velocitySource, type GridSource, type VelocityRequest } from '../map/source'
import { FILTERS, useOpen } from '../state/open'
import type { Cell, LayerName } from '../state/study'
import { keepThumb, readThumb } from '../state/thumbs'
import { cx, useLayout } from '../ui/env'
import { morph } from '../ui/morph'
import { Button, Card, Fade, Field, NumberInput, PathInput, Popover, Reveal, Said, Trouble } from '../ui/kit'
import { Pane } from './Pane'
import { Missing, Overview, Scale } from './Scale'

const same = (a: VelocityRequest, b: VelocityRequest) => a.path === b.path && (a.maskPath ?? null) === (b.maskPath ?? null) && (a.coherencePath ?? null) === (b.coherencePath ?? null) && (a.coherencePath ? a.coherenceThreshold === b.coherenceThreshold : true)
const conditionOf = (input: VelocityRequest) => [input.maskPath && '마스크 적용', input.coherencePath && `일관성 ${num(input.coherenceThreshold!, 2)} 이상`].filter(Boolean).join(', ') || '없음'

export function Velocity() {
  const opened = useOpen((state) => state.velocity)
  return opened && <Sheet key={opened.path} path={opened.path} first={opened.report} />
}

function Sheet({ path, first }: { path: string; first: VelocityReport }) {
  const [read, setRead] = useState<{ input: VelocityRequest; report: VelocityReport }>({ input: { path }, report: first })
  const [wanted, setWanted] = useState<VelocityRequest>({ path, coherenceThreshold: 0.7 })
  const [busy, setBusy] = useState(false)
  // 실패는 시도한 조건과 함께 기억한다. 입력이 그 조건과 달라지면 더는 지금 입력에 대한 말이 아니다.
  const [failed, setFailed] = useState<{ input: VelocityRequest; error: EngineError } | null>(null)
  const [source, setSource] = useState<GridSource | null>(null)
  const cell = useOpen((state) => state.cell), setCell = (next: Cell | null) => { const turn = () => useOpen.setState({ cell: next }); if (cell && next) turn(); else morph(turn) }
  const [hover, setHover] = useState<Hover | null>(null)
  const [layer, setLayer] = useState<LayerName>('value')
  const abort = useRef<AbortController | null>(null)
  const { merged } = useLayout(), { report } = read, { grid } = report, names = component(report.component), key = `file:${path}`
  useEffect(() => { const made = velocitySource(read.input, read.report); setSource(made); return () => made.close() }, [read])
  useEffect(() => () => abort.current?.abort(), [])
  const active = source?.layers.includes(layer) ? layer : 'value', kept = useRef(readThumb(key)).current, scaling = useScale(source, active, 0, { unit: 'mm/year', limit: kept?.limit ?? 0 }), missing = useMissing(source), changed = useProblem(source)?.code === 'source_changed'
  /** 요약부터 다시 읽는다. 새 요약이 올 때까지 앞의 지도가 그대로 남는다. */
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
    <Pane id={key} grid={grid} aspect={aspect} source={source} behind={busy} layer={active} scaling={scaling} selected={cell} reference={reference} name={fileName(path)} describe="연간 속도 지도"
      onSelect={setCell} onHover={setHover} onEscape={() => setCell(null)} problem={failed && same(failed.input, read.input) ? failed.error : changed ? { code: 'file_changed', message: '' } : null} onRetry={() => { if (failed || changed) void summarise(read.input) }}
      onWhole={(src) => { if (same(read.input, { path })) keepThumb(key, { src, shape: grid.height * aspect / grid.width, name: fileName(path), measure: 'velocity', component: report.component, start: report.start, end: report.end, example: false, coarse: grid.width < 200, limit: scaling.scale.limit, missing: missing! }) }}
      side={<>
        <Card className="controls" label="조절">
          <h2>연간 속도</h2>
          <Scale source={source} layer={active} onLayer={(next) => morph(() => setLayer(next))} scaling={scaling} names={names} hover={hover} selected={cell} />
          <div className="lines">
            {!merged && <Missing source={source} layer={active} onLayer={(next) => morph(() => setLayer(next))} before={same(read.input, { path }) ? kept?.missing : undefined} />}
            <Popover wide className="line" label="품질 조건" trigger={<><span>품질 조건</span><b>{conditionOf(read.input)}</b></>}>{() => <>
              <Field label="마스크 파일" error={onMask ? describe(refused) : null}><PathInput value={wanted.maskPath ?? ''} onChange={(next) => setWanted({ ...wanted, maskPath: next })} title="마스크" filter={FILTERS.raster} /></Field>
              <Field label="일관성 파일" error={onCoherence ? describe(refused) : null}><PathInput value={wanted.coherencePath ?? ''} onChange={(next) => setWanted({ ...wanted, coherencePath: next })} title="일관성 파일" filter={FILTERS.raster} /></Field>
              <Reveal>{wanted.coherencePath && <Field label="이 값보다 낮은 칸 빼기"><NumberInput value={wanted.coherenceThreshold ?? null} min={0} max={1} onChange={(coherenceThreshold) => setWanted({ ...wanted, coherenceThreshold })} /></Field>}</Reveal>
              <Reveal>{refused && !onMask && !onCoherence && <Trouble error={refused} />}</Reveal>
              <Reveal>{refused && <p className="note">지도는 바뀌지 않았습니다. 적용된 조건: {conditionOf(read.input)}</p>}</Reveal>
              <div className="save"><Fade>{refused ? <Button label="지도의 조건으로 되돌리기" icon={<Undo2 size={16} />} onClick={back} /> : applied && (read.input.maskPath || read.input.coherencePath) && <Button label="조건 모두 빼기" icon={<FilterX size={16} />} onClick={() => { setWanted({ path, coherenceThreshold: 0.7 }); void summarise({ path }) }} />}</Fade><Button kind="primary" label="적용하기" icon={<Tick size={16} />} busy={busy} blocked={busy ? '읽고 있습니다.' : applied ? '지도에 이미 적용된 조건입니다.' : asked.coherencePath && asked.coherenceThreshold === null ? '일관성 기준을 0에서 1 사이로 적으세요.' : null} onClick={() => void summarise(asked)} /></div>
            </>}</Popover>
            {!merged && <Popover className="line" label="파일 정보" trigger={<><span>기간</span><b>{report.start && report.end ? `${report.start} – ${report.end}` : '적혀 있지 않음'}</b></>}>{() => <dl className="facts">
              <div><dt>측정 방향</dt><dd>{names.name}, {names.positive}이 +</dd></div>
              <div><dt>기준점</dt><dd>{reference ? place(reference.cell) : '파일에 적혀 있지 않음'}</dd></div>
              <div><dt>원래 단위</dt><dd>{report.sourceUnit}</dd></div>
              <div><dt>평균</dt><dd>{report.mean === null ? '값 없음' : `${signed(report.mean, 2)} mm/년`}</dd></div>
              <div><dt>최소</dt><dd>{report.minimum === null ? '값 없음' : `${signed(report.minimum, 2)} mm/년`}</dd></div>
              <div><dt>최대</dt><dd>{report.maximum === null ? '값 없음' : `${signed(report.maximum, 2)} mm/년`}</dd></div>
            </dl>}</Popover>}
          </div>
        </Card>
        <Card className="summary" shows={cell ? place(cell) : ''} label={cell ? '고른 칸' : '요약'}>{cell && source ? <Reading cell={cell} at={centre(grid, cell.row, cell.column)} source={source} name={report.component} onClose={() => setCell(null)} /> : <Overview source={source} names={names} invite="칸을 누르면 속도를 읽습니다." onSelect={setCell} />}</Card>
      </>} />
  )
}
const describe = (error: EngineError) => error.code.endsWith('_grid') ? '속도 지도와 격자가 다릅니다.' : explain(error).detail

function Reading({ cell, at, source, name, onClose }: { cell: Cell; at: string | null; source: GridSource; name: string; onClose: () => void }) {
  const { row, column } = cell, value = source.at('value', row, column), status = source.at('status', row, column), std = source.at('std', row, column), coherence = source.at('coherence', row, column)
  return <>
    <header><h2>{place(cell)}{at && <small>{at}</small>}</h2><Button kind="quiet" label="고른 칸 닫기" icon={<X size={16} />} onClick={onClose} /></header>
    <Said>{(value !== null || status !== null) && [place(cell), value === null ? VELOCITY_STATES[VELOCITY_ORDER[status!]!].detail : `${signed(value, 1)} mm/년`, value !== null && direction(name, 'velocity', value)]}</Said>
    <div className="reading">
      {value !== null ? <><p className={cx('big', value < 0 ? 'less' : value > 0 && 'more')}><strong>{signed(value, 1)}</strong><span>mm/년</span></p><p>{direction(name, 'velocity', value)}</p></>
        : status === null ? <p className="big void" aria-busy><strong>&nbsp;</strong></p> : <><p className="big void"><strong>값 없음</strong></p><p>{VELOCITY_STATES[VELOCITY_ORDER[status]!].detail}</p></>}
    </div>
    {(std !== null || coherence !== null) && <dl className="facts">{std !== null && <div><dt>표준편차</dt><dd>{num(std, 2)} mm/년</dd></div>}{coherence !== null && <div><dt>일관성</dt><dd>{num(coherence, 2)}</dd></div>}</dl>}
  </>
}
