import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { create } from 'zustand'
import { fitIn, roomOf, shapeOf, type Shape } from '../map/grid'
import { useApp } from '../state/app'
import { dataset, useStudy } from '../state/study'
import { morph } from './morph'

const dark = matchMedia('(prefers-color-scheme: dark)'), still = matchMedia('(prefers-reduced-motion: reduce)')
const lookOf = () => {
  const { theme, motion } = useApp.getState().settings
  return { scheme: theme === 'system' ? dark.matches ? 'dark' as const : 'light' as const : theme, reduced: motion === 'reduced' || still.matches }
}
const useLook = create(lookOf)
/** 색은 CSS가 뿌리의 주제에서, 지도가 scheme에서 읽는다. 뿌리에 먼저 적은 다음에 알려야 어느 조각이 먼저 그려져도 두 주제가 섞이지 않는다. */
function dress(next: ReturnType<typeof lookOf>) {
  Object.assign(document.documentElement.dataset, { theme: next.scheme, motion: next.reduced ? 'reduced' : 'full' })
  useLook.setState(next)
}
const watch = () => { const next = lookOf(), now = useLook.getState(); if (next.scheme !== now.scheme || next.reduced !== now.reduced) dress(next) }
dress(useLook.getState())
useApp.subscribe(watch)
for (const list of [dark, still]) list.addEventListener('change', watch)
export const useScheme = () => useLook((state) => state.scheme)
export const useReduced = () => useLook((state) => state.reduced)

interface Layout {
  narrow: boolean
  merged: boolean
  panel: number
  side: number
  plot: number
  dock: number
  inset: number
  roomy: boolean
}
export const insetsOf = (side: number, rise: number) => ({ left: 8, top: 52, right: side + 20, bottom: rise + (rise ? 64 : 56) })
const BARE = 60, HEAD = 116, LEAST = 0.9
const plotOf = (height: number) => height >= 1000 ? 208 : height >= 880 ? 160 : height >= 740 ? 132 : 96
function layoutOf(width: number, height: number, merged: boolean, folded: boolean, shape: Shape | null): Layout {
  const narrow = width <= 1000
  const panel = narrow ? 268 : Math.round(Math.min(400, Math.max(320, width * 0.2)) / 4) * 4, side = !merged ? panel : narrow ? 264 : 296
  const scale = (rise: number) => shape ? fitIn(roomOf(width - (narrow || folded ? 56 : 216), height, insetsOf(side, rise)), shape) : 1
  const deep = plotOf(height), plot = (merged ? height >= 640 : width >= 1200 && height >= 700) && scale(deep + HEAD) >= scale(BARE) * LEAST ? deep : 0
  return { narrow, merged, panel, side, plot, dock: plot ? plot + HEAD : BARE, inset: merged && height < 640 ? 0 : height >= 880 ? 224 : 160, roomy: height >= 740 }
}
const gridOf = () => dataset()?.grid ?? null
let grid = gridOf()
const measure = () => { const { folded } = useApp.getState().settings, shape = grid && shapeOf(grid); return { split: layoutOf(innerWidth, innerHeight, false, folded, shape), merged: layoutOf(innerWidth, innerHeight, true, folded, shape) } }
const useLayouts = create(measure)
function arrange(joined = true) {
  const now = useLayouts.getState(), next = measure(), way = useApp.getState().settings.merged ? 'merged' : 'split'
  if (JSON.stringify(next) === JSON.stringify(now)) return
  const put = () => useLayouts.setState(next)
  if (joined && (['plot', 'narrow', 'inset', 'roomy'] as const).some((key) => next[way][key] !== now[way][key])) morph(put); else put()
}
addEventListener('resize', () => arrange())
useApp.subscribe((state, before) => { if (state.settings.folded !== before.settings.folded) arrange() })
useStudy.subscribe(() => { const next = gridOf(); if (next !== grid) { grid = next; arrange(false) } })
export function useLayout() {
  const merged = useApp((state) => state.settings.merged)
  return useLayouts((state) => merged ? state.merged : state.split)
}

export function useLate(on: boolean, ms: number): boolean {
  const [late, setLate] = useState(false)
  useEffect(() => { if (!on) return setLate(false); const timer = setTimeout(() => setLate(true), ms); return () => clearTimeout(timer) }, [on])
  return on && late
}
export function useLinger<T>(now: T, ms: number): [shown: T, leaving: boolean] {
  const last = useRef(now), [kept, setKept] = useState(!!now)
  if (now) last.current = now
  useEffect(() => { if (now) return setKept(true); const timer = setTimeout(() => setKept(false), ms + 200); return () => clearTimeout(timer) }, [!!now])
  return now ? [now, false] : kept ? [last.current, true] : [now, false]
}
export const cx = (...names: Array<string | false | null | undefined>) => names.filter(Boolean).join(' ')

export function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  useLayoutEffect(() => {
    if (ref.current) { const { paddingLeft, paddingRight, paddingTop, paddingBottom } = getComputedStyle(ref.current), { clientWidth, clientHeight } = ref.current; setSize({ width: Math.round(clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight)), height: Math.round(clientHeight - parseFloat(paddingTop) - parseFloat(paddingBottom)) }) }
    const observer = new ResizeObserver(([entry]) => setSize({ width: Math.round(entry!.contentRect.width), height: Math.round(entry!.contentRect.height) }))
    if (ref.current) observer.observe(ref.current)
    return () => observer.disconnect()
  }, [])
  return [ref, size] as const
}
