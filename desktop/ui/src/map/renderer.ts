import type { Cell, LayerName, Overlay } from '../state/study'
import { TILE } from './atlas'
import { Camera, type Spot } from './camera'
import { colour, type Rgb, type Scale, type Scheme } from './colour'
import type { Insets } from './grid'
import type { Land } from './land'
import { whyEmpty } from './layers'
import { Marks, type History, type Labels, type Theme, type Voice, type Written } from './marks'
import type { GridSource, Tile } from './source'
import { clamp, ease, since, Spring } from './spring'
import { surface, type Fault, type Look, type Paper } from './surface'

export type { History, Labels }
export interface Hover { cell: Cell; loaded: boolean; value: number | null; samples: number | null; why: string | null }
export interface Opening { x: number; y: number; width: number; height: number }
interface View { scale: number; fitted: boolean }
export interface Placeholder { image: HTMLImageElement; relief: boolean; shape: number }

export interface Snapshot { src: Record<Scheme, string>; shape: number; relief: boolean }

interface Shown { paint: Uint8Array; voices: Array<Voice | undefined> }
const HAS = 255, EMPTY = 128

const SMALL = 4096
const FRONT = 280, ARRIVE = 200, OPEN = 280, UNCOVER = 200
const PAST = 0.6, BEHIND = 0.7
const FINE = 2
const SOFT = 0.12
const MOVING_MS = 5

const probe = new OffscreenCanvas(1, 1).getContext('2d', { willReadFrequently: true })!
function pixel(css: string): [...Rgb, number] {
  probe.clearRect(0, 0, 1, 1)
  probe.fillStyle = css
  probe.fillRect(0, 0, 1, 1)
  return [...probe.getImageData(0, 0, 1, 1).data] as [...Rgb, number]
}

function paperOf(scheme: Scheme, inside: Element): { theme: Theme; paper: Paper } {
  const swatch = inside.appendChild(Object.assign(document.createElement('i'), { hidden: true }))
  swatch.dataset.theme = scheme
  const style = getComputedStyle(swatch), read = (name: string) => style.getPropertyValue(name).trim(), rgb = (name: string) => pixel(read(name)).slice(0, 3) as Rgb
  const found = {
    theme: { field: read('--pane'), paper: read('--card'), ink: read('--ink'), muted: read('--ink-2'), faint: read('--fill-2'), pins: [read('--pin-1'), read('--pin-2'), read('--pin-3')], font: style.fontFamily },
    paper: { field: rgb('--pane'), ink: rgb('--ink'), hatch: pixel(read('--hatch')) }
  }
  swatch.remove()
  return found
}

function soften(g: CanvasRenderingContext2D, width: number, height: number) {
  g.globalCompositeOperation = 'destination-in'
  for (const [x, y] of [[width, 0], [0, height]] as const) {
    const fall = g.createLinearGradient(0, 0, x, y)
    ;[[0, 0], [SOFT, 1], [1 - SOFT, 1], [1, 0]].forEach(([at, alpha]) => fall.addColorStop(at!, `rgb(0 0 0 / ${alpha})`))
    g.fillStyle = fall
    g.fillRect(0, 0, width, height)
  }
}

export class MapRenderer {
  onHover: (hover: Hover | null) => void = () => {}
  onBox: (box: { row: number; column: number; height: number; width: number }) => void = () => {}
  onView: (view: View) => void = () => {}
  onTurn: (turn: number) => void = () => {}
  onFault: (fault: Fault | null) => void = () => {}

  readonly camera = new Camera()
  private readonly surface = surface()
  private readonly marks: Marks
  private paper!: Paper
  private scheme: Scheme = 'light'
  private ratio = 1
  private covered = false
  private source: GridSource | null = null
  private unsubscribe = () => {}
  private layer: LayerName = 'value'
  private scales: [Scale, Scale] = [{ layer: 'value', limit: 0, scheme: 'light' }, { layer: 'value', limit: 0, scheme: 'light' }]

  private now: Shown | null = null
  private before: Shown | null = null
  private front: { at: number; row: number; column: number } | null = null
  private origin: Cell = { row: 0, column: 0 }

  private born = new Float64Array(0)
  private past = new Uint8Array(0)
  private kept = new Uint8Array(0)
  private readonly waiting = new Set<number>()
  private fade = PAST
  private same = false
  private stale = true

  private placeholder: Placeholder | null = null
  private cover: { gone: number | null } | null = null
  private awaiting = false
  private readonly veil = new Spring(1)
  private opening: { at: number | null; from: Opening } | null = null
  private turned = 0
  private fault: Fault | null = null
  private frame = 0
  private last = 0
  private wantKey = ''

  constructor(private readonly frameElement: HTMLElement, private readonly over: HTMLCanvasElement) {
    this.surface.reset()
    frameElement.prepend(this.surface.canvas)
    this.marks = new Marks(over.getContext('2d')!, this.camera)
    this.camera.onView = () => { this.onView({ scale: Math.exp(this.camera.zoom.target), fitted: this.camera.fitted }); this.invalidate() }
    this.surface.onLost = () => { this.surface.shape(this.rows, this.columns, this.small); this.refill() }
  }

  private get rows() { return this.camera.shape.rows }
  private get columns() { return this.camera.shape.columns }
  private get small() { return this.rows * this.columns <= SMALL }
  private get down() { return Math.ceil(this.rows / TILE) }
  private get across() { return Math.ceil(this.columns / TILE) }

  setTheme(scheme: Scheme, reduced: boolean) {
    const { theme, paper } = paperOf(scheme, this.frameElement)
    this.marks.theme = theme
    this.paper = paper
    this.scheme = scheme
    this.camera.reduced = reduced
    this.scales[1] = { ...this.scales[1], scheme }
    this.setScale({ ...this.scales[0], scheme })
  }

  fresh(width: number, height: number, ratio: number) { Object.assign(this.camera, { width, height }); this.ratio = ratio }
  openFrom(from: Opening) { if (!this.camera.reduced) { this.opening = { at: null, from }; this.invalidate() } }
  resize(width: number, height: number, ratio: number) {
    const { camera } = this, first = camera.width === 1, leap = Math.abs(width - camera.width) > 60 || Math.abs(height - camera.height) > 60
    camera.resize(width, height)
    this.ratio = ratio
    this.sizeBuffers()
    if (first || camera.fitted) camera.fit(first || !leap)
    this.draw(performance.now())
  }

  setCovered(covered: boolean) {
    if (this.covered === covered) return
    this.covered = covered
    this.sizeBuffers()
    if (covered) this.surface.wipe()
    else this.draw(performance.now())
  }
  private sizeBuffers() {
    const width = this.covered ? 1 : Math.round(this.camera.width * this.ratio)
    const height = this.covered ? 1 : Math.round(this.camera.height * this.ratio)
    for (const canvas of [this.surface.canvas, this.over]) {
      if (canvas.width !== width) canvas.width = width
      if (canvas.height !== height) canvas.height = height
    }
  }

  setGrid(rows: number, columns: number, aspect: number) {
    const { shape } = this.camera
    if (shape.rows === rows && shape.columns === columns && shape.aspect === aspect) return
    this.camera.shape = { rows, columns, aspect }
    this.camera.land = null
    this.surface.shape(rows, columns, this.small)
    this.born = new Float64Array(this.down * this.across).fill(-1)
    this.past = new Uint8Array(this.born.length)
    this.kept = new Uint8Array(this.born.length)
    this.now = this.before = this.front = null
    this.stale = true
    this.camera.fit(true)
  }

  setSource(source: GridSource | null, origin: Cell | null, same = false) {
    if (source === this.source) return
    this.unsubscribe()
    this.origin = origin ?? { row: (this.rows - 1) / 2, column: (this.columns - 1) / 2 }
    this.same = same
    this.retire()
    this.source = this.marks.source = source
    this.unsubscribe = source?.subscribe((tile, layer) => { if (tile && layer === this.layer) this.arrived(tile); else this.invalidate() }) ?? (() => {})
    this.collect()
  }
  setLayer(layer: LayerName) {
    if (layer === this.layer) return
    this.same = false
    this.retire()
    this.layer = this.marks.layer = layer
    this.collect()
  }
  private retire() {
    this.wantKey = ''
    this.waiting.clear()
    if (this.small) return
    if (this.born.some((at) => at >= 0) && this.past.every((had, index) => !had || this.born[index]! >= 0)) {
      this.surface.swap()
      this.scales[1] = this.scales[0]
      this.past = Uint8Array.from(this.born, (at) => at >= 0 ? 1 : 0)
    }
    this.surface.release(0)
    this.kept = this.past.slice()
    this.born.fill(-1)
    this.fade = this.same ? 1 : PAST
    this.stale = true
  }
  private collect() {
    const { source } = this
    if (source) for (let i = 0; i < source.tiles; i++) if (source.isLoaded(this.layer, i)) this.arrived(source.tile(i))
    this.invalidate()
  }
  private refill() {
    this.past.fill(0); this.kept.fill(0); this.born.fill(-1)
    this.stale = true
    if (this.placeholder) this.setPlaceholder(this.placeholder)
    if (this.small && this.now) this.surface.paint(0, this.now.paint)
    this.front = this.before = null
    if (!this.small) this.collect()
    this.invalidate()
  }

  setScale(scale: Scale) {
    const { layer, limit, scheme } = this.scales[0], next = { ...scale, scheme: this.scheme }, changed = next.layer !== layer || next.limit !== limit || next.scheme !== scheme
    this.scales[0] = next
    if (this.small && this.source && (changed || !this.now)) this.change(next.layer === layer && this.now?.voices[0]?.source === this.source)
    this.stale = true
    this.invalidate()
  }
  setInsets(next: Insets[], instant: boolean) {
    const { camera } = this
    if (JSON.stringify(next) === JSON.stringify(camera.insets)) return
    camera.hold(() => { camera.insets = next })
    if (camera.fitted) camera.fit(instant)
    else if (this.marks.selected) camera.reveal(this.marks.selected)
    this.invalidate()
  }
  setPlaceholder(placeholder: Placeholder | null) {
    if (placeholder !== this.placeholder) this.cover = placeholder?.relief ? { gone: null } : null
    this.placeholder = placeholder
    if (placeholder && !placeholder.relief) this.surface.show(placeholder.image, !this.small)
    this.invalidate()
  }
  setAwaiting(awaiting: boolean) { this.awaiting = awaiting; this.invalidate() }
  setFaded(faded: boolean) { this.veil.target = faded ? BEHIND : 1; if (this.camera.reduced) this.veil.jump(this.veil.target); this.invalidate() }
  setHistory(history: History | null) { this.marks.history = history; this.invalidate() }
  setLand(land: Land | null, times: number) {
    const { camera } = this, up = !!land
    if (land) { if (camera.land) camera.rise.target = times; else camera.rise.jump(times); camera.land = land }
    if (up !== camera.lean.target > 0) camera.stand(up, !!this.cover && !this.cover.gone)
    else if (up && camera.fitted) camera.fit()
    this.invalidate()
  }
  setMarks(marks: { pins: Cell[]; reference: { cell: Cell; changed: boolean } | null; overlay: Overlay; labels: Labels }) { Object.assign(this.marks, marks); this.invalidate() }
  setSelected(cell: Cell | null) {
    const before = this.marks.selected
    this.marks.select(cell)
    if (cell && (before?.row !== cell.row || before.column !== cell.column)) this.camera.reveal(cell)
    this.invalidate()
  }
  ring() { this.marks.ring() }

  fit() { this.camera.fit(); this.invalidate() }
  follow() { if (this.marks.selected) this.camera.reveal(this.marks.selected, true); this.invalidate() }
  zoomBy(factor: number, sx?: number, sy?: number) { this.camera.zoomBy(factor, sx, sy); this.invalidate() }
  turnBy(angle: number) { this.camera.turnBy(angle); this.invalidate() }
  north() { this.camera.north(); this.invalidate() }
  drag(dx: number, dy: number) { this.camera.drag(dx, dy); this.invalidate() }
  orbit(dx: number, dy: number) { if (!this.camera.flat) { this.camera.orbit(dx, dy); this.invalidate() } }
  release(vx: number, vy: number) { this.camera.release(vx, vy); this.invalidate() }
  hold() { this.camera.halt() }
  cellAt(sx: number, sy: number) { return this.camera.cellAt(sx, sy) }
  place() {
    const { camera, cover, placeholder } = this, picture = camera.lean.target > 0 ? camera.portrait() : null
    return camera.place(picture ? picture.height / picture.width : cover ? placeholder!.shape : undefined)
  }

  hover(sx: number, sy: number) {
    const cell = this.camera.cellAt(sx, sy), { hovered } = this.marks
    if (cell?.row === hovered?.row && cell?.column === hovered?.column) return
    this.marks.hovered = cell
    this.report()
    this.invalidate()
  }
  leave() { this.marks.hovered = null; this.onHover(null); this.invalidate() }
  private report() {
    const { source, marks: { hovered: cell } } = this
    if (!cell || !source) return this.onHover(null)
    this.onHover({ cell, loaded: source.has(this.layer, cell.row, cell.column), value: source.at(this.layer, cell.row, cell.column), samples: source.at('samples', cell.row, cell.column), why: whyEmpty(source, cell.row, cell.column) })
  }

  boxStart(sx: number, sy: number) { const cell = this.camera.nearest(sx, sy); this.marks.box = { from: cell, to: cell }; this.invalidate() }
  boxMove(sx: number, sy: number) { if (this.marks.box) { this.marks.box.to = this.camera.nearest(sx, sy); this.invalidate() } }
  boxEnd() {
    if (!this.marks.box) return
    const { from, to } = this.marks.box
    this.marks.box = null
    this.onBox({ row: Math.min(from.row, to.row), column: Math.min(from.column, to.column), height: Math.abs(from.row - to.row) + 1, width: Math.abs(from.column - to.column) + 1 })
    this.invalidate()
  }

  private arrived(tile: Tile) {
    if (this.small) this.change(false); else this.waiting.add(tile.index)
    this.report()
    this.invalidate()
  }
  private change(instant: boolean) {
    const cells = this.rows * this.columns, { source, layer } = this, plane = source?.planes[layer]?.dense(), scale = this.scales[0]
    if (!source || !plane || plane.length !== cells || !scale.limit) return
    const next: Shown = { paint: new Uint8Array(cells * 4), voices: new Array<Voice>(cells).fill({ source, layer }) }
    for (let i = 0; i < cells; i++) {
      if (!Number.isNaN(plane[i]!)) next.paint.set([...colour(plane[i]!, scale).map(Math.round), HAS], i * 4)
      else if (source.has(layer, Math.floor(i / this.columns), i % this.columns)) next.paint[i * 4 + 3] = EMPTY
    }
    if (instant || this.camera.reduced || !this.now && this.placeholder) this.before = this.front = null
    else { this.before = this.settled(); this.front = { at: performance.now(), ...this.origin }; this.surface.paint(1, this.before.paint) }
    this.now = next
    this.surface.paint(0, next.paint)
  }
  private settled(): Shown {
    if (!this.now) return { paint: new Uint8Array(this.rows * this.columns * 4), voices: [] }
    if (!this.front || !this.before) return this.now
    const mixed: Shown = { paint: this.before.paint.slice(), voices: this.before.voices.slice() }, radius = this.spread(performance.now()), { row, column } = this.front
    for (let i = 0; i < this.rows * this.columns; i++) if (Math.hypot((Math.floor(i / this.columns) - row) * this.camera.shape.aspect, i % this.columns - column) <= radius) { mixed.paint.set(this.now.paint.subarray(i * 4, i * 4 + 4), i * 4); mixed.voices[i] = this.now.voices[i] }
    return mixed
  }
  private spread(now: number) {
    const { at, row, column } = this.front!
    return ease(since(at, now, FRONT)) * Math.hypot(Math.max(row + 1, this.rows - row) * this.camera.shape.aspect, Math.max(column + 1, this.columns - column))
  }

  private demand() {
    const { source, camera } = this
    if (!source) return
    const { left, right, top, bottom } = camera.seen, { aspect } = camera.shape, at = (value: number, count: number) => clamp(Math.floor(value / TILE), 0, count - 1)
    const [c0, c1, r0, r1] = [at(left, source.across), at(right, source.across), at(top / aspect, source.down), at(bottom / aspect, source.down)], key = [this.layer, c0, c1, r0, r1].join()
    if (key === this.wantKey) return
    this.wantKey = key
    const seen: Array<[number, number]> = [], near: Array<[number, number]> = []
    for (let row = Math.max(0, r0 - 1); row <= Math.min(source.down - 1, r1 + 1); row++) for (let column = Math.max(0, c0 - 1); column <= Math.min(source.across - 1, c1 + 1); column++)
      (row >= r0 && row <= r1 && column >= c0 && column <= c1 ? seen : near).push([row * source.across + column, Math.hypot(row - (r0 + r1) / 2, column - (c0 + c1) / 2)])
    const order = (list: Array<[number, number]>) => list.sort((a, b) => a[1] - b[1]).map(([index]) => index)
    source.want(this.layer, order(seen), order(near))
  }

  private move(now: number) {
    const { source, layer } = this, plane = source?.planes[layer], from = performance.now()
    if (!plane || !this.scales[0].limit) return
    for (const index of this.waiting) {
      this.surface.store(plane, source!.tile(index))
      this.waiting.delete(index)
      this.born[index] = this.camera.reduced || this.same && this.kept[index] ? now - ARRIVE : now
      this.kept[index] = 0
      this.stale = true
      if (performance.now() - from > MOVING_MS) return
    }
  }
  private reveal(now: number): boolean {
    if (this.small) return false
    const busy = this.born.some((at) => at >= 0 && at > now - ARRIVE)
    if (!busy && !this.stale) return false
    const state = new Uint8Array(this.born.length * 2)
    this.born.forEach((at, index) => { state[index * 2] = at < 0 ? 0 : Math.ceil(since(at, now, ARRIVE) * 255); state[index * 2 + 1] = this.kept[index]! * 255 })
    this.surface.progress(state, this.across, this.down)
    if (!this.kept.includes(1)) this.surface.release(1)
    this.stale = busy
    return busy
  }

  invalidate() { if (!this.frame) this.frame = requestAnimationFrame((now) => { this.frame = 0; this.draw(now) }) }
  private draw(at: number) {
    if (!this.paper) return
    const now = Math.max(at, this.last), dt = Math.min(0.034, this.last ? (now - this.last) / 1000 : 0.016), { camera } = this
    this.last = now
    let opened: Opening | null = null
    if (this.opening) {
      const { from } = this.opening, t = ease(since(this.opening.at ??= now, now, OPEN)), to = this.place(), mix = (a: number, b: number) => a + (b - a) * t
      opened = { x: mix(from.x, to.x), y: mix(from.y, to.y), width: mix(from.width, to.width), height: mix(from.height, to.height) }
      if (!this.cover) camera.cover(opened)
      if (t >= 1) { this.opening = null; camera.fit(true) }
    }
    const moving = camera.step(dt) || !!opened
    if (!moving || this.born.every((born) => born < 0)) this.demand()
    this.move(now)
    const arriving = this.reveal(now), veiled = this.veil.step(dt), covered = this.uncover(now), painting = this.paint(now, covered >= 1)
    this.surface.canvas.style.opacity = String(this.veil.value)
    this.marks.corner = this.corner
    this.marks.partial = !this.small && this.born.some((at) => at < 0)
    this.marks.clear(this.ratio)
    let marking = false
    if (!this.covered && covered < 1) { this.marks.write((row, column, spot, half) => this.written(row, column, spot, half, now), this.veil.value); if (!opened) marking = this.marks.draw(now, dt, !moving) }
    if (!this.covered && covered > 0) { const { x, y, width, height } = opened ?? this.place(), g = this.over.getContext('2d')!; g.globalAlpha = covered; g.drawImage(this.placeholder!.image, x, y, width, height); g.globalAlpha = 1 }
    if (camera.turn.value !== this.turned) this.onTurn(this.turned = camera.turn.value)
    if (this.surface.fault !== this.fault) this.onFault(this.fault = this.surface.fault)
    if (moving || arriving || veiled || painting || marking || this.waiting.size && this.scales[0].limit || this.cover?.gone) this.invalidate()
    else this.last = 0
  }
  private uncover(now: number): number {
    if (!this.cover) return 0
    const read = this.small ? !!this.now : this.born.length > 0 && !this.waiting.size && !!this.source && this.source.progress(this.layer).total > 0 && this.source.progress(this.layer).read === this.source.progress(this.layer).total
    if (this.cover.gone === null && read && !this.awaiting && !this.opening) this.cover.gone = now
    const left = this.cover.gone === null ? 1 : 1 - since(this.cover.gone, now, UNCOVER)
    if (!left) this.cover = null
    return left
  }

  private get corner() { return this.small && this.camera.k > 40 && this.camera.flat ? 14 : 0 }
  private look(): Look {
    const { small, camera: { k, shape: { aspect } }, front } = this, wide = small && k > 26, flat = this.placeholder && !this.placeholder.relief
    return {
      painted: small, scales: this.scales, fade: this.fade, gap: small && k > 8 ? 1 : 0, corner: this.corner, hatch: wide ? 12 : 8,
      front: front && this.before ? { x: front.column + 0.5, y: (front.row + 0.5) * aspect, radius: 0 } : null,
      pictured: !!flat && (small ? !this.now : !this.kept.includes(1) && this.born.some((at) => at < 0 || at > this.last - ARRIVE))
    }
  }
  private paint(now: number, hidden: boolean): boolean {
    if (this.front && now - this.front.at >= FRONT) this.front = this.before = null
    if (this.covered) return false
    const look = this.look()
    if (look.front) look.front.radius = this.spread(now)
    if (hidden) { this.surface.wipe(); return false }
    this.surface.draw(this.camera, look, this.paper, this.ratio)
    return !!this.front
  }
  private written(row: number, column: number, at: Spot, half: { w: number; h: number }, now: number): Written | null {
    const { source, layer, front, before, camera } = this, i = row * this.columns + column
    if (!this.small) {
      if (!source?.has(layer, row, column) || !this.scales[0].limit || this.born[Math.floor(row / TILE) * this.across + Math.floor(column / TILE)]! < 0) return null
      const value = source.at(layer, row, column)
      return { voice: { source, layer }, ink: value === null ? null : colour(value, this.scales[0]), passing: false }
    }
    if (!this.now) return null
    let shown = this.now, passing = false
    if (front && before) {
      const middle = camera.project(front.column + 0.5, (front.row + 0.5) * camera.shape.aspect), radius = this.spread(now) * camera.k, dx = Math.abs(at.x - middle.x), dy = Math.abs(at.y - middle.y)
      if (Math.hypot(dx + half.w, dy + half.h) > radius) {
        const outside = Math.hypot(Math.max(0, dx - half.w), Math.max(0, dy - half.h)) >= radius, alike = [0, 1, 2, 3].every((n) => before.paint[i * 4 + n] === this.now!.paint[i * 4 + n])
        passing = !outside && !alike
        if (outside || passing && Math.hypot(dx, dy) >= radius) shown = before
      }
    }
    const voice = shown.voices[i], state = shown.paint[i * 4 + 3]
    return voice && state ? { voice, ink: state === HAS ? shown.paint.subarray(i * 4, i * 4 + 3) : null, passing } : null
  }

  snapshot(longest: number): Snapshot | null {
    const { source, camera } = this
    if (!source?.planes[this.layer] || source.count(this.layer) < source.tiles || this.waiting.size) return null
    const relief = camera.lean.target > 0, { rows, columns, aspect } = camera.shape
    if (relief && !camera.land) return null
    const from = relief ? camera.portrait() : { width: columns, height: rows * aspect, at: null }, shape = from.height / from.width
    const width = Math.round(shape > 1 ? longest / shape : longest), height = Math.max(1, Math.round(width * shape))
    const draw = (scheme: Scheme) => {
      const out = Object.assign(document.createElement('canvas'), { width, height }), g = out.getContext('2d')!
      if (from.at) { g.drawImage(this.portray(from.at(width * FINE, height * FINE), scheme), 0, 0, width, height); soften(g, width, height) }
      else g.putImageData(this.flatten(scheme, width, height), 0, 0)
      return out.toDataURL('image/webp', 0.9)
    }
    return { src: { light: draw('light'), dark: draw('dark') }, shape, relief }
  }
  private flatten(scheme: Scheme, width: number, height: number) {
    const { rows, columns } = this, plane = this.source!.planes[this.layer]!, image = new ImageData(width, height)
    for (let y = 0, p = 0; y < height; y++) for (let x = 0; x < width; x++, p += 4) {
      const value = plane.get(Math.floor(y / height * rows), Math.floor(x / width * columns))
      if (!Number.isNaN(value)) image.data.set([...colour(value, { ...this.scales[0], scheme }), 255], p)
    }
    return image
  }
  private portray(camera: Camera, scheme: Scheme) {
    const scales = this.scales.map((scale) => ({ ...scale, scheme })) as [Scale, Scale], { small, now } = this, { width, height } = camera, out = new OffscreenCanvas(width, height)
    if (small && now) this.surface.paint(0, this.recolour(scheme))
    const image = this.surface.capture(camera, { ...this.look(), scales, front: null, gap: 0, corner: 0, pictured: false }, paperOf(scheme, this.frameElement).paper, width, height)
    if (small && now) this.surface.paint(0, now.paint)
    if (image) out.getContext('2d')!.putImageData(image, 0, 0)
    return out
  }
  private recolour(scheme: Scheme) {
    const paint = this.now!.paint.slice(), plane = this.source!.planes[this.layer]!.dense()
    for (let i = 0; i < plane.length; i++) if (!Number.isNaN(plane[i]!)) paint.set(colour(plane[i]!, { ...this.scales[0], scheme }).map(Math.round), i * 4)
    return paint
  }
  dispose() { cancelAnimationFrame(this.frame); this.unsubscribe(); this.surface.onLost = () => {}; this.surface.reset() }
}
