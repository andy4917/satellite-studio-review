import { useMemo, useRef, useState } from 'react'
import { Map as MapIcon, MoveHorizontal, SlidersHorizontal, WandSparkles } from 'lucide-react'
import { count, num, place, signed, SUPPORT_ORDER, SUPPORTS, unit as unitName, VELOCITY_ORDER, VELOCITY_STATES } from '../engine/text'
import { colour, gradient } from '../map/colour'
import { CATEGORIES, layerName } from '../map/layers'
import type { Hover } from '../map/renderer'
import { useCounts, useMissing, type useScale } from '../map/scale'
import type { GridSource } from '../map/source'
import { useApp } from '../state/app'
import type { Cell, LayerName } from '../state/study'
import { cx, useScheme } from '../ui/env'
import { Button, Choices, Fade, Field, NumberInput, Popover, Thumb } from '../ui/kit'
import { Readout } from './DatePlot'

const digits = (limit: number) => limit >= 10 ? 0 : limit >= 1 ? 1 : 2
const hang = (at: number, side: number, share: number) => at < 5 ? 0 : at > 95 ? -100 : side && share < 0.16 ? side < 0 ? -100 : 0 : -50
const BINS = 48, ENOUGH = 400
export function Scale({ source, cells, layer, onLayer, scaling, names, hover, selected }: {
  source: GridSource | null; cells: number; layer: LayerName; onLayer: (layer: LayerName) => void; scaling: ReturnType<typeof useScale>; names: { less: string; more: string }; hover: Hover | null; selected: Cell | null
}) {
  const scheme = useScheme(), track = useRef<HTMLDivElement>(null), [held, setHeld] = useState<-1 | 1 | null>(null)
  const { scale, setFixed, beyond, enough, suggested } = scaling, known = scale.limit > 0, limit = scale.limit || 1, categories = CATEGORIES[layer], both = layer === 'value', fixedRange = layer === 'samples' || layer === 'coherence'
  const layers = source?.layers ?? ['value' as const], unit = categories ? '' : layer === 'rmse' ? 'mm' : layer === 'samples' ? '일' : layer === 'coherence' ? '' : unitName(scaling.unit)
  const counts = useCounts(source)
  const reach = useRef<Record<string, number>>({}), slot = `${layer}:${scaling.unit}`
  const wide = useMemo(() => source ? Math.min(source.peak(layer), source.magnitude(layer) * 3) : 0, [source, layer])
  if (!held) reach.current[slot] = fixedRange ? limit : Math.max(limit * 1.3, wide * 1.04)
  const far = reach.current[slot] ?? limit
  const bins = useMemo(() => {
    const plane = source?.planes[layer]
    if (!plane || !known || categories || plane.length < ENOUGH) return null
    return plane.histogram(BINS, far, both)
  }, [source, layer, far, both])
  const at = (value: number) => Math.max(0, Math.min(1, both ? (value / far + 1) / 2 : value / far)) * 100
  const chosen = selected ? source?.at(layer, selected.row, selected.column) ?? null : null, pointed = hover?.loaded ? hover.value : null
  const tidy = (value: number) => Number(Math.max(far / 100, Math.min(far, value)).toPrecision(2))
  const move = (clientX: number) => { const { left, width } = track.current!.getBoundingClientRect(), t = (clientX - left) / width; setFixed(tidy(Math.abs(both ? t * 2 - 1 : t) * far)) }
  const step = (side: -1 | 1) => (way: -1 | 1 | 'first' | 'last') => setFixed(tidy(way === 'first' || way === 'last' ? (way === 'last') === (side > 0) ? far : far / 100 : limit * (1 + 0.08 * way * side)))
  const tallest = Math.max(1, ...bins ?? [])
  return (
    <div className="scale">
      <div className="scale-head">
        <Popover label="지도에 표시할 값" trigger={layerName(layer, scaling.unit)}>{(close) => <Choices value={layer} options={layers.map((name) => ({ value: name, label: layerName(name, scaling.unit) }))} onChange={(next) => { onLayer(next); close() }} />}</Popover>
        <span className="grow" />{unit && <small>{unit}</small>}
        {!categories && !fixedRange && <Popover label="색 범위" tip="색 범위 입력" icon={<SlidersHorizontal size={16} />}>{(close) => <>
          <Field label={both ? '최댓값 (±)' : '최댓값'}><NumberInput value={limit} min={1e-6} unit={unit} onChange={(value) => { if (value) setFixed(value) }} /></Field>
          {suggested && <Button label={`현재 값에 맞추기 (${both ? '±' : ''}${num(suggested, digits(suggested))})`} icon={<WandSparkles size={16} />} onClick={() => { setFixed(suggested); close() }} />}</>}</Popover>}
      </div>
      {categories ? <ul className="keys">{categories.map(({ name, colours }, index) => (!counts || layer === 'network' || counts[index]! > 0) && <li key={name}><i style={{ background: `rgb(${colours[scheme].join(' ')})` }} />{name}{counts && layer !== 'network' && <b>{count(counts[index]!)}</b>}</li>)}</ul>
        : <div className={cx('ramp', !known && 'unknown')}>
          {!fixedRange && <div className="ways"><span>{both && names.less}</span><Fade>{beyond > 0 && <button type="button" data-tip="전체 범위로 넓히기" onClick={() => setFixed(enough)}>범위 밖 {count(beyond)}칸<MoveHorizontal size={14} aria-hidden /></button>}</Fade><span>{both && names.more}</span></div>}
          {cells >= ENOUGH && <div className="bins" aria-hidden data-tip="칸 수 분포 (제곱근 눈금)">{bins?.map((cells, index) => <i key={index} style={{ height: cells ? `max(1px, ${Math.sqrt(cells / tallest) * 100}%)` : 0, background: `color-mix(in srgb, rgb(${colour(((both ? (index + 0.5) / BINS * 2 - 1 : (index + 0.5) / BINS)) * far, { ...scale, limit, scheme }).map(Math.round).join(' ')}), var(--ink) 14%)` }} />)}</div>}
          <div ref={track} className="track" style={{ background: gradient({ ...scale, limit, scheme }, limit / far) }}>
            {pointed !== null && <i className="pointed" style={{ left: `${at(pointed)}%` }} />}
            {chosen !== null && <i className={cx('chosen', Math.abs(chosen) > limit && 'beyond')} data-value={chosen} style={{ left: `${at(chosen)}%` }} />}
            {!fixedRange && (both ? [-1, 1] as const : [1] as const).map((side) => <Thumb key={side} at={at(side * limit)} label={both ? `${side < 0 ? names.less : names.more} 색 범위` : '색 범위'} now={limit} min={0} max={far} text={`${num(side * limit, digits(limit))} ${unit}`} held={held === side} onHold={() => setHeld(side)} onMove={move} onStep={step(side)} onDrop={() => setHeld(null)} />)}
          </div>
          <p className="ends">{(both ? [-1, 0, 1] : [0, 1]).map((side) => (side !== 0 || !both || limit / far > 0.25) && <span key={side} style={{ left: `${at(side * limit)}%`, translate: `${hang(at(side * limit), side, limit / far)}% 0` }}>{both ? signed(side * limit, side ? digits(limit) : 0) : num(side * limit, side ? digits(limit) : 0)}</span>)}</p>
        </div>}
    </div>
  )
}

export function Missing({ source, layer, failed, onLayer }: { source: GridSource | null; layer: LayerName; failed: boolean; onLayer: (layer: LayerName) => void }) {
  const lost = useApp((state) => state.engine.kind !== 'ready') || failed, counts = useCounts(source), found = useMissing(source), why = source?.layers.includes('status') ? 'status' as const : 'support' as const
  const reasons = why === 'status' ? VELOCITY_ORDER.map((name) => VELOCITY_STATES[name]) : SUPPORT_ORDER.map((name) => SUPPORTS[name])
  const empty = counts?.map((cells, index) => ({ cells, index, ...reasons[index]! })).filter((entry) => entry.cells > 0 && entry.index > (why === 'status' ? 1 : 0)) ?? []
  if (!empty.length) return <p className="line"><span><i className="hatch" />값 없는 칸</span><b>{found === 0 ? '없음' : found !== null ? count(found) : lost && '읽기 실패'}</b></p>
  return <Popover className="line" label="값이 없는 이유" trigger={<><span><i className="hatch" />값 없는 칸</span><b>{count(empty.reduce((sum, entry) => sum + entry.cells, 0))}</b></>}>{(close) => <>
    <dl className="facts">{empty.map(({ index, name, cells }) => <div key={index}><dt>{name}</dt><dd>{count(cells)}</dd></div>)}</dl>
    {layer !== why && <Button label="지도에 표시" icon={<MapIcon size={16} />} onClick={() => { onLayer(why); close() }} />}</>}
  </Popover>
}

interface Extreme { tone: 'less' | 'more'; value: number; cell: Cell }
export function useExtremes(source: GridSource | null): Extreme[] | null {
  return useMemo(() => {
    if (!source) return null
    const plane = source.planes.value!, [low, high] = plane.extremes()
    return ([['less', low], ['more', high]] as const).filter(([, index]) => index >= 0).map(([tone, index]) => ({ tone, value: plane.get(Math.floor(index / source.width), index % source.width), cell: { row: Math.floor(index / source.width), column: index % source.width } }))
  }, [source])
}
export function Overview({ source, unit, waits, names, onSelect }: { source: GridSource | null; unit: string; waits: boolean; names: { less: string; more: string }; onSelect: (cell: Cell) => void }) {
  const found = useExtremes(source)
  if (!found?.length && (found || !waits)) return null
  return <Readout><div className="overview"><p className="axis-name"><strong>{unit === 'mm/year' ? '최대 속도' : '최대 이동거리'}</strong></p>
    {found?.map(({ tone, value, cell }) => <button key={tone} type="button" className="line" onClick={() => onSelect(cell)}><span>{names[tone]}</span><b className={tone}>{signed(value, 1)}<small>{unitName(unit)}</small></b><small className="spot">{place(cell)}</small></button>) ?? (['less', 'more'] as const).map((tone) => <p key={tone} className="line"><span>{names[tone]}</span><b /><small className="spot">{'\u00a0'}</small></p>)}</div></Readout>
}
