import { useLayoutEffect, useRef } from 'react'
import { create } from 'zustand'
import { useReduced } from './env'
import { settled } from './morph'

export interface Rect { x: number; y: number; width: number; height: number }

/** 처음 화면에서 누른 그림. 지도가 이 그림과 자리를 넘겨받아 같은 캔버스 안에서 펼친다. */
let picked: { key: string; image: HTMLImageElement; rect: Rect; at: number } | null = null
export function unfold(key: string, image: HTMLImageElement) { const { x, y, width, height } = image.getBoundingClientRect(); image.dataset.taken = ''; picked = { key, image, rect: { x, y, width, height }, at: performance.now() } }
/** 화면을 그리는 중에 두 번 불려도 같은 답을 준다. 오래된 것은 쓰지 않는다. */
export const unfolding = (key: string) => picked?.key === key && performance.now() - picked.at < 1500 ? picked : null

/** 지도에서 처음 화면으로 접혀 돌아가는 그림. */
interface Folding { key: string; src: string; from: Rect; to: Rect | null }
const useFold = create<{ folding: Folding | null }>(() => ({ folding: null }))
let lost: ReturnType<typeof setTimeout> | undefined
export function fold(key: string, src: string, from: Rect) {
  clearTimeout(lost)
  useFold.setState({ folding: { key, src, from, to: null } })
  lost = setTimeout(() => useFold.setState({ folding: null }), 1500)
}
export const useFolding = (key: string) => useFold((state) => state.folding?.key === key)
export function land(key: string, to: Rect) {
  const { folding } = useFold.getState()
  if (folding?.key === key && !folding.to) useFold.setState({ folding: { ...folding, to } })
}
/** 지금 화면의 지도가 놓인 자리. */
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
  return <img ref={image} className="fold" src={folding.src} decoding="sync" alt="" style={{ width: at.width, height: at.height, transform: `translate(${folding.from.x}px,${folding.from.y}px) scale(${folding.from.width / at.width},${folding.from.height / at.height})` }} />
}
