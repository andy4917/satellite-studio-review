import type { CSSProperties, ReactNode } from 'react'

const Rings = () => <><i /><i /><i /></>
/** 읽는 동안 가운데에서 퍼지는 물결. 다 읽은 지도의 색도 같은 가운데에서 퍼진다. */
export const Tide = ({ plain, style }: { plain?: boolean; style: CSSProperties }) => <div className={plain ? 'tide plain' : 'tide'} style={style} aria-hidden><Rings /></div>
/** 아직 보일 것이 없는 자리에서 다 읽을 때까지 기다린다. */
export const Waiting = ({ children }: { children: ReactNode }) => <div className="waiting" role="status"><span className="tide" aria-hidden><Rings /></span><p>{children}</p></div>
export const Loading = ({ children }: { children: ReactNode }) => <main className="pane alone" aria-busy><Waiting>{children}</Waiting></main>
