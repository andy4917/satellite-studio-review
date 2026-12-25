import type { Cell, LayerName, Overlay } from '../state/study'
import { num, signed } from '../engine/text'
import type { Camera, Spot } from './camera'
import { inkOn } from './colour'
import { RULER } from './grid'
import { CATEGORIES, whyEmpty, wording } from './layers'
import { notesOf, outlineOf, type Outline } from './regions'
import type { GridSource } from './source'
import { clamp, ease, since, Spring } from './spring'

export interface Theme { field: string; paper: string; ink: string; muted: string; faint: string; pins: string[]; font: string }
export interface Labels { regions?: Int32Array; covered?: Int32Array }
export interface History { at: number[]; values: Array<ArrayLike<number | null>>; low: number; high: number; used: boolean[] }
export interface Voice { source: GridSource; layer: LayerName }
export interface Written { voice: Voice; ink: ArrayLike<number> | null; passing: boolean }

const ROOMY = 58, READABLE = 40
const NOTE = { step: 14, letter: 12, most: 12 }
const PING = 260

export class Marks {
  theme!: Theme
  source: GridSource | null = null
  layer: LayerName = 'value'
  selected: Cell | null = null
  hovered: Cell | null = null
  pins: Cell[] = []
  reference: { cell: Cell; changed: boolean } | null = null
  overlay: Overlay = {}
  labels: Labels = {}
  history: History | null = null
  box: { from: Cell; to: Cell } | null = null
  corner = 0
  partial = false
  private readonly reticleX = new Spring(0, 30)
  private readonly reticleY = new Spring(0, 30)
  private readonly reticleOn = new Spring(0, 24)
  private ping = -1
  private outline: Outline | null = null
  private notes: { key: string; list: Array<Spot & { text: string }> } = { key: '', list: [] }

  constructor(private readonly g: CanvasRenderingContext2D, private readonly camera: Camera) {}

  private get k() { return this.camera.k }
  private get tall() { return this.k * this.camera.shape.aspect * Math.cos(this.camera.lean.value) }
  get readable() { return this.k >= ROOMY && this.tall >= READABLE }
  private get roomy() { return this.k > ROOMY && this.tall > ROOMY }
  private at(column: number, row: number): Spot { const { camera } = this, y = row * camera.shape.aspect; return camera.project(column, y, camera.flat ? 0 : camera.heightAt(column, y) ?? 0) }

  select(cell: Cell | null) {
    const before = this.selected, { aspect } = this.camera.shape
    this.selected = cell
    if (cell) {
      const [x, y] = [cell.column + 0.5, (cell.row + 0.5) * aspect]
      if (!before || this.camera.reduced) { this.reticleX.jump(x); this.reticleY.jump(y) } else { this.reticleX.target = x; this.reticleY.target = y }
    }
    this.reticleOn.target = cell ? 1 : 0
    if (this.camera.reduced) this.reticleOn.jump(this.reticleOn.target)
  }
  ring() { if (!this.camera.reduced) this.ping = performance.now() }

  clear(ratio: number) {
    const { g } = this
    g.setTransform(1, 0, 0, 1, 0, 0)
    g.clearRect(0, 0, g.canvas.width, g.canvas.height)
    g.setTransform(ratio, 0, 0, ratio, 0, 0)
    g.lineJoin = 'round'
    g.textAlign = 'center'
    g.textBaseline = 'middle'
  }
  write(written: (row: number, column: number, at: Spot, half: { w: number; h: number }) => Written | null, veil: number) {
    const { g, camera, k, tall } = this, { rows, columns, aspect } = camera.shape, { left, right, top, bottom } = camera.seen
    if (!this.readable) return
    g.globalAlpha = veil
    for (let row = clamp(Math.floor(top / aspect), 0, rows); row < clamp(Math.ceil(bottom / aspect), 0, rows); row++) for (let column = clamp(Math.floor(left), 0, columns); column < clamp(Math.ceil(right), 0, columns); column++) {
      const at = this.at(column + 0.5, row + 0.5), found = written(row, column, at, { w: k * 0.36, h: tall * 0.38 })
      if (!found) continue
      const { voice, ink, passing } = found, line = camera.flat && !!this.history && !this.overlay.ends && !this.overlay.plates && !this.labels.regions && !!ink && voice.layer === 'value' && k >= 96 && tall >= 96
      if (line) this.trace(row * columns + column, at, inkOn(ink as unknown as [number, number, number]), veil)
      if (!passing) this.value(voice, row, column, at.x, at.y - (line ? tall * 0.16 : 0), ink)
    }
    g.globalAlpha = 1
  }
  private trace(cell: number, centre: Spot, ink: string, veil: number) {
    const { g, k, tall } = this, { at, values, low, high, used } = this.history!, from = centre.x - k / 2 + 18, wide = k - 36, top = centre.y + tall * 0.06, deep = tall * 0.28
    const X = (i: number) => from + at[i]! * wide, Y = (value: number) => top + (1 - (value - low) / (high - low || 1)) * deep
    const draw = (kept: (i: number) => boolean) => {
      let open = false
      g.beginPath()
      for (let i = 0; i < at.length; i++) { const value = values[i]![cell]; if (value == null || !kept(i)) { open = value == null ? false : open; continue } if (open) g.lineTo(X(i), Y(value)); else g.moveTo(X(i), Y(value)); open = true }
      g.stroke()
    }
    g.save()
    g.strokeStyle = g.fillStyle = ink
    g.lineCap = 'round'
    g.lineWidth = 1.5; g.globalAlpha = 0.35 * veil; draw(() => true)
    const first = used.indexOf(true), last = used.lastIndexOf(true)
    g.lineWidth = 2; g.globalAlpha = veil; draw((i) => i >= first && i <= last)
    for (let i = 0; i < at.length; i++) { const value = values[i]![cell]; if (value == null || !used[i]) continue; g.beginPath(); g.arc(X(i), Y(value), at.length > 20 ? 1.6 : 2.6, 0, Math.PI * 2); g.fill() }
    g.restore()
  }
  private value({ source, layer }: Voice, row: number, column: number, x: number, y: number, paint: ArrayLike<number> | null) {
    const { g, k, tall, theme } = this, value = source.at(layer, row, column), ink = paint ? inkOn(paint as unknown as [number, number, number]) : ''
    if (this.overlay.ends || this.overlay.plates) y -= tall * 0.2
    if (layer === 'network') return
    if (value === null) {
      if (source.layers.includes('support') && !source.has('support', row, column)) return
      const text = whyEmpty(source, row, column) ?? '값 없음'
      g.font = `500 ${clamp(k * 0.1, 11.5, 13)}px ${theme.font}`
      this.pill(x, y, g.measureText(text).width + 16, 22, theme.field)
      g.fillStyle = theme.muted
      g.fillText(text, x, y + 0.5)
      return
    }
    const category = CATEGORIES[layer]?.[value]
    g.font = category ? `600 ${clamp(k * 0.1, 11.5, 13)}px ${theme.font}` : `550 ${clamp(Math.min(k * 0.18, tall * 0.34), 13, 36)}px ${theme.font}`
    g.fillStyle = ink
    const digits = layer === 'coherence' ? 2 : Math.abs(value) >= 100 ? 0 : 1
    g.fillText(category ? category.name : layer === 'samples' ? num(value, 0) : layer === 'value' ? signed(value, digits) : num(value, digits), x, y + 0.5)
  }

  draw(now: number, dt: number, settled: boolean): boolean {
    const { g, theme, k, camera, corner } = this, { rows, columns } = camera.shape
    let busy = false
    if (this.partial && camera.flat) { const from = this.at(0, 0); g.strokeStyle = theme.faint; g.lineWidth = 1; g.strokeRect(Math.round(from.x) + 0.5, Math.round(from.y) + 0.5, Math.round(columns * k) - 1, Math.round(rows * this.tall) - 1) }
    const { regions, covered } = this.labels
    if (regions) this.regions(regions)
    if (covered && k > 3) {
      g.strokeStyle = theme.ink
      g.lineWidth = 1.5
      g.beginPath()
      for (let i = 0; i < covered.length; i++) {
        if (covered[i] || regions && !regions[i]) continue
        const { x, y } = this.at(i % columns + 0.5, Math.floor(i / columns) + 0.5), s = Math.min(5, k / 4)
        g.moveTo(x - s, y - s); g.lineTo(x + s, y + s); g.moveTo(x + s, y - s); g.lineTo(x - s, y + s)
      }
      g.stroke()
    }
    const box = this.box ? { row: Math.min(this.box.from.row, this.box.to.row), column: Math.min(this.box.from.column, this.box.to.column), height: Math.abs(this.box.from.row - this.box.to.row) + 1, width: Math.abs(this.box.from.column - this.box.to.column) + 1 } : this.overlay.bounds
    if (box) this.halo(() => this.around(box.column, box.row, box.width, box.height), 2)

    const roomy = this.roomy, below = roomy ? 0.72 : 0.5, { ends, plates } = this.overlay
    if (ends) {
      const points = ends.map((cell) => this.at(cell.column + 0.5, cell.row + below))
      this.halo(() => { g.beginPath(); points.forEach(({ x, y }, index) => index ? g.lineTo(x, y) : g.moveTo(x, y)) }, 2)
      points.forEach(({ x, y }, index) => this.tag(x, y, index ? 'B' : 'A', theme.ink))
    }
    if (this.reference) {
      const { cell, changed } = this.reference, spot = roomy ? this.at(cell.column, cell.row) : this.at(cell.column + 0.5, cell.row + 0.5), [x, y] = roomy ? [spot.x + 18, spot.y + 18] : [spot.x, spot.y]
      this.halo(() => { g.beginPath(); g.arc(x, y, 6, 0, Math.PI * 2) }, 2)
      g.fillStyle = changed ? theme.ink : theme.paper; g.fill()
      g.beginPath(); g.arc(x, y, 2, 0, Math.PI * 2); g.fillStyle = changed ? theme.paper : theme.ink; g.fill()
      if (k > 100) { g.font = `500 12px ${theme.font}`; g.textAlign = 'left'; this.text('기준점', x + 13, y + 0.5); g.textAlign = 'center' }
    }
    for (const { id, cell } of this.overlay.survey ?? []) {
      const spot = roomy ? this.at(cell.column + 1, cell.row) : this.at(cell.column + 0.5, cell.row + 0.5), [x, y] = roomy ? [spot.x - 20, spot.y + 19] : [spot.x, spot.y], s = 6
      this.halo(() => { g.beginPath(); g.moveTo(x, y - s); g.lineTo(x + s, y + s * 0.8); g.lineTo(x - s, y + s * 0.8); g.closePath() }, 2)
      g.fillStyle = theme.ink; g.fill()
      g.font = `600 12px ${theme.font}`
      if (roomy) { g.textAlign = 'right'; this.text(id, x - 12, y + 0.5); g.textAlign = 'center' } else this.text(id, x, y - 15)
    }
    for (const { cell } of plates ?? []) {
      const { x, y } = this.at(cell % columns + 0.5, Math.floor(cell / columns) + below)
      this.halo(() => { g.beginPath(); g.arc(x, y, 5, 0, Math.PI * 2) }, 2)
      g.fillStyle = theme.ink; g.fill()
    }
    this.pins.forEach((cell, index) => { const { x, y } = this.at(cell.column + 1, cell.row); this.tag(x - Math.min(16, k / 4), y + Math.min(16, this.tall / 4), 'ABC'[index]!, theme.pins[index]!) })

    if (this.hovered && k > 5) {
      const inset = 1 / k
      g.globalAlpha = 0.55
      g.strokeStyle = theme.ink
      g.lineWidth = 1.5
      this.around(this.hovered.column + inset, this.hovered.row + inset / camera.shape.aspect, 1 - inset * 2, 1 - inset * 2 / camera.shape.aspect)
      g.stroke()
      g.globalAlpha = 1
    }

    const moved = [this.reticleX.step(dt), this.reticleY.step(dt), this.reticleOn.step(dt)].some(Boolean)
    if (this.reticleOn.value > 0.01) {
      const row = this.reticleY.value / camera.shape.aspect, { x, y } = this.at(this.reticleX.value, row), wide = k > 14 && this.tall > 14, [rw, rh] = wide ? [k / 2, this.tall / 2] : [7, 7]
      const at = this.selected, edge = (first: boolean, last: boolean) => at && corner && first && last ? corner : wide ? 2 : 0
      const corners = [edge(at?.row === 0, at?.column === 0), edge(at?.row === 0, at?.column === columns - 1), edge(at?.row === rows - 1, at?.column === columns - 1), edge(at?.row === rows - 1, at?.column === 0)]
      g.globalAlpha = this.reticleOn.value
      this.halo(() => { if (!wide) { g.beginPath(); g.arc(x, y, rw, 0, Math.PI * 2) } else if (camera.flat) { g.beginPath(); g.roundRect(x - rw, y - rh, rw * 2, rh * 2, corners) } else this.around(this.reticleX.value - 0.5, row - 0.5, 1, 1) }, 2.5)
      if (this.ping >= 0) {
        const t = since(this.ping, now, PING)
        if (t >= 1) this.ping = -1
        else {
          const out = 2 + ease(t) * 12
          g.globalAlpha = (1 - t) * 0.6
          g.strokeStyle = theme.ink
          g.lineWidth = 2
          g.beginPath()
          if (wide && camera.flat) g.roundRect(x - rw - out, y - rh - out, (rw + out) * 2, (rh + out) * 2, out)
          else g.arc(x, y, Math.min(rw, rh) + out, 0, Math.PI * 2)
          g.stroke()
          busy = true
        }
      }
      g.globalAlpha = 1
    }
    if (camera.flat) { if (settled && k < ROOMY) this.why(); this.rulers() } else this.veil()
    this.pointer()
    return busy || moved
  }

  private halo(path: () => void, width: number, stroke = this.theme.ink) {
    const { g, theme } = this
    g.strokeStyle = theme.paper; g.lineWidth = width + 3; path(); g.stroke()
    g.strokeStyle = stroke; g.lineWidth = width; path(); g.stroke()
  }
  private around(column: number, row: number, width: number, height: number) {
    const { g, camera } = this
    g.beginPath()
    if (camera.flat) { const { x, y } = this.at(column, row); g.rect(x, y, width * this.k, height * this.tall); return }
    const line = (c0: number, r0: number, c1: number, r1: number) => this.along(c0, r0, c1, r1, (at) => g.lineTo(at.x, at.y)), start = this.at(column, row)
    g.moveTo(start.x, start.y)
    line(column, row, column + width, row); line(column + width, row, column + width, row + height); line(column + width, row + height, column, row + height); line(column, row + height, column, row)
    g.closePath()
  }
  private along(c0: number, r0: number, c1: number, r1: number, visit: (at: Spot) => void) {
    const { land } = this.camera, parts = land ? clamp(Math.ceil(Math.max(Math.abs(c1 - c0), Math.abs(r1 - r0)) / land.plan.step), 1, 256) : 1
    for (let i = 1; i <= parts; i++) visit(this.at(c0 + (c1 - c0) * i / parts, r0 + (r1 - r0) * i / parts))
  }
  private regions(labels: Int32Array) {
    const { g, camera } = this, { rows, columns } = camera.shape, { edges, tags } = this.outline?.labels === labels ? this.outline : this.outline = outlineOf(labels, rows, columns), big = this.k > ROOMY
    this.halo(() => {
      g.beginPath()
      for (let i = 0; i < edges.length; i += 4) { const [c0, r0, c1, r1] = edges.slice(i, i + 4) as [number, number, number, number], from = this.at(c0, r0); g.moveTo(from.x, from.y); this.along(c0, r0, c1, r1, ({ x, y }) => g.lineTo(x, y)) }
    }, 2)
    for (const { label, cell } of tags) { const off = big ? 1 : 0.5, { x, y } = this.at(cell % columns + off, Math.floor(cell / columns) + off); this.tag(x - (big ? 18 : 0), y - (big ? 18 : 0), String(label % 1000), this.theme.ink) }
  }
  private why() {
    const { g, source, theme, k, camera, layer } = this
    if (!source || layer === 'support' || layer === 'status' || layer === 'network') return
    const { step, letter, most } = NOTE, { x: left, y: top, w, h } = camera.clear
    const key = [layer, source.key, source.count('support'), source.count(layer), camera.x.value.toFixed(3), camera.y.value.toFixed(3), k.toFixed(5), w, h].join()
    if (key !== this.notes.key) {
      const across = Math.floor(w / step), grid = Array.from({ length: across * Math.floor(h / step) }, (_, i) => {
        const cell = camera.cellAt(left + (i % across + 0.5) * step, top + (Math.floor(i / across) + 0.5) * step)
        return cell && source.has(layer, cell.row, cell.column) && source.at(layer, cell.row, cell.column) === null ? whyEmpty(source, cell.row, cell.column) ?? '값 없음' : ''
      })
      this.notes = { key, list: notesOf(grid, across, (text) => Math.ceil((text.length + 1) * letter / step)).slice(0, most).map(({ column, row, text }) => ({ x: left + column * step, y: top + row * step, text })) }
    }
    g.font = `500 12.5px ${theme.font}`
    for (const { x, y, text } of this.notes.list) { g.strokeStyle = theme.field; g.lineWidth = 5; g.strokeText(text, x, y); g.fillStyle = theme.muted; g.fillText(text, x, y) }
  }
  private veil() {
    const { g, camera, theme } = this, top = camera.insets[0]!.top, fall = g.createLinearGradient(0, top * 0.6, 0, top * 1.6)
    fall.addColorStop(0, theme.field)
    fall.addColorStop(1, `rgb(from ${theme.field} r g b / 0)`)
    g.globalAlpha = camera.raised
    g.fillStyle = fall
    g.fillRect(0, 0, camera.width, top * 1.6)
    g.globalAlpha = 1
  }
  private rulers() {
    const { g, theme, k, camera, tall } = this, { rows, columns, aspect } = camera.shape, { x: left, y: top, w, h } = camera.clear, [ox, oy] = [camera.x.value, camera.y.value]
    const brim = camera.insets[0]!.top, side = Math.max(left - RULER.left, -ox * k - RULER.left), y0 = Math.max(brim, -oy * k - RULER.top), end = left + w, middle = y0 + RULER.top / 2
    g.fillStyle = theme.field
    if (y0 === brim) g.fillRect(0, 0, camera.width, top)
    if (side === left - RULER.left) g.fillRect(0, 0, left, camera.height)
    const step = (size: number, room: number) => { const rough = room / size, power = 10 ** Math.floor(Math.log10(Math.max(1, rough))); return [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough)! }
    const at = (cell: Cell) => ({ x: (cell.column + 0.5 - ox) * k, y: ((cell.row + 0.5) * aspect - oy) * k })
    const flags = [this.hovered && { ...at(this.hovered), cell: this.hovered, strong: false }, this.selected && this.reticleOn.target && { ...at(this.selected), cell: this.selected, strong: true }].filter((entry) => !!entry)
    g.font = `500 11.5px ${theme.font}`
    g.fillStyle = theme.muted
    for (let c = 0, by = step(k, 64); c < columns; c += by) {
      const x = (c + 0.5 - ox) * k
      if (x >= left + 6 && x <= end - 6 && flags.every((flag) => Math.abs(flag.x - x) >= 34)) g.fillText(String(c), x, middle)
    }
    for (let r = 0, by = step(tall, 44); r < rows; r += by) {
      const y = ((r + 0.5) * aspect - oy) * k
      if (y >= top + 8 && y <= top + h - 8 && flags.every((flag) => Math.abs(flag.y - y) >= 20)) g.fillText(String(r), side + RULER.left / 2, y + 0.5)
    }
    for (const { x, y, cell, strong } of flags) {
      const mark = (cx: number, cy: number, text: string) => { this.pill(cx, cy, Math.max(20, g.measureText(text).width + 12), 18, strong ? theme.ink : theme.faint); g.fillStyle = strong ? theme.paper : theme.ink; g.fillText(text, cx, cy + 0.5) }
      if (x >= left && x <= end) mark(clamp(x, left + 12, end - 12), middle, String(cell.column))
      if (y >= top && y <= top + h) mark(side + RULER.left / 2, clamp(y, top + 10, top + h - 10), String(cell.row))
    }
  }
  private pointer() {
    const { g, hovered: cell, source, theme, camera } = this
    if (!cell || !source?.has(this.layer, cell.row, cell.column) || this.readable) return
    const value = source.at(this.layer, cell.row, cell.column), text = value === null ? whyEmpty(source, cell.row, cell.column) ?? '값 없음' : wording(this.layer, value, source.unit)
    g.font = `550 13px ${theme.font}`
    const width = g.measureText(text).width + 22, { x: left, y: top, w } = camera.clear, spot = this.at(cell.column + 0.5, cell.row + 0.5), half = this.tall / 2
    const x = clamp(spot.x, left + width / 2 + 4, left + w - width / 2 - 4), above = spot.y - half - 26, y = above > top + 14 ? above : spot.y + half + 26
    this.pill(x, y, width, 26, theme.ink)
    g.fillStyle = theme.paper
    g.fillText(text, x, y + 0.5)
  }
  private pill(x: number, y: number, width: number, height: number, fill: string) {
    const { g } = this
    g.beginPath()
    g.roundRect(x - width / 2, y - height / 2, width, height, height / 2)
    g.fillStyle = fill
    g.fill()
  }
  private tag(x: number, y: number, text: string, fill: string) {
    const { g, theme } = this
    g.font = `600 12px ${theme.font}`
    const half = Math.max(10, g.measureText(text).width / 2 + 5)
    g.beginPath()
    g.roundRect(x - half, y - 10, half * 2, 20, 10)
    g.strokeStyle = theme.paper
    g.lineWidth = 3
    g.stroke()
    g.fillStyle = fill
    g.fill()
    g.fillStyle = theme.paper
    g.fillText(text, x, y + 0.5)
  }
  private text(text: string, x: number, y: number) {
    const { g, theme } = this
    g.strokeStyle = theme.paper
    g.lineWidth = 4
    g.strokeText(text, x, y)
    g.fillStyle = theme.ink
    g.fillText(text, x, y)
  }
}
