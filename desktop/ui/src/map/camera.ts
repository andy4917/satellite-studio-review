import type { Cell } from '../state/study'
import { fitIn, roomOf, type Insets, type Shape } from './grid'
import type { Land } from './land'
import { clamp, Spring } from './spring'

export interface Spot { x: number; y: number }
interface Room { x: number; y: number; w: number; h: number }

const LEAN = 0.92, LEANS = [0.35, 1.2] as const
const RISING = 9
const CLOSEST = 240

export class Camera {
  width = 1
  height = 1
  shape: Shape = { rows: 1, columns: 1, aspect: 1 }
  insets: Insets[] = [{ left: 0, top: 0, right: 0, bottom: 0 }]
  fitted = true
  reduced = false
  /** 배경 지도가 화면 끝까지 깔렸는지. 이때는 눈금 자리에도 지도가 있다. */
  bleed = false
  land: Land | null = null
  readonly zoom = new Spring(0)
  readonly x = new Spring(0)
  readonly y = new Spring(0)
  readonly lean = new Spring(0)
  readonly turn = new Spring(0)
  readonly rise = new Spring(1, 12)
  private anchor: (Spot & { at: Spot; z: number }) | null = null
  private glide: Spot | null = null
  private pace: number | undefined
  onView: () => void = () => {}

  get k() { return Math.exp(this.zoom.value) }
  get flat() { return this.lean.value === 0 && this.lean.target === 0 }
  get raised() { return Math.min(1, Math.sin(this.lean.value) / Math.sin(LEANS[0])) }
  get clear(): Room {
    const rooms = this.insets.map((inset) => roomOf(this.width, this.height, inset))
    return rooms.reduce((best, room) => this.scaleIn(room) > this.scaleIn(best) * 1.02 ? room : best)
  }
  get pivot(): Spot { const { x, y, w, h } = this.clear; return { x: x + w / 2, y: y + h / 2 } }
  get centre(): Spot { const { x, y } = this.pivot; return { x: this.x.value + x / this.k, y: this.y.value + y / this.k } }

  lift(metres: number) { return this.land ? (metres - this.land.middle) * this.rise.value / this.land.metres : 0 }
  heightAt(x: number, y: number): number | null { const metres = this.land?.at(x, y / this.shape.aspect); return metres == null ? null : this.lift(metres) }

  project(x: number, y: number, z = 0): Spot {
    const { k, centre, pivot } = this, dx = x - centre.x, dy = y - centre.y, c = Math.cos(this.turn.value), s = Math.sin(this.turn.value)
    return { x: pivot.x + k * (dx * c - dy * s), y: pivot.y + k * ((dx * s + dy * c) * Math.cos(this.lean.value) - z * Math.sin(this.lean.value)) }
  }
  ground(sx: number, sy: number, z = 0): Spot {
    const { centre, pivot } = this, { x, y } = this.back((sx - pivot.x) / this.k, (sy - pivot.y) / this.k + z * Math.sin(this.lean.value))
    return { x: centre.x + x, y: centre.y + y }
  }
  private back(u: number, v: number): Spot {
    const c = Math.cos(this.turn.value), s = Math.sin(this.turn.value), w = v / Math.cos(this.lean.value)
    return { x: u * c + w * s, y: w * c - u * s }
  }
  private put(world: Spot, sx: number, sy: number, z = 0) {
    const { pivot, k } = this, { x, y } = this.back((sx - pivot.x) / k, (sy - pivot.y) / k + z * Math.sin(this.lean.value))
    this.x.jump(world.x - x - pivot.x / k)
    this.y.jump(world.y - y - pivot.y / k)
  }
  meet(sx: number, sy: number): (Spot & { z: number }) | null {
    const { land } = this
    if (this.flat || !land) return { ...this.ground(sx, sy), z: 0 }
    const high = this.lift(land.high), low = this.lift(land.low), reach = (high - low) * Math.tan(this.lean.value), steps = Math.min(4096, Math.ceil(reach / land.plan.step * 2) + 1)
    const over = (z: number) => { const { x, y } = this.ground(sx, sy, z), at = this.heightAt(x, y); return at === null ? null : at - z }
    let above = high
    for (let i = 0; i <= steps; i++) {
      const z = high + (low - high) * i / steps, gap = over(z)
      if (gap === null || gap < 0) { above = z; continue }
      let below = z
      for (let n = 0; n < 24; n++) { const middle = (above + below) / 2; if ((over(middle) ?? -1) >= 0) below = middle; else above = middle }
      return { ...this.ground(sx, sy, below), z: below }
    }
    return null
  }
  cellAt(sx: number, sy: number): Cell | null {
    const { rows, columns, aspect } = this.shape
    if (!this.bleed && (sx < this.clear.x && this.flat || sy < this.clear.y)) return null
    const at = this.meet(sx, sy)
    if (!at) return null
    const row = Math.floor(at.y / aspect), column = Math.floor(at.x)
    return row >= 0 && column >= 0 && row < rows && column < columns ? { row, column } : null
  }
  nearest(sx: number, sy: number): Cell {
    const { rows, columns, aspect } = this.shape, { x, y } = this.meet(sx, sy) ?? this.ground(sx, sy)
    return { row: clamp(Math.floor(y / aspect), 0, rows - 1), column: clamp(Math.floor(x), 0, columns - 1) }
  }
  get seen() {
    const { land, flat } = this, levels = flat || !land ? [0] : [this.lift(land.low), this.lift(land.high)]
    const all = levels.flatMap((z) => [[0, 0], [this.width, 0], [0, this.height], [this.width, this.height]].map(([x, y]) => this.ground(x!, y!, z)))
    return { left: Math.min(...all.map(({ x }) => x)), right: Math.max(...all.map(({ x }) => x)), top: Math.min(...all.map(({ y }) => y)), bottom: Math.max(...all.map(({ y }) => y)) }
  }

  /** 땅 모형의 옆면만큼 아래가 더 보인다. 가운데에 놓으려고 올릴 거리다. */
  private lower(lean: number, turn: number): Spot {
    const drop = lean && this.land ? this.sunk * Math.tan(lean) / 2 : 0
    return { x: drop * Math.sin(turn), y: drop * Math.cos(turn) }
  }
  private get sunk() { return this.land!.foot }
  private size(lean = this.lean.target, turn = this.turn.target) {
    const { rows, columns, aspect } = this.shape
    if (!lean || !this.land) return { w: columns, h: rows * aspect }
    const around = this.land.plan.margin, c = Math.abs(Math.cos(turn)), s = Math.abs(Math.sin(turn)), wide = columns + around * 2, tall = rows * aspect + around * 2
    return { w: wide * c + tall * s, h: (wide * s + tall * c) * Math.cos(lean) + ((this.land.high - this.land.low) * this.rise.target / this.land.metres + this.sunk) * Math.sin(lean) }
  }
  private scaleIn(room: { w: number; h: number }) {
    const { w, h } = this.size(), most = fitIn(room, this.shape)
    return this.lean.target && this.land ? Math.min(room.w / w, room.h / h, CLOSEST) : most
  }
  get fitScale() { return this.scaleIn(this.clear) }
  place(shape?: number) {
    const { x, y, w, h } = this.clear, size = this.size(), k = this.fitScale
    const width = shape ? Math.min(w, h / shape) : size.w * k, height = shape ? width * shape : size.h * k
    return { x: x + (w - width) / 2, y: y + (h - height) / 2, width, height }
  }

  portrait() {
    const { w, h } = this.size(LEAN, 0)
    return { width: w, height: h, at: (width: number, height: number) => {
      const made = Object.assign(new Camera(), { width, height, shape: this.shape, land: this.land }), { rows, columns, aspect } = this.shape
      made.lean.jump(LEAN); made.rise.jump(this.rise.target); made.zoom.jump(Math.log(width / w))
      const down = this.lower(LEAN, 0)
      made.put({ x: columns / 2 + down.x, y: rows * aspect / 2 + down.y }, width / 2, height / 2)
      return made
    } }
  }
  fit(instant = false) {
    const k = Math.max(1e-4, this.fitScale), { rows, columns, aspect } = this.shape, { x, y } = this.pivot, down = this.lower(this.lean.target, this.turn.target)
    this.fitted = true
    this.moveTo(Math.log(k), columns / 2 + down.x - x / k, rows * aspect / 2 + down.y - y / k, instant)
  }
  private moveTo(zoom: number, x: number, y: number, instant = false) {
    this.anchor = this.glide = null
    if (instant || this.reduced) { this.zoom.jump(zoom); this.x.jump(x); this.y.jump(y) } else { this.zoom.target = zoom; this.x.target = x; this.y.target = y }
    this.onView()
  }
  cover({ x, y, width, height }: { x: number; y: number; width: number; height: number }) {
    const k = width / this.shape.columns
    this.zoom.jump(Math.log(k)); this.x.jump(-x / k); this.y.jump(-(y + (height - k * this.shape.rows * this.shape.aspect) / 2) / k)
  }
  hold(change: () => void) {
    if (this.fitted) return change()
    const { x, y } = this.pivot, world = this.ground(x, y)
    change()
    this.put(world, x, y)
  }
  resize(width: number, height: number) {
    const world = this.ground(this.width / 2, this.height / 2)
    this.width = Math.max(1, width); this.height = Math.max(1, height)
    if (!this.fitted) this.put(world, width / 2, height / 2)
  }
  zoomBy(factor: number, sx = this.pivot.x, sy = this.pivot.y) {
    const target = clamp(this.zoom.target + Math.log(factor), Math.log(this.fitScale * 0.5), Math.log(Math.max(CLOSEST, this.fitScale * 1.6))), { x, y, z } = this.meet(sx, sy) ?? { ...this.ground(sx, sy), z: 0 }
    this.fitted = false
    this.glide = null
    this.anchor = { x: sx, y: sy, at: { x, y }, z }
    this.zoom.target = target
    if (this.reduced) this.zoom.jump(target)
    this.onView()
  }
  reveal(cell: Cell, instant = false) {
    if (this.fitted) return
    const k = Math.exp(this.zoom.target), [wx, wy] = [cell.column + 0.5, (cell.row + 0.5) * this.shape.aspect]
    const now = this.project(wx, wy, this.heightAt(wx, wy) ?? 0), settled = this.flat ? { x: (wx - this.x.target) * k, y: (wy - this.y.target) * k } : now
    const room = this.clear, edge = Math.min(48, room.w / 6, room.h / 6), off = (at: number, from: number, to: number) => at < from ? at - from : at > to ? at - to : 0
    const move = this.back(off(settled.x, room.x + edge, room.x + room.w - edge) / k, off(settled.y, room.y + edge, room.y + room.h - edge) / k)
    if (move.x || move.y) this.moveTo(this.zoom.target, this.x.target + move.x, this.y.target + move.y, instant)
  }
  drag(dx: number, dy: number) {
    this.anchor = this.glide = null
    this.fitted = false
    this.zoom.jump(this.zoom.value)
    this.shift(dx, dy)
    this.onView()
  }
  private shift(dx: number, dy: number) {
    const { x, y } = this.back(dx / this.k, dy / this.k), { rows, columns, aspect } = this.shape, bound = (origin: number, size: number, extent: number) => { const half = size / 2 / this.k; return clamp(origin, -half, extent - half) }
    this.x.jump(bound(this.x.value - x, this.width, columns))
    this.y.jump(bound(this.y.value - y, this.height, rows * aspect))
  }
  release(vx: number, vy: number) { if (!this.reduced && Math.hypot(vx, vy) > 120) this.glide = { x: vx, y: vy } }
  halt() { this.anchor = this.glide = null; for (const spring of [this.zoom, this.x, this.y]) spring.jump(spring.value) }

  stand(up: boolean, instant = false) {
    this.lean.target = up ? LEAN : 0
    this.turn.target = up ? this.turn.target : Math.round(this.turn.target / Math.PI / 2) * Math.PI * 2
    this.pace = RISING
    if (instant || this.reduced) { this.lean.jump(this.lean.target); this.turn.jump(this.turn.target) }
    this.fit(instant)
  }
  orbit(dx: number, dy: number) {
    this.anchor = this.glide = null
    this.turn.jump(this.turn.value - dx * 0.006)
    this.lean.jump(clamp(this.lean.value - dy * 0.005, ...LEANS))
    this.fitted = false
    this.onView()
  }
  turnBy(angle: number) { this.aim(this.turn.target + angle) }
  north() { this.aim(Math.round(this.turn.target / Math.PI / 2) * Math.PI * 2) }
  private aim(turn: number) { this.turn.target = turn; if (this.reduced) this.turn.jump(turn); if (this.fitted) this.fit(); else this.onView() }

  step(dt: number): boolean {
    const leaning = [this.lean.step(dt, RISING), this.turn.step(dt, this.pace ?? 14), this.rise.step(dt)].some(Boolean)
    if (!leaning) this.pace = undefined
    let moving = this.zoom.step(dt, this.pace) || leaning
    if (this.anchor) {
      const { x, y, at, z } = this.anchor
      this.put(at, x, y, z)
      if (!moving) this.anchor = null
    } else moving = [this.x.step(dt, this.pace), this.y.step(dt, this.pace)].some(Boolean) || moving
    if (this.glide) {
      const { x, y } = this.glide, keep = Math.exp(-6.5 * dt)
      this.shift(x * dt, y * dt)
      this.glide = Math.hypot(x, y) * keep > 12 ? { x: x * keep, y: y * keep } : null
      moving = true
    }
    return moving
  }
}
