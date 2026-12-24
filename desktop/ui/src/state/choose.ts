/** 남은 차이가 처음과 끝을 이은 직선보다 가장 많이 아래로 꺾인 구역 수. 꺾인 곳이 없거나 같으면 적은 쪽이다. */
export function elbow(scores: Array<{ k: number; sse: number }>): number {
  const first = scores[0]!, last = scores.at(-1)!
  let best = first.k, deepest = 0
  for (const { k, sse } of scores) {
    const depth = (first.sse - sse) * (last.k - first.k) - (first.sse - last.sse) * (k - first.k)
    if (depth > deepest) { deepest = depth; best = k }
  }
  return best
}

/** 한 번에 열 수 있는 만큼 가운데에서 잡은 영역. 다 들어가면 전체다. */
export function middle({ height: tall, width: wide }: { height: number; width: number }, most: number) {
  const across = Math.min(wide, Math.max(Math.floor(Math.sqrt(most)), Math.floor(most / tall))), down = Math.min(tall, Math.floor(most / across))
  return { row: Math.floor((tall - down) / 2), column: Math.floor((wide - across) / 2), height: down, width: across }
}
