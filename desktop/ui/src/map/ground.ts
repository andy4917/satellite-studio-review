import type { Earth } from './earth'
import { fitting } from './lay'
import type { Surface } from './surface'

/** EOX::Maps. 출처를 적으면 앱에서 쓸 수 있고 계정과 열쇠가 필요 없다. 호스트와 CSP도 이 서버만 연다. */
const SERVER = 'https://tiles.maps.eox.at/wmts/1.0.0'
export const CREDIT = '© OpenStreetMap contributors, © EOX maps.eox.at'
export const SPLIT = 4
const KINDS = { land: { id: 'terrain-light_3857', file: 'jpg', deepest: 17 }, names: { id: 'overlay_3857', file: 'png', deepest: 14 } }
type Kind = keyof typeof KINDS
const PIXELS = 256, AT_ONCE = 8, MOST = 110, KEPT = 300, ABOVE = 5
const POLE = 85.05

export interface Region { left: number; top: number; right: number; bottom: number }
export interface Patch { kind: Kind; z: number; x: number; y: number; spots: Float32Array; box: Region; texture: WebGLTexture | null; state: 'waiting' | 'reading' | 'have' | 'none' | 'lost' }
export type Reading = 'reading' | 'ready' | 'lost'

const lonOf = (x: number, z: number) => x / 2 ** z * 360 - 180
const latOf = (y: number, z: number) => Math.atan(Math.sinh(Math.PI * (1 - 2 * y / 2 ** z))) * 180 / Math.PI
const tileX = (lon: number, z: number) => (lon + 180) / 360 * 2 ** z
const tileY = (lat: number, z: number) => (1 - Math.asinh(Math.tan(lat * Math.PI / 180)) / Math.PI) / 2 * 2 ** z
const levelOf = (across: number, pixels: number, deepest: number) => Math.min(deepest, Math.max(0, Math.round(Math.log2(across / pixels))))

export class Ground {
  onChange: () => void = () => {}
  times = 0
  /** 앱에 한글 이름이 없는 곳에서만 서버의 이름을 받는다. */
  foreign = false
  private earth: Earth | null = null
  private readonly patches = new Map<string, Patch>()
  private wanted: Patch[] = []
  private want = ''
  private readonly asked = new Map<Patch, AbortController>()

  constructor(private readonly surface: Surface) {}

  use(earth: Earth | null) { if (earth !== this.earth) { this.clear(); this.earth = earth } }
  clear() {
    this.asked.forEach((asked) => asked.abort())
    this.asked.clear()
    this.patches.forEach(({ texture }) => this.surface.drop(texture))
    this.patches.clear()
    this.wanted = []
    this.want = ''
    this.times++
  }
  retry() { for (const [key, patch] of this.patches) if (patch.state === 'lost') this.patches.delete(key); this.want = ''; this.onChange() }
  get reading(): Reading {
    const lands = this.wanted.filter(({ kind }) => kind === 'land')
    return lands.some(({ state }) => state === 'waiting' || state === 'reading') || !lands.length ? 'reading' : lands.some(({ state }) => state === 'have' || state === 'none') ? 'ready' : 'lost'
  }

  /** 보이는 곳을 덮는 조각을 가운데부터 읽는다. 땅은 화면의 화소에, 이름은 글자 크기에 맞춘 단계를 고른다. */
  look(region: Region, scale: number, ratio: number) {
    const { earth } = this
    if (!earth) return
    const spots = Array.from({ length: 25 }, (_, i) => earth.toEarth(region.left + (region.right - region.left) * (i % 5) / 4, region.top + (region.bottom - region.top) * Math.floor(i / 5) / 4)), middle = spots[12]!
    const across = Math.abs(earth.toCell(middle.x + 0.01, middle.y).x - earth.toCell(middle.x, middle.y).x) * 36000 * scale
    const [west, east] = [Math.min(...spots.map(({ x }) => x)), Math.max(...spots.map(({ x }) => x))], [south, north] = [Math.max(-POLE, Math.min(...spots.map(({ y }) => y))), Math.min(POLE, Math.max(...spots.map(({ y }) => y)))]
    if (!(across > 0) || !(east > west) || !(north > south)) return
    const cover = (kind: Kind, pixels: number) => {
      const z = levelOf(across, pixels, KINDS[kind].deepest), last = 2 ** z - 1, inside = (value: number) => Math.min(last, Math.max(0, Math.floor(value)))
      return { kind, ...fitting({ z, x0: inside(tileX(west, z)), x1: inside(tileX(east, z)), y0: inside(tileY(north, z)), y1: inside(tileY(south, z)) }, MOST) }
    }
    const sets = [cover('land', PIXELS / ratio), ...(this.foreign ? [cover('names', PIXELS)] : [])], want = JSON.stringify(sets)
    if (want === this.want) return
    this.want = want
    this.wanted = sets.flatMap(({ kind, z, x0, x1, y0, y1 }) => {
      const list: Array<[Patch, number]> = []
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) list.push([this.patch(kind, z, x, y), Math.hypot(x - (x0 + x1) / 2, y - (y0 + y1) / 2)])
      return list.sort((a, b) => a[1] - b[1]).map(([patch]) => patch)
    })
    this.asked.forEach((asked, patch) => { if (!this.wanted.includes(patch)) { asked.abort(); this.asked.delete(patch); patch.state = 'waiting' } })
    this.forget()
    this.next()
    this.times++
  }
  private patch(kind: Kind, z: number, x: number, y: number): Patch {
    const key = `${kind}/${z}/${y}/${x}`, known = this.patches.get(key)
    this.patches.delete(key)
    const patch = known ?? { kind, z, x, y, ...this.lie(z, x, y), texture: null, state: 'waiting' }
    this.patches.set(key, patch)
    return patch
  }
  private lie(z: number, x: number, y: number) {
    const spots = new Float32Array((SPLIT + 1) ** 2 * 2), box: Region = { left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity }
    for (let i = 0; i < (SPLIT + 1) ** 2; i++) {
      const at = this.earth!.toCell(lonOf(x + i % (SPLIT + 1) / SPLIT, z), latOf(y + Math.floor(i / (SPLIT + 1)) / SPLIT, z))
      spots.set([at.x, at.y], i * 2)
      box.left = Math.min(box.left, at.x); box.right = Math.max(box.right, at.x); box.top = Math.min(box.top, at.y); box.bottom = Math.max(box.bottom, at.y)
    }
    return { spots, box }
  }
  private forget() {
    for (const [key, patch] of this.patches) {
      if (this.patches.size <= KEPT) return
      if (this.wanted.includes(patch)) continue
      this.surface.drop(patch.texture)
      this.patches.delete(key)
    }
  }
  private next() {
    for (const patch of this.wanted) {
      if (this.asked.size >= AT_ONCE) return
      if (patch.state === 'waiting') void this.read(patch)
    }
  }
  private async read(patch: Patch) {
    const asked = new AbortController(), { id, file } = KINDS[patch.kind]
    this.asked.set(patch, asked)
    patch.state = 'reading'
    try {
      const answer = await fetch(`${SERVER}/${id}/default/g/${patch.z}/${patch.y}/${patch.x}.${file}`, { signal: asked.signal, credentials: 'omit', referrerPolicy: 'no-referrer' })
      const image = answer.ok ? await createImageBitmap(await answer.blob()) : null
      if (asked.signal.aborted) return image?.close()
      if (image) { patch.texture = this.surface.keep(image); image.close() }
      patch.state = image ? 'have' : answer.status === 404 ? 'none' : 'lost'
    } catch { if (asked.signal.aborted) return; patch.state = 'lost' }
    this.asked.delete(patch)
    this.times++
    this.next()
    this.onChange()
  }
  /** 아직 오지 않은 조각의 자리에는 이미 읽은 다른 단계의 조각을 깐다. */
  over(region: Region): Patch[] {
    const depth = { land: 0, names: 0 }
    for (const { kind, z } of this.wanted) depth[kind] = z
    const rank = ({ kind, z }: Patch) => z === depth[kind] ? 100 : z > depth[kind] ? 50 - z : z
    return [...this.patches.values()].filter(({ kind, z, texture, box }) => texture && z >= depth[kind] - ABOVE && z <= depth[kind] + 2 && box.left < region.right && box.right > region.left && box.top < region.bottom && box.bottom > region.top)
      .sort((a, b) => rank(a) - rank(b))
  }
}
