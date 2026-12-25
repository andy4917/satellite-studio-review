export const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value))
export const ease = (t: number) => 1 - (1 - t) ** 3
/** 시작하고 지난 정도, 0에서 1. 화면이 바쁘면 장면의 시각이 방금 적은 시작보다 앞설 수 있다. */
export const since = (start: number, now: number, length: number) => clamp((now - start) / length, 0, 1)

export class Spring {
  velocity = 0
  value: number
  target: number
  private readonly rate: number
  constructor(value: number, rate = 22) { this.value = this.target = value; this.rate = rate }
  step(dt: number, rate = this.rate): boolean {
    const offset = this.value - this.target
    if (Math.abs(offset) < 1e-4 && Math.abs(this.velocity) < 1e-3) { this.value = this.target; this.velocity = 0; return false }
    const pull = (this.velocity + rate * offset) * dt, decay = Math.exp(-rate * dt)
    this.velocity = (this.velocity - rate * pull) * decay
    this.value = this.target + (offset + pull) * decay
    return true
  }
  jump(value: number) { this.value = this.target = value; this.velocity = 0 }
}
