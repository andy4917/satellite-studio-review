import { useEffect, useMemo, useReducer, useRef, useState } from 'react'
import { SUPPORT_ORDER, VELOCITY_ORDER } from '../engine/text'
import { useApp } from '../state/app'
import type { LayerName } from '../state/study'
import { nice, type Scale } from './colour'
import type { GridSource } from './source'

/** 색 범위. 보이는 조각을 처음 다 읽었을 때의 값에 맞추고, 그 뒤로는 사용자가 바꾸기 전까지 그대로 둔다.
 *  조건을 바꿀 때마다 범위가 따라 움직이면 값이 같은 칸의 색이 달라져 움직임이 변한 것처럼 보인다. 넘는 칸은 따로 센다. */
/** 가장 큰 값이 나머지와 크게 다르지 않으면 모두 담는다. 몇 칸만 유난히 클 때는 98%에 맞추고 넘는 칸을 따로 알린다. */
const fit = (source: GridSource, layer: LayerName) => { const most = source.magnitude(layer), peak = source.peak(layer); return most ? nice(peak <= most * 1.6 ? peak : most) : source.count(layer) === source.tiles ? 1 : 0 }

/** start: 값의 단위와, 앞서 본 그림이 있으면 그 색 범위. 같은 값을 다시 읽는 동안 그림의 색을 그대로 읽을 수 있고, 다 읽은 뒤에도 색이 바뀌지 않는다. */
export function useScale(source: GridSource | null, layer: LayerName, samples: number, start?: { unit: string; limit: number }) {
  const [, refresh] = useReducer((n: number) => n + 1, 0)
  const [fixed, setFixed] = useState<Record<string, number | null>>({})
  const held = useRef<Record<string, { limit: number; settled: boolean }>>(start?.limit ? { [`value:${start.unit}`]: { limit: start.limit, settled: true } } : {})
  useEffect(() => source?.subscribe(() => refresh()), [source])
  const unit = source?.unit ?? start?.unit ?? '', slot = `${layer}:${unit}`
  const read = source ? source.count(layer) : 0, found = useMemo(() => source ? fit(source, layer) : 0, [source, layer, read])
  const now = held.current[slot] ??= { limit: 0, settled: false }, progress = source ? source.progress(layer) : { read: 0, total: 0 }
  if (found && !now.settled) { now.limit = Math.max(now.limit, found); now.settled = progress.total > 0 && progress.read === progress.total }
  const limit = fixed[slot] ?? (layer === 'samples' ? samples : layer === 'coherence' ? 1 : now.limit)
  const beyond = useMemo(() => {
    let cells = 0
    if (source && limit && source.peak(layer) > limit * (1 + 1e-9)) for (const value of source.planes[layer]!) if (Math.abs(value) > limit * (1 + 1e-9)) cells++
    return cells
  }, [source, layer, read, limit])
  return {
    unit, scale: { layer, limit } as Omit<Scale, 'scheme'>, fixed: fixed[slot] ?? null,
    setFixed: (value: number | null) => setFixed({ ...fixed, [slot]: value }),
    /** 읽은 칸 가운데 색 범위를 넘는 수와, 모두 담으려면 필요한 끝값. */
    beyond, enough: source && beyond ? nice(source.peak(layer)) : null,
    /** 읽은 값에 맞춘 범위가 지금과 다르면 그 끝값. */
    suggested: found && layer !== 'samples' && layer !== 'coherence' && found !== limit ? found : null,
    progress,
    whole: !!source && source.count(layer) === source.tiles
  }
}
/** 엔진이 끊겨 실패한 조각은 다시 연결되면 이어서 읽는다. 끊긴 동안의 안내는 위쪽 띠가 맡는다. */
export function useProblem(source: GridSource | null) {
  const ready = useApp((state) => state.engine.kind === 'ready')
  const lost = source?.error?.code === 'engine_lost'
  useEffect(() => { if (ready && lost) source!.retry() }, [ready, lost, source])
  return lost ? null : source?.error ?? null
}
/** 지도를 끝까지 읽은 다음에 센, 값이 없는 칸 수. 이유는 몰라도 수는 안다. */
export function useMissing(source: GridSource | null): number | null {
  const whole = !!source && source.count('value') === source.tiles
  return useMemo(() => { if (!whole) return null; let cells = 0; for (const value of source!.planes.value!) if (Number.isNaN(value)) cells++; return cells }, [source, whole])
}
/** 지도를 끝까지 읽은 다음에 센, 판정별 칸 수. */
export function useCounts(source: GridSource | null): number[] | null {
  const layer = source?.layers.includes('status') ? 'status' : 'support'
  const ready = !!source && source.count(layer) === source.tiles
  return useMemo(() => {
    if (!ready) return null
    const counts = new Array<number>((layer === 'status' ? VELOCITY_ORDER : SUPPORT_ORDER).length).fill(0)
    for (const code of source!.planes[layer]!) if (!Number.isNaN(code)) counts[code]!++
    return counts
  }, [source, ready])
}
