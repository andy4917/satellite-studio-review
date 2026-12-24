import type { Cell, LayerName, Overlay } from '../state/study'
import { num, signed } from '../engine/text'
import { CATEGORIES, whyEmpty, wording } from './layers'
import { colour, inkOn, type Scale, type Scheme } from './colour'
import { TILE, type GridSource, type Tile } from './source'

/** 임계 감쇠 스프링. 목표가 중간에 바뀌면 지금 위치와 속도에서 이어 간다. */
class Spring {
  velocity = 0
  constructor(public value: number, public target = value, private readonly rate = 22) {}
  step(dt: number, rate = this.rate): boolean {
    const offset = this.value - this.target
    if (Math.abs(offset) < 1e-4 && Math.abs(this.velocity) < 1e-3) { this.value = this.target; this.velocity = 0; return false }
    const pull = (this.velocity + rate * offset) * dt, decay = Math.exp(-rate * dt)
    this.velocity = (this.velocity - rate * pull) * decay
    this.value = this.target + (offset + pull) * decay
    return true
  }
  jump(value: number) { this.value = this.target = value; this.velocity = 0 }
}

export interface Hover { cell: Cell; loaded: boolean; value: number | null; samples: number | null; why: string | null }
/** 구역의 경계선과 번호를 달 칸. 화면을 옮길 때마다 다시 구하지 않는다. */
function outlineOf(labels: Int32Array, rows: number, columns: number) {
  const edges: number[] = [], sums = new Map<number, { row: number; column: number; n: number; best: number; distance: number }>()
  // 이어지는 경계는 한 줄로 잇는다.
  for (let row = 1; row < rows; row++) for (let column = 0, from = -1; column <= columns; column++) {
    const split = column < columns && labels[(row - 1) * columns + column] !== labels[row * columns + column]
    if (split && from < 0) from = column
    else if (!split && from >= 0) { edges.push(from, row, column, row); from = -1 }
  }
  for (let column = 1; column < columns; column++) for (let row = 0, from = -1; row <= rows; row++) {
    const split = row < rows && labels[row * columns + column - 1] !== labels[row * columns + column]
    if (split && from < 0) from = row
    else if (!split && from >= 0) { edges.push(column, from, column, row); from = -1 }
  }
  for (let i = 0; i < labels.length; i++) if (labels[i]) {
    const sum = sums.get(labels[i]!) ?? { row: 0, column: 0, n: 0, best: -1, distance: Infinity }
    sum.row += Math.floor(i / columns); sum.column += i % columns; sum.n++
    sums.set(labels[i]!, sum)
  }
  // 중심에 가장 가까운, 실제로 그 구역에 속한 칸에 번호를 단다.
  for (let i = 0; i < labels.length; i++) if (labels[i]) {
    const sum = sums.get(labels[i]!)!, distance = (Math.floor(i / columns) - sum.row / sum.n) ** 2 + (i % columns - sum.column / sum.n) ** 2
    if (distance < sum.distance) { sum.distance = distance; sum.best = i }
  }
  return { labels, edges, tags: [...sums].map(([label, sum]) => ({ label, cell: sum.best })) }
}
export interface Labels { regions?: Int32Array; covered?: Int32Array }
/** 종이 조각이 덮고 있는 가장자리. 전체 보기는 그 안쪽을 기준으로 맞춘다. */
export interface Insets { left: number; top: number; right: number; bottom: number }
interface Theme { field: string; paper: string; ink: string; muted: string; hatch: string; faint: string; pins: string[]; font: string }
/** 지도 둘레의 번호. 위는 열, 왼쪽은 행이다. */
const RULER = { top: 22, left: 38 }
/** 칸에 적힌 값이 어디서 왔는지. */
interface Voice { source: GridSource; layer: LayerName }
/** 칸마다 보이는 색과 그 색이 나온 값의 출처. 숫자와 색이 따로 바뀌지 않도록 늘 함께 바꾼다. */
interface Look { paint: Float32Array; voices: Array<Voice | undefined> }
/** 칸이 몇 개뿐인 지도에서 칸마다 그리는 날짜별 변위. 모든 칸이 같은 눈금을 쓴다. */
export interface History { at: number[]; values: Array<ArrayLike<number | null>>; low: number; high: number; used: boolean[] }
export interface Opening { x: number; y: number; width: number; height: number }

const SMALL = 4096
/** 전체 보기에서 칸 하나가 이보다 커지지 않는다. 몇 칸뿐인 자료가 화면을 덮는 색 덩어리가 되지 않게 하되, 넓은 창에서는 함께 커진다. */
const widest = (w: number, h: number) => clamp(Math.min(w, h) * 0.5, 148, 260)
const FRONT = 280
const ease = (t: number) => 1 - (1 - t) ** 3
const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value))
/** 시작하고 지난 정도, 0에서 1. 장면의 시각은 그 장면을 준비한 때라, 화면이 바쁘면 방금 적은 시작보다 앞선다. */
const since = (start: number, now: number, length: number) => clamp((now - start) / length, 0, 1)

export class MapRenderer {
  onHover: (hover: Hover | null) => void = () => {}
  onSelect: (cell: Cell, additive: boolean) => void = () => {}
  onBox: (box: { row: number; column: number; height: number; width: number }) => void = () => {}
  onView: (view: { scale: number; fitted: boolean }) => void = () => {}
  mode: 'pan' | 'cell' | 'box' = 'pan'

  private readonly base: CanvasRenderingContext2D
  private readonly over: CanvasRenderingContext2D
  private theme!: Theme
  private scheme: Scheme = 'light'
  private reduced = false
  private width = 1
  private height = 1
  private ratio = 1
  private rows = 1
  private columns = 1
  private aspect = 1

  // 화면 = (세계 − 원점) × 배율. 배율은 로그 공간에서 움직인다.
  private readonly zoom = new Spring(0)
  private readonly originX = new Spring(0)
  private readonly originY = new Spring(0)
  private anchor: { sx: number; sy: number; wx: number; wy: number } | null = null
  private fitted = true
  private insets: Insets[] = [{ left: 0, top: 0, right: 0, bottom: 0 }]
  private placeholder: CanvasImageSource | null = null
  private notes: { key: string; list: Array<{ x: number; y: number; text: string }> } = { key: '', list: [] }
  private glide: { x: number; y: number } | null = null

  private source: GridSource | null = null
  private unsubscribe = () => {}
  private layer: LayerName = 'value'
  private scale: Scale = { layer: 'value', limit: 1, scheme: 'light' }

  // 작은 격자는 고른 칸에서 퍼지는 파면이 지나간 자리만 새 모습이 된다. 두 값 사이의 색은 어떤 값도 아니므로 만들지 않는다.
  private now: Look | null = null
  private before: Look | null = null
  private front: { at: number; row: number; column: number } | null = null
  private origin: Cell = { row: 0, column: 0 }
  private history: History | null = null
  /** 처음 화면의 그림 자리에서 지도 자리로 펼쳐지는 중. */
  private opening: { at: number | null; from: Opening } | null = null
  private readonly images = new Map<number, { canvas: OffscreenCanvas; born: number }>()
  private readonly older = new Map<number, OffscreenCanvas>()
  private fade = 0.6

  private selected: Cell | null = null
  private readonly reticleX = new Spring(0, 0, 30)
  private readonly reticleY = new Spring(0, 0, 30)
  private readonly reticleOn = new Spring(0, 0, 24)
  private ping = -1
  private hovered: Cell | null = null
  private pins: Cell[] = []
  private reference: { cell: Cell; changed: boolean } | null = null
  private overlay: Overlay = {}
  private labels: Labels = {}
  private outline: { labels: Int32Array; edges: number[]; tags: Array<{ label: number; cell: number }> } | null = null
  private box: { from: Cell; to: Cell } | null = null

  private frame = 0
  private last = 0
  private hatch: CanvasPattern | null = null
  private hatchWide: CanvasPattern | null = null
  private wantKey = ''

  constructor(private readonly baseCanvas: HTMLCanvasElement, private readonly overCanvas: HTMLCanvasElement) {
    this.base = baseCanvas.getContext('2d')!
    this.over = overCanvas.getContext('2d')!
  }

  // ── 입력 상태 ──
  setTheme(scheme: Scheme, reduced: boolean) {
    const style = getComputedStyle(this.baseCanvas)
    const read = (name: string) => style.getPropertyValue(name).trim()
    this.theme = {
      field: read('--pane'), paper: read('--card'), ink: read('--ink'), muted: read('--ink-2'), hatch: read('--hatch'), faint: read('--fill-2'),
      pins: [read('--pin-1'), read('--pin-2'), read('--pin-3')], font: style.fontFamily
    }
    this.scheme = scheme
    this.reduced = reduced
    this.hatch = this.pattern(8, 1)
    this.hatchWide = this.pattern(12, 1)
    this.setScale({ ...this.scale, scheme })
  }

  private pattern(size: number, weight: number) {
    const canvas = new OffscreenCanvas(size, size)
    const g = canvas.getContext('2d')!
    g.strokeStyle = this.theme.hatch
    g.lineWidth = weight
    g.beginPath()
    for (const shift of [-size, 0, size]) { g.moveTo(shift, size); g.lineTo(shift + size, 0) }
    g.stroke()
    return this.base.createPattern(canvas, 'repeat')
  }

  /** 색을 정하기 전에 크기만 먼저 안다. */
  fresh(width: number, height: number, ratio: number) { Object.assign(this, { width, height, ratio }) }
  /** 처음 화면의 그림이 있던 자리에서 시작한다. 같은 캔버스가 그 자리에서 커지므로 그림이 두 겹이 되지 않는다. */
  openFrom(from: Opening) { if (!this.reduced) { this.opening = { at: null, from }; this.invalidate() } }
  resize(width: number, height: number, ratio: number) {
    // 최대화하거나 되돌릴 때는 한 번에 크게 바뀐다. 지도가 있던 자리에서 새 자리로 이어지고, 가장자리를 끄는 동안에는 바로 따라온다.
    const first = this.width === 1, leap = Math.abs(width - this.width) > 60 || Math.abs(height - this.height) > 60
    const [wx, wy] = [this.originX.value + this.width / 2 / this.k, this.originY.value + this.height / 2 / this.k]
    Object.assign(this, { width: Math.max(1, width), height: Math.max(1, height), ratio })
    for (const canvas of [this.baseCanvas, this.overCanvas]) {
      canvas.width = Math.round(width * ratio)
      canvas.height = Math.round(height * ratio)
    }
    if (first || this.fitted) this.fit(first || !leap)
    else { this.originX.jump(wx - width / 2 / this.k); this.originY.jump(wy - height / 2 / this.k) }
    // 크기 변경은 캔버스를 비운다. 같은 프레임에 다시 그려 깜빡임을 막는다.
    this.draw(performance.now())
  }

  setGrid(rows: number, columns: number, aspect: number) {
    if (this.rows === rows && this.columns === columns && this.aspect === aspect) return
    Object.assign(this, { rows, columns, aspect })
    this.images.clear(); this.older.clear()
    this.now = this.before = this.front = null
    this.fit(true)
  }

  /** same: 이미 그린 것과 같은 값을 다른 곳에서 읽는다. 흐려지지 않고 이어진다. */
  setSource(source: GridSource | null, origin: Cell | null, same = false) {
    if (source === this.source) return
    this.fade = same ? 1 : 0.6
    this.unsubscribe()
    this.source = source
    this.wantKey = ''
    if (this.small) this.origin = origin ?? { row: (this.rows - 1) / 2, column: (this.columns - 1) / 2 }
    else {
      for (const [index, { canvas }] of this.images) this.older.set(index, canvas)
      this.images.clear()
    }
    this.unsubscribe = source?.subscribe((tile, layer) => { if (tile && layer === this.layer) this.arrived(tile); else this.invalidate() }) ?? (() => {})
    if (source) for (let i = 0; i < source.tiles; i++) if (source.isLoaded(this.layer, i)) this.arrived(source.tile(i))
    this.invalidate()
  }

  setLayer(layer: LayerName) {
    if (layer === this.layer) return
    this.layer = layer
    this.wantKey = ''
    if (!this.small) { this.older.clear(); this.images.clear() }
    this.invalidate()
  }

  setScale(scale: Scale) {
    const { layer, limit } = this.scale, changed = scale.layer !== layer || scale.limit !== limit || scale.scheme !== this.scale.scheme
    this.scale = { ...scale, scheme: this.scheme }
    if (!changed && this.now) return
    if (!this.source) return this.invalidate()
    // 색 범위를 끄는 동안에는 손을 바로 따라오고, 볼 것을 바꿀 때만 파면이 지나간다.
    if (this.small) this.change(scale.layer === layer && this.now?.voices[0]?.source === this.source)
    else for (let i = 0; i < this.source.tiles; i++) if (this.source.isLoaded(this.layer, i)) this.paint(this.source.tile(i), false)
    this.invalidate()
  }

  /** 종이 조각이 열리고 닫히면 그리던 지도를 그대로 두고 시점만 옮긴다. */
  setInsets(next: Insets[], instant: boolean) {
    if (JSON.stringify(next) === JSON.stringify(this.insets)) return
    this.insets = next
    if (this.fitted) this.fit(instant)
    else if (this.selected) this.reveal(this.selected)
    this.invalidate()
  }
  /** 새 값을 읽는 동안 깔아 둘, 앞서 저장한 그림. 오래 걸리면 흐려진다. */
  setPlaceholder(image: CanvasImageSource | null) { this.placeholder = image; this.invalidate() }
  /** 지금 층을 자료 전체가 들어가는 작은 그림으로 남긴다. 밝은 화면과 어두운 화면의 그림을 함께 만든다. 값이 없는 칸은 비워 바탕이 비치게 한다. */
  snapshot(longest: number): Record<Scheme, string> | null {
    const { source, rows, columns, aspect } = this
    const plane = source?.planes[this.layer]
    if (!source || !plane || source.count(this.layer) < source.tiles) return null
    const shape = rows * aspect / columns
    const width = Math.round(shape > 1 ? longest / shape : longest), height = Math.max(1, Math.round(width * shape))
    const draw = (scheme: Scheme) => {
      const out = document.createElement('canvas')
      Object.assign(out, { width, height })
      const g = out.getContext('2d')!, image = g.createImageData(width, height)
      for (let y = 0, p = 0; y < height; y++) for (let x = 0; x < width; x++, p += 4) {
        const value = plane[Math.floor(y / height * rows) * columns + Math.floor(x / width * columns)]!
        if (Number.isNaN(value)) continue
        const rgb = colour(value, { ...this.scale, scheme })
        image.data[p] = rgb[0]; image.data[p + 1] = rgb[1]; image.data[p + 2] = rgb[2]; image.data[p + 3] = 255
      }
      g.putImageData(image, 0, 0)
      return out.toDataURL('image/webp', 0.9)
    }
    return { light: draw('light'), dark: draw('dark') }
  }
  /** 전체 보기에서 지도가 놓일 자리. 처음 화면의 그림이 여기로 펼쳐진다. */
  place() {
    const { x, y, w, h } = this.clear, k = this.fitScale, width = this.columns * k, height = this.rows * this.aspect * k
    return { x: x + (w - width) / 2, y: y + (h - height) / 2, width, height }
  }
  /** 눌러서 고른 자리에서 고리가 한 번 퍼진다. 방향키로 옮길 때는 부르지 않는다. */
  ring() { if (!this.reduced) this.ping = performance.now() }

  setSelected(cell: Cell | null) {
    const before = this.selected
    this.selected = cell
    if (cell) {
      const [x, y] = [cell.column + 0.5, (cell.row + 0.5) * this.aspect]
      if (!before || this.reduced) { this.reticleX.jump(x); this.reticleY.jump(y) } else { this.reticleX.target = x; this.reticleY.target = y }
      if (!before || before.row !== cell.row || before.column !== cell.column) {
        this.reveal(cell)
      }
    }
    this.reticleOn.target = cell ? 1 : 0
    if (this.reduced) this.reticleOn.jump(this.reticleOn.target)
    this.invalidate()
  }

  setMarks(marks: { pins: Cell[]; reference: { cell: Cell; changed: boolean } | null; overlay: Overlay; labels: Labels }) {
    Object.assign(this, marks)
    this.invalidate()
  }

  // ── 시점 ──
  private get k() { return Math.exp(this.zoom.value) }
  private get small() { return this.rows * this.columns <= SMALL }
  /** 가려지지 않은 자리. 여러 곳이면 지도가 가장 크게 들어가는 곳이다. */
  private get clear() {
    const rooms = this.insets.map(({ left, top, right, bottom }) => ({ x: left + RULER.left, y: top + RULER.top, w: Math.max(80, this.width - left - right - RULER.left), h: Math.max(80, this.height - top - bottom - RULER.top) }))
    return rooms.reduce((best, room) => this.scaleIn(room) > this.scaleIn(best) * 1.02 ? room : best)
  }
  private scaleIn({ w, h }: { w: number; h: number }) { return Math.min(w / this.columns, h / (this.rows * this.aspect), widest(w, h) / Math.max(1, this.aspect)) }
  private get fitScale() { return this.scaleIn(this.clear) }

  fit(instant = false) {
    const k = Math.max(1e-4, this.fitScale), { x, y, w, h } = this.clear
    this.fitted = true
    this.moveTo(Math.log(k), this.columns / 2 - (x + w / 2) / k, this.rows * this.aspect / 2 - (y + h / 2) / k, instant)
  }

  private moveTo(zoom: number, x: number, y: number, instant = false) {
    this.anchor = null
    this.glide = null
    if (instant || this.reduced) { this.zoom.jump(zoom); this.originX.jump(x); this.originY.jump(y) }
    else { this.zoom.target = zoom; this.originX.target = x; this.originY.target = y }
    this.onView({ scale: Math.exp(zoom), fitted: this.fitted })
    this.invalidate()
  }

  zoomBy(factor: number, sx = this.clear.x + this.clear.w / 2, sy = this.clear.y + this.clear.h / 2) {
    const target = clamp(this.zoom.target + Math.log(factor), Math.log(this.fitScale * 0.5), Math.log(Math.max(240, this.fitScale * 1.6)))
    this.fitted = false
    this.glide = null
    this.anchor = { sx, sy, wx: this.originX.value + sx / this.k, wy: this.originY.value + sy / this.k }
    this.zoom.target = target
    if (this.reduced) this.zoom.jump(target)
    this.onView({ scale: Math.exp(target), fitted: false })
    this.invalidate()
  }

  private reveal(cell: Cell) {
    // 전체 보기에서는 모든 칸이 이미 보인다.
    if (this.fitted) return
    const k = Math.exp(this.zoom.target)
    const [x, y] = [(cell.column + 0.5 - this.originX.target) * k, ((cell.row + 0.5) * this.aspect - this.originY.target) * k]
    const room = this.clear, margin = Math.min(48, room.w / 6, room.h / 6)
    const [x0, x1, y0, y1] = [room.x + margin, room.x + room.w - margin, room.y + margin, room.y + room.h - margin]
    const dx = x < x0 ? x - x0 : x > x1 ? x - x1 : 0
    const dy = y < y0 ? y - y0 : y > y1 ? y - y1 : 0
    if (!dx && !dy) return
    this.fitted = false
    this.moveTo(this.zoom.target, this.originX.target + dx / k, this.originY.target + dy / k)
  }

  drag(dx: number, dy: number) {
    this.anchor = null
    this.glide = null
    this.fitted = false
    this.zoom.jump(this.zoom.value)
    this.originX.jump(this.bound(this.originX.value - dx / this.k, this.width, this.columns))
    this.originY.jump(this.bound(this.originY.value - dy / this.k, this.height, this.rows * this.aspect))
    this.onView({ scale: this.k, fitted: false })
    this.invalidate()
  }
  /** 놓은 순간의 속도로 미끄러지다 멈춘다. */
  release(vx: number, vy: number) {
    if (!this.reduced && Math.hypot(vx, vy) > 120) { this.glide = { x: vx, y: vy }; this.invalidate() }
  }
  hold() { this.glide = null; this.anchor = null; this.zoom.jump(this.zoom.value); this.originX.jump(this.originX.value); this.originY.jump(this.originY.value) }
  private bound(origin: number, size: number, extent: number) { const half = size / 2 / this.k; return clamp(origin, -half, extent - half) }

  cellAt(sx: number, sy: number): Cell | null {
    if (sx < this.clear.x || sy < this.clear.y) return null
    const column = Math.floor(this.originX.value + sx / this.k), row = Math.floor((this.originY.value + sy / this.k) / this.aspect)
    return row >= 0 && column >= 0 && row < this.rows && column < this.columns ? { row, column } : null
  }
  private nearest(sx: number, sy: number): Cell {
    return {
      row: clamp(Math.floor((this.originY.value + sy / this.k) / this.aspect), 0, this.rows - 1),
      column: clamp(Math.floor(this.originX.value + sx / this.k), 0, this.columns - 1)
    }
  }

  hover(sx: number, sy: number) {
    const cell = this.cellAt(sx, sy)
    if (cell?.row === this.hovered?.row && cell?.column === this.hovered?.column) return
    this.hovered = cell
    this.report()
    this.invalidate()
  }
  leave() { this.hovered = null; this.onHover(null); this.invalidate() }
  private report() {
    const { hovered: cell, source } = this
    if (!cell || !source) return this.onHover(null)
    this.onHover({ cell, loaded: source.has(this.layer, cell.row, cell.column), value: source.at(this.layer, cell.row, cell.column), samples: source.at('samples', cell.row, cell.column), why: whyEmpty(source, cell.row, cell.column) })
  }

  boxStart(sx: number, sy: number) { const cell = this.nearest(sx, sy); this.box = { from: cell, to: cell }; this.invalidate() }
  boxMove(sx: number, sy: number) { if (this.box) { this.box.to = this.nearest(sx, sy); this.invalidate() } }
  boxEnd() {
    if (!this.box) return
    const { from, to } = this.box
    this.box = null
    this.onBox({ row: Math.min(from.row, to.row), column: Math.min(from.column, to.column), height: Math.abs(from.row - to.row) + 1, width: Math.abs(from.column - to.column) + 1 })
    this.invalidate()
  }

  // ── 자료 ──
  private arrived(tile: Tile) {
    if (this.small) this.change(false)
    else { this.paint(tile, true); this.older.delete(tile.index) }
    this.report()
    this.invalidate()
  }

  /** 작은 격자를 지금 자료의 모습으로 바꾼다. */
  private change(instant: boolean) {
    const cells = this.rows * this.columns
    const plane = this.source?.planes[this.layer]
    if (!plane || plane.length !== cells || !this.scale.limit) return
    const next: Look = { paint: new Float32Array(cells * 4), voices: new Array<Voice>(cells).fill({ source: this.source!, layer: this.layer }) }
    for (let i = 0; i < cells; i++) if (!Number.isNaN(plane[i]!)) next.paint.set([...colour(plane[i]!, this.scale), 1], i * 4)
    // 앞서 본 그림 위에 처음 그릴 때는 이미 같은 색이 보이고 있어 바로 채운다.
    if (instant || this.reduced || (!this.now && this.placeholder)) this.before = this.front = null
    else { this.before = this.settled(); this.front = { at: performance.now(), ...this.origin } }
    this.now = next
  }
  /** 파면이 지나가던 중에 또 바뀌면, 이미 지나간 칸은 새 모습에서 아직인 칸은 앞 모습에서 이어 간다. */
  private settled(): Look {
    const cells = this.rows * this.columns
    if (!this.now) return { paint: new Float32Array(cells * 4), voices: [] }
    if (!this.front || !this.before) return this.now
    const mixed: Look = { paint: this.before.paint.slice(), voices: this.before.voices.slice() }, radius = this.spread(performance.now())
    for (let i = 0; i < cells; i++) if (Math.hypot((Math.floor(i / this.columns) - this.front.row) * this.aspect, i % this.columns - this.front.column) <= radius) { mixed.paint.set(this.now.paint.subarray(i * 4, i * 4 + 4), i * 4); mixed.voices[i] = this.now.voices[i] }
    return mixed
  }
  /** 파면이 지금까지 간 거리. 칸의 너비가 1이다. */
  private spread(now: number) {
    const { at, row, column } = this.front!, far = Math.hypot(Math.max(row + 1, this.rows - row) * this.aspect, Math.max(column + 1, this.columns - column))
    return ease(since(at, now, FRONT)) * far
  }
  setHistory(history: History | null) { this.history = history; this.invalidate() }

  private paint(tile: Tile, fresh: boolean) {
    const plane = this.source?.planes[this.layer]
    if (!plane || !this.scale.limit) return
    const existing = this.images.get(tile.index)
    const canvas = existing?.canvas ?? new OffscreenCanvas(tile.width, tile.height)
    const g = canvas.getContext('2d')!
    const image = g.createImageData(tile.width, tile.height)
    for (let r = 0, p = 0; r < tile.height; r++)
      for (let c = 0; c < tile.width; c++, p += 4) {
        const value = plane[(tile.row + r) * this.columns + tile.column + c]!
        if (Number.isNaN(value)) continue
        const rgb = colour(value, this.scale)
        image.data[p] = rgb[0]; image.data[p + 1] = rgb[1]; image.data[p + 2] = rgb[2]; image.data[p + 3] = 255
      }
    g.putImageData(image, 0, 0)
    this.images.set(tile.index, { canvas, born: fresh && !this.reduced ? performance.now() : existing?.born ?? 0 })
  }

  private demand() {
    const { source } = this
    if (!source) return
    const k = this.k
    const left = clamp(Math.floor(this.originX.value / TILE), 0, source.across - 1), right = clamp(Math.floor((this.originX.value + this.width / k) / TILE), 0, source.across - 1)
    const top = clamp(Math.floor(this.originY.value / this.aspect / TILE), 0, source.down - 1), bottom = clamp(Math.floor((this.originY.value + this.height / k) / this.aspect / TILE), 0, source.down - 1)
    const key = `${this.layer}:${left}:${right}:${top}:${bottom}`
    if (key === this.wantKey) return
    this.wantKey = key
    const seen: Array<[number, number]> = [], near: Array<[number, number]> = []
    for (let row = Math.max(0, top - 1); row <= Math.min(source.down - 1, bottom + 1); row++) for (let column = Math.max(0, left - 1); column <= Math.min(source.across - 1, right + 1); column++)
      (row >= top && row <= bottom && column >= left && column <= right ? seen : near).push([row * source.across + column, Math.hypot(row - (top + bottom) / 2, column - (left + right) / 2)])
    const order = (list: Array<[number, number]>) => list.sort((a, b) => a[1] - b[1]).map(([index]) => index)
    source.want(this.layer, order(seen), order(near))
  }

  // ── 그리기 ──
  invalidate() { if (!this.frame) this.frame = requestAnimationFrame((now) => { this.frame = 0; this.draw(now) }) }

  private draw(at: number) {
    if (!this.theme) return
    // 크기를 바꾸며 바로 그린 다음에 오는 장면은 그보다 이른 시각을 들고 올 수 있다. 되돌아가면 움직이던 것이 뒤로 튄다.
    const now = Math.max(at, this.last)
    const dt = Math.min(0.034, this.last ? (now - this.last) / 1000 : 0.016)
    this.last = now
    if (this.opening) {
      // 위치와 크기를 한 사각형으로 묶어 옮겨야 네 귀퉁이가 곧게 간다.
      // 화면을 차리느라 첫 장면이 늦어도 그림이 있던 자리에서 떠난다.
      const { from } = this.opening, t = ease(since(this.opening.at ??= now, now, 280)), to = this.place()
      const mix = (a: number, b: number) => a + (b - a) * t, k = mix(from.width, to.width) / this.columns
      this.zoom.jump(Math.log(k))
      this.originX.jump(-mix(from.x, to.x) / k)
      this.originY.jump(-(mix(from.y, to.y) + (mix(from.height, to.height) - k * this.rows * this.aspect) / 2) / k)
      if (t >= 1) { this.opening = null; this.fit(true) }
    }
    let moving = this.zoom.step(dt) || !!this.opening
    if (this.anchor) {
      this.originX.jump(this.anchor.wx - this.anchor.sx / this.k)
      this.originY.jump(this.anchor.wy - this.anchor.sy / this.k)
      if (!moving) this.anchor = null
    } else {
      moving = this.originX.step(dt) || moving
      moving = this.originY.step(dt) || moving
    }
    if (this.glide) {
      const { x, y } = this.glide
      this.originX.jump(this.bound(this.originX.value - x * dt / this.k, this.width, this.columns))
      this.originY.jump(this.bound(this.originY.value - y * dt / this.k, this.height, this.rows * this.aspect))
      const keep = Math.exp(-6.5 * dt)
      this.glide = Math.hypot(x, y) * keep > 12 ? { x: x * keep, y: y * keep } : null
      moving = true
    }
    if (!moving || !this.images.size) this.demand()
    const painting = this.drawBase(now)
    const marking = this.drawOver(now, dt, moving)
    if (moving || painting || marking) this.invalidate()
    else this.last = 0
  }

  private drawBase(now: number): boolean {
    const g = this.base, { source, k } = this
    // 창 높이가 화소로 나누어떨어지지 않아도 마지막 줄까지 지운다.
    g.setTransform(1, 0, 0, 1, 0, 0)
    g.clearRect(0, 0, g.canvas.width, g.canvas.height)
    g.setTransform(this.ratio, 0, 0, this.ratio, 0, 0)
    const x0 = -this.originX.value * k, y0 = -this.originY.value * k
    const w = this.columns * k, h = this.rows * this.aspect * k
    const cellH = k * this.aspect
    let busy = false
    const labels = k >= 58 && cellH >= 40, top = clamp(Math.floor(-y0 / cellH), 0, this.rows), bottom = clamp(Math.ceil((this.height - y0) / cellH), 0, this.rows), left = clamp(Math.floor(-x0 / k), 0, this.columns), right = clamp(Math.ceil((this.width - x0) / k), 0, this.columns)
    g.textAlign = 'center'
    g.textBaseline = 'middle'
    if (this.small) {
      const gap = k > 8 ? 1 : 0, wide = k > 26, corner = this.corner
      g.save()
      if (corner) { g.beginPath(); g.roundRect(x0, y0, w, h, corner); g.clip() }
      if (this.placeholder && !this.now) this.drawPlaceholder(g, x0, y0, w, h, wide)
      const cells = (look: Look) => {
        for (let row = top; row < bottom; row++) for (let column = left; column < right; column++) {
          const i = row * this.columns + column, voice = look.voices[i]
          if (!voice?.source.has(voice.layer, row, column)) continue
          const x = x0 + column * k + gap / 2, y = y0 + row * cellH + gap / 2, p = i * 4, empty = !look.paint[p + 3]
          g.fillStyle = empty ? this.theme.field : `rgb(${look.paint[p]! | 0} ${look.paint[p + 1]! | 0} ${look.paint[p + 2]! | 0})`
          g.fillRect(x, y, k - gap, cellH - gap)
          if (empty) { g.fillStyle = (wide ? this.hatchWide : this.hatch)!; g.fillRect(x, y, k - gap, cellH - gap) }
        }
      }
      const { front, before } = this, radius = front ? this.spread(now) * k : Infinity
      if (front && now - front.at >= FRONT) this.front = this.before = null
      const cx = front ? x0 + (front.column + 0.5) * k : 0, cy = front ? y0 + (front.row + 0.5) * cellH : 0
      if (this.front && before) {
        busy = true
        cells(before)
        g.save(); g.beginPath(); g.arc(cx, cy, radius, 0, Math.PI * 2); g.clip()
        if (this.now) cells(this.now)
        g.restore()
      } else if (this.now) cells(this.now)
      g.restore()
      if (labels && this.now) for (let row = top; row < bottom; row++) for (let column = left; column < right; column++) {
        const i = row * this.columns + column, x = x0 + (column + 0.5) * k, y = y0 + (row + 0.5) * cellH
        let look: Look | null = this.now
        if (this.front && before) {
          // 파면이 글자 위를 지나는 순간에는 적지 않는다. 적힌 숫자 둘레의 색은 언제나 그 숫자의 색이다. 날짜별 선이 있으면 숫자가 위로 올라가므로 그만큼 넓게 본다.
          const dx = Math.abs(x - cx), dy = Math.abs(y - cy), [bw, bh] = [k * 0.36, cellH * 0.38]
          if (Math.hypot(dx + bw, dy + bh) > radius) look = Math.hypot(Math.max(0, dx - bw), Math.max(0, dy - bh)) >= radius ? before : [0, 1, 2, 3].every((n) => before.paint[i * 4 + n] === this.now!.paint[i * 4 + n]) ? this.now : null
        }
        const drawn = look ?? (Math.hypot(x - cx, y - cy) < radius ? this.now : before!), voice = drawn.voices[i]
        if (!voice?.source.has(voice.layer, row, column)) continue
        const paint = drawn.paint[i * 4 + 3] ? drawn.paint.subarray(i * 4, i * 4 + 3) : null
        const line = !!this.history && !this.overlay.ends && !this.overlay.plates && !this.labels.regions && !!paint && voice.layer === 'value' && k >= 96 && cellH >= 96
        if (line) this.cellHistory(g, i, x, y0 + row * cellH, k, cellH, inkOn(paint as unknown as [number, number, number]))
        if (look) this.cellLabel(g, voice, row, column, x, y - (line ? cellH * 0.16 : 0), k, paint)
      }
    } else {
      g.imageSmoothingEnabled = k < 1
      if (this.placeholder && !this.older.size && (!source || this.images.size < source.tiles)) this.drawPlaceholder(g, x0, y0, w, h, false)
      if (!this.opening && this.images.size < (source?.tiles ?? 1)) {
        // 아직 읽지 않은 곳도 지도가 어디까지인지는 보인다.
        g.strokeStyle = this.theme.faint
        g.lineWidth = 1
        g.strokeRect(Math.round(x0) + 0.5, Math.round(y0) + 0.5, Math.round(w) - 1, Math.round(h) - 1)
      }
      if (source) for (let index = 0; index < source.tiles; index++) {
        const tile = source.tile(index)
        // 조각의 가장자리를 화소에 맞춰 이음매가 비치지 않게 한다.
        const snap = (value: number) => Math.round(value * this.ratio) / this.ratio
        const x = snap(x0 + tile.column * k), y = snap(y0 + tile.row * cellH), tw = snap(x0 + (tile.column + tile.width) * k) - x, th = snap(y0 + (tile.row + tile.height) * cellH) - y
        if (x > this.width || y > this.height || x + tw < 0 || y + th < 0) continue
        const image = this.images.get(index), old = this.older.get(index)
        const age = image ? since(image.born, now, 200) : 0
        // 읽은 조각 아래에 깔아 둔 그림이 비치면 값 없는 칸의 빗금이 두 겹이 된다.
        if (image && this.placeholder) { g.globalAlpha = age; g.fillStyle = this.theme.field; g.fillRect(x, y, tw, th); g.globalAlpha = 1 }
        if (image || old) { g.globalAlpha = old ? 1 : age; g.fillStyle = this.hatch!; g.fillRect(x, y, tw, th); g.globalAlpha = 1 }
        // 아직 바뀌지 않은 조각은 흐리게 남겨 새 값과 헷갈리지 않게 한다.
        if (old && age < 1) { g.globalAlpha = this.fade; g.drawImage(old, x, y, tw, th); g.globalAlpha = 1 }
        if (image) {
          g.globalAlpha = age
          g.drawImage(image.canvas, x, y, tw, th)
          g.globalAlpha = 1
          if (age < 1) busy = true
        }
      }
      if (labels && source && this.scale.limit) for (let row = top; row < bottom; row++) for (let column = left; column < right; column++) {
        if (!source.has(this.layer, row, column)) continue
        const value = source.at(this.layer, row, column)
        this.cellLabel(g, { source, layer: this.layer }, row, column, x0 + (column + 0.5) * k, y0 + (row + 0.5) * cellH, k, value === null ? null : colour(value, this.scale))
      }
    }
    return busy
  }
  /** 몇 칸뿐인 지도의 바깥 모서리만 둥글린다. 칸과 칸 사이는 실제 경계 그대로다. */
  private get corner() { return this.small && this.k > 40 ? 14 : 0 }

  /** 칸의 날짜별 변위. 기준 0에서 얼마나 내려가고 올라갔는지가 칸끼리 그대로 비교된다. */
  private cellHistory(g: CanvasRenderingContext2D, cell: number, x: number, top: number, k: number, cellH: number, ink: string) {
    const { at, values, low, high, used } = this.history!, from = x - k / 2 + 18, wide = k - 36, high0 = top + cellH * 0.56, tall = cellH * 0.28
    const X = (i: number) => from + at[i]! * wide, Y = (value: number) => high0 + (1 - (value - low) / (high - low || 1)) * tall
    const draw = (kept: (i: number) => boolean) => {
      let open = false
      g.beginPath()
      for (let i = 0; i < at.length; i++) { const value = values[i]![cell]; if (value == null || !kept(i)) { open = value == null ? false : open; continue } if (open) g.lineTo(X(i), Y(value)); else g.moveTo(X(i), Y(value)); open = true }
      g.stroke()
    }
    g.save()
    g.strokeStyle = g.fillStyle = ink
    g.lineJoin = g.lineCap = 'round'
    g.lineWidth = 1.5; g.globalAlpha = 0.35; draw(() => true)
    const first = used.indexOf(true), last = used.lastIndexOf(true)
    g.lineWidth = 2; g.globalAlpha = 1; draw((i) => i >= first && i <= last)
    for (let i = 0; i < at.length; i++) { const value = values[i]![cell]; if (value == null || !used[i]) continue; g.beginPath(); g.arc(X(i), Y(value), at.length > 20 ? 1.6 : 2.6, 0, Math.PI * 2); g.fill() }
    g.restore()
  }

  /** 지난번에 본 그림. 값 없는 칸은 비어 있어 빗금 위에 얹으면 다시 읽은 조각과 이어진다. */
  private drawPlaceholder(g: CanvasRenderingContext2D, x: number, y: number, w: number, h: number, wide: boolean) {
    g.fillStyle = (wide ? this.hatchWide : this.hatch)!
    g.fillRect(x, y, w, h)
    g.imageSmoothingEnabled = !wide && this.k < 1
    g.drawImage(this.placeholder!, x, y, w, h)
  }

  private cellLabel(g: CanvasRenderingContext2D, { source, layer }: Voice, row: number, column: number, x: number, y: number, k: number, paint: ArrayLike<number> | null) {
    const value = source.at(layer, row, column), ink = paint ? inkOn(paint as unknown as [number, number, number]) : ''
    const size = clamp(Math.min(k * 0.18, k * this.aspect * 0.34), 13, 36)
    // 칸 가운데에 표식이 놓이는 동안에는 값을 아래로 내려 둘 다 읽히게 한다.
    if (this.overlay.ends || this.overlay.plates) y -= k * this.aspect * 0.2
    if (layer === 'network') return
    if (value === null) {
      // 저장한 지도는 값을 먼저 읽고 이유를 이어서 읽는다. 이유를 읽기 전에는 적지 않는다.
      if (source.layers.includes('support') && !source.has('support', row, column)) return
      const text = whyEmpty(source, row, column) ?? '값 없음'
      g.font = `500 ${clamp(k * 0.1, 11.5, 13)}px ${this.theme.font}`
      this.pill(g, x, y, g.measureText(text).width + 16, 22, this.theme.field)
      g.fillStyle = this.theme.muted
      g.fillText(text, x, y + 0.5)
      return
    }
    const category = CATEGORIES[layer]?.[value]
    if (category) {
      g.font = `600 ${clamp(k * 0.1, 11.5, 13)}px ${this.theme.font}`
      g.fillStyle = ink
      g.fillText(category.name, x, y + 0.5)
      return
    }
    g.font = `550 ${size}px ${this.theme.font}`
    g.fillStyle = ink
    const digits = layer === 'coherence' ? 2 : Math.abs(value) >= 100 ? 0 : 1
    g.fillText(layer === 'samples' ? num(value, 0) : layer === 'value' ? signed(value, digits) : num(value, digits), x, y + 0.5)
  }

  private drawOver(now: number, dt: number, moving: boolean): boolean {
    const g = this.over, { theme, k } = this
    const cellH = k * this.aspect
    const X = (column: number) => (column - this.originX.value) * k, Y = (row: number) => (row * this.aspect - this.originY.value) * k
    // 창 높이가 화소로 나누어떨어지지 않아도 마지막 줄까지 지운다.
    g.setTransform(1, 0, 0, 1, 0, 0)
    g.clearRect(0, 0, g.canvas.width, g.canvas.height)
    g.setTransform(this.ratio, 0, 0, this.ratio, 0, 0)
    g.lineJoin = 'round'
    g.textAlign = 'center'
    g.textBaseline = 'middle'
    let busy = false

    const halo = (draw: () => void, width: number, stroke = theme.ink) => {
      g.strokeStyle = theme.paper; g.lineWidth = width + 3; draw(); g.stroke()
      g.strokeStyle = stroke; g.lineWidth = width; draw(); g.stroke()
    }
    const { regions, covered } = this.labels
    if (regions) this.drawRegions(g, regions, X, Y, halo)
    if (covered && k > 3) {
      g.strokeStyle = theme.ink
      g.lineWidth = 1.5
      g.beginPath()
      for (let i = 0; i < covered.length; i++) {
        if (covered[i] || (regions && !regions[i])) continue
        const x = X(i % this.columns + 0.5), y = Y(Math.floor(i / this.columns) + 0.5), s = Math.min(5, k / 4)
        g.moveTo(x - s, y - s); g.lineTo(x + s, y + s); g.moveTo(x + s, y - s); g.lineTo(x - s, y + s)
      }
      g.stroke()
    }

    const box = this.box ? { row: Math.min(this.box.from.row, this.box.to.row), column: Math.min(this.box.from.column, this.box.to.column), height: Math.abs(this.box.from.row - this.box.to.row) + 1, width: Math.abs(this.box.from.column - this.box.to.column) + 1 } : this.overlay.bounds
    if (box) halo(() => { g.beginPath(); g.rect(X(box.column), Y(box.row), box.width * k, box.height * cellH) }, 2)

    // 숫자가 적힌 큰 칸에서는 표식을 숫자 아래에 놓는다.
    const below = k > 58 && cellH > 58 ? 0.72 : 0.5, { ends, plates } = this.overlay
    if (ends) {
      const points = ends.map((cell) => [X(cell.column + 0.5), Y(cell.row + below)] as const) as [readonly [number, number], readonly [number, number]]
      halo(() => { g.beginPath(); g.moveTo(...points[0]); g.lineTo(...points[1]) }, 2, theme.ink)
      points.forEach(([x, y], index) => this.tag(g, x, y, index ? 'B' : 'A', theme.ink))
    }

    if (this.reference) {
      const { cell, changed } = this.reference
      // 큰 칸에서는 숫자를 가리지 않게 왼쪽 위 모서리에 놓는다.
      const roomy = k > 58 && cellH > 58, x = roomy ? X(cell.column) + 18 : X(cell.column + 0.5), y = roomy ? Y(cell.row) + 18 : Y(cell.row + 0.5)
      // 원본에 적힌 기준점은 빈 고리, 사용자가 옮긴 기준점은 채운 고리.
      halo(() => { g.beginPath(); g.arc(x, y, 6, 0, Math.PI * 2) }, 2)
      g.fillStyle = changed ? theme.ink : theme.paper; g.fill()
      g.beginPath(); g.arc(x, y, 2, 0, Math.PI * 2); g.fillStyle = changed ? theme.paper : theme.ink; g.fill()
      if (k > 100) { g.font = `500 12px ${theme.font}`; g.textAlign = 'left'; this.text(g, '기준점', x + 13, y + 0.5); g.textAlign = 'center' }
    }
    for (const station of this.overlay.survey ?? []) {
      const roomy = k > 58 && cellH > 58, x = roomy ? X(station.cell.column + 1) - 20 : X(station.cell.column + 0.5), y = roomy ? Y(station.cell.row) + 19 : Y(station.cell.row + 0.5), s = 6
      halo(() => { g.beginPath(); g.moveTo(x, y - s); g.lineTo(x + s, y + s * 0.8); g.lineTo(x - s, y + s * 0.8); g.closePath() }, 2)
      g.fillStyle = theme.ink; g.fill()
      g.font = `600 12px ${theme.font}`
      if (roomy) { g.textAlign = 'right'; this.text(g, station.id, x - 12, y + 0.5); g.textAlign = 'center' } else this.text(g, station.id, x, y - 15)
    }
    if (plates) for (const station of plates) {
      const x = X(station.cell % this.columns + 0.5), y = Y(Math.floor(station.cell / this.columns) + below)
      halo(() => { g.beginPath(); g.arc(x, y, 5, 0, Math.PI * 2) }, 2)
      g.fillStyle = theme.ink; g.fill()
    }
    this.pins.forEach((cell, index) => {
      const x = X(cell.column + 1) - Math.min(16, k / 4), y = Y(cell.row) + Math.min(16, cellH / 4)
      this.tag(g, x, y, 'ABC'[index]!, theme.pins[index]!)
    })

    if (this.hovered && k > 5) {
      const { column, row } = this.hovered
      g.globalAlpha = 0.55
      g.strokeStyle = theme.ink
      g.lineWidth = 1.5
      g.strokeRect(X(column) + 1, Y(row) + 1, k - 2, cellH - 2)
      g.globalAlpha = 1
    }

    const moved = [this.reticleX.step(dt), this.reticleY.step(dt), this.reticleOn.step(dt)].some(Boolean)
    if (this.reticleOn.value > 0.01) {
      const cx = X(this.reticleX.value), cy = (this.reticleY.value - this.originY.value) * k
      const wide = k > 14 && cellH > 14, rw = wide ? k / 2 : 7, rh = wide ? cellH / 2 : 7
      const at = this.selected, edge = (row: boolean, column: boolean) => at && this.corner && row && column ? this.corner : wide ? 2 : 0
      const corners = [edge(at?.row === 0, at?.column === 0), edge(at?.row === 0, at?.column === this.columns - 1), edge(at?.row === this.rows - 1, at?.column === this.columns - 1), edge(at?.row === this.rows - 1, at?.column === 0)]
      g.globalAlpha = this.reticleOn.value
      // 칸이 보일 만큼 크면 칸의 실제 테두리를, 너무 작으면 그 자리를 두르는 고리를 그린다.
      halo(() => { g.beginPath(); if (wide) g.roundRect(cx - rw, cy - rh, rw * 2, rh * 2, corners); else g.arc(cx, cy, rw, 0, Math.PI * 2) }, 2.5)
      if (this.ping >= 0) {
        const t = since(this.ping, now, 260)
        if (t >= 1) this.ping = -1
        else {
          const out = 2 + ease(t) * 12
          g.globalAlpha = (1 - t) * 0.6
          g.strokeStyle = theme.ink
          g.lineWidth = 2
          g.beginPath()
          if (wide) g.roundRect(cx - rw - out, cy - rh - out, (rw + out) * 2, (rh + out) * 2, out)
          else g.arc(cx, cy, rw + out, 0, Math.PI * 2)
          g.stroke()
          busy = true
        }
      }
      g.globalAlpha = 1
    }
    if (!this.small && !moving && k < 58) this.regionNotes(g)
    if (!this.opening) this.rulers(g)
    this.pointer(g, X, Y)
    return busy || moved
  }

  /** 값이 없는 넓은 자리에는 이유를 그 위에 적는다. 화면에 보이는 만큼만 성기게 훑는다. */
  private regionNotes(g: CanvasRenderingContext2D) {
    const { source, theme, k } = this
    if (!source || this.layer === 'support' || this.layer === 'status' || this.layer === 'network') return
    const step = 14, { x: left, y: top, w, h } = this.clear
    const key = [this.layer, source.key, source.count('support'), source.count(this.layer), this.originX.value.toFixed(3), this.originY.value.toFixed(3), k.toFixed(5), w, h].join()
    if (key !== this.notes.key) {
      const across = Math.floor(w / step), down = Math.floor(h / step)
      const grid: string[] = new Array(across * down).fill('')
      for (let r = 0; r < down; r++) for (let c = 0; c < across; c++) {
        const cell = this.cellAt(left + (c + 0.5) * step, top + (r + 0.5) * step)
        if (cell && source.has(this.layer, cell.row, cell.column) && source.at(this.layer, cell.row, cell.column) === null) grid[r * across + c] = whyEmpty(source, cell.row, cell.column) ?? '값 없음'
      }
      // 같은 이유가 이어진 자리마다, 글자가 들어갈 만큼 옆으로 가장 넓은 곳을 찾는다.
      const seen = new Uint8Array(grid.length), list: typeof this.notes.list = []
      for (let i = 0; i < grid.length; i++) {
        if (!grid[i] || seen[i]) continue
        const text = grid[i]!, stack = [i], part: number[] = []
        seen[i] = 1
        while (stack.length) {
          const at = stack.pop()!, c = at % across
          part.push(at)
          for (const next of [c ? at - 1 : -1, c < across - 1 ? at + 1 : -1, at - across, at + across]) if (next >= 0 && next < grid.length && !seen[next] && grid[next] === text) { seen[next] = 1; stack.push(next) }
        }
        const need = Math.ceil((text.length * 12 + 12) / step), rows = new Map<number, number[]>()
        if (part.length < need * 3) continue
        for (const at of part) { const r = Math.floor(at / across); rows.set(r, [...(rows.get(r) ?? []), at % across]) }
        const middle = part.reduce((sum, at) => sum + Math.floor(at / across), 0) / part.length
        let best: { x: number; y: number; far: number } | null = null
        for (const [r, columns] of rows) {
          columns.sort((a, b) => a - b)
          for (let from = 0, to = 0; to < columns.length; to++) {
            if (to + 1 < columns.length && columns[to + 1] === columns[to]! + 1) continue
            const far = Math.abs(r - middle)
            const at = r * across + Math.floor((columns[from]! + columns[to]!) / 2)
            // 글자가 경계에 걸리지 않게 위아래 줄도 같은 이유인 곳만 쓴다.
            if (to - from + 1 >= need && grid[at - across] === grid[at] && grid[at + across] === grid[at] && (!best || far < best.far)) best = { x: left + (columns[from]! + columns[to]! + 1) / 2 * step, y: top + (r + 0.5) * step, far }
            from = to + 1
          }
        }
        if (best) list.push({ ...best, text })
      }
      this.notes = { key, list: list.slice(0, 12) }
    }
    g.font = `500 12.5px ${theme.font}`
    for (const { x, y, text } of this.notes.list) { g.strokeStyle = theme.field; g.lineWidth = 5; g.strokeText(text, x, y); g.fillStyle = theme.muted; g.fillText(text, x, y) }
  }

  private rulers(g: CanvasRenderingContext2D) {
    const { theme, k } = this, { x: left, y: top, w, h } = this.clear
    const cellH = k * this.aspect
    // 지도의 가장자리가 보이면 번호도 그 옆에 붙는다.
    const side = Math.max(left - RULER.left, -this.originX.value * k - RULER.left), y0 = Math.max(this.insets[0]!.top, -this.originY.value * k - RULER.top)
    const end = left + w, middle = y0 + RULER.top / 2
    g.fillStyle = theme.field
    // 지도가 번호 밖으로 밀려나면 이름과 번호가 놓인 자리는 비운다. 글자는 언제나 판 위에 있다.
    if (y0 === this.insets[0]!.top) g.fillRect(0, 0, this.width, top)
    if (side === left - RULER.left) g.fillRect(0, 0, left, this.height)
    const step = (size: number, room: number) => { const rough = room / size, power = 10 ** Math.floor(Math.log10(Math.max(1, rough))); return [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough) ?? power * 10 }
    const at = (cell: Cell) => ({ x: (cell.column + 0.5 - this.originX.value) * k, y: ((cell.row + 0.5) * this.aspect - this.originY.value) * k })
    // 고른 칸과 가리킨 칸의 번호가 놓일 자리에는 눈금 번호를 겹쳐 적지 않는다.
    const flags = [this.hovered && { ...at(this.hovered), cell: this.hovered, strong: false }, this.selected && this.reticleOn.target && { ...at(this.selected), cell: this.selected, strong: true }].filter((entry) => !!entry)
    g.font = `500 11.5px ${theme.font}`
    g.fillStyle = theme.muted
    const stepC = step(k, 64), stepR = step(cellH, 44)
    g.textAlign = 'center'
    for (let c = 0; c < this.columns; c += stepC) {
      const x = (c + 0.5 - this.originX.value) * k
      if (x < left + 6 || x > end - 6 || flags.some((flag) => Math.abs(flag.x - x) < 34)) continue
      g.fillText(String(c), x, middle)
    }
    for (let r = 0; r < this.rows; r += stepR) {
      const y = ((r + 0.5) * this.aspect - this.originY.value) * k
      if (y < top + 8 || y > top + h - 8 || flags.some((flag) => Math.abs(flag.y - y) < 20)) continue
      g.fillText(String(r), side + RULER.left / 2, y + 0.5)
    }
    for (const { x, y, cell, strong } of flags) {
      const mark = (cx: number, cy: number, text: string) => {
        this.pill(g, cx, cy, Math.max(20, g.measureText(text).width + 12), 18, strong ? theme.ink : theme.faint)
        g.fillStyle = strong ? theme.paper : theme.ink
        g.fillText(text, cx, cy + 0.5)
      }
      if (x >= left && x <= end) mark(clamp(x, left + 12, end - 12), middle, String(cell.column))
      if (y >= top && y <= top + h) mark(side + RULER.left / 2, clamp(y, top + 10, top + h - 10), String(cell.row))
    }
  }
  private pill(g: CanvasRenderingContext2D, x: number, y: number, width: number, height: number, fill: string) {
    g.beginPath()
    g.roundRect(x - width / 2, y - height / 2, width, height, height / 2)
    g.fillStyle = fill
    g.fill()
  }

  /** 가리킨 칸의 값을 칸 옆에 적는다. 칸 안에 이미 글자가 있으면 적지 않는다. */
  private pointer(g: CanvasRenderingContext2D, X: (column: number) => number, Y: (row: number) => number) {
    const { hovered: cell, source, theme, k } = this
    if (!cell || !source?.has(this.layer, cell.row, cell.column) || (k >= 58 && k * this.aspect >= 40)) return
    const value = source.at(this.layer, cell.row, cell.column)
    const text = value === null ? whyEmpty(source, cell.row, cell.column) ?? '값 없음' : wording(this.layer, value, source.unit)
    g.font = `550 13px ${theme.font}`
    const width = g.measureText(text).width + 22, { x: left, y: top, w } = this.clear
    const x = clamp(X(cell.column + 0.5), left + width / 2 + 4, left + w - width / 2 - 4)
    const above = Y(cell.row) - 26, y = above > top + 14 ? above : Y(cell.row + 1) + 26
    this.pill(g, x, y, width, 26, theme.ink)
    g.fillStyle = theme.paper
    g.fillText(text, x, y + 0.5)
  }

  private drawRegions(g: CanvasRenderingContext2D, labels: Int32Array, X: (c: number) => number, Y: (r: number) => number, halo: (draw: () => void, width: number) => void) {
    const { edges, tags } = this.outline?.labels === labels ? this.outline : this.outline = outlineOf(labels, this.rows, this.columns), big = this.k > 58
    halo(() => {
      g.beginPath()
      for (let i = 0; i < edges.length; i += 4) { g.moveTo(X(edges[i]!), Y(edges[i + 1]!)); g.lineTo(X(edges[i + 2]!), Y(edges[i + 3]!)) }
    }, 2)
    // 큰 칸에서는 기준점 표식과 숫자를 피해 오른쪽 아래에 단다.
    for (const { label, cell } of tags) this.tag(g, X(cell % this.columns + (big ? 1 : 0.5)) - (big ? 18 : 0), Y(Math.floor(cell / this.columns) + (big ? 1 : 0.5)) - (big ? 18 : 0), String(label % 1000), this.theme.ink)
  }

  private tag(g: CanvasRenderingContext2D, x: number, y: number, text: string, fill: string) {
    g.font = `600 12px ${this.theme.font}`
    const half = Math.max(10, g.measureText(text).width / 2 + 5)
    g.beginPath()
    g.roundRect(x - half, y - 10, half * 2, 20, 10)
    g.strokeStyle = this.theme.paper
    g.lineWidth = 3
    g.stroke()
    g.fillStyle = fill
    g.fill()
    g.fillStyle = this.theme.paper
    g.fillText(text, x, y + 0.5)
  }

  private text(g: CanvasRenderingContext2D, text: string, x: number, y: number) {
    g.strokeStyle = this.theme.paper
    g.lineWidth = 4
    g.strokeText(text, x, y)
    g.fillStyle = this.theme.ink
    g.fillText(text, x, y)
  }

  dispose() { cancelAnimationFrame(this.frame); this.unsubscribe() }
}
