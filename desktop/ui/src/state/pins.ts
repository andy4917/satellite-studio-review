import { useEffect, useState } from 'react'
import { asError, call, isAbort, type EngineError } from '../engine/client'
import type { Dataset } from '../engine/contract'
import { periodOf, relativeOf, type Cell, type Conditions } from './study'

/** 비교하는 칸들의 값과 날짜별 변위. 값은 지도와 같은 조건으로, 시계열은 같은 기준으로 읽는다. */
export function usePins(projectId: string, item: Dataset, conditions: Conditions, pins: Cell[]) {
  const [found, setFound] = useState<{ key: string; values: Array<number | null> | null; series: Array<Array<number | null>> | null; error: EngineError | null }>({ key: '', values: null, series: null, error: null })
  const key = JSON.stringify([conditions, pins])
  useEffect(() => {
    const abort = new AbortController(), { signal } = abort, relativeTo = relativeOf(conditions), base = { projectId, datasetId: item.id }
    void (async () => {
      try {
        const reads = call('analysis.previewBatch', { ...base, period: periodOf(conditions), relativeTo, windows: pins.map((cell) => ({ ...cell, height: 1, width: 1 })) }, { signal })
        const lines = call('dataset.profiles', { ...base, points: pins, relativeTo }, { signal })
        lines.catch(() => {})
        const values = (await reads).map((answer) => answer.values[0] ?? null)
        if (!signal.aborted) setFound({ key, values, series: null, error: null })
        const series = (await lines).map((entry) => entry.millimetres)
        if (!signal.aborted) setFound({ key, values, series, error: null })
      } catch (error) { if (!isAbort(error) && !signal.aborted) setFound({ key, values: null, series: null, error: asError(error) }) }
    })()
    return () => abort.abort()
  }, [key])
  // 앞 칸의 값을 새 칸의 것으로 보여주지 않는다.
  return found.key === key ? found : { values: null, series: null, error: null }
}
