import { ArrowLeft, RotateCw } from 'lucide-react'
import { EngineError } from '../engine/client'
import { working } from '../state/study'
import { Button, Trouble } from '../ui/kit'

export const NOT_DRAWN = new EngineError('not_drawn', '')
export const Undrawn = ({ onLeave }: { onLeave?: () => void }) => <main className="pane alone"><div className="ask"><Trouble error={NOT_DRAWN}>
  {onLeave ? <Button kind="primary" label="모든 지도로" icon={<ArrowLeft size={16} />} onClick={onLeave} /> : <><Button kind="primary" label="화면 다시 열기" icon={<RotateCw size={16} />} onClick={() => location.reload()} />{working() && <p>진행 중인 작업은 중단됩니다.</p>}</>}</Trouble></div></main>
