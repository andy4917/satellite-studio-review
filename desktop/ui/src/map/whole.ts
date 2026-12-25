import { useEffect, useReducer, useRef } from 'react'
import type { LayerName } from '../state/study'
import { hold, phaseOf } from './hold'
import type { GridSource } from './source'

export interface Read { read: number; total: number; whole: boolean }
export function useRead(source: GridSource | null, layer: LayerName): Read {
  const [, refresh] = useReducer((n: number) => n + 1, 0)
  useEffect(() => source?.subscribe(() => refresh()), [source])
  useEffect(() => { source?.want(layer) }, [source, layer])
  return { read: source?.count(layer) ?? 0, total: source?.tiles ?? 0, whole: !!source?.ready(layer) }
}

export function useHeld<T>(wanted: T | null, ready: boolean, current: (shown: T) => boolean, failed: boolean) {
  const held = useRef<T | null>(null), shown = held.current = hold(held.current, wanted, ready)
  return { shown, phase: phaseOf(shown !== null, shown !== null && current(shown), failed) }
}
