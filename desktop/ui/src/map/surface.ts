import { atlasOf, sheetSize, slotOrigin, TileSlots, TILE, TILE_CELLS } from './atlas'
import type { Camera } from './camera'
import { paletteOf, RELIEF, type Rgb, type Scale } from './colour'
import type { Land } from './land'
import { FRAGMENT, MISSING, STOPS, VERTEX } from './shaders'
import { tileAt, type Chunk, type Tile, type TilePlane } from './plane'

export type Set = 0 | 1
export interface Paper { field: Rgb; ink: Rgb; hatch: [...Rgb, alpha: number] }
export interface Look { painted: boolean; scales: [Scale, Scale]; fade: number; gap: number; corner: number; hatch: number; front: { x: number; y: number; radius: number } | null; pictured: boolean }
export type Fault = 'graphics_unavailable' | 'map_too_large'

const KINDS = { centred: 0, rising: 1, named: 2 }
const unit = (rgb: ArrayLike<number>) => Array.from(rgb, (part) => part / 255)

class Surface {
  readonly canvas = document.createElement('canvas')
  fault: Fault | null = null
  onLost: () => void = () => {}
  private gl!: WebGL2RenderingContext
  private program!: WebGLProgram
  private at: Record<string, WebGLUniformLocation> = {}
  private sheets: [WebGLTexture | null, WebGLTexture | null] = [null, null]
  private pages: [TileSlots | null, TileSlots | null] = [null, null]
  private details = new Float32Array(0)
  private tiles: WebGLTexture | null = null
  private picture: WebGLTexture | null = null
  private ground: WebGLTexture | null = null
  private mesh: WebGLBuffer | null = null
  private corners = 0
  private land: Land | null = null
  private rows = 0
  private columns = 0
  private atlas = { across: 1, width: 1, height: 1 }
  private painted = false
  private readonly scratch = new Float32Array(TILE_CELLS)

  constructor() {
    this.canvas.addEventListener('webglcontextlost', (event) => event.preventDefault())
    this.canvas.addEventListener('webglcontextrestored', () => { this.prepare(); this.onLost() })
    const gl = this.canvas.getContext('webgl2', { alpha: true, antialias: true, depth: true })
    if (!gl) { this.fault = 'graphics_unavailable'; return }
    this.gl = gl
    this.prepare()
  }
  reset() {
    if (!this.gl) return
    this.sheets.forEach((sheet) => this.gl.deleteTexture(sheet))
    this.gl.deleteTexture(this.picture)
    this.gl.deleteTexture(this.ground)
    this.gl.deleteTexture(this.tiles)
    this.gl.deleteBuffer(this.mesh)
    this.sheets = [null, null]
    this.pages = [null, null]
    this.picture = this.ground = this.tiles = this.land = this.mesh = null
    this.rows = this.columns = this.corners = 0
    this.canvas.width = this.canvas.height = 1
    if (this.fault === 'map_too_large') this.fault = null
  }
  wipe() { const { gl } = this; if (gl) { gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT) } }
  private prepare() {
    const { gl } = this, program = this.program = gl.createProgram()
    for (const [kind, code] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]] as const) { const shader = gl.createShader(kind)!; gl.shaderSource(shader, code); gl.compileShader(shader); gl.attachShader(program, shader) }
    gl.linkProgram(program)
    this.at = {}
    this.sheets = [null, null]
    this.pages = [null, null]
    this.tiles = this.picture = this.ground = this.mesh = null
    this.land = null
    this.rows = this.columns = this.corners = 0
  }
  private ready() {
    const { gl, program } = this
    if (gl.isContextLost()) return false
    if (Object.keys(this.at).length) return true
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) { console.error(`MAP_SHADER_FAILED ${gl.getProgramInfoLog(program)}`); this.fault = 'graphics_unavailable'; return false }
    for (let i = 0; i < gl.getProgramParameter(program, gl.ACTIVE_UNIFORMS); i++) { const name = gl.getActiveUniform(program, i)!.name.replace('[0]', ''); this.at[name] = gl.getUniformLocation(program, name)! }
    gl.bindVertexArray(gl.createVertexArray())
    gl.useProgram(program)
    ;['uNow', 'uOld', 'uTiles', 'uPicture', 'uLand'].forEach((name, slot) => gl.uniform1i(this.at[name]!, slot))
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1)
    return true
  }
  private texture(filter: number) {
    const { gl } = this, made = gl.createTexture()
    gl.bindTexture(gl.TEXTURE_2D, made)
    for (const [name, value] of [[gl.TEXTURE_MIN_FILTER, filter], [gl.TEXTURE_MAG_FILTER, filter], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]] as const) gl.texParameteri(gl.TEXTURE_2D, name, value)
    return made
  }

  shape(rows: number, columns: number, painted: boolean) {
    if (!this.gl || rows === this.rows && columns === this.columns && painted === this.painted) return
    const { gl } = this, atlas = painted ? { across: 1, width: columns, height: rows } : atlasOf(rows, columns, gl.getParameter(gl.MAX_TEXTURE_SIZE))
    this.sheets.forEach((sheet) => gl.deleteTexture(sheet))
    this.sheets = [null, null]
    this.pages = [null, null]
    Object.assign(this, { rows, columns, painted })
    this.fault = atlas ? null : 'map_too_large'
    if (atlas) this.atlas = atlas
  }
  private sheet(set: Set, capacity = 0) {
    const { gl, atlas, painted } = this, made = this.sheets[set]
    gl.activeTexture(gl.TEXTURE0)
    if (made) { gl.bindTexture(gl.TEXTURE_2D, made); return }
    const { width, height } = painted ? atlas : sheetSize(atlas.across, atlas.width, atlas.height, capacity)
    this.sheets[set] = this.texture(gl.NEAREST)
    gl.texStorage2D(gl.TEXTURE_2D, 1, painted ? gl.RGBA8 : gl.R32F, width, height)
  }
  swap() { this.sheets.reverse(); this.pages.reverse() }
  release(set: Set) {
    if (this.sheets[set]) this.gl.deleteTexture(this.sheets[set])
    this.sheets[set] = this.pages[set] = null
  }

  private upload(slot: number, tile: Tile, block: Chunk) {
    const { gl, scratch } = this, { x, y } = slotOrigin(slot, this.atlas.across)
    for (let i = 0; i < block.length; i++) scratch[i] = Number.isNaN(block[i]) ? MISSING : block[i]!
    gl.texSubImage2D(gl.TEXTURE_2D, 0, x, y, tile.width, tile.height, gl.RED, gl.FLOAT, scratch)
  }

  store(plane: TilePlane, tile: Tile) {
    const { gl } = this
    if (this.fault || gl.isContextLost()) return
    const page = this.pages[0] ??= new TileSlots(Math.ceil(this.columns / TILE) * Math.ceil(this.rows / TILE))
    const block = plane.blocks[tile.index]!
    if (block.length === 1) {
      page.fixed[tile.index] = Number.isNaN(block[0]) ? MISSING : block[0]!
      return
    }
    const slot = page.assign(tile.index)
    if (!page.capacity) page.capacity = page.address.length - plane.blocks.reduce((n, data) => n + Number(data?.length === 1), 0)
    if (slot >= page.capacity) {
      gl.deleteTexture(this.sheets[0])
      this.sheets[0] = null
      page.capacity = page.address.length
      this.sheet(0, page.capacity)
      page.address.forEach((at, i) => {
        if (at >= 0 && Number.isNaN(page.fixed[i])) this.upload(at, tileAt(i, this.rows, this.columns), plane.blocks[i]!)
      })
      return
    }
    this.sheet(0, page.capacity)
    this.upload(slot, tile, block)
  }
  paint(set: Set, colours: Uint8Array) {
    const { gl } = this
    if (this.fault || gl.isContextLost()) return
    this.sheet(set)
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, this.columns, this.rows, gl.RGBA, gl.UNSIGNED_BYTE, colours)
  }
  progress(state: Uint8Array, across: number, down: number) {
    const { gl } = this
    if (this.fault || gl.isContextLost()) return
    gl.activeTexture(gl.TEXTURE2)
    if (this.tiles) gl.bindTexture(gl.TEXTURE_2D, this.tiles); else this.tiles = this.texture(gl.NEAREST)
    const count = across * down
    if (this.details.length !== count * 4) this.details = new Float32Array(count * 4)
    const out = this.details
    for (let i = 0; i < count; i++) {
      const old = state[i * 2 + 1] !== 0, page = this.pages[old ? 1 : 0]
      const fixed = page?.fixed[i] ?? NaN
      out[i * 4] = state[i * 2]! / 255
      out[i * 4 + 1] = old ? 1 : 0
      out[i * 4 + 2] = page && Number.isNaN(fixed) ? page.address[i]! : -1
      out[i * 4 + 3] = Number.isNaN(fixed) ? MISSING : fixed
    }
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA32F, across, down, 0, gl.RGBA, gl.FLOAT, out)
  }
  show(image: TexImageSource, smooth: boolean) {
    const { gl } = this
    if (this.fault || gl.isContextLost()) return
    gl.deleteTexture(this.picture)
    gl.activeTexture(gl.TEXTURE3)
    this.picture = this.texture(smooth ? gl.LINEAR : gl.NEAREST)
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image)
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false)
  }
  private raise(land: Land) {
    if (land === this.land) return
    const { gl } = this, { rows, columns } = land.plan
    this.land = land
    gl.deleteTexture(this.ground)
    gl.activeTexture(gl.TEXTURE4)
    this.ground = this.texture(gl.NEAREST)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32F, columns, rows, 0, gl.RED, gl.FLOAT, land.heights.map((height) => Number.isNaN(height) ? MISSING : height))
    const list = new Uint32Array((rows - 1) * (columns - 1) * 6)
    for (let r = 0, n = 0; r < rows - 1; r++) for (let c = 0; c < columns - 1; c++, n += 6) { const a = r * columns + c, d = a + columns; list.set([a, a + 1, d, a + 1, d + 1, d], n) }
    this.corners = list.length
    this.mesh ??= gl.createBuffer()
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.mesh)
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, list, gl.STATIC_DRAW)
  }

  draw(camera: Camera, look: Look, paper: Paper, ratio: number, width = this.canvas.width, height = this.canvas.height) {
    if (this.fault || !this.ready()) return
    const { gl, at, rows, columns } = this, land = camera.flat ? null : camera.land, { centre, pivot, seen, shape: { aspect } } = camera
    gl.viewport(0, 0, width, height)
    gl.clearColor(0, 0, 0, 0)
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
    if (this.painted) this.sheet(0)
    else if (!this.pages[0] && !this.pages[1] && !look.pictured && !land) return
    this.sheets.forEach((sheet, slot) => { gl.activeTexture(gl.TEXTURE0 + slot); gl.bindTexture(gl.TEXTURE_2D, sheet) })
    const base = [Math.floor(centre.x), Math.floor(centre.y / aspect)] as const, [left, top] = [Math.max(0, Math.floor(seen.left)), Math.max(0, Math.floor(seen.top / aspect))], [right, bottom] = [Math.min(columns, Math.ceil(seen.right)), Math.min(rows, Math.ceil(seen.bottom / aspect))]
    if (!land && (left >= right || top >= bottom)) return
    const palettes = look.scales.map(({ layer, scheme }) => paletteOf(layer, scheme)), stops = new Float32Array(STOPS * 6)
    palettes.forEach((palette, set) => stops.set(palette.stops.flatMap(unit), set * STOPS * 3))
    gl.uniform2f(at.uScreen!, width / ratio, height / ratio)
    gl.uniform2f(at.uPivot!, pivot.x, pivot.y)
    gl.uniform2f(at.uCentre!, centre.x - base[0], centre.y / aspect - base[1])
    gl.uniform1f(at.uScale!, camera.k)
    gl.uniform1f(at.uAspect!, aspect)
    gl.uniform4f(at.uAngle!, Math.cos(camera.turn.value), Math.sin(camera.turn.value), Math.cos(camera.lean.value), Math.sin(camera.lean.value))
    gl.uniform1i(at.uRaised!, land ? 1 : 0)
    gl.uniform1f(at.uUp!, land ? camera.raised : 0)
    gl.uniform4f(at.uQuad!, left - base[0], top - base[1], right - base[0], bottom - base[1])
    gl.uniform2i(at.uSize!, columns, rows)
    gl.uniform2i(at.uBase!, ...base)
    gl.uniform1i(at.uAcross!, this.atlas.across)
    gl.uniform1f(at.uRatio!, ratio)
    gl.uniform1f(at.uHeight!, height)
    gl.uniform1i(at.uPainted!, look.painted ? 1 : 0)
    gl.uniform1i(at.uPictured!, look.pictured && this.picture ? 1 : 0)
    gl.uniform3fv(at.uStops!, stops)
    gl.uniform3fv(at.uOver!, palettes.flatMap(({ over }) => over ? over.flatMap(unit) : [-1, -1, -1, -1, -1, -1]))
    gl.uniform2i(at.uCount!, palettes[0]!.stops.length, palettes[1]!.stops.length)
    gl.uniform2i(at.uKind!, KINDS[palettes[0]!.kind], KINDS[palettes[1]!.kind])
    gl.uniform2f(at.uLimit!, look.scales[0].limit || 1, look.scales[1].limit || 1)
    gl.uniform1f(at.uFade!, look.fade)
    gl.uniform1f(at.uGap!, look.gap * ratio)
    gl.uniform1f(at.uCorner!, look.corner * ratio)
    gl.uniform1f(at.uHatchSize!, look.hatch)
    gl.uniform3f(at.uFront!, look.front?.x ?? 0, look.front?.y ?? 0, look.front?.radius ?? -1)
    gl.uniform3fv(at.uField!, unit(paper.field))
    gl.uniform3fv(at.uInk!, unit(paper.ink))
    gl.uniform4fv(at.uHatch!, unit(paper.hatch))
    gl.uniform3fv(at.uRelief!, RELIEF[look.scales[0].scheme].flatMap(unit))
    if (!land) { gl.disable(gl.DEPTH_TEST); gl.uniform2f(at.uMargin!, 1, 1); gl.uniform3f(at.uRise!, 0, 0, 1); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); return }
    this.raise(land)
    const { plan } = land, far = (plan.columns + plan.rows) * plan.step
    gl.enable(gl.DEPTH_TEST)
    gl.uniform3f(at.uLandAt!, plan.column - base[0], plan.row - base[1], plan.step)
    gl.uniform3f(at.uRise!, land.middle, camera.rise.value / land.metres, far)
    gl.uniform2f(at.uMargin!, plan.margin / (plan.columns * plan.step), plan.margin / (plan.rows * plan.step))
    gl.drawElements(gl.TRIANGLES, this.corners, gl.UNSIGNED_INT, 0)
  }
  capture(camera: Camera, look: Look, paper: Paper, width: number, height: number): ImageData | null {
    const { gl } = this
    if (this.fault || !this.ready()) return null
    const frame = gl.createFramebuffer(), [colours, depth] = [gl.createRenderbuffer(), gl.createRenderbuffer()], pixels = new Uint8ClampedArray(width * height * 4), rows = new Uint8ClampedArray(pixels.length)
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame)
    for (const [buffer, kind, place] of [[colours, gl.RGBA8, gl.COLOR_ATTACHMENT0], [depth, gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]] as const) { gl.bindRenderbuffer(gl.RENDERBUFFER, buffer); gl.renderbufferStorage(gl.RENDERBUFFER, kind, width, height); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, place, gl.RENDERBUFFER, buffer) }
    this.draw(camera, look, paper, 1, width, height)
    gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, pixels)
    gl.bindFramebuffer(gl.FRAMEBUFFER, null)
    gl.deleteFramebuffer(frame); gl.deleteRenderbuffer(colours); gl.deleteRenderbuffer(depth)
    for (let i = 0; i < pixels.length; i += 4) { const a = pixels[i + 3]!; if (a && a < 255) for (let n = i; n < i + 3; n++) pixels[n] = pixels[n]! * 255 / a }
    for (let y = 0; y < height; y++) rows.set(pixels.subarray((height - 1 - y) * width * 4, (height - y) * width * 4), y * width * 4)
    return new ImageData(rows, width, height)
  }
}
export type { Surface }

let made: Surface | null = null
export const surface = () => made ??= new Surface()
