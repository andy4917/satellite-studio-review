import type { Cell, LayerName, Overlay } from '../state/study'
import { Camera, type Spot } from './camera'
import { colour, type Rgb, type Scale, type Scheme } from './colour'
import type { Earth } from './earth'
import type { Insets } from './grid'
import { Ground, type Reading } from './ground'
import { namesOf } from './names'
import type { Land } from './land'
import { whyEmpty } from './layers'
import { Marks, type History, type Labels, type Theme, type Voice, type Written } from './marks'
import type { GridSource } from './source'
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
const FRONT = 420, OPEN = 280, UNCOVER = 200
const BEHIND = 0.5, FORMER = 0.3
const FINE = 2
/** 목록에 놓이는 그림의 너비. 줄과 빗금은 이 크기에서 1px로 보이게 그린다. */
const SHOWN = 440
const MOVING_MS = 5
/** 아직 바꾸지 않은 큰 지도는 파면이 어디에도 닿지 않은 것과 같다. */
const NOWHERE = { x: -1, y: -1, radius: 0 }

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

export class MapRenderer {
  onHover: (hover: Hover | null) => void = () => {}
  onBox: (box: { row: number; column: number; height: number; width: number }) => void = () => {}
  onView: (view: View) => void = () => {}
  onTurn: (turn: number) => void = () => {}
  onFault: (fault: Fault | null) => void = () => {}
  onGround: (reading: Reading | null) => void = () => {}

  readonly camera = new Camera()
  private readonly surface = surface()
  private readonly ground = new Ground(this.surface)
  private readonly marks: Marks
  private grounded = false
  private readonly laid = new Spring(0, 9)
  private laidKey = ''
  private reading: Reading | null = null
  private paper!: Paper
  private scheme: Scheme = 'light'
  private ratio = 1
  private covered = false
  private source: GridSource | null = null
  private unsubscribe = () => {}
  private layer: LayerName = 'value'
  private scales: [Scale, Scale] = [{ layer: 'value', limit: 0, scheme: 'light' }, { layer: 'value', limit: 0, scheme: 'light' }]

  // 고른 칸에서 퍼지는 파면이 지나간 자리만 새 모습이 된다. 두 값 사이의 색은 어떤 값도 아니므로 만들지 않는다.
  private now: Shown | null = null
  private before: Shown | null = null
  private front: { at: number; row: number; column: number } | null = null
  private origin: Cell = { row: 0, column: 0 }

  private readonly waiting = new Set<number>()
  private held = false
  private bare = false
  private past = false
  private basis = ''
  private still = false

  private placeholder: Placeholder | null = null
  private cover: { gone: number | null } | null = null
  private readonly veil = new Spring(1)
  private opening: { at: number | null; from: Opening } | null = null
  private turned = 0
  private fault: Fault | null = null
  private frame = 0
  private last = 0

  constructor(private readonly frameElement: HTMLElement, private readonly over: HTMLCanvasElement) {
    this.surface.reset()
    frameElement.prepend(this.surface.canvas)
    this.marks = new Marks(over.getContext('2d')!, this.camera)
    this.camera.onView = () => { this.onView({ scale: Math.exp(this.camera.zoom.target), fitted: this.camera.fitted }); this.invalidate() }
    this.surface.onLost = () => { this.ground.clear(); this.surface.shape(this.rows, this.columns, this.small); this.refill() }
    this.ground.onChange = () => this.invalidate()
  }

  private get rows() { return this.camera.shape.rows }
  private get columns() { return this.camera.shape.columns }
  private get small() { return this.rows * this.columns <= SMALL }

  setTheme(scheme: Scheme, reduced: boolean) {
    const { theme, paper } = paperOf(scheme, this.frameElement)
    this.marks.theme = theme
    this.paper = paper
    this.scheme = scheme
    this.camera.reduced = reduced
    this.scales[1] = { ...this.scales[1], scheme }
    this.dye(this.scales[0])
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
    this.held = this.past = false
    this.now = this.before = this.front = null
    this.camera.fit(true)
  }

  /** 다 읽은 지도를 받는다. basis가 앞과 같으면 값도 같으므로 움직임 없이 바꾼다. */
  show(source: GridSource | null, scale: Omit<Scale, 'scheme'>, origin: Cell | null, basis: string) {
    if (source === this.source && scale.layer === this.layer) return this.dye(scale)
    this.unsubscribe()
    this.still = basis === this.basis && scale.layer === this.layer
    this.basis = basis
    this.origin = origin ?? { row: (this.rows - 1) / 2, column: (this.columns - 1) / 2 }
    this.retire()
    this.source = this.marks.source = source
    this.layer = this.marks.layer = scale.layer
    this.unsubscribe = source?.subscribe(() => this.invalidate()) ?? (() => {})
    this.scales[0] = { ...scale, scheme: this.scheme }
    this.take()
  }
  private retire() {
    this.waiting.clear()
    if (this.small) return
    if (!this.held) { this.surface.release(0); return }
    this.surface.release(1)
    this.surface.swap()
    this.scales[1] = this.scales[0]
    this.held = false
    this.past = true
  }
  private take() {
    const { source } = this
    if (source && this.small) this.change(this.still)
    else if (source) for (let index = 0; index < source.tiles; index++) this.waiting.add(index)
    this.report()
    this.invalidate()
  }
  private refill() {
    this.held = this.past = false
    if (this.placeholder) this.setPlaceholder(this.placeholder)
    this.front = this.before = null
    if (!this.small) this.take()
    else if (this.now) this.surface.paint(0, this.now.paint)
    this.invalidate()
  }
  private dye(scale: Omit<Scale, 'scheme'>) {
    const [{ limit, scheme }] = this.scales, changed = scale.limit !== limit || scheme !== this.scheme
    this.scales[0] = { ...scale, scheme: this.scheme }
    if (this.small && this.source && (changed || !this.now)) this.change(true)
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
  /** bare는 아직 보일 지도가 없다는 뜻이다. 지난번 그림만 흐리게 남기고 지명과 표시는 지도와 함께 나온다. */
  setFaded(faded: boolean, bare: boolean) {
    this.bare = bare
    this.veil.target = bare ? this.placeholder ? FORMER : 0 : faded ? BEHIND : 1
    if (this.camera.reduced || bare && !this.placeholder) this.veil.jump(this.veil.target)
    this.invalidate()
  }
  setHistory(history: History | null) { this.marks.history = history; this.invalidate() }
  setLand(land: Land | null, times: number) {
    const { camera } = this, up = !!land
    if (land) { if (camera.land) camera.rise.target = times; else camera.rise.jump(times); camera.land = land }
    if (up !== camera.lean.target > 0) camera.stand(up, !!this.cover && !this.cover.gone)
    else if (up && camera.fitted) camera.fit()
    this.invalidate()
  }
  setGround(earth: Earth | null, on: boolean) {
    if (earth !== this.marks.earth) {
      this.marks.earth = earth
      this.marks.named = null
      this.ground.foreign = false
      if (earth) void namesOf(earth, this.rows, this.columns).then((named) => { if (earth === this.marks.earth) { this.marks.named = named; this.ground.foreign = !named.home; this.invalidate() } })
    }
    this.grounded = on && !!earth
    if (this.grounded) this.ground.use(earth)
    else this.ground.clear()
    this.invalidate()
  }
  reground() { this.ground.retry() }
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

  /** 지금 창에서 지도가 보이는 자리. */
  room(): Opening {
    const { camera, rows, columns } = this, { x, y, w, h } = camera.clear
    if (camera.fitted) return this.place()
    if (!camera.flat) return { x, y, width: w, height: h }
    const from = camera.project(0, 0), to = camera.project(columns, rows * camera.shape.aspect), left = clamp(from.x, x, x + w), top = clamp(from.y, y, y + h)
    return { x: left, y: top, width: clamp(to.x, x, x + w) - left, height: clamp(to.y, y, y + h) - top }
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

  private move(now: number) {
    const { source, layer } = this, plane = source?.planes[layer], from = performance.now()
    if (!plane || !this.waiting.size) return
    for (const index of this.waiting) {
      this.surface.store(plane, source!.tile(index))
      this.waiting.delete(index)
      if (performance.now() - from > MOVING_MS) break
    }
    if (this.waiting.size) return
    this.held = true
    this.front = this.still || this.camera.reduced || !this.past && this.placeholder ? null : { at: now, ...this.origin }
  }

  /** 배경 지도는 보이는 만큼만 읽어 칸의 좌표에 맞춰 한 장으로 깐다. 입체에서는 같은 장이 땅의 높이를 따라간다. */
  private settle(dt: number): boolean {
    const { ground, camera, laid } = this
    if (this.grounded && !this.covered) {
      const { left, right, top, bottom } = camera.seen, { aspect } = camera.shape, plan = camera.flat ? null : camera.land?.plan
      const region = { left, right, top: top / aspect, bottom: bottom / aspect }
      if (plan) Object.assign(region, { left: Math.max(left, plan.column), right: Math.min(right, plan.column + plan.columns * plan.step), top: Math.max(region.top, plan.row), bottom: Math.min(region.bottom, plan.row + plan.rows * plan.step / aspect) })
      if (region.right > region.left && region.bottom > region.top) {
        ground.look(region, Math.exp(camera.zoom.target), this.ratio)
        const key = [region.left, region.right, region.top, region.bottom, camera.k, this.ratio, ground.times].join()
        if (key !== this.laidKey) { this.laidKey = key; this.surface.lay(ground.over(region), region, (region.right - region.left) * camera.k * this.ratio, (region.bottom - region.top) * aspect * camera.k * this.ratio) }
      }
    }
    const reading = this.grounded ? ground.reading : null
    if (reading !== this.reading) this.onGround(this.reading = reading)
    if (reading !== 'reading') { laid.target = reading === 'ready' ? 1 : 0; if (camera.reduced) laid.jump(laid.target) }
    camera.bleed = laid.target > 0
    const moving = laid.step(dt)
    this.marks.grounded = laid.value
    if (!this.grounded && !laid.value && this.laidKey) { ground.clear(); this.surface.clearEarth(); this.laidKey = '' }
    return moving
  }

  invalidate() { if (!this.frame) this.frame = requestAnimationFrame((now) => { this.frame = 0; this.draw(now) }) }
  private draw(at: number) {
    if (!this.paper) return
    // 크기를 바꾸며 바로 그린 다음에 오는 장면은 그보다 이른 시각을 들고 올 수 있다. 되돌아가면 움직이던 것이 뒤로 튄다.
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
    this.move(now)
    const veiled = [this.veil.step(dt), this.settle(dt)].some(Boolean), covered = this.uncover(now), painting = this.paint(now, covered >= 1)
    this.surface.canvas.style.opacity = String(this.veil.value)
    this.marks.corner = this.corner
    this.marks.clear(this.ratio)
    let marking = false
    if (!this.covered && covered < 1 && !this.bare) { this.marks.write((row, column, spot, half) => this.written(row, column, spot, half, now), this.veil.value); if (!opened) marking = this.marks.draw(now, dt, !moving) }
    if (!this.covered && covered > 0) { const { x, y, width, height } = opened ?? this.place(), g = this.over.getContext('2d')!; g.save(); g.globalAlpha = covered * this.veil.value; if (!this.placeholder!.relief) { g.beginPath(); g.roundRect(x, y, width, height, this.corner); g.clip() } g.drawImage(this.placeholder!.image, x, y, width, height); g.restore() }
    if (camera.turn.value !== this.turned) this.onTurn(this.turned = camera.turn.value)
    if (this.surface.fault !== this.fault) this.onFault(this.fault = this.surface.fault)
    if (moving || veiled || painting || marking || this.waiting.size || this.cover?.gone) this.invalidate()
    else this.last = 0
  }
  private uncover(now: number): number {
    if (!this.cover) return 0
    if (this.cover.gone === null && (this.now || this.held) && !this.opening) this.cover.gone = now
    const left = this.cover.gone === null ? 1 : 1 - since(this.cover.gone, now, UNCOVER)
    if (!left) this.cover = null
    return left
  }

  private get corner() { const { camera } = this; return clamp(camera.k / 4, 8, 14) * (camera.flat ? 1 : 1 - camera.raised) }
  private look(): Look {
    const names = this.marks.readable ? 0 : this.laid.value, { small, camera: { k, shape: { aspect } }, front } = this, wide = small && k > 26, flat = this.placeholder && !this.placeholder.relief
    return {
      painted: small, scales: this.scales, held: [this.held, this.past], gap: small && k > 8 ? 1 : 0, corner: this.corner, hatch: wide ? 12 : 8,
      earth: this.laid.value > 0 ? { on: this.laid.value, names } : null,
      front: front ? { x: front.column + 0.5, y: (front.row + 0.5) * aspect, radius: 0 } : small || this.held ? null : NOWHERE,
      pictured: !!flat && !this.now && !this.held && !this.past
    }
  }
  private paint(now: number, hidden: boolean): boolean {
    if (this.front && now - this.front.at >= FRONT) this.front = this.before = null
    if (this.held && this.past && !this.front) { this.surface.release(1); this.past = false }
    if (this.covered) return false
    const look = this.look()
    if (look.front && this.front) look.front.radius = this.spread(now)
    if (hidden) { this.surface.wipe(); return false }
    this.surface.draw(this.camera, look, this.paper, this.ratio)
    return !!this.front
  }
  private written(row: number, column: number, at: Spot, half: { w: number; h: number }, now: number): Written | null {
    const { source, layer, front, before, camera } = this, i = row * this.columns + column
    if (!this.small) {
      if (!source || !this.held || front) return null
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
    if (!source?.planes[this.layer] || this.waiting.size) return null
    const relief = camera.lean.target > 0, { rows, columns, aspect } = camera.shape
    if (relief && !camera.land) return null
    const from = relief ? camera.portrait() : { width: columns, height: rows * aspect, at: null }, shape = from.height / from.width
    const width = Math.round(shape > 1 ? longest / shape : longest), height = Math.max(1, Math.round(width * shape))
    const draw = (scheme: Scheme) => {
      const out = Object.assign(document.createElement('canvas'), { width, height }), g = out.getContext('2d')!
      if (from.at) { g.imageSmoothingQuality = 'high'; g.drawImage(this.portray(from.at(SHOWN, SHOWN * shape), width * FINE / SHOWN, scheme), 0, 0, width, height) }
      else g.putImageData(this.flatten(scheme, width, height), 0, 0)
      return out.toDataURL('image/webp', 0.86)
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
  private portray(camera: Camera, ratio: number, scheme: Scheme) {
    const scales = this.scales.map((scale) => ({ ...scale, scheme })) as [Scale, Scale], { small, now } = this, width = Math.round(camera.width * ratio), height = Math.round(camera.height * ratio), out = new OffscreenCanvas(width, height)
    if (small && now) this.surface.paint(0, this.recolour(scheme))
    const image = this.surface.capture(camera, { ...this.look(), scales, front: null, gap: 0, corner: 0, pictured: false, earth: null }, paperOf(scheme, this.frameElement).paper, ratio, width, height)
    if (small && now) this.surface.paint(0, now.paint)
    if (image) out.getContext('2d')!.putImageData(image, 0, 0)
    return out
  }
  private recolour(scheme: Scheme) {
    const paint = this.now!.paint.slice(), plane = this.source!.planes[this.layer]!.dense()
    for (let i = 0; i < plane.length; i++) if (!Number.isNaN(plane[i]!)) paint.set(colour(plane[i]!, { ...this.scales[0], scheme }).map(Math.round), i * 4)
    return paint
  }
  dispose() { cancelAnimationFrame(this.frame); this.ground.onChange = () => {}; this.ground.clear(); this.unsubscribe(); this.surface.onLost = () => {}; this.surface.reset() }
}
