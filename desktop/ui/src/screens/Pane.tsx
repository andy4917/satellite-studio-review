import { Crosshair, Layers, Map as MapIcon, Minus, Mountain, PanelRightClose, PanelRightOpen, Plus, RotateCw, Scan, Table2, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { MapCanvas, type MapHandle } from '../map/MapCanvas'
import type { History, Hover, Labels, Opening, Snapshot } from '../map/renderer'
import { useProblem, type useScale } from '../map/scale'
import type { Phase } from '../map/hold'
import type { GridSource } from '../map/source'
import type { Read } from '../map/whole'
import type { Fault } from '../map/surface'
import { earthOf, whereIs } from '../map/earth'
import type { AnyGrid } from '../map/grid'
import type { Reading } from '../map/ground'
import type { Cell, LayerName, Overlay, Picking } from '../state/study'
import { layGround, updateSettings, useApp } from '../state/app'
import { cannotRaise, leave, lower, raise, useTerrain } from '../state/terrain'
import { readThumb } from '../state/thumbs'
import { cx, useLate, useLayout, useSize } from '../ui/env'
import { spot, unfolding } from '../ui/flight'
import { Button, Fade, Trouble } from '../ui/kit'
import { arriving, morph } from '../ui/morph'
import { EDGE, insetsOf } from '../ui/room'
import { Tide } from '../ui/Tide'
import { Cells } from './Cells'
import { AskGround, Foot, useGround } from './Ground'
import { AskHeights, Orbit, useEmphasis } from './Relief'

export function Pane({ id, grid, aspect, source, reading, phase, renewing = true, basis, layer, scaling, selected, pins, reference, overlay, labels, history, picking, name, title, marks, side: parts, bottom, rise = 0, describe, onSelect, onMove, onHover, onEscape, onUnpick, problem, remedy, unreal, onRetry, onWhole }: {
  id: string; grid: AnyGrid; aspect: number; source: GridSource | null; reading: { source: GridSource | null } & Read; phase: Phase; renewing?: boolean; basis: string; layer: LayerName; scaling: ReturnType<typeof useScale>
  selected: Cell | null; pins?: Cell[]; reference: { cell: Cell; changed: boolean } | null; overlay?: Overlay; labels?: Labels; history?: History | null; picking?: Picking | null; name: string; title?: ReactNode; marks?: ReactNode; side: ReactNode; bottom?: (still: boolean) => ReactNode; rise?: number; describe: string
  onSelect: (cell: Cell, additive: boolean) => void; onMove?: (cell: Cell) => void; onHover: (hover: Hover | null) => void; onEscape: () => void; onUnpick?: () => void; problem?: { code: string; message: string } | null; remedy?: { label: string; run: () => void } | null; unreal?: boolean; onRetry: () => void
  onWhole: (made: Snapshot) => void
}) {
  const map = useRef<MapHandle>(null), fresh = useRef(!arriving()).current, layout = useLayout(), { merged } = layout, [side, card] = useSize<HTMLDivElement>(), opening = useRef(unfolding(id)).current
  const placeholder = useRef(opening && { image: opening.image, relief: !!readThumb(id)?.relief, shape: readThumb(id)?.shape ?? 1 }).current
  const [fault, setFault] = useState<Fault | null>(null), trouble = useProblem(reading.source), wrong = fault ? { code: fault, message: '' } : problem ?? trouble
  const { land, busy: surveying, ask } = useTerrain(), times = useEmphasis(), needle = useRef<HTMLSpanElement>(null), flat = cannotRaise(grid), standing = !!land || surveying
  useLayoutEffect(() => {
    if (!flat && useApp.getState().settings.terrain.raised[id]) void raise(id, grid)
    return leave
  }, [id, JSON.stringify(grid)])
  const earth = useMemo(() => unreal ? null : earthOf(grid), [JSON.stringify(grid), unreal]), ground = useGround(), [asking, setAsking] = useState(ground === null), [laid, setLaid] = useState<Reading | null>(null), here = useRef<HTMLSpanElement>(null)
  const below = merged && card.height > 0 && card.height < 280 ? card.height + 8 : 0
  const insets = useMemo(() => { const own = insetsOf(layout.side, rise, merged); return below ? [own, { ...own, top: below, right: EDGE }] : [own] }, [layout.side, below, rise, merged])
  const widen = () => morph(() => { updateSettings({ merged: !merged }); if (document.activeElement === document.body) map.current?.focus() }), toggle = useRef(widen)
  toggle.current = widen
  useEffect(() => {
    const key = (event: KeyboardEvent) => { if (event.key === 'F9' && !event.repeat && !document.querySelector('dialog[open]')) { event.preventDefault(); toggle.current() } }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  }, [])
  const [k, setK] = useState(0), [table, setTable] = useState(false)
  const tabulate = () => morph(() => { if (table) map.current!.follow(); else if (picking) onUnpick?.(); setTable(!table) })
  const opened = useRef(false)
  if (phase === 'failed' || phase === 'whole' && !surveying) opened.current = true
  const late = useLate(opened.current && (phase === 'next' || phase === 'first'), 160), wait = !opened.current ? 'first' : late ? 'next' : undefined, { read, total } = reading, [room, setRoom] = useState<Opening | null>(null)
  useEffect(() => { if (wait) setRoom((now) => { const next = map.current!.room(); return now && (['x', 'y', 'width', 'height'] as const).every((side) => Math.abs(now[side] - next[side]) < 0.5) ? now : next }) })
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
    if (phase !== 'whole' || layer !== 'value' || surveying) return
    const timer = setTimeout(() => { const made = map.current?.snapshot(PICTURE); if (made) onWhole(made) }, 500)
    return () => clearTimeout(timer)
  }, [phase, source, layer, scaling.scale.limit, land, surveying, times])
  return (
    <main className={cx('pane study', fresh && 'fresh', merged && 'merged', rise > 60 && 'charted')} aria-busy={!!wait || phase === 'next' || phase === 'first'} data-wait={wait} style={{ '--side': `${layout.side}px`, '--rise': `${rise}px`, '--floor': `${rise ? rise + 24 : 12}px` } as CSSProperties}>
      <MapCanvas ref={map} source={opened.current ? source : null} basis={basis} rows={grid.height} columns={grid.width} aspect={aspect} layer={layer} scale={scaling.scale} selected={picking && cursor || selected} pins={pins} reference={reference} insets={insets} placeholder={placeholder} opening={opening?.rect ?? null} land={land} times={times} earth={earth} ground={!!ground}
        overlay={overlay} labels={labels} history={history} faded={!!wait || phase === 'failed'} bare={!source || wait === 'first'} covered={table} mode={picking?.mode ?? 'pan'} label={`${describe}, ${grid.height}행 ${grid.width}열`}
        describe={`방향키로 칸을 옮기고 Shift와 함께 누르면 10칸씩 옮깁니다. 더하기와 빼기로 확대하고 0으로 전체를 봅니다.${land ? ' 대괄호로 돌립니다.' : ''}`}
        onSelect={wait === 'first' ? NOTHING : picking ? (cell) => picking.pick(cell) : onSelect} onMove={wait === 'first' ? NOTHING : picking ? setCursor : onMove} onBox={(box) => picking?.pick(box, box)} onHover={(hover) => { if (here.current && earth) here.current.textContent = hover ? whereIs(grid, earth, hover.cell.row, hover.cell.column) : ''; onHover(hover) }} onView={({ scale }) => setK(scale)} onTurn={(turn) => { if (needle.current) needle.current.style.rotate = `${turn}rad` }} onFault={setFault} onGround={setLaid} onEscape={picking ? onUnpick : onEscape} />
      {table && <Cells source={source} layer={layer} grid={grid} selected={selected} onSelect={(cell) => picking?.mode === 'cell' ? picking.pick(cell) : onSelect(cell, false)} />}
      <header className="name">{title ?? <h1>{name}</h1>}{marks}
        <Fade className="busy" role="status">{wait && <>{wait === 'first' || !renewing ? '지도를 읽고 있습니다' : '새 조건을 적용하고 있습니다'}<progress max={total > 1 && read ? total : undefined} value={total > 1 && read ? read : undefined} /></>}</Fade></header>
      <Fade className="tides">{wait && room && <Tide plain={wait === 'next' && !!source || !!placeholder} style={{ left: room.x, top: room.y, width: room.width, height: room.height }} />}</Fade>
      <Fade className="picking-bar" role="status">{picking && <><Crosshair size={16} aria-hidden />{picking.prompt}<Button label="멈추기" icon={<X size={16} />} onClick={onUnpick!} /></>}</Fade>
      <Fade className="on-map card">{wrong && <div><Trouble error={wrong}>{fault ? !table && <Button label="표로 보기" icon={<Table2 size={16} />} onClick={tabulate} /> : remedy ? <Button label={remedy.label} icon={<RotateCw size={16} />} onClick={remedy.run} /> : <Button label="다시 읽기" icon={<RotateCw size={16} />} onClick={() => { onRetry(); reading.source?.retry() }} />}</Trouble></div>}</Fade>
      <div className="merge"><Button kind="quiet" label={merged ? '원래 크기로 보기 (F9)' : '넓게 보기 (F9)'} icon={merged ? <PanelRightOpen size={18} /> : <PanelRightClose size={18} />} onClick={widen} /></div>
      <div className="side" inert={!!picking || wait === 'first'}><div ref={side}>{parts}</div></div>
      {bottom?.(wait === 'first')}
      <AskHeights id={id} grid={grid} />
      <AskGround open={asking && wait !== 'first' && phase !== 'failed' && !!earth && !selected && !table && !picking && !ask} onClose={() => { setAsking(false); map.current!.focus() }} />
      <div className="deck" inert={wait === 'first'}><div className="tools"><div className="zoom" role="group" aria-label="보기">
        {!table && <><Button kind="quiet" label={ground ? '배경 지도 끄기' : '배경 지도 켜기'} pressed={!!ground && !!earth} busy={laid === 'reading'} blocked={fault ? '지도를 그릴 수 없습니다.' : unreal ? '가상 예제라 실제 위치가 없습니다.' : earth ? null : '배경 지도를 지원하지 않는 좌표계입니다.'} icon={<Layers size={16} />} onClick={() => { if (ground === null) setAsking(true); else void layGround(!ground) }} />
        <Orbit id={id} grid={grid} map={map} needle={needle} />
        <Button kind="quiet" label={standing ? '평면으로 보기' : '입체로 보기'} pressed={standing} busy={surveying} blocked={standing ? null : fault ? '지도를 그릴 수 없습니다.' : flat} icon={<Mountain size={16} />} onClick={() => { if (standing || ask) lower(id); else void raise(id, grid) }} /></>}
        <Button kind="quiet" label={table ? '지도로 보기' : '표로 보기'} icon={table ? <MapIcon size={16} /> : <Table2 size={16} />} onClick={tabulate} /></div>
        {!table && <div className="zoom" role="group" aria-label="확대와 축소"><Button kind="quiet" label="축소" icon={<Minus size={16} />} onClick={() => map.current!.zoom(1 / 1.6)} />
        <Button kind="quiet" label="확대" icon={<Plus size={16} />} onClick={() => map.current!.zoom(1.6)} />
        <Button kind="quiet" label="화면에 맞추기" icon={<Scan size={16} />} onClick={() => map.current!.fit()} /></div>}
      </div>{!table && <Foot grid={grid} k={k} reading={laid} here={here} map={map} />}</div>
    </main>
  )
}

const PICTURE = 1400, NOTHING = () => {}
