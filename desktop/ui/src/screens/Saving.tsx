import { isActive } from '../engine/text'
import { cancelSaving, useStudy } from '../state/study'
import { Button } from '../ui/kit'

/** 지도를 저장하거나 ZIP을 만드는 동안의 말과 취소. */
export function Saving() {
  const { saving, jobs } = useStudy(), step = saving && saving.stage !== 'failed' ? saving : null
  const pack = step ? null : jobs.find((job) => job.process === 'study.export' && isActive(job)), stopping = step?.stage === 'stopping' || (step?.job ?? pack)?.cancellationRequested
  return <div className="save busy" role="status"><span>{stopping ? '멈추는 중' : !step ? 'ZIP 만드는 중' : step.stage === 'checking' ? '원본 확인 중' : '저장하는 중'}</span><progress max={100} value={step?.job?.progress.percent ?? undefined} />{!stopping && <Button onClick={cancelSaving}>취소</Button>}</div>
}
