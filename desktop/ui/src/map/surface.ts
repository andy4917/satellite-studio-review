import { atlasOf, sheetSize, slotOrigin, TileSlots, TILE, TILE_CELLS } from './atlas'
import type { Camera } from './camera'
import { GROUND, paletteOf, RELIEF, SIDE, type Rgb, type Scale } from './colour'
import type { Land } from './land'
import { SPLIT, type Patch, type Region } from './ground'
import { FRAGMENT, LAID, LAY, MISSING, SHEET as WHOLE, SKY, STOPS, VERTEX } from './shaders'
import type { Chunk, Tile, TilePlane } from './plane'

export type Set = 0 | 1
export interface Paper { field: Rgb; ink: Rgb; hatch: [...Rgb, alpha: number] }
interface Laid { on: number; names: number }
export interface Look { painted: boolean; scales: [Scale, Scale]; held: [now: boolean, past: boolean]; gap: number; corner: number; hatch: number; front: { x: number; y: number; radius: number } | null; pictured: boolean; earth: Laid | null }
export type Fault = 'graphics_unavailable' | 'map_too_large'

const KINDS = { centred: 0, rising: 1, named: 2 }
const unit = (rgb: ArrayLike<number>) => Array.from(rgb, (part) => part / 255)
const SHEET = 4096
const EDGE = 0.55

function build(gl: WebGL2RenderingContext, vertex: string, fragment: string) {
  const program = gl.createProgram()
  for (const [kind, code] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]] as const) { const shader = gl.createShader(kind)!; gl.shaderSource(shader, code); gl.compileShader(shader); gl.attachShader(program, shader) }
  gl.linkProgram(program)
  return program
}
function places(gl: WebGL2RenderingContext, program: WebGLProgram) {
  const at: Record<string, WebGLUniformLocation> = {}
  for (let i = 0; i < gl.getProgramParameter(program, gl.ACTIVE_UNIFORMS); i++) { const name = gl.getActiveUniform(program, i)!.name.replace('[0]', ''); at[name] = gl.getUniformLocation(program, name)! }
  return at
}

function facets(rows: number, columns: number) {
  const list = new Uint32Array((rows - 1) * (columns - 1) * 6)
  for (let r = 0, n = 0; r < rows - 1; r++) for (let c = 0; c < columns - 1; c++, n += 6) { const a = r * columns + c, d = a + columns; list.set([a, a + 1, d, a + 1, d + 1, d], n) }
  return list
}

class Surface {
  readonly canvas = document.createElement('canvas')
  fault: Fault | null = null
  onLost: () => void = () => {}
  private gl!: WebGL2RenderingContext
  private program!: WebGLProgram
  private at: Record<string, WebGLUniformLocation> = {}
  private layer!: WebGLProgram
  private spots: Record<string, WebGLUniformLocation> = {}
  private rooms: [WebGLVertexArrayObject, WebGLVertexArrayObject] | null = null
  private frame: WebGLFramebuffer | null = null
  private earth: { texture: WebGLTexture; width: number; height: number; region: Region } | null = null
  private sheets: [WebGLTexture | null, WebGLTexture | null] = [null, null]
  private pages: [WebGLTexture | null, WebGLTexture | null] = [null, null]
  private current: TileSlots | null = null
  private picture: WebGLTexture | null = null
  private ground: WebGLTexture | null = null
  private slope: WebGLTexture | null = null
  private sky: WebGLTexture | null = null
  private opened: WebGLProgram | null = null
  private open: Record<string, WebGLUniformLocation> = {}
  private tall = 0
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
    this.release(0)
    this.release(1)
    this.clearEarth()
    this.gl.deleteBuffer(this.mesh)
    this.mesh = null
    this.canvas.width = this.canvas.height = 1
    this.gl.deleteTexture(this.picture)
    for (const texture of [this.ground, this.slope, this.sky]) this.gl.deleteTexture(texture)
    this.picture = this.ground = this.slope = this.sky = this.land = null
    this.rows = this.columns = 0
    if (this.fault === 'map_too_large') this.fault = null
  }
  wipe() { const { gl } = this; if (gl) { gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT) } }
  private prepare() {
    const { gl } = this
    this.program = build(gl, VERTEX, FRAGMENT)
    this.layer = build(gl, LAY, LAID)
    this.at = {}
    this.rooms = this.frame = this.earth = this.current = null
    this.pages = [null, null]
    this.sheets = [null, null]
    this.picture = this.ground = this.slope = this.sky = this.opened = this.mesh = null
    this.land = null
    this.rows = this.columns = this.corners = 0
  }
  private ready() {
    const { gl, program } = this
    if (gl.isContextLost()) return false
    if (Object.keys(this.at).length) return true
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) { console.error(`MAP_SHADER_FAILED ${gl.getProgramInfoLog(program)}`); this.fault = 'graphics_unavailable'; return false }
    this.at = places(gl, program)
    this.spots = places(gl, this.layer)
    this.rooms = [gl.createVertexArray(), gl.createVertexArray()]
    gl.bindVertexArray(this.rooms[1])
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer())
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, facets(SPLIT + 1, SPLIT + 1), gl.STATIC_DRAW)
    gl.useProgram(this.layer)
    gl.uniform1i(this.spots.uPatch!, 5)
    gl.bindVertexArray(this.rooms[0])
    gl.useProgram(program)
    for (const [name, slot] of Object.entries({ uNow: 0, uOld: 1, uPicture: 2, uLand: 3, uEarth: 4, uSlope: 6, uSky: 7, uNowAt: 8, uOldAt: 9 })) gl.uniform1i(this.at[name]!, slot)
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
    this.release(0)
    this.release(1)
    Object.assign(this, { rows, columns, painted })
    this.fault = atlas ? null : 'map_too_large'
    if (atlas) this.atlas = atlas
  }
  private sheet(set: Set, capacity = 0) {
    const { gl, atlas, painted } = this, made = this.sheets[set]
    gl.activeTexture(gl.TEXTURE0)
    if (made) { gl.bindTexture(gl.TEXTURE_2D, made); return }
    const { width, height } = painted ? atlas : capacity ? sheetSize(atlas.across, atlas.width, atlas.height, capacity) : { width: 1, height: 1 }
    this.sheets[set] = this.texture(gl.NEAREST)
    gl.texStorage2D(gl.TEXTURE_2D, 1, painted ? gl.RGBA8 : gl.R32F, width, height)
  }
  swap() {
    this.sheets.reverse()
    this.pages.reverse()
    this.current = null
  }
  release(set: Set) {
    if (this.sheets[set]) this.gl.deleteTexture(this.sheets[set])
    if (this.pages[set]) this.gl.deleteTexture(this.pages[set])
    this.sheets[set] = this.pages[set] = null
    if (!set) this.current = null
  }

  private upload(slot: number, tile: Tile, block: Chunk) {
    const { gl, scratch } = this, { x, y } = slotOrigin(slot, this.atlas.across)
    for (let i = 0; i < block.length; i++) scratch[i] = Number.isNaN(block[i]) ? MISSING : block[i]!
    gl.texSubImage2D(gl.TEXTURE_2D, 0, x, y, tile.width, tile.height, gl.RED, gl.FLOAT, scratch)
  }

  private layout(plane: TilePlane) {
    const { gl } = this, width = Math.ceil(this.columns / TILE), height = Math.ceil(this.rows / TILE)
    const slots = new TileSlots(width * height)
    const entries = new Float32Array(width * height * 2)
    for (let i = 0; i < slots.address.length; i++) {
      const block = plane.blocks[i]!
      if (block.length === 1) slots.fixed[i] = Number.isNaN(block[0]) ? MISSING : block[0]!
      else slots.assign(i)
      entries[i * 2] = slots.address[i]!
      entries[i * 2 + 1] = slots.fixed[i]!
    }
    gl.activeTexture(gl.TEXTURE8)
    this.pages[0] = this.texture(gl.NEAREST)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RG32F, width, height, 0, gl.RG, gl.FLOAT, entries)
    this.sheet(0, slots.count)
    return slots
  }

  store(plane: TilePlane, tile: Tile) {
    if (this.fault || this.gl.isContextLost()) return
    const slots = this.current ??= this.layout(plane)
    const slot = slots.address[tile.index]!
    if (slot < 0) return
    this.sheet(0)
    this.upload(slot, tile, plane.blocks[tile.index]!)
  }
  paint(set: Set, colours: Uint8Array) {
    const { gl } = this
    if (this.fault || gl.isContextLost()) return
    this.sheet(set)
    gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, this.columns, this.rows, gl.RGBA, gl.UNSIGNED_BYTE, colours)
  }
  show(image: TexImageSource, smooth: boolean) {
    const { gl } = this
    if (this.fault || gl.isContextLost()) return
    gl.deleteTexture(this.picture)
    gl.activeTexture(gl.TEXTURE2)
    this.picture = this.texture(smooth ? gl.LINEAR : gl.NEAREST)
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image)
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false)
  }
  private raise(land: Land) {
    if (land === this.land) return
    const { gl } = this, { rows, columns } = land.plan
    this.land = land
    this.tall = 0
    for (const texture of [this.ground, this.slope, this.sky]) gl.deleteTexture(texture)
    gl.activeTexture(gl.TEXTURE6)
    this.slope = this.texture(gl.LINEAR)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RG16F, columns, rows, 0, gl.RG, gl.FLOAT, land.slopes())
    gl.activeTexture(gl.TEXTURE7)
    this.sky = this.texture(gl.LINEAR)
    gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, columns, rows)
    gl.activeTexture(gl.TEXTURE3)
    this.ground = this.texture(gl.NEAREST)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.R32F, columns, rows, 0, gl.RED, gl.FLOAT, land.heights.map((height) => Number.isNaN(height) ? MISSING : height))
    const list = facets(rows, columns)
    this.corners = list.length
    this.mesh ??= gl.createBuffer()
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this.mesh)
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, list, gl.STATIC_DRAW)
  }
  private brighten(land: Land, times: number, width: number, height: number) {
    if (times === this.tall) return
    const { gl } = this, { plan } = land, into = gl.getParameter(gl.FRAMEBUFFER_BINDING) as WebGLFramebuffer | null
    this.tall = times
    if (!this.opened) { this.opened = build(gl, WHOLE, SKY); this.open = places(gl, this.opened); gl.useProgram(this.opened); gl.uniform1i(this.open.uLand!, 3) }
    gl.useProgram(this.opened)
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.frame ??= gl.createFramebuffer())
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.sky, 0)
    gl.viewport(0, 0, plan.columns, plan.rows)
    gl.disable(gl.DEPTH_TEST)
    gl.uniform1f(this.open.uTall!, times / land.metres / plan.step)
    gl.drawArrays(gl.TRIANGLES, 0, 3)
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, null, 0)
    gl.bindFramebuffer(gl.FRAMEBUFFER, into)
    gl.viewport(0, 0, width, height)
    gl.useProgram(this.program)
  }

  keep(image: ImageBitmap): WebGLTexture | null {
    const { gl } = this
    if (this.fault || !this.ready()) return null
    gl.activeTexture(gl.TEXTURE5)
    const made = this.texture(gl.LINEAR)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image)
    return made
  }
  drop(texture: WebGLTexture | null) { this.gl?.deleteTexture(texture) }
  clearEarth() {
    if (!this.earth) return
    this.gl.deleteTexture(this.earth.texture)
    this.earth = null
  }
  lay(patches: Patch[], region: Region, wide: number, tall: number) {
    if (this.fault || !this.ready()) return
    const { gl, spots } = this, width = Math.min(SHEET, Math.max(1, Math.round(wide))), height = Math.min(SHEET, Math.max(1, Math.round(tall)))
    if (this.earth?.width !== width || this.earth.height !== height) {
      gl.deleteTexture(this.earth?.texture ?? null)
      gl.activeTexture(gl.TEXTURE4)
      const texture = this.texture(gl.LINEAR)
      gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA8, width, height)
      this.earth = { texture, width, height, region }
    }
    this.earth.region = region
    gl.bindFramebuffer(gl.FRAMEBUFFER, this.frame ??= gl.createFramebuffer())
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.earth.texture, 0)
    gl.viewport(0, 0, width, height)
    gl.clearColor(0, 0, 0, 0)
    gl.clear(gl.COLOR_BUFFER_BIT)
    gl.disable(gl.DEPTH_TEST)
    gl.useProgram(this.layer)
    gl.bindVertexArray(this.rooms![1])
    gl.uniform4f(spots.uRegion!, region.left, region.top, 1 / (region.right - region.left), 1 / (region.bottom - region.top))
    gl.activeTexture(gl.TEXTURE5)
    for (const { kind, texture, spots: at } of patches) {
      const names = kind === 'names'
      gl.colorMask(!names, names, names, !names)
      gl.uniform1i(spots.uNames!, names ? 1 : 0)
      gl.uniform2fv(spots.uSpots!, at)
      gl.bindTexture(gl.TEXTURE_2D, texture)
      gl.drawElements(gl.TRIANGLES, SPLIT * SPLIT * 6, gl.UNSIGNED_INT, 0)
    }
    gl.colorMask(true, true, true, true)
    gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, null, 0)
    gl.bindFramebuffer(gl.FRAMEBUFFER, null)
    gl.bindVertexArray(this.rooms![0])
    gl.useProgram(this.program)
  }
  draw(camera: Camera, look: Look, paper: Paper, ratio: number, width = this.canvas.width, height = this.canvas.height) {
    if (this.fault || !this.ready()) return
    const { gl, at, rows, columns } = this, land = camera.flat ? null : camera.land, { centre, pivot, seen, shape: { aspect } } = camera
    gl.viewport(0, 0, width, height)
    gl.clearColor(0, 0, 0, 0)
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
    if (this.painted) this.sheet(0)
    else if (!this.sheets[0] && !this.sheets[1] && !look.pictured && !land && !look.earth) return
    this.sheets.forEach((sheet, slot) => { gl.activeTexture(gl.TEXTURE0 + slot); gl.bindTexture(gl.TEXTURE_2D, sheet) })
    this.pages.forEach((page, slot) => { gl.activeTexture(gl.TEXTURE8 + slot); gl.bindTexture(gl.TEXTURE_2D, page) })
    const base = [Math.floor(centre.x), Math.floor(centre.y / aspect)] as const, earth = look.earth && this.earth
    const [least, most] = earth ? [-Infinity, Infinity] : [0, 1], [left, top] = [Math.max(least, Math.floor(seen.left)), Math.max(least, Math.floor(seen.top / aspect))], [right, bottom] = [Math.min(columns * most, Math.ceil(seen.right)), Math.min(rows * most, Math.ceil(seen.bottom / aspect))]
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
    gl.uniform2i(at.uHeld!, look.held[0] ? 1 : 0, look.held[1] ? 1 : 0)
    gl.uniform1f(at.uGap!, look.gap * ratio)
    gl.uniform1f(at.uCorner!, look.corner * ratio)
    gl.uniform1f(at.uHatchSize!, look.hatch)
    gl.uniform3f(at.uFront!, look.front?.x ?? 0, look.front?.y ?? 0, look.front?.radius ?? -1)
    gl.uniform3fv(at.uField!, unit(paper.field))
    gl.uniform3fv(at.uInk!, unit(paper.ink))
    gl.uniform4fv(at.uHatch!, unit(paper.hatch))
    gl.uniform3fv(at.uRelief!, RELIEF[look.scales[0].scheme].flatMap(unit))
    gl.uniform3fv(at.uTone!, unit(GROUND[look.scales[0].scheme].tone))
    gl.uniform1f(at.uDepth!, GROUND[look.scales[0].scheme].depth)
    gl.uniform2f(at.uEarthOn!, earth ? look.earth!.on : 0, earth ? look.earth!.names : 0)
    gl.uniform1f(at.uEdge!, Math.max(land ? camera.raised : 0, earth ? look.earth!.on : 0) * EDGE)
    if (earth) { const { region } = earth; gl.uniform4f(at.uEarthAt!, region.left - base[0], region.top - base[1], 1 / (region.right - region.left), 1 / (region.bottom - region.top)) }
    if (!land) { gl.disable(gl.DEPTH_TEST); gl.uniform1i(at.uWall!, 0); gl.uniform3f(at.uRise!, 0, 0, 1); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); return }
    this.raise(land)
    this.brighten(land, camera.rise.target, width, height)
    const { plan } = land, far = (plan.columns + plan.rows) * plan.step
    gl.enable(gl.DEPTH_TEST)
    gl.uniform3f(at.uLandAt!, plan.column - base[0], plan.row - base[1], plan.step)
    gl.uniform3f(at.uRise!, land.middle, camera.rise.value / land.metres, far)
    gl.uniform1f(at.uSteep!, camera.rise.value)
    gl.uniform1f(at.uFloor!, camera.lift(land.low) - land.foot)
    gl.uniform3fv(at.uSide!, SIDE[look.scales[0].scheme].flatMap(unit))
    gl.uniform1i(at.uWall!, 0)
    gl.drawElements(gl.TRIANGLES, this.corners, gl.UNSIGNED_INT, 0)
    gl.uniform1i(at.uWall!, 1)
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4 * (plan.columns + plan.rows - 2) + 2)
  }
  capture(camera: Camera, look: Look, paper: Paper, ratio: number, width: number, height: number): ImageData | null {
    const { gl } = this
    if (this.fault || !this.ready()) return null
    const frame = gl.createFramebuffer(), [colours, depth] = [gl.createRenderbuffer(), gl.createRenderbuffer()], pixels = new Uint8ClampedArray(width * height * 4), rows = new Uint8ClampedArray(pixels.length)
    gl.bindFramebuffer(gl.FRAMEBUFFER, frame)
    for (const [buffer, kind, place] of [[colours, gl.RGBA8, gl.COLOR_ATTACHMENT0], [depth, gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]] as const) { gl.bindRenderbuffer(gl.RENDERBUFFER, buffer); gl.renderbufferStorage(gl.RENDERBUFFER, kind, width, height); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, place, gl.RENDERBUFFER, buffer) }
    this.draw(camera, look, paper, ratio, width, height)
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
