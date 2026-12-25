import type { PreviewTileList } from '../engine/contract'
import { NETWORK_ORDER, SUPPORT_ORDER } from '../engine/text'
import type { Tile } from './plane'

const little = new Uint8Array(new Uint16Array([1]).buffer)[0] === 1
const native = (Uint8Array as typeof Uint8Array & { fromBase64?: (s: string) => Uint8Array<ArrayBuffer> }).fromBase64

function invalid(): never { throw Object.assign(new RangeError('Invalid preview tile'), { code: 'engine_invalid_tile' }) }

function column<T extends Float64ArrayConstructor | Int32ArrayConstructor | Uint8ArrayConstructor>(
  encoded: string, Type: T, count: number
): InstanceType<T> {
  const width = Type.BYTES_PER_ELEMENT
  if (typeof encoded !== 'string' || encoded.length > Math.ceil(count * width / 3) * 4) invalid()
  let bytes: Uint8Array<ArrayBuffer>
  try {
    if (native) bytes = native(encoded)
    else {
      const decoded = atob(encoded)
      bytes = new Uint8Array(decoded.length)
      for (let i = 0; i < decoded.length; i++) bytes[i] = decoded.charCodeAt(i)
    }
  } catch { return invalid() }
  if (bytes.length !== width && bytes.length !== count * width) invalid()
  if (!little && width > 1)
    for (let i = 0; i < bytes.length; i += width) bytes.subarray(i, i + width).reverse()
  return new Type(bytes.buffer, bytes.byteOffset, bytes.length / width) as InstanceType<T>
}

export function unpack(answers: PreviewTileList, tiles: Tile[], reasonsOnly: boolean) {
  if (!Array.isArray(answers) || answers.length !== tiles.length) invalid()
  return answers.map((answer, i) => {
    if (!answer || typeof answer.isExample !== 'boolean') invalid()
    const tile = tiles[i]!, window = answer.window
    if (!window || window.row !== tile.row || window.column !== tile.column ||
        window.height !== tile.height || window.width !== tile.width) invalid()
    const n = window.width * window.height
    const support = column(answer.supportU8, Uint8Array, n), network = column(answer.networkU8, Uint8Array, n)
    if (support.some(code => code >= SUPPORT_ORDER.length) || network.some(code => code >= NETWORK_ORDER.length)) invalid()
    if (reasonsOnly) return { support, network }
    const samples = column(answer.samplesI32, Int32Array, n)
    if (samples.some(count => count < 0)) invalid()
    const value = column(answer.valuesF64, Float64Array, n)
    const rmse = answer.fitRmseMmF64 === null ? null : column(answer.fitRmseMmF64, Float64Array, n)
    return { value, support, network, samples, ...(rmse ? { rmse } : {}) }
  })
}
