import { useEffect, useImperativeHandle, useRef, type KeyboardEvent, type PointerEvent, type Ref } from 'react'
import { cx, useReduced, useScheme } from '../ui/env'
import type { Cell, LayerName, Overlay } from '../state/study'
import type { Scale, Scheme } from './colour'
import { MapRenderer, type History, type Hover, type Insets, type Labels, type Opening } from './renderer'
import type { GridSource } from './source'

export interface MapHandle { fit: () => void; zoom: (factor: number) => void; focus: () => void; snapshot: (longest: number) => Record<Scheme, string> | null; place: () => { x: number; y: number; width: number; height: number } }
interface Props {
  ref?: Ref<MapHandle>
  source: GridSource | null
  /** 앞의 지도와 같은 값을 저장본에서 다시 읽는 중. */
  same?: boolean
  rows: number
  columns: number
  aspect: number
  layer: LayerName
  scale: Omit<Scale, 'scheme'>
  selected: Cell | null
  pins?: Cell[]
  reference?: { cell: Cell; changed: boolean } | null
  insets: Insets[]
  placeholder?: CanvasImageSource | null
  /** 처음 화면의 그림이 있던 자리. 있으면 거기서 펼쳐진다. */
  opening?: Opening | null
  overlay?: Overlay
  labels?: Labels
  history?: History | null
  mode?: 'pan' | 'cell' | 'box'
  faded?: boolean
  label: string
  describe: string
  onSelect: (cell: Cell, additive: boolean) => void
  /** 방향키로 옮길 때. 위치를 고르는 중에는 Enter를 눌러야 확정된다. */
  onMove?: (cell: Cell) => void
  onBox?: (box: { row: number; column: number; height: number; width: number }) => void
  onHover?: (hover: Hover | null) => void
  onView?: (view: { scale: number; fitted: boolean }) => void
  onEscape?: () => void
}
const NONE: Overlay = {}
const NO_LABELS: Labels = {}
const NO_PINS: Cell[] = []

export function MapCanvas({ ref, source, same, rows, columns, aspect, layer, scale, selected, pins = NO_PINS, reference = null, insets, placeholder = null, opening = null, overlay = NONE, labels = NO_LABELS, history = null, mode = 'pan', faded, label, describe, onSelect, onMove, onBox, onHover, onView, onEscape }: Props) {
  const frame = useRef<HTMLDivElement>(null)
  const base = useRef<HTMLCanvasElement>(null)
  const over = useRef<HTMLCanvasElement>(null)
  const renderer = useRef<MapRenderer>(null)
  const scheme = useScheme()
  const reduced = useReduced()
  const press = useRef<{ x: number; y: number; at: number; vx: number; vy: number; moved: boolean; box: boolean } | null>(null)

  useEffect(() => {
    const map = renderer.current = new MapRenderer(base.current!, over.current!)
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry!.contentRect
      if (width && height) map.resize(width, height, devicePixelRatio)
    })
    // 첫 장면부터 제 크기로 그리고, 지도가 놓일 자리를 바로 알려준다.
    const box = frame.current!.getBoundingClientRect()
    if (box.width && box.height) map.fresh(box.width, box.height, devicePixelRatio)
    // 배율만 바뀌어도(다른 모니터로 옮길 때) 다시 불린다. 그러지 않으면 글자가 흐려진다.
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
  useEffect(() => { renderer.current!.setTheme(scheme, reduced) }, [scheme, reduced])
  const first = useRef(true)
  useEffect(() => { renderer.current!.setInsets(insets, first.current); first.current = false }, [insets])
  useEffect(() => { renderer.current!.setPlaceholder(placeholder) }, [placeholder])
  useEffect(() => { renderer.current!.setGrid(rows, columns, aspect) }, [rows, columns, aspect])
  useEffect(() => {
    const box = frame.current!.getBoundingClientRect()
    if (opening && box.width) renderer.current!.openFrom({ ...opening, x: opening.x - box.left, y: opening.y - box.top })
  }, [])
  useEffect(() => { renderer.current!.setSource(source, selected, same) }, [source])
  useEffect(() => { renderer.current!.setLayer(layer); renderer.current!.setScale({ ...scale, scheme }) }, [layer, scale.layer, scale.limit, scheme])
  useEffect(() => { renderer.current!.setSelected(selected) }, [selected?.row, selected?.column])
  useEffect(() => { renderer.current!.setMarks({ pins, reference, overlay, labels }) }, [pins, reference?.cell.row, reference?.cell.column, reference?.changed, overlay, labels])
  useEffect(() => { renderer.current!.setHistory(history) }, [history])
  useEffect(() => { Object.assign(renderer.current!, { onSelect, onBox: onBox ?? (() => {}), onHover: onHover ?? (() => {}), onView: onView ?? (() => {}), mode }) })
  useImperativeHandle(ref, () => ({
    fit: () => renderer.current!.fit(), zoom: (factor) => renderer.current!.zoomBy(factor), focus: () => frame.current!.focus(), snapshot: (longest) => renderer.current!.snapshot(longest),
    place: () => { const { left, top } = frame.current!.getBoundingClientRect(), { x, y, width, height } = renderer.current!.place(); return { x: x + left, y: y + top, width, height } }
  }), [])

  const at = (event: PointerEvent) => { const { left, top } = frame.current!.getBoundingClientRect(); return [event.clientX - left, event.clientY - top] as const }
  const down = (event: PointerEvent) => {
    if (event.button !== 0) return
    frame.current!.setPointerCapture(event.pointerId)
    renderer.current!.hold()
    const box = mode === 'box'
    press.current = { x: event.clientX, y: event.clientY, at: event.timeStamp, vx: 0, vy: 0, moved: false, box }
    if (box) renderer.current!.boxStart(...at(event))
  }
  const move = (event: PointerEvent) => {
    const map = renderer.current!, state = press.current
    map.hover(...at(event))
    if (!state) return
    if (state.box) return map.boxMove(...at(event))
    const dx = event.clientX - state.x, dy = event.clientY - state.y
    if (!state.moved && Math.hypot(dx, dy) < 4) return
    const dt = Math.max(1, event.timeStamp - state.at) / 1000
    Object.assign(state, { moved: true, x: event.clientX, y: event.clientY, at: event.timeStamp, vx: state.vx * 0.6 + dx / dt * 0.4, vy: state.vy * 0.6 + dy / dt * 0.4 })
    map.drag(dx, dy)
  }
  const up = (event: PointerEvent) => {
    const map = renderer.current!, state = press.current
    press.current = null
    if (!state) return
    if (state.box) return map.boxEnd()
    if (state.moved) { if (event.timeStamp - state.at < 60) map.release(state.vx, state.vy); return }
    const cell = map.cellAt(...at(event))
    if (cell) { map.ring(); onSelect(cell, event.ctrlKey || event.shiftKey) }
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
    else if (event.key === 'Enter' && selected && mode === 'cell') onSelect(selected, false)
    else if (event.key === 'Escape' && onEscape) onEscape()
    else return
    event.preventDefault()
  }
  return (
    <div ref={frame} className={cx('map-canvas', mode !== 'pan' && 'picking')} tabIndex={0} role="application" aria-roledescription="지도" aria-label={label} aria-description={describe}
      onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => { press.current = null }} onPointerLeave={() => renderer.current!.leave()} onKeyDown={key}>
      <canvas ref={base} className={cx(faded && 'faded')} />
      <canvas ref={over} />
    </div>
  )
}
