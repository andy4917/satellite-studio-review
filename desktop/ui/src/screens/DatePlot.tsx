import { useLayoutEffect, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { create } from 'zustand'
import { useLayout } from '../ui/env'

/** 아래 기간이 내주는 두 자리. chart에는 날짜별 그래프가, readout에는 넓게 보는 동안 결과의 이름과 값이 놓인다.
 *  taken은 도구의 결과가 그래프 자리를 쓰고 있다는 뜻이다. */
export const useDock = create<{ chart: HTMLElement | null; readout: HTMLElement | null; dates: [string, string]; taken: boolean }>(() => ({ chart: null, readout: null, dates: ['', ''], taken: false }))
/** 그래프가 받는 틀. dates가 있으면 가로 눈금을 아래 기간과 맞추고 날짜는 기간이 적는다. */
export interface Frame { height?: number; dates?: [string, string] }

/** 가로가 날짜인 그래프. 자리가 있으면 아래 기간과 합쳐지고, 아니면 카드 안에 있다. */
export function DatePlot({ title, marks, taking, children }: { title: string; marks?: ReactNode; taking?: boolean; children: (frame: Frame) => ReactNode }) {
  const { plot, inset } = useLayout(), { chart, dates } = useDock()
  useLayoutEffect(() => {
    if (!taking || !plot) return
    useDock.setState({ taken: true })
    return () => useDock.setState({ taken: false })
  }, [taking, !plot])
  const head = <p className="axis-name"><strong>{title}</strong>{marks}</p>
  if (plot) return chart && createPortal(<>{head}{children({ height: plot, dates })}</>, chart)
  // 넓게 보는데 그래프를 놓을 높이가 없으면 지도를 가리지 않는다.
  return !inset ? null : <div className="plot" data-part="chart">{head}{children({ height: inset })}</div>
}

/** 결과의 이름과 값. 넓게 보는 동안에는 아래 그래프 옆으로 간다. */
export function Readout({ children }: { children: ReactNode }) {
  const { merged, plot } = useLayout(), { readout } = useDock(), body = <div className="readout" data-part="readout">{children}</div>
  return merged && plot && readout ? createPortal(body, readout) : body
}
