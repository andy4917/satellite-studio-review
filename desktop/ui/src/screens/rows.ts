import { clamp } from '../map/spring'
import type { Plane } from '../map/source'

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
  const counts = new Uint32Array(65536)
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
    for (let k = high ? 0x8000 : 0xffff; k >= 0; k--) {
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
