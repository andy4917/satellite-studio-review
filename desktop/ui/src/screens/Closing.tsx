import { useEffect, useState } from 'react'
import { host, onHost } from '../engine/host'
import { useApp } from '../state/app'
import { cancelAll, working } from '../state/study'
import { Button, Dialog } from '../ui/kit'

/** 창을 닫으려 할 때 진행 중인 작업을 어떻게 할지 묻는다. 다른 화면이 무너져도 닫을 수 있게 App 바깥에 있다. */
export function Closing() {
  const [stage, setStage] = useState<'ask' | 'over' | 'stopping' | null>(null)
  useEffect(() => onHost('closing', () => {
    // 답이 없으면 창이 스스로 닫을지 묻는다. 여기서 맡았다고 먼저 알린다.
    void host('app.closing', {})
    if (useApp.getState().engine.kind === 'ready' && working()) setStage('ask'); else void host('app.exit', {})
  }), [])
  // 물어보는 사이에 작업이 끝나면 더는 진행 중이라고 말하지 않는다.
  useEffect(() => {
    if (stage !== 'ask') return
    const timer = setInterval(() => { if (!working()) setStage('over') }, 200)
    return () => clearInterval(timer)
  }, [stage])
  const quit = async () => { setStage('stopping'); await cancelAll(); await host('app.exit', {}) }
  return <Dialog open={stage !== null} title={stage === 'stopping' ? '작업을 멈추고 있습니다' : stage === 'over' ? '작업이 끝났습니다' : '아직 작업하고 있습니다'} onClose={() => { if (stage !== 'stopping') setStage(null) }}>
    {stage === 'ask' && <><p>닫으면 이 작업은 취소되고 결과가 남지 않습니다. 이미 저장한 지도는 그대로 있습니다.</p><div className="row"><Button kind="primary" onClick={() => setStage(null)}>계속하기</Button><Button onClick={() => void quit()}>작업을 취소하고 닫기</Button></div></>}
    {stage === 'over' && <><p>이제 닫아도 됩니다.</p><div className="row"><Button kind="primary" onClick={() => void quit()}>SatSonar 닫기</Button><Button onClick={() => setStage(null)}>계속하기</Button></div></>}
  </Dialog>
}
