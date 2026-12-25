interface Tiles { z: number; x0: number; x1: number; y0: number; y1: number }
/** 한 단계 위의 조각은 네 조각을 덮는다. 한 번에 받을 만큼이 될 때까지 올라간다. */
export function fitting(tiles: Tiles, most: number): Tiles {
  let { z, x0, x1, y0, y1 } = tiles
  while (z > 0 && (x1 - x0 + 1) * (y1 - y0 + 1) > most) { z--; x0 >>= 1; x1 >>= 1; y0 >>= 1; y1 >>= 1 }
  return { z, x0, x1, y0, y1 }
}
export interface Room { left: number; top: number; right: number; bottom: number; gap: number }
/** 앞의 것부터 자리를 잡는다. 이미 놓인 것과 gap보다 가까우면 놓지 않는다. */
export function apart<T extends Room>(rooms: T[]): T[] {
  const placed: T[] = []
  for (const room of rooms) if (placed.every((other) => room.left - room.gap >= other.right || other.left >= room.right + room.gap || room.top - room.gap >= other.bottom || other.top >= room.bottom + room.gap)) placed.push(room)
  return placed
}
