/** 첫 자료를 읽는 중, 앞의 것을 보이며 다음을 읽는 중, 읽지 못함, 원하는 것이 다 보임. */
export type Phase = 'first' | 'next' | 'failed' | 'whole'

/** 다 읽은 것만 화면에 넘긴다. 읽는 동안에는 앞에 보이던 것이 그대로 남는다. */
export const hold = <T>(shown: T | null, wanted: T | null, ready: boolean): T | null => ready && wanted !== null ? wanted : shown
export const phaseOf = (shown: boolean, current: boolean, failed: boolean): Phase => shown && current ? 'whole' : failed ? 'failed' : shown ? 'next' : 'first'
