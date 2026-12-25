import { useLayoutEffect, useRef } from 'react'
import { create } from 'zustand'
import { cx, useReduced } from './env'
import { settled } from './morph'

interface Rect { x: number; y: number; width: number; height: number }

const FORGET = 1500

let picked: { key: string; image: HTMLImageElement; rect: Rect; at: number } | null = null
export function unfold(key: string, image: HTMLImageElement) { const { x, y, width, height } = image.getBoundingClientRect(); image.dataset.taken = ''; picked = { key, image, rect: { x, y, width, height }, at: performance.now() } }
export const unfolding = (key: string) => picked?.key === key && performance.now() - picked.at < FORGET ? picked : null

interface Folding { key: string; src: string; relief: boolean; from: Rect; to: Rect | null }
const useFold = create<{ folding: Folding | null }>(() => ({ folding: null }))
let lost: ReturnType<typeof setTimeout> | undefined
export function fold(key: string, src: string, from: Rect, relief: boolean) {
  clearTimeout(lost)
  useFold.setState({ folding: { key, src, relief, from, to: null } })
  lost = setTimeout(() => useFold.setState({ folding: null }), FORGET)
}
export const useFolding = (key: string) => useFold((state) => state.folding?.key === key)
export function land(key: string, to: Rect) {
  const { folding } = useFold.getState()
  if (folding?.key === key && !folding.to) useFold.setState({ folding: { ...folding, to } })
}
export const spot: { read: (() => Rect) | null } = { read: null }

export function FoldLayer() {
  const folding = useFold((state) => state.folding), image = useRef<HTMLImageElement>(null), reduced = useReduced()
  useLayoutEffect(() => {
    if (!folding?.to) return
    if (reduced) { useFold.setState({ folding: null }); return }
    const { from, to } = folding
    const move = image.current!.animate([{ transform: `translate(${from.x}px,${from.y}px) scale(${from.width / to.width},${from.height / to.height})`, borderRadius: '0px' }, { transform: `translate(${to.x}px,${to.y}px)`, borderRadius: '10px' }],
      { duration: 420, easing: 'cubic-bezier(.3,.9,.2,1)', fill: 'forwards' })
    Promise.all([move.finished, settled()]).then(() => useFold.setState((state) => state.folding === folding ? { folding: null } : state), () => {})
    return () => move.cancel()
  }, [folding?.to])
  if (!folding) return null
  const at = folding.to ?? folding.from
  return <img ref={image} className={cx('fold', folding.relief && 'relief')} src={folding.src} decoding="sync" alt="" style={{ width: at.width, height: at.height, transform: `translate(${folding.from.x}px,${folding.from.y}px) scale(${folding.from.width / at.width},${folding.from.height / at.height})` }} />
}
