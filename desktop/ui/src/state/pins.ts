import { useEffect, useState } from 'react'
import { asError, call, isAbort, type EngineError } from '../engine/client'
import type { Dataset } from '../engine/contract'
import { periodOf, relativeOf, type Cell, type Conditions } from './study'

interface Found { key: string; values: Array<number | null> | null; series: Array<Array<number | null>> | null; error: EngineError | null }
const NONE: Found = { key: '', values: null, series: null, error: null }
/** 칸마다의 값과 날짜별 값. 둘 다 읽은 다음에 함께 준다. */
export function usePins(projectId: string, item: Dataset, conditions: Conditions, pins: Cell[]) {
  const [found, setFound] = useState(NONE), key = JSON.stringify([conditions, pins])
  useEffect(() => {
    if (!pins.length) return
    const abort = new AbortController(), { signal } = abort, relativeTo = relativeOf(conditions), base = { projectId, datasetId: item.id }
    void (async () => {
      try {
        const [reads, lines] = await Promise.all([call('analysis.previewBatch', { ...base, period: periodOf(conditions), relativeTo, windows: pins.map((cell) => ({ ...cell, height: 1, width: 1 })) }, { signal }), call('dataset.profiles', { ...base, points: pins, relativeTo }, { signal })])
        if (!signal.aborted) setFound({ key, values: reads.map((answer) => answer.values[0] ?? null), series: lines.map((entry) => entry.millimetres), error: null })
      } catch (error) { if (!isAbort(error) && !signal.aborted) setFound({ key, values: null, series: null, error: asError(error) }) }
    })()
    return () => abort.abort()
  }, [key])
  return found.key === key ? found : NONE
}
