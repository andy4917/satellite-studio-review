import { useEffect, useMemo, useRef, useState } from 'react'
import { SUPPORT_ORDER, VELOCITY_ORDER } from '../engine/text'
import { useApp } from '../state/app'
import type { LayerName } from '../state/study'
import { nice, type Scale } from './colour'
import type { GridSource } from './source'

const fit = (source: GridSource, layer: LayerName) => { const most = source.magnitude(layer), peak = source.peak(layer); return most ? nice(peak <= most * 1.6 ? peak : most) : 1 }

export function useScale(source: GridSource | null, layer: LayerName, samples: number, start?: { unit: string; limit: number }) {
  const [fixed, setFixed] = useState<Record<string, number | null>>({}), held = useRef<Record<string, number>>(start?.limit ? { [`value:${start.unit}`]: start.limit } : {})
  const unit = source?.unit ?? start?.unit ?? '', slot = `${layer}:${unit}`, found = useMemo(() => source ? fit(source, layer) : 0, [source, layer])
  if (found) held.current[slot] ??= found
  const limit = fixed[slot] ?? (layer === 'samples' ? samples : layer === 'coherence' ? 1 : held.current[slot] ?? 0)
  const beyond = useMemo(() => {
    let cells = 0
    if (source && limit && source.peak(layer) > limit * (1 + 1e-9)) source.planes[layer]!.visit((value, n) => { if (Math.abs(value) > limit * (1 + 1e-9)) cells += n })
    return cells
  }, [source, layer, limit])
  return {
    unit, scale: { layer, limit } as Omit<Scale, 'scheme'>, fixed: fixed[slot] ?? null,
    setFixed: (value: number | null) => setFixed({ ...fixed, [slot]: value }),
    beyond, enough: source && beyond ? nice(source.peak(layer)) : null,
    suggested: found && layer !== 'samples' && layer !== 'coherence' && found !== limit ? found : null
  }
}
export function useProblem(source: GridSource | null) {
  const ready = useApp((state) => state.engine.kind === 'ready')
  const lost = source?.error?.code === 'engine_lost'
  useEffect(() => { if (ready && lost) source!.retry() }, [ready, lost, source])
  return lost ? null : source?.error ?? null
}
export function useMissing(source: GridSource | null): number | null {
  const whole = !!source?.whole('value')
  return useMemo(() => { if (!whole) return null; let cells = 0; source!.planes.value!.visit((value, n) => { if (Number.isNaN(value)) cells += n }); return cells }, [source, whole])
}
export function useCounts(source: GridSource | null): number[] | null {
  const layer = source?.layers.includes('status') ? 'status' : 'support'
  const ready = !!source?.whole(layer)
  return useMemo(() => {
    if (!ready) return null
    const counts = new Array<number>((layer === 'status' ? VELOCITY_ORDER : SUPPORT_ORDER).length).fill(0)
    source!.planes[layer]!.visit((code, n) => { if (!Number.isNaN(code)) counts[code]! += n })
    return counts
  }, [source, ready])
}
