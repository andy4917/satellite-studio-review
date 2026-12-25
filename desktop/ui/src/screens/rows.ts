import { clamp } from '../map/spring'
import type { Plane, TilePlane } from '../map/plane'

const RADIX = 1 << 16
export const ROW = 34
const SPARE = 10
/** 스크롤 위치는 한 정밀도 실수로 다뤄져 2^24px을 넘으면 줄이 어긋난다. 이보다 긴 표는 이만큼씩 잘라 이어 보인다. */
export const MOST = 400_000

export interface View { base: number; top: number; room: number }

export function reach(top: number, room: number, row: number, rows: number): number {
  const at = row * ROW
  if (at >= top && at + ROW <= top + room) return top
  const near = at < top ? at : at + ROW - room
  return clamp(Math.abs(near - top) > room ? at - Math.floor((room - ROW) / 2) : near, 0, Math.max(0, rows * ROW - room))
}
export const drawnRows = (top: number, room: number, rows: number) => ({ from: Math.max(0, Math.floor(top / ROW) - SPARE), to: Math.min(rows, Math.ceil((top + room) / ROW) + SPARE) })
export const holding = (base: number, rank: number, total: number, most = MOST) => rank >= base && rank < base + most ? base : clamp(rank - Math.floor(most / 2), 0, Math.max(0, total - most))

/** 원래 정밀도로 절댓값 내림차순 정렬. 동률과 끝에 모은 결측은 칸 번호 순이다. */
export function bySize(plane: Plane): Uint32Array {
  const n = plane.length
  if (n < 2) return new Uint32Array(n)
  let order = new Uint32Array(n), scratch = new Uint32Array(n)
  for (let i = 0; i < n; i++) order[i] = i
  const width = plane.BYTES_PER_ELEMENT / 2
  const words = new Uint16Array(plane.buffer, plane.byteOffset, n * width)
  const counts = new Uint32Array(RADIX)
  const little = new Uint8Array(new Uint16Array([1]).buffer)[0] === 1
  for (let part = 0; part < width; part++) {
    const offset = little ? part : width - part - 1
    const high = part === width - 1
    // 최상위 자리에서 부호를 제외하고 0은 결측에만 배정한다.
    const digit = (i: number) => {
      if (Number.isNaN(plane[i])) return 0
      const word = words[i * width + offset]!
      return high ? (word & 0x7fff) + 1 : word
    }
    counts.fill(0)
    for (let i = 0; i < n; i++) counts[digit(i)]!++
    if (counts[digit(0)] === n) continue
    let start = 0
    for (let k = high ? 0x8000 : RADIX - 1; k >= 0; k--) {
      const size = counts[k]!
      counts[k] = start
      start += size
    }
    for (let i = 0; i < n; i++) {
      const index = order[i]!
      scratch[counts[digit(index)]!++] = index
    }
    const previous = order
    order = scratch
    scratch = previous
  }
  return order
}

function descendingOffsets(counts: Uint32Array, stride?: number) {
  let offset = 0
  for (let i = counts.length - 1; i >= 0; i--) {
    const n = counts[i]!
    if (!n) continue
    counts[i] = offset
    offset += stride ?? n
  }
}

export const jointBins = (n: number, lower: number, upper: number) => lower * upper <= n ? lower * upper : 0

export function tableOrder(plane: TilePlane) {
  let version = -1, index: Uint32Array | null = null
  return (byMagnitude: boolean) => {
    if (!byMagnitude) return null
    if (version !== plane.version) {
      index = byTileSize(plane)
      version = plane.version
    }
    return index
  }
}

export function byTileSize(plane: TilePlane): Uint32Array | null {
  if (!plane.singlePrecision || !plane.complete) return bySize(plane.dense())

  const value = new Float32Array(1), word = new Uint32Array(value.buffer)
  const key = (v: number) => {
    value[0] = v
    const bits = word[0]! & 0x7fffffff
    return bits > 0x7f800000 ? 0 : bits + RADIX
  }
  const low = new Uint32Array(RADIX), high = new Uint32Array(RADIX)
  let lower = 0, upper = 0
  plane.visit((v, count) => {
    const code = key(v), lo = code & (RADIX - 1), hi = code >>> 16
    if (!low[lo]) lower++
    if (!high[hi]) upper++
    low[lo]! += count
    high[hi]! += count
  })
  if (lower === 1 && upper === 1) return null
  const order = new Uint32Array(plane.length)
  const bins = jointBins(plane.length, lower, upper)
  if (bins) {
    descendingOffsets(low, 1)
    descendingOffsets(high, lower)
    const slots = new Uint32Array(bins)
    const group = (code: number) => high[code >>> 16]! + low[code & (RADIX - 1)]!
    plane.visit((v, count) => { slots[group(key(v))]! += count })
    let start = 0
    for (let i = 0; i < slots.length; i++) {
      const n = slots[i]!
      slots[i] = start
      start += n
    }
    plane.rows((data, at, from, size) => {
      if (data.length === 1) {
        const slot = group(key(data[0]!)), dest = slots[slot]!
        for (let i = 0; i < size; i++) order[dest + i] = at + i
        slots[slot]! += size
      } else for (let i = 0; i < size; i++) order[slots[group(key(data[from + i]!))]!++] = at + i
    })
    return order
  }
  descendingOffsets(low)
  descendingOffsets(high)
  const indices = new Uint32Array(plane.length), upperDigits = new Uint16Array(plane.length)
  plane.rows((data, at, from, size) => {
    for (let i = 0; i < size; i++) {
      const code = key(data[data.length === 1 ? 0 : from + i]!)
      const dest = low[code & (RADIX - 1)]!++
      indices[dest] = at + i
      upperDigits[dest] = code >>> 16
    }
  })
  for (let i = 0; i < indices.length; i++) order[high[upperDigits[i]!]!++] = indices[i]!
  return order
}
