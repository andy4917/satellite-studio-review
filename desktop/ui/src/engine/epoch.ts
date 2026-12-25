/** 엔진을 시작할 때마다 번호가 커진다. 시작했다는 답과 앞 엔진이 끝났다는 알림은 어느 쪽이 먼저 와도 된다. */
export interface Epochs { running: number | null; ended: number }
export const NONE: Epochs = { running: null, ended: 0 }
export const asked = (now: Epochs): Epochs => ({ ...now, running: null })
export const answered = (now: Epochs, epoch: number): Epochs => ({ ...now, running: epoch })
export const exited = (now: Epochs, epoch: number): Epochs => ({ ...now, ended: Math.max(now.ended, epoch) })
export const lost = ({ running, ended }: Epochs) => running !== null && ended >= running
