import { X } from 'lucide-react'
import { useRef } from 'react'
import { isActive } from '../engine/text'
import { cancelSaving, useStudy } from '../state/study'
import { Button } from '../ui/kit'

/** 지도를 저장하거나 ZIP을 만드는 동안의 말과 취소. */
export function Saving() {
  const { saving, jobs } = useStudy(), step = saving && saving.stage !== 'failed' ? saving : null
  const pack = step ? null : jobs.find((job) => job.process === 'study.export' && isActive(job)), stopping = step?.stage === 'stopping' || (step?.job ?? pack)?.cancellationRequested
  // 끝나고 물러나는 동안에는 하던 말을 그대로 둔다.
  const said = useRef('')
  if (step || pack) said.current = stopping ? '멈추고 있습니다' : !step ? 'ZIP을 만들고 있습니다' : step.stage === 'checking' ? '원본을 확인하고 있습니다' : '저장하고 있습니다'
  return <div className="save busy" role="status"><span>{said.current}</span><progress max={100} value={step?.job?.progress.percent ?? undefined} />{!stopping && <Button label="취소" icon={<X size={16} />} onClick={cancelSaving} />}</div>
}
