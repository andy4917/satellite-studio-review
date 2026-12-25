import { useLayoutEffect, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { create } from 'zustand'
import { useLayout } from '../ui/env'

export const useDock = create<{ chart: HTMLElement | null; readout: HTMLElement | null; dates: [string, string]; taken: boolean }>(() => ({ chart: null, readout: null, dates: ['', ''], taken: false }))
export interface Frame { height?: number; dates?: [string, string] }

export function DatePlot({ title, marks, taking, children }: { title: string; marks?: ReactNode; taking?: boolean; children: (frame: Frame) => ReactNode }) {
  const { plot, inset } = useLayout(), { chart, dates } = useDock()
  useLayoutEffect(() => {
    if (!taking || !plot) return
    useDock.setState({ taken: true })
    return () => useDock.setState({ taken: false })
  }, [taking, !plot])
  const head = <p className="axis-name"><strong>{title}</strong>{marks}</p>
  if (plot) return chart && createPortal(<>{head}{children({ height: plot, dates })}</>, chart)
  return !inset ? null : <div className="plot" data-part="chart">{head}{children({ height: inset })}</div>
}

export function Readout({ children }: { children: ReactNode }) {
  const { merged, plot } = useLayout(), { readout } = useDock(), body = <div className="readout" data-part="readout">{children}</div>
  return merged && plot && readout ? createPortal(body, readout) : body
}
