import { useEffect, useRef, useState } from 'react'
import { X } from 'lucide-react'
import { asError, call, type EngineError } from '../engine/client'
import { bytes, component, count, fileName, num, place, signed, unit as unitName } from '../engine/text'
import { earthOf, whereIs } from '../map/earth'
import { aspectOf } from '../map/grid'
import type { Hover } from '../map/renderer'
import { useMissing, useProblem, useScale } from '../map/scale'
import { tiffSource, type GridSource } from '../map/source'
import { useHeld, useRead } from '../map/whole'
import { useOpen, type FileView } from '../state/open'
import type { Cell } from '../state/study'
import { useLayout } from '../ui/env'
import { Button, Card, Popover, Said } from '../ui/kit'
import { morph } from '../ui/morph'
import { Pane } from './Pane'
import { Height } from './Relief'
import { Scale } from './Scale'

export function File() {
  const file = useOpen((state) => state.file)
  return !file ? null : file.kind === 'tiff' ? <Tiff key={file.path} file={file} /> : <Zip file={file} />
}

function Tiff({ file: { path, info } }: { file: Extract<FileView, { kind: 'tiff' }> }) {
  const cell = useOpen((state) => state.cell), setCell = (next: Cell | null) => { const turn = () => useOpen.setState({ cell: next }); if (cell && next) turn(); else morph(turn) }, [made, setMade] = useState<{ source: GridSource; info: typeof info } | null>(null), [hover, setHover] = useState<Hover | null>(null), names = component(''), { merged } = useLayout()
  const [busy, setBusy] = useState(false), [failed, setFailed] = useState<EngineError | null>(null), coming = made?.source ?? null, changed = useProblem(coming)?.code === 'source_changed', reading = useRead(coming, 'value')
  useEffect(() => { const source = tiffSource(path, info); setMade({ source, info }); return () => source.close() }, [info])
  const { shown, phase } = useHeld(made, reading.whole, (shown) => !busy && shown.info === info, !!coming?.error), source = phase === 'failed' ? null : shown?.source ?? null, { grid, bounds, unit, dataType, hasNoData, noDataValue, description } = shown?.info ?? info
  const reread = async () => {
    setBusy(true); setFailed(null)
    try { const next = await call('geotiff.inspect', { path }); useOpen.setState({ file: { path, kind: 'tiff', info: next }, cell: cell && cell.row < next.grid.height && cell.column < next.grid.width ? cell : null }) }
    catch (reason) { setFailed(asError(reason)) } finally { setBusy(false) }
  }
  const scaling = useScale(shown?.source ?? null, 'value', 0), missing = useMissing(source), value = cell && source?.has('value', cell.row, cell.column) ? source.at('value', cell.row, cell.column) : undefined, none = useRef(() => {}).current
  return <Pane id={`file:${path}`} grid={grid} aspect={aspectOf(grid)} source={shown?.source ?? null} reading={{ source: coming, ...reading }} phase={phase} renewing={false} basis="" layer="value" scaling={scaling} selected={cell} reference={null} name={fileName(path)} describe="GeoTIFF"
    onSelect={setCell} onHover={setHover} onEscape={() => setCell(null)} problem={failed ?? (changed ? { code: 'file_changed', message: '' } : null)} onRetry={() => { if (failed || changed) void reread() }} onWhole={none}
    side={<>
      <Card className="controls" label="조절">
        <Scale cells={grid.height * grid.width} source={source} layer="value" onLayer={none} scaling={scaling} names={names.ends} hover={hover} selected={cell} />
        {!merged && <div className="lines"><p className="line"><span><i className="hatch" />값 없는 칸</span><b>{missing === null ? '' : missing ? count(missing) : '없음'}</b></p>
          <Popover className="line" label="파일 정보" trigger={<><span>크기</span><b>{count(grid.height)}행 {count(grid.width)}열</b></>}>{() => <dl className="facts">
            <div><dt>좌표계</dt><dd>EPSG {grid.epsg}</dd></div><div><dt>단위</dt><dd>{unit || '정보 없음'}</dd></div><div><dt>값 형식</dt><dd>{dataType}</dd></div><div><dt>빈 값 표시</dt><dd>{hasNoData ? noDataValue ?? 'NaN' : '정보 없음'}</dd></div>
            <div><dt>남서</dt><dd>{num(bounds.south, 4)}, {num(bounds.west, 4)}</dd></div><div><dt>북동</dt><dd>{num(bounds.north, 4)}, {num(bounds.east, 4)}</dd></div></dl>}</Popover></div>}
      </Card>
      <Card className="summary" label={cell ? '고른 칸' : '요약'} shows={cell ? place(cell) : ''}>{cell ? <><header><h2>{place(cell)}<small>{whereIs(grid, earthOf(grid), cell.row, cell.column)}</small><Height cell={cell} /></h2><Button kind="quiet" label="고른 칸 닫기" icon={<X size={16} />} onClick={() => setCell(null)} /></header>
        <Said>{value !== undefined && [place(cell), value === null ? '값 없음' : `${signed(value, 2)} ${unitName(info.unit)}`]}</Said>
        <div className="reading">{value === undefined ? <p className="big"><strong /></p> : value === null ? <p className="big void"><strong>값 없음</strong></p> : <p className="big"><strong>{signed(value, 2)}</strong><span>{unitName(info.unit)}</span></p>}</div></>
        : <div className="about">{description && <p className="note">파일 설명</p>}<p><span>{description || '부호와 기준점 정보가 없습니다.'}</span></p></div>}</Card>
    </>} />
}

function Zip({ file: { path, files } }: { file: Extract<FileView, { kind: 'zip' }> }) {
  return <main className="pane page"><h1>{fileName(path)}</h1>
    <p>파일 {files.length}개가 모두 정상입니다.</p>
    <table aria-label="ZIP에 든 파일"><thead><tr><th>파일</th><th>크기</th></tr></thead><tbody>{files.map((entry) => <tr key={entry.name}><th scope="row" data-tip={`SHA-256 ${entry.sha256}`}>{entry.name}</th><td>{bytes(entry.bytes)}</td></tr>)}</tbody></table>
  </main>
}
