import { Check as Tick, RotateCw, X } from 'lucide-react'
import { useState, type RefObject } from 'react'
import { distance, metresPerCell, type AnyGrid } from '../map/grid'
import { CREDIT, type Reading } from '../map/ground'
import type { MapHandle } from '../map/MapCanvas'
import { layGround, updateSettings, useApp } from '../state/app'
import { Button, Fade, Whole } from '../ui/kit'

/** 처음 한 번은 무엇이 밖으로 나가는지 알리고 묻는다. */
export function AskGround({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [busy, setBusy] = useState(false), lay = async () => { setBusy(true); await layGround(true); setBusy(false); onClose() }
  return <Fade className="ask-ground card">{open && <section aria-label="배경 지도">
    <h2>배경 지도를 켤까요?</h2><p><Whole>보는 위치만 지도 서버(EOX)로 보냅니다.</Whole></p>
    <div className="row"><Button kind="primary" label="배경 지도 켜기" icon={<Tick size={16} />} busy={busy} onClick={() => void lay()} /><Button label="닫기" icon={<X size={16} />} onClick={() => { updateSettings({ ground: false }); onClose() }} /></div>
  </section>}</Fade>
}

const STEPS = [1, 2, 5]
export function Foot({ grid, k, reading, here, map }: { grid: AnyGrid; k: number; reading: Reading | null; here: RefObject<HTMLSpanElement | null>; map: RefObject<MapHandle | null> }) {
  const metres = metresPerCell(grid), most = metres && k ? 130 / k * metres : 0, power = 10 ** Math.floor(Math.log10(most)), length = STEPS.map((step) => step * power).filter((value) => value <= most).at(-1)
  return <div className="foot">
    <Fade className="credit">{reading === 'lost' ? <span role="status">배경 지도를 받지 못했습니다.<Button kind="quiet" label="다시 받기" icon={<RotateCw size={14} />} onClick={() => map.current!.reground()} /></span> : reading && CREDIT}</Fade>
    <div>{!!length && <div className="ruler" role="img" aria-label={`축척 ${distance(length)}`}><i style={{ width: length / metres! * k }} /><span>{distance(length)}</span></div>}<span ref={here} className="here" aria-hidden /></div>
  </div>
}
export const useGround = () => useApp((state) => state.settings.ground)
