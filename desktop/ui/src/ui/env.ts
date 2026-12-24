import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { create } from 'zustand'
import { useApp } from '../state/app'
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

/** 창 크기와 보기 방식에 맞춘 배치. 지도를 그리는 쪽과 CSS가 같은 수를 쓴다. */
export interface Layout {
  narrow: boolean
  /** 가운데가 오른쪽까지 넓어지고, 결과는 아래 그래프 옆으로, 조작은 작게 줄어 지도 위로 간다. */
  merged: boolean
  /** 나뉜 화면의 오른쪽 폭, 지금 보기의 오른쪽 폭, 아래에 놓인 날짜별 그래프의 높이(없으면 0), 그래프까지 합친 기간의 높이. */
  panel: number
  side: number
  plot: number
  dock: number
}
const plotOf = (height: number) => height >= 1000 ? 208 : height >= 880 ? 160 : height >= 740 ? 132 : 96
function layoutOf(width: number, height: number, merged: boolean): Layout {
  const narrow = width <= 1000, plot = (merged ? height >= 640 : width >= 1200 && height >= 800) ? plotOf(height) : 0
  const panel = narrow ? 268 : Math.round(Math.min(400, Math.max(320, width * 0.2)) / 4) * 4, side = !merged ? panel : narrow ? 264 : 296
  return { narrow, merged, panel, side, plot, dock: plot ? plot + 116 : 60 }
}
const measure = () => ({ split: layoutOf(innerWidth, innerHeight, false), merged: layoutOf(innerWidth, innerHeight, true) })
const useLayouts = create(measure)
addEventListener('resize', () => {
  const now = useLayouts.getState(), next = measure(), way = useApp.getState().settings.merged ? 'merged' : 'split'
  if (JSON.stringify(next) === JSON.stringify(now)) return
  const put = () => useLayouts.setState(next)
  if (next[way].plot !== now[way].plot || next[way].narrow !== now[way].narrow) morph(put); else put()
})
export function useLayout() {
  const merged = useApp((state) => state.settings.merged)
  return useLayouts((state) => merged ? state.merged : state.split)
}


/** 잠깐 스치는 상태는 보이지 않게 하고, 그보다 오래 이어질 때만 참이 된다. */
export function useLate(on: boolean, ms: number): boolean {
  const [late, setLate] = useState(false)
  useEffect(() => { if (!on) return setLate(false); const timer = setTimeout(() => setLate(true), ms); return () => clearTimeout(timer) }, [on])
  return on && late
}
export const cx = (...names: Array<string | false | null | undefined>) => names.filter(Boolean).join(' ')

export function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [size, setSize] = useState({ width: 0, height: 0 })
  useLayoutEffect(() => {
    // 배치를 바꾸는 순간에도 첫 크기를 알아야 내용이 함께 나타난다.
    if (ref.current) { const { paddingLeft, paddingRight, paddingTop, paddingBottom } = getComputedStyle(ref.current), { clientWidth, clientHeight } = ref.current; setSize({ width: Math.round(clientWidth - parseFloat(paddingLeft) - parseFloat(paddingRight)), height: Math.round(clientHeight - parseFloat(paddingTop) - parseFloat(paddingBottom)) }) }
    const observer = new ResizeObserver(([entry]) => setSize({ width: Math.round(entry!.contentRect.width), height: Math.round(entry!.contentRect.height) }))
    if (ref.current) observer.observe(ref.current)
    return () => observer.disconnect()
  }, [])
  return [ref, size] as const
}
