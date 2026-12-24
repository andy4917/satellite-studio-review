import { Crosshair, Map as MapIcon, Minus, PanelRightClose, PanelRightOpen, Plus, RotateCw, Scan, Table2, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import type { Scheme } from '../map/colour'
import { MapCanvas, type MapHandle } from '../map/MapCanvas'
import type { History, Hover, Labels } from '../map/renderer'
import { useProblem, type useScale } from '../map/scale'
import type { GridSource } from '../map/source'
import { distance, metresPerCell, type AnyGrid } from '../map/grid'
import type { Cell, LayerName, Overlay, Picking } from '../state/study'
import { updateSettings } from '../state/app'
import { cx, insetsOf, useLate, useLayout, useSize } from '../ui/env'
import { spot, unfolding } from '../ui/flight'
import { Button, Fade, Trouble } from '../ui/kit'
import { arriving, morph } from '../ui/morph'
import { Cells } from './Cells'

/** 지도 한 장과 그 위에 떠 있는 조각들. 왼쪽 위는 이름, 오른쪽은 조절과 요약, 아래는 기간이다. */
export function Pane({ id, grid, aspect, source, same, behind, layer, scaling, selected, pins, reference, overlay, labels, history, picking, name, title, marks, side: parts, bottom, rise = 0, describe, onSelect, onMove, onHover, onEscape, onUnpick, problem, remedy, onRetry, onWhole }: {
  id: string; grid: AnyGrid; aspect: number; source: GridSource | null; same?: boolean; behind: boolean; layer: LayerName; scaling: ReturnType<typeof useScale>
  selected: Cell | null; pins?: Cell[]; reference: { cell: Cell; changed: boolean } | null; overlay?: Overlay; labels?: Labels; history?: History | null; picking?: Picking | null; name: string; /** 이름 자리에 이름 대신 놓는 단추. */ title?: ReactNode; marks?: ReactNode; side: ReactNode; bottom?: ReactNode; /** 아래 조각의 높이. */ rise?: number; describe: string
  onSelect: (cell: Cell, additive: boolean) => void; onMove?: (cell: Cell) => void; onHover: (hover: Hover | null) => void; onEscape: () => void; onUnpick?: () => void; problem?: { code: string; message: string } | null; /** 다시 읽어도 소용없는 문제를 푸는 일. */ remedy?: { label: string; run: () => void } | null; onRetry: () => void
  /** 지도 전체를 그린 다음에 작은 그림을 건네준다. */
  onWhole: (image: Record<Scheme, string>) => void
}) {
  const map = useRef<MapHandle>(null), fresh = useRef(!arriving()).current, layout = useLayout(), { merged } = layout, [side, card] = useSize<HTMLDivElement>(), arrived = unfolding(id), opening = useRef(arrived)
  const trouble = useProblem(source), wrong = problem ?? trouble
  // 넓게 볼 때 떠 있는 조작 카드가 낮으면 지도는 그 아래로 창 너비를 다 쓸 수도 있다. 둘 가운데 지도가 커지는 쪽을 고른다.
  const below = merged && card.height > 0 && card.height < 280 ? card.height + 8 : 0
  const insets = useMemo(() => { const own = insetsOf(layout.side, rise); return below ? [own, { ...own, top: below, right: 28 }] : [own] }, [layout.side, below, rise])
  const widen = () => morph(() => { updateSettings({ merged: !merged }); if (document.activeElement === document.body) map.current?.focus() }), toggle = useRef(widen)
  toggle.current = widen
  useEffect(() => {
    const key = (event: KeyboardEvent) => { if (event.key === 'F9' && !event.repeat && !document.querySelector('dialog[open]')) { event.preventDefault(); toggle.current() } }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  }, [])
  const [k, setK] = useState(0), [table, setTable] = useState(false)
  // 표는 지도 전체의 값을 쓴다. 확대해 둔 채로 바꾸면 일부 조각만 읽혀 있다.
  const tabulate = () => morph(() => { if (!table) { map.current!.fit(); if (picking) onUnpick?.() } setTable(!table) })
  // 첫 조각을 기다리는 동안과 나머지를 읽는 동안은 하나로 이어진 일이다. 표시도 끊기지 않는다.
  const { read, total } = scaling.progress, waiting = !behind && (!source || source.count(layer) === 0)
  const reading = useLate(!wrong && !source?.error && (behind || waiting || read < total), 250)
  // 지도를 연 단추는 앞 화면과 함께 사라졌다. 키보드는 지도에서 이어진다.
  useEffect(() => { if (document.activeElement === document.body) map.current!.focus() }, [])
  // 지도에서 고르는 동안에는 키보드도 지도로 온다. 마치면 고르기를 시작한 단추로 돌아간다.
  const from = useRef<HTMLElement | null>(null)
  const [cursor, setCursor] = useState<Cell | null>(null)
  useLayoutEffect(() => {
    if (!picking) return
    setCursor(null)
    from.current = document.activeElement as HTMLElement | null
    map.current!.focus()
    return () => { const back = from.current; if (back?.isConnected && back !== document.body) requestAnimationFrame(() => back.focus()) }
  }, [!!picking])
  useEffect(() => { const look = spot.read = () => map.current!.place(); return () => { if (spot.read === look) spot.read = null } }, [])
  useEffect(() => {
    if (!scaling.whole || layer !== 'value' || behind) return
    const timer = setTimeout(() => { const made = map.current?.snapshot(900); if (made) onWhole(made) }, 500)
    return () => clearTimeout(timer)
  }, [scaling.whole, source, layer, behind, scaling.scale.limit])
  return (
    <main className={cx('pane study', fresh && 'fresh', merged && 'merged', rise > 60 && 'charted')} aria-busy={waiting} style={{ '--side': `${layout.side}px`, '--rise': `${rise}px`, '--floor': `${rise ? rise + 24 : 12}px` } as CSSProperties}>
      <MapCanvas ref={map} source={source} same={same} rows={grid.height} columns={grid.width} aspect={aspect} layer={layer} scale={scaling.scale} selected={picking && cursor || selected} pins={pins} reference={reference} insets={insets} placeholder={opening.current?.image ?? null} opening={opening.current?.rect ?? null}
        overlay={overlay} labels={labels} history={history} faded={behind} mode={picking?.mode ?? 'pan'} label={`${describe}, ${grid.height}행 ${grid.width}열`}
        describe="방향키로 칸을 옮기고 Shift와 함께 누르면 10칸씩 옮깁니다. 더하기와 빼기로 확대하고 0으로 전체를 봅니다."
        onSelect={picking ? (cell) => picking.pick(cell) : onSelect} onMove={picking ? setCursor : onMove} onBox={(box) => picking?.pick(box, box)} onHover={onHover} onView={({ scale }) => setK(scale)} onEscape={picking ? onUnpick : onEscape} />
      {table && <Cells source={source} layer={layer} grid={grid} selected={selected} onSelect={(cell) => onSelect(cell, false)} />}
      <header className="name">{title ?? <h1>{name}</h1>}{marks}
        <Fade className="busy" role="status">{reading && <>{waiting ? '지도를 읽고 있습니다' : behind ? '새 조건으로 읽고 있습니다' : '읽고 있습니다'}<progress max={total > 1 && !waiting ? total : undefined} value={total > 1 && !waiting ? read : undefined} /></>}</Fade></header>
      {!table && <Ruler grid={grid} k={k} />}
      <Fade className="picking-bar" role="status">{picking && <><Crosshair size={16} aria-hidden />{picking.prompt}<Button label="그만두기" icon={<X size={16} />} onClick={onUnpick!} /></>}</Fade>
      <Fade className="on-map card">{wrong && <div><Trouble error={wrong}>{remedy ? <Button label={remedy.label} icon={<RotateCw size={16} />} onClick={remedy.run} /> : <Button label="다시 읽기" icon={<RotateCw size={16} />} onClick={() => { onRetry(); source?.retry() }} />}</Trouble></div>}</Fade>
      <div className="merge"><Button kind="quiet" label={merged ? '오른쪽 펼치기 (F9)' : '넓게 보기 (F9)'} icon={merged ? <PanelRightOpen size={18} /> : <PanelRightClose size={18} />} onClick={widen} /></div>
      <div className="side" inert={!!picking}><div ref={side}>{parts}</div></div>
      {bottom}
      <div className="zoom" role="group" aria-label="보기">
        <Button kind="quiet" label={table ? '지도로 보기' : '표로 보기'} icon={table ? <MapIcon size={16} /> : <Table2 size={16} />} onClick={tabulate} />
        <Button kind="quiet" label="작게" icon={<Minus size={16} />} onClick={() => map.current!.zoom(1 / 1.6)} />
        <Button kind="quiet" label="크게" icon={<Plus size={16} />} onClick={() => map.current!.zoom(1.6)} />
        <Button kind="quiet" label="지도를 화면에 맞추기" icon={<Scan size={16} />} onClick={() => map.current!.fit()} />
      </div>
    </main>
  )
}

const steps = [1, 2, 5]
/** 축척. 화면의 이 길이가 땅에서 얼마인지. 격자의 좌표 단위를 모르면 그리지 않는다. */
function Ruler({ grid, k }: { grid: AnyGrid; k: number }) {
  const metres = metresPerCell(grid)
  if (!metres || !k) return null
  const most = 130 / k * metres, power = 10 ** Math.floor(Math.log10(most)), length = steps.map((step) => step * power).filter((value) => value <= most).at(-1)!
  return <div className="ruler" role="img" aria-label={`축척 ${distance(length)}`}><i style={{ width: length / metres * k }} /><span>{distance(length)}</span></div>
}
