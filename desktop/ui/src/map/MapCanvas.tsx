import { useEffect, useImperativeHandle, useLayoutEffect, useRef, type KeyboardEvent, type PointerEvent, type Ref } from 'react'
import { cx, useReduced, useScheme } from '../ui/env'
import type { Cell, LayerName, Overlay } from '../state/study'
import type { Scale } from './colour'
import type { Earth } from './earth'
import type { Insets } from './grid'
import type { Reading } from './ground'
import type { Land } from './land'
import { MapRenderer, type History, type Hover, type Labels, type Opening, type Placeholder, type Snapshot } from './renderer'
import type { GridSource } from './source'
import type { Fault } from './surface'

export interface MapHandle { fit: () => void; follow: () => void; zoom: (factor: number) => void; turn: (angle: number) => void; north: () => void; focus: () => void; reground: () => void; snapshot: (longest: number) => Snapshot | null; place: () => Opening; room: () => Opening }
interface Props {
  ref?: Ref<MapHandle>
  source: GridSource | null
  basis?: string
  rows: number
  columns: number
  aspect: number
  layer: LayerName
  scale: Omit<Scale, 'scheme'>
  selected: Cell | null
  pins?: Cell[]
  reference?: { cell: Cell; changed: boolean } | null
  insets: Insets[]
  placeholder?: Placeholder | null
  land?: Land | null
  times?: number
  earth?: Earth | null
  ground?: boolean
  opening?: Opening | null
  overlay?: Overlay
  labels?: Labels
  history?: History | null
  mode?: 'pan' | 'cell' | 'box'
  covered?: boolean
  faded?: boolean
  bare?: boolean
  label: string
  describe: string
  onSelect: (cell: Cell, additive: boolean) => void
  onMove?: (cell: Cell) => void
  onBox?: (box: { row: number; column: number; height: number; width: number }) => void
  onHover?: (hover: Hover | null) => void
  onView?: (view: { scale: number; fitted: boolean }) => void
  onTurn?: (turn: number) => void
  onFault?: (fault: Fault | null) => void
  onGround?: (reading: Reading | null) => void
  onEscape?: () => void
}
const NONE: Overlay = {}
const NO_LABELS: Labels = {}
const NO_PINS: Cell[] = []
const NOTHING = () => {}
const SLACK = 4
const TURN = Math.PI / 12

export function MapCanvas({ ref, source, basis = '', rows, columns, aspect, layer, scale, selected, pins = NO_PINS, reference = null, insets, placeholder = null, land = null, times = 1, earth = null, ground = false, opening = null, overlay = NONE, labels = NO_LABELS, history = null, mode = 'pan', covered = false, faded = false, bare = false, label, describe, onSelect, onMove, onBox, onHover, onView, onTurn, onFault, onGround, onEscape }: Props) {
  const frame = useRef<HTMLDivElement>(null)
  const over = useRef<HTMLCanvasElement>(null)
  const renderer = useRef<MapRenderer>(null)
  const scheme = useScheme()
  const reduced = useReduced()
  const press = useRef<{ x: number; y: number; at: number; vx: number; vy: number; moved: boolean; way: 'pan' | 'box' | 'orbit' } | null>(null)

  useEffect(() => {
    const map = renderer.current = new MapRenderer(frame.current!, over.current!)
    map.setCovered(covered)
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry!.contentRect
      if (width && height) map.resize(width, height, devicePixelRatio)
    })
    const box = frame.current!.getBoundingClientRect()
    if (box.width && box.height) map.fresh(box.width, box.height, devicePixelRatio)
    observer.observe(frame.current!, { box: 'device-pixel-content-box' })
    const wheel = (event: WheelEvent) => {
      event.preventDefault()
      const { left, top } = frame.current!.getBoundingClientRect()
      map.zoomBy(Math.exp(-event.deltaY * (event.deltaMode === 1 ? 0.06 : 0.0022)), event.clientX - left, event.clientY - top)
    }
    frame.current!.addEventListener('wheel', wheel, { passive: false })
    const element = frame.current!
    return () => { observer.disconnect(); element.removeEventListener('wheel', wheel); map.dispose() }
  }, [])
  useLayoutEffect(() => { renderer.current?.setCovered(covered) }, [covered])
  useEffect(() => { renderer.current!.setTheme(scheme, reduced) }, [scheme, reduced])
  const first = useRef(true)
  useEffect(() => { renderer.current!.setInsets(insets, first.current); first.current = false }, [insets])
  useEffect(() => { renderer.current!.setPlaceholder(placeholder) }, [placeholder])
  useEffect(() => { renderer.current!.setGrid(rows, columns, aspect) }, [rows, columns, aspect])
  useEffect(() => { renderer.current!.setFaded(faded, bare) }, [faded, bare])
  useEffect(() => {
    const box = frame.current!.getBoundingClientRect()
    if (opening && box.width) renderer.current!.openFrom({ ...opening, x: opening.x - box.left, y: opening.y - box.top })
  }, [])
  useEffect(() => { renderer.current!.setLand(land, times) }, [land, times])
  useEffect(() => { renderer.current!.setGround(earth, ground) }, [earth, ground])
  useEffect(() => { renderer.current!.show(source, { ...scale, layer }, selected, basis) }, [source, layer, scale.limit])
  useEffect(() => { renderer.current!.setSelected(selected) }, [selected?.row, selected?.column])
  useEffect(() => { renderer.current!.setMarks({ pins, reference, overlay, labels }) }, [pins, reference?.cell.row, reference?.cell.column, reference?.changed, overlay, labels])
  useEffect(() => { renderer.current!.setHistory(history) }, [history])
  useEffect(() => { Object.assign(renderer.current!, { onBox: onBox ?? NOTHING, onHover: onHover ?? NOTHING, onView: onView ?? NOTHING, onTurn: onTurn ?? NOTHING, onFault: onFault ?? NOTHING, onGround: onGround ?? NOTHING }) })
  useImperativeHandle(ref, () => ({
    fit: () => renderer.current!.fit(), follow: () => renderer.current!.follow(), zoom: (factor) => renderer.current!.zoomBy(factor), turn: (angle) => renderer.current!.turnBy(angle), north: () => renderer.current!.north(), focus: () => frame.current!.focus(), reground: () => renderer.current!.reground(), snapshot: (longest) => renderer.current!.snapshot(longest),
    place: () => { const { left, top } = frame.current!.getBoundingClientRect(), { x, y, width, height } = renderer.current!.place(); return { x: x + left, y: y + top, width, height } },
    room: () => renderer.current!.room()
  }), [])

  const at = (event: PointerEvent) => { const { left, top } = frame.current!.getBoundingClientRect(); return [event.clientX - left, event.clientY - top] as const }
  const down = (event: PointerEvent) => {
    const orbit = !!land && (event.button === 2 || event.button === 0 && event.ctrlKey && mode === 'pan')
    if (event.button !== 0 && !orbit) return
    frame.current!.setPointerCapture(event.pointerId)
    renderer.current!.hold()
    press.current = { x: event.clientX, y: event.clientY, at: event.timeStamp, vx: 0, vy: 0, moved: false, way: orbit ? 'orbit' : mode === 'box' ? 'box' : 'pan' }
    if (press.current.way === 'box') renderer.current!.boxStart(...at(event))
  }
  const move = (event: PointerEvent) => {
    const map = renderer.current!, state = press.current
    map.hover(...at(event))
    if (!state) return
    if (state.way === 'box') return map.boxMove(...at(event))
    const dx = event.clientX - state.x, dy = event.clientY - state.y
    if (!state.moved && Math.hypot(dx, dy) < SLACK) return
    const dt = Math.max(1, event.timeStamp - state.at) / 1000
    Object.assign(state, { moved: true, x: event.clientX, y: event.clientY, at: event.timeStamp, vx: state.vx * 0.6 + dx / dt * 0.4, vy: state.vy * 0.6 + dy / dt * 0.4 })
    if (state.way === 'orbit') map.orbit(dx, dy); else map.drag(dx, dy)
  }
  const up = (event: PointerEvent) => {
    const map = renderer.current!, state = press.current
    press.current = null
    if (!state) return
    if (state.way === 'box') return map.boxEnd()
    if (state.moved) { if (state.way === 'pan' && event.timeStamp - state.at < 60) map.release(state.vx, state.vy); return }
    const cell = map.cellAt(...at(event))
    if (cell && event.button === 0) { map.ring(); onSelect(cell, event.ctrlKey || event.shiftKey) }
  }
  const key = (event: KeyboardEvent) => {
    const map = renderer.current!
    const steps: Record<string, [number, number]> = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] }
    const step = steps[event.key]
    if (step) {
      const size = event.shiftKey ? 10 : 1
      const from = selected ?? { row: reference?.cell.row ?? 0, column: reference?.cell.column ?? 0 }
      const next = selected ? { row: Math.min(rows - 1, Math.max(0, from.row + step[0] * size)), column: Math.min(columns - 1, Math.max(0, from.column + step[1] * size)) } : from
      if (onMove) onMove(next); else onSelect(next, false)
    } else if (event.key === '+' || event.key === '=') map.zoomBy(1.5)
    else if (event.key === '-') map.zoomBy(1 / 1.5)
    else if (event.key === '0') map.fit()
    else if (land && event.key === '[') map.turnBy(-TURN)
    else if (land && event.key === ']') map.turnBy(TURN)
    else if (event.key === 'Enter' && selected && mode === 'cell') onSelect(selected, false)
    else if (event.key === 'Escape' && onEscape) onEscape()
    else return
    event.preventDefault()
  }
  return (
    <div ref={frame} className={cx('map-canvas', mode !== 'pan' && 'picking')} tabIndex={0} inert={covered} role="application" aria-roledescription="지도" aria-label={label} aria-description={describe}
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => { press.current = null }} onPointerLeave={() => renderer.current!.leave()} onContextMenu={(event) => { if (land) event.preventDefault() }} onKeyDown={key}>
      <canvas ref={over} />
    </div>
  )
}
