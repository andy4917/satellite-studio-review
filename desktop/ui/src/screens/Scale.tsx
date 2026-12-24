import { useMemo, useRef, useState } from 'react'
import { Map as MapIcon, MoveHorizontal, SlidersHorizontal, WandSparkles } from 'lucide-react'
import { count, num, signed, SUPPORT_ORDER, SUPPORTS, unit as unitName, VELOCITY_ORDER, VELOCITY_STATES } from '../engine/text'
import { colour, gradient } from '../map/colour'
import { CATEGORIES, LAYERS } from '../map/layers'
import type { Hover } from '../map/renderer'
import { useCounts, useMissing, type useScale } from '../map/scale'
import type { GridSource } from '../map/source'
import { useApp } from '../state/app'
import type { Cell, LayerName } from '../state/study'
import { cx, useScheme } from '../ui/env'
import { Button, Choices, Fade, Field, NumberInput, Popover, Thumb } from '../ui/kit'
import { Readout } from './DatePlot'

const digits = (limit: number) => limit >= 10 ? 0 : limit >= 1 ? 1 : 2
/** 숫자는 손잡이 아래 가운데에 두되, 막대 끝이나 다른 숫자에 걸리면 바깥쪽으로 비킨다. */
const hang = (at: number, side: number, share: number) => at < 5 ? 0 : at > 95 ? -100 : side && share < 0.16 ? side < 0 ? -100 : 0 : -50
const BINS = 48
/** 색이 뜻하는 값. 값의 분포 위에 색 범위를 놓고 두 손잡이로 고친다. 범위를 넘은 값은 손잡이 바깥에 그대로 보인다. */
export function Scale({ source, layer, onLayer, scaling, names, hover, selected }: {
  source: GridSource | null; layer: LayerName; onLayer: (layer: LayerName) => void; scaling: ReturnType<typeof useScale>; names: { less: string; more: string }; hover: Hover | null; selected: Cell | null
}) {
  const scheme = useScheme(), track = useRef<HTMLDivElement>(null), [held, setHeld] = useState<-1 | 1 | null>(null)
  const { scale, setFixed, beyond, enough, suggested } = scaling, known = scale.limit > 0, limit = scale.limit || 1, categories = CATEGORIES[layer], both = layer === 'value', fixedRange = layer === 'samples' || layer === 'coherence'
  const layers = source?.layers ?? ['value' as const], unit = categories ? '' : layer === 'rmse' ? 'mm' : layer === 'samples' ? '개' : layer === 'coherence' ? '' : unitName(scaling.unit)
  const counts = useCounts(source), read = source?.count(layer) ?? 0
  // 막대가 놓이는 폭. 몇 칸의 아주 큰 값이 나머지를 한 줄로 누르지 않게 98% 크기의 세 배까지만 넓힌다.
  const reach = useRef<Record<string, number>>({}), slot = `${layer}:${scaling.unit}`
  const wide = useMemo(() => source ? Math.min(source.peak(layer), source.magnitude(layer) * 3) : 0, [source, layer, read])
  if (!held) reach.current[slot] = fixedRange ? limit : Math.max(limit * 1.3, wide * 1.04)
  const far = reach.current[slot] ?? limit
  const bins = useMemo(() => {
    const plane = source?.planes[layer]
    if (!plane || !known || categories || plane.length < 400) return null
    const list = new Array<number>(BINS).fill(0)
    for (const value of plane) if (!Number.isNaN(value)) list[Math.max(0, Math.min(BINS - 1, Math.floor((both ? (value / far + 1) / 2 : value / far) * BINS)))]!++
    return list
  }, [source, layer, read, far])
  const at = (value: number) => Math.max(0, Math.min(1, both ? (value / far + 1) / 2 : value / far)) * 100
  const chosen = selected ? source?.at(layer, selected.row, selected.column) ?? null : null, pointed = hover?.loaded ? hover.value : null
  const tidy = (value: number) => Number(Math.max(far / 100, Math.min(far, value)).toPrecision(2))
  const move = (clientX: number) => { const { left, width } = track.current!.getBoundingClientRect(), t = (clientX - left) / width; setFixed(tidy(Math.abs(both ? t * 2 - 1 : t) * far)) }
  const step = (side: -1 | 1) => (way: -1 | 1 | 'first' | 'last') => setFixed(tidy(way === 'first' || way === 'last' ? (way === 'last') === (side > 0) ? far : far / 100 : limit * (1 + 0.08 * way * side)))
  const tallest = Math.max(1, ...bins ?? [])
  return (
    <div className="scale">
      <div className="scale-head">
        <Popover label="지도에 표시할 내용" trigger={LAYERS[layer]}>{(close) => <Choices value={layer} options={layers.map((name) => ({ value: name, label: LAYERS[name] }))} onChange={(next) => { onLayer(next); close() }} />}</Popover>
        <span className="grow" />{unit && <small>{unit}</small>}
        {!categories && !fixedRange && <Popover label="색 범위" tip="색 범위를 숫자로 정하기" icon={<SlidersHorizontal size={16} />}>{(close) => <>
          <Field label={both ? '끝값 (±)' : '끝값'}><NumberInput value={limit} min={1e-6} unit={unit} onChange={(value) => { if (value) setFixed(value) }} /></Field>
          {suggested && <Button label={`지금 값에 맞추기 (${both ? '±' : ''}${num(suggested, digits(suggested))})`} icon={<WandSparkles size={16} />} onClick={() => { setFixed(suggested); close() }} />}</>}</Popover>}
      </div>
      {categories ? <ul className="keys">{categories.map(({ name, colours }, index) => (!counts || layer === 'network' || counts[index]! > 0) && <li key={name}><i style={{ background: `rgb(${colours[scheme].join(' ')})` }} />{name}{counts && layer !== 'network' && <b>{count(counts[index]!)}</b>}</li>)}</ul>
        : <div className={cx('ramp', !known && 'unknown')}>
          {!fixedRange && <div className="ways"><span>{both && names.less}</span><Fade>{beyond > 0 && <button type="button" data-tip="색 범위를 넘는 칸입니다. 누르면 범위를 넓혀 모두 담습니다" onClick={() => setFixed(enough)}>범위 밖 {count(beyond)}칸<MoveHorizontal size={14} aria-hidden /></button>}</Fade><span>{both && names.more}</span></div>}
          {source && source.width * source.height >= 400 && <div className="bins" aria-hidden data-tip="값마다 칸이 얼마나 있는지. 막대 높이는 칸 수의 제곱근입니다">{bins?.map((cells, index) => <i key={index} style={{ height: cells ? `max(1px, ${Math.sqrt(cells / tallest) * 100}%)` : 0, background: `rgb(${colour(((both ? (index + 0.5) / BINS * 2 - 1 : (index + 0.5) / BINS)) * far, { ...scale, limit, scheme }).map(Math.round).join(' ')})` }} />)}</div>}
          <div ref={track} className="track" style={{ background: gradient({ ...scale, limit, scheme }, limit / far) }}>
            {pointed !== null && <i className="pointed" style={{ left: `${at(pointed)}%` }} />}
            {chosen !== null && <i className={cx('chosen', Math.abs(chosen) > limit && 'beyond')} data-value={chosen} style={{ left: `${at(chosen)}%` }} />}
            {!fixedRange && (both ? [-1, 1] as const : [1] as const).map((side) => <Thumb key={side} at={at(side * limit)} label={both ? `${side < 0 ? names.less : names.more} 쪽 색 범위` : '색 범위'} now={limit} min={0} max={far} text={`${num(side * limit, digits(limit))} ${unit}`} held={held === side} onHold={() => setHeld(side)} onMove={move} onStep={step(side)} onDrop={() => setHeld(null)} />)}
          </div>
          <p className="ends">{(both ? [-1, 0, 1] : [0, 1]).map((side) => (side !== 0 || !both || limit / far > 0.25) && <span key={side} style={{ left: `${at(side * limit)}%`, translate: `${hang(at(side * limit), side, limit / far)}% 0` }}>{both ? signed(side * limit, side ? digits(limit) : 0) : num(side * limit, side ? digits(limit) : 0)}</span>)}</p>
        </div>}
    </div>
  )
}

export function Missing({ source, layer, onLayer, before }: { source: GridSource | null; layer: LayerName; onLayer: (layer: LayerName) => void; /** 앞서 본 그림에서 센 수. 다시 읽을 때까지 보여준다. */ before?: number }) {
  const lost = useApp((state) => state.engine.kind !== 'ready'), counts = useCounts(source), found = useMissing(source) ?? before ?? null, why = source?.layers.includes('status') ? 'status' as const : 'support' as const
  const reasons = why === 'status' ? VELOCITY_ORDER.map((name) => VELOCITY_STATES[name]) : SUPPORT_ORDER.map((name) => SUPPORTS[name])
  const empty = counts?.map((cells, index) => ({ cells, index, ...reasons[index]! })).filter((entry) => entry.cells > 0 && entry.index > (why === 'status' ? 1 : 0)) ?? []
  // 이유를 읽기 전에도 수는 보여주고, 세기 전에도 자리를 비워 두어 아래 줄이 밀리지 않게 한다.
  if (!empty.length) return <p className="line"><span><i className="hatch" />값 없는 칸</span><b>{found === 0 ? '없음' : found !== null ? count(found) : lost && '읽지 못함'}</b></p>
  return <Popover className="line" label="값이 없는 이유" trigger={<><span><i className="hatch" />값 없는 칸</span><b>{count(empty.reduce((sum, entry) => sum + entry.cells, 0))}</b></>}>{(close) => <>
    <ul className="reasons">{empty.map(({ index, name, detail, cells }) => <li key={index}><strong>{name}<b>{count(cells)}</b></strong><p>{detail}</p></li>)}</ul>
    {layer !== why && <Button label="이유를 지도에 표시" icon={<MapIcon size={16} />} onClick={() => { onLayer(why); close() }} />}</>}
  </Popover>
}

interface Extreme { tone: 'less' | 'more'; value: number; cell: Cell }
/** 양쪽으로 가장 크게 움직인 칸. 지도를 다 읽기 전에는 알 수 없다. */
export function useExtremes(source: GridSource | null): Extreme[] | null {
  const whole = !!source && source.count('value') === source.tiles
  return useMemo(() => {
    if (!whole) return null
    let low = -1, high = -1
    const plane = source.planes.value!
    for (let i = 0; i < plane.length; i++) { const value = plane[i]!; if (value < 0 && (low < 0 || value < plane[low]!)) low = i; if (value > 0 && (high < 0 || value > plane[high]!)) high = i }
    return ([['less', low], ['more', high]] as const).filter(([, index]) => index >= 0).map(([tone, index]) => ({ tone, value: plane[index]!, cell: { row: Math.floor(index / source.width), column: index % source.width } }))
  }, [source, whole])
}
/** 고른 칸이 없을 때의 요약. 가장 크게 움직인 두 칸으로 바로 갈 수 있다. */
export function Overview({ source, names, invite, onSelect }: { source: GridSource | null; names: { less: string; more: string }; invite: string; onSelect: (cell: Cell) => void }) {
  const found = useExtremes(source)
  return <Readout><div className="overview"><p>{invite}</p>
    {found?.map(({ tone, value, cell }) => <button key={tone} type="button" className="line" onClick={() => onSelect(cell)}><span>{names[tone]} 최대</span><b className={tone}>{signed(value, 1)}<small>{unitName(source!.unit)}</small></b></button>)}</div></Readout>
}
