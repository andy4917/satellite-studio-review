import { useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { create } from 'zustand'
import { useLayout } from '../ui/env'
import { BARE, chartOf } from '../ui/room'

export const useDock = create<{ chart: HTMLElement | null; readout: HTMLElement | null; dates: [string, string]; taken: boolean }>(() => ({ chart: null, readout: null, dates: ['', ''], taken: false }))
export interface Frame { height?: number; dates?: [string, string] }

export function DatePlot({ title, marks, taking, children }: { title: string; marks?: ReactNode; taking?: boolean; children: (frame: Frame) => ReactNode }) {
  const { plot } = useLayout(), { chart, dates } = useDock()
  useLayoutEffect(() => {
    if (!taking || !plot) return
    useDock.setState({ taken: true })
    return () => useDock.setState({ taken: false })
  }, [taking, !plot])
  const head = <p className="axis-name"><strong>{title}</strong>{marks}</p>
  if (plot) return chart && createPortal(<>{head}{children({ height: plot, dates })}</>, chart)
  return <Inset head={head}>{children}</Inset>
}

function Inset({ head, children }: { head: ReactNode; children: (frame: Frame) => ReactNode }) {
  const own = useRef<HTMLDivElement>(null), { merged } = useLayout(), [height, setHeight] = useState(chartOf(0))
  useLayoutEffect(() => {
    const side = own.current!.closest<HTMLElement>('.side')!, stack = side.firstElementChild!, inner = [...stack.children].map((card) => card.firstElementChild as HTMLElement)
    const measure = () => {
      const { paddingTop, paddingBottom, rowGap } = getComputedStyle(stack), parts = inner.map((part) => part.offsetHeight).filter(Boolean)
      const used = parts.reduce((sum, part) => sum + part, parseFloat(paddingTop) + parseFloat(paddingBottom) + parseFloat(rowGap) * (parts.length - 1)) - (own.current!.querySelector<HTMLElement>('.series')?.offsetHeight ?? 0)
      setHeight(chartOf(side.parentElement!.clientHeight - (merged ? BARE + 12 : 0) - used))
    }
    const observer = new ResizeObserver(measure)
    for (const part of [side.parentElement!, ...inner]) observer.observe(part)
    measure()
    return () => observer.disconnect()
  }, [merged])
  return <div ref={own} className="plot" data-part="chart">{head}{children({ height })}</div>
}

export function Readout({ children }: { children: ReactNode }) {
  const { merged, plot } = useLayout(), { readout } = useDock(), body = <div className="readout" data-part="readout">{children}</div>
  return merged && plot && readout ? createPortal(body, readout) : body
}
