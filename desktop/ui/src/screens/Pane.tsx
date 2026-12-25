import { Crosshair, Map as MapIcon, Minus, Mountain, PanelRightClose, PanelRightOpen, Plus, RotateCw, Scan, Table2, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { MapCanvas, type MapHandle } from '../map/MapCanvas'
import type { History, Hover, Labels, Snapshot } from '../map/renderer'
import { useProblem, type useScale } from '../map/scale'
import type { GridSource } from '../map/source'
import type { Fault } from '../map/surface'
import { distance, metresPerCell, type AnyGrid } from '../map/grid'
import type { Cell, LayerName, Overlay, Picking } from '../state/study'
import { updateSettings, useApp } from '../state/app'
import { cannotRaise, leave, lower, raise, useTerrain } from '../state/terrain'
import { readThumb } from '../state/thumbs'
import { cx, useLate, useLayout, useSize } from '../ui/env'
import { spot, unfolding } from '../ui/flight'
import { Button, Fade, Trouble } from '../ui/kit'
import { arriving, morph } from '../ui/morph'
import { insetsOf } from '../ui/room'
import { Cells } from './Cells'
import { AskHeights, Orbit, useEmphasis } from './Relief'

export function Pane({ id, grid, aspect, source, same, behind, layer, scaling, selected, pins, reference, overlay, labels, history, picking, name, title, marks, side: parts, bottom, rise = 0, describe, onSelect, onMove, onHover, onEscape, onUnpick, problem, remedy, onRetry, onWhole }: {
  id: string; grid: AnyGrid; aspect: number; source: GridSource | null; same?: boolean; behind: boolean; layer: LayerName; scaling: ReturnType<typeof useScale>
  selected: Cell | null; pins?: Cell[]; reference: { cell: Cell; changed: boolean } | null; overlay?: Overlay; labels?: Labels; history?: History | null; picking?: Picking | null; name: string; title?: ReactNode; marks?: ReactNode; side: ReactNode; bottom?: ReactNode; rise?: number; describe: string
  onSelect: (cell: Cell, additive: boolean) => void; onMove?: (cell: Cell) => void; onHover: (hover: Hover | null) => void; onEscape: () => void; onUnpick?: () => void; problem?: { code: string; message: string } | null; remedy?: { label: string; run: () => void } | null; onRetry: () => void
  onWhole: (made: Snapshot) => void
}) {
  const map = useRef<MapHandle>(null), fresh = useRef(!arriving()).current, layout = useLayout(), { merged } = layout, [side, card] = useSize<HTMLDivElement>(), opening = useRef(unfolding(id)).current
  const placeholder = useRef(opening && { image: opening.image, relief: !!readThumb(id)?.relief, shape: readThumb(id)?.shape ?? 1 }).current
  const [fault, setFault] = useState<Fault | null>(null), trouble = useProblem(source), wrong = fault ? { code: fault, message: '' } : problem ?? trouble
  const { land, busy: surveying, ask } = useTerrain(), times = useEmphasis(), needle = useRef<HTMLSpanElement>(null), flat = cannotRaise(grid), standing = !!land || surveying
  useLayoutEffect(() => {
    if (!flat && useApp.getState().settings.terrain.raised[id]) void raise(id, grid)
    return leave
  }, [id, JSON.stringify(grid)])
  const below = merged && card.height > 0 && card.height < 280 ? card.height + 8 : 0
  const insets = useMemo(() => { const own = insetsOf(layout.side, rise); return below ? [own, { ...own, top: below, right: 28 }] : [own] }, [layout.side, below, rise])
  const widen = () => morph(() => { updateSettings({ merged: !merged }); if (document.activeElement === document.body) map.current?.focus() }), toggle = useRef(widen)
  toggle.current = widen
  useEffect(() => {
    const key = (event: KeyboardEvent) => { if (event.key === 'F9' && !event.repeat && !document.querySelector('dialog[open]')) { event.preventDefault(); toggle.current() } }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  }, [])
  const [k, setK] = useState(0), [table, setTable] = useState(false)
  const tabulate = () => morph(() => { if (table) map.current!.follow(); else if (picking) onUnpick?.(); setTable(!table) })
  const { read, total } = scaling.progress, waiting = !behind && (!source || source.count(layer) === 0)
  const reading = useLate(!wrong && !source?.error && (behind || waiting || read < total), 250)
  useEffect(() => { if (document.activeElement === document.body) map.current!.focus() }, [])
  const from = useRef<HTMLElement | null>(null)
  const [cursor, setCursor] = useState<Cell | null>(null)
  useLayoutEffect(() => {
    if (!picking) return
    setCursor(null)
    from.current = document.activeElement as HTMLElement | null
    if (!fault) setTable(false)
    queueMicrotask(() => map.current?.focus())
    return () => { const back = from.current; if (back?.isConnected && back !== document.body) requestAnimationFrame(() => back.focus()) }
  }, [!!picking])
  useEffect(() => { const look = spot.read = () => map.current!.place(); return () => { if (spot.read === look) spot.read = null } }, [])
  useEffect(() => {
    if (!scaling.whole || layer !== 'value' || behind || surveying) return
    const timer = setTimeout(() => { const made = map.current?.snapshot(PICTURE); if (made) onWhole(made) }, 500)
    return () => clearTimeout(timer)
  }, [scaling.whole, source, layer, behind, scaling.scale.limit, land, surveying, times])
  return (
    <main className={cx('pane study', fresh && 'fresh', merged && 'merged', rise > 60 && 'charted')} aria-busy={waiting} style={{ '--side': `${layout.side}px`, '--rise': `${rise}px`, '--floor': `${rise ? rise + 24 : 12}px` } as CSSProperties}>
      <MapCanvas ref={map} source={source} same={same} rows={grid.height} columns={grid.width} aspect={aspect} layer={layer} scale={scaling.scale} selected={picking && cursor || selected} pins={pins} reference={reference} insets={insets} placeholder={placeholder} opening={opening?.rect ?? null} land={land} times={times} awaiting={surveying}
        overlay={overlay} labels={labels} history={history} faded={behind} covered={table} mode={picking?.mode ?? 'pan'} label={`${describe}, ${grid.height}행 ${grid.width}열`}
        describe={`방향키로 칸을 옮기고 Shift와 함께 누르면 10칸씩 옮깁니다. 더하기와 빼기로 확대하고 0으로 전체를 봅니다.${land ? ' 대괄호로 돌립니다.' : ''}`}
        onSelect={picking ? (cell) => picking.pick(cell) : onSelect} onMove={picking ? setCursor : onMove} onBox={(box) => picking?.pick(box, box)} onHover={onHover} onView={({ scale }) => setK(scale)} onTurn={(turn) => { if (needle.current) needle.current.style.rotate = `${turn}rad` }} onFault={setFault} onEscape={picking ? onUnpick : onEscape} />
      {table && <Cells source={source} layer={layer} grid={grid} selected={selected} onSelect={(cell) => picking?.mode === 'cell' ? picking.pick(cell) : onSelect(cell, false)} />}
      <header className="name">{title ?? <h1>{name}</h1>}{marks}
        <Fade className="busy" role="status">{reading && <>{waiting ? '지도를 읽고 있습니다' : behind ? '새 조건으로 읽고 있습니다' : '읽고 있습니다'}<progress max={total > 1 && !waiting ? total : undefined} value={total > 1 && !waiting ? read : undefined} /></>}</Fade></header>
      {!table && <Ruler grid={grid} k={k} />}
      <Fade className="picking-bar" role="status">{picking && <><Crosshair size={16} aria-hidden />{picking.prompt}<Button label="그만두기" icon={<X size={16} />} onClick={onUnpick!} /></>}</Fade>
      <Fade className="on-map card">{wrong && <div><Trouble error={wrong}>{fault ? !table && <Button label="표로 보기" icon={<Table2 size={16} />} onClick={tabulate} /> : remedy ? <Button label={remedy.label} icon={<RotateCw size={16} />} onClick={remedy.run} /> : <Button label="다시 읽기" icon={<RotateCw size={16} />} onClick={() => { onRetry(); source?.retry() }} />}</Trouble></div>}</Fade>
      <div className="merge"><Button kind="quiet" label={merged ? '오른쪽 펼치기 (F9)' : '넓게 보기 (F9)'} icon={merged ? <PanelRightOpen size={18} /> : <PanelRightClose size={18} />} onClick={widen} /></div>
      <div className="side" inert={!!picking}><div ref={side}>{parts}</div></div>
      {bottom}
      <AskHeights id={id} grid={grid} />
      <div className="zoom" role="group" aria-label="보기">
        {!table && <><Orbit id={id} grid={grid} map={map} needle={needle} />
        <Button kind="quiet" label={standing ? '평면으로 보기' : '입체로 보기'} pressed={standing} busy={surveying} blocked={standing ? null : fault ? '지도를 그릴 수 없습니다.' : flat} icon={<Mountain size={16} />} onClick={() => { if (standing || ask) lower(id); else void raise(id, grid) }} /></>}
        <Button kind="quiet" label={table ? '지도로 보기' : '표로 보기'} icon={table ? <MapIcon size={16} /> : <Table2 size={16} />} onClick={tabulate} />
        {!table && <><Button kind="quiet" label="작게" icon={<Minus size={16} />} onClick={() => map.current!.zoom(1 / 1.6)} />
        <Button kind="quiet" label="크게" icon={<Plus size={16} />} onClick={() => map.current!.zoom(1.6)} />
        <Button kind="quiet" label="화면에 맞추기" icon={<Scan size={16} />} onClick={() => map.current!.fit()} /></>}
      </div>
    </main>
  )
}

const PICTURE = 900
const steps = [1, 2, 5]
function Ruler({ grid, k }: { grid: AnyGrid; k: number }) {
  const metres = metresPerCell(grid)
  if (!metres || !k) return null
  const most = 130 / k * metres, power = 10 ** Math.floor(Math.log10(most)), length = steps.map((step) => step * power).filter((value) => value <= most).at(-1)!
  return <div className="ruler" role="img" aria-label={`축척 ${distance(length)}`}><i style={{ width: length / metres * k }} /><span>{distance(length)}</span></div>
}
