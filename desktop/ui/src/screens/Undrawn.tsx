import { ArrowLeft, RotateCw } from 'lucide-react'
import { EngineError } from '../engine/client'
import { working } from '../state/study'
import { Button, Trouble } from '../ui/kit'

export const NOT_DRAWN = new EngineError('not_drawn', '')
/** 화면 하나를 통째로 그리지 못했을 때. 갈 곳을 주지 않으면 화면을 처음부터 다시 연다. */
export const Undrawn = ({ onLeave }: { onLeave?: () => void }) => <main className="pane alone"><div className="ask"><Trouble error={NOT_DRAWN}>
  {onLeave ? <Button kind="primary" label="모든 지도로" icon={<ArrowLeft size={16} />} onClick={onLeave} /> : <><Button kind="primary" label="화면 다시 열기" icon={<RotateCw size={16} />} onClick={() => location.reload()} />{working() && <p>지금 하는 작업은 멈춥니다.</p>}</>}</Trouble></div></main>
