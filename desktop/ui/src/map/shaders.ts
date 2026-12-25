import { TILE } from './atlas'

/** 값이 없는 칸과 높이를 모르는 표본. 텍스처에는 NaN 대신 이 값을 적는다. */
export const MISSING = 3e38
export const STOPS = 9
const TAPS = 4

const HEAD = `#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
#define MISSING 1e38
#define TILE ${TILE}
#define STOPS ${STOPS}
#define TAPS ${TAPS}
`

export const VERTEX = `${HEAD}
uniform vec2 uScreen, uPivot, uCentre;
uniform float uScale, uAspect;
uniform vec4 uAngle;
uniform bool uRaised;
uniform vec4 uQuad;
uniform sampler2D uLand;
uniform vec3 uLandAt;
uniform vec3 uRise;
out vec2 vCell;
out vec2 vMesh;
out float vLight;
out float vKnown;

float metres(ivec2 at, float otherwise) {
  float value = texelFetch(uLand, clamp(at, ivec2(0), textureSize(uLand, 0) - 1), 0).r;
  return value < MISSING ? value : otherwise;
}
vec2 turned(vec2 at) { return vec2(at.x * uAngle.x - at.y * uAngle.y, at.x * uAngle.y + at.y * uAngle.x); }

void main() {
  float z = 0.0;
  vLight = vKnown = 1.0;
  vMesh = vec2(0.5);
  if (uRaised) {
    ivec2 size = textureSize(uLand, 0), at = ivec2(gl_VertexID % size.x, gl_VertexID / size.x);
    float own = metres(at, MISSING);
    vKnown = own < MISSING ? 1.0 : 0.0;
    if (own >= MISSING) own = uRise.x;
    vec2 slope = vec2(metres(at + ivec2(1, 0), own) - metres(at - ivec2(1, 0), own), metres(at + ivec2(0, 1), own) - metres(at - ivec2(0, 1), own)) * uRise.y / (2.0 * uLandAt.z);
    // 가파른 곳도 밝기가 한쪽 끝에 몰리지 않게 기울기를 누른다.
    slope /= 1.0 + length(slope);
    vec3 sun = normalize(vec3(-1.0, -1.0, 1.3));
    vLight = dot(normalize(vec3(-turned(slope), 1.0)), sun) / sun.z;
    z = (own - uRise.x) * uRise.y;
    vMesh = (vec2(at) + 0.5) / vec2(size);
    vCell = uLandAt.xy + (vec2(at) + 0.5) * uLandAt.z / vec2(1.0, uAspect);
  } else vCell = vec2((gl_VertexID & 1) == 0 ? uQuad.x : uQuad.z, gl_VertexID < 2 ? uQuad.y : uQuad.w);
  vec2 at = turned((vCell - uCentre) * vec2(1.0, uAspect));
  vec2 spot = uPivot + uScale * vec2(at.x, at.y * uAngle.z - z * uAngle.w);
  gl_Position = vec4(spot.x / uScreen.x * 2.0 - 1.0, 1.0 - spot.y / uScreen.y * 2.0, -(at.y * uAngle.w + z * uAngle.z) / uRise.z, 1.0);
}`

export const FRAGMENT = `${HEAD}
in vec2 vCell;
in vec2 vMesh;
in float vLight;
in float vKnown;
uniform ivec2 uSize, uBase;
uniform int uAcross;
uniform float uAspect, uRatio, uHeight;
uniform bool uRaised, uPainted, uPictured;
uniform sampler2D uNow, uOld, uTiles, uPicture;
uniform vec3 uStops[STOPS * 2], uOver[4];
uniform ivec2 uCount, uKind;
uniform vec2 uLimit;
uniform float uFade, uGap, uCorner, uHatchSize, uUp;
uniform vec3 uFront;
uniform vec3 uField, uInk, uRelief[3];
uniform vec4 uHatch;
uniform vec2 uMargin;
out vec4 colour;

vec3 tint(int set, float value) {
  int from = set * STOPS, last = uCount[set] - 1;
  if (uKind[set] == 2) return int(value) <= last ? uStops[from + int(value)] : vec3(128.0 / 255.0);
  if (abs(value) > uLimit[set] && uOver[set * 2].r >= 0.0) return uOver[set * 2 + (value < 0.0 ? 0 : 1)];
  float at = clamp(uKind[set] == 0 ? 0.5 + value / (2.0 * uLimit[set]) : value / uLimit[set], 0.0, 1.0) * float(last);
  int stop = min(last - 1, int(at));
  return mix(uStops[from + stop], uStops[from + stop + 1], at - float(stop));
}
ivec2 texel(ivec2 cell) {
  int index = cell.y / TILE * ((uSize.x + TILE - 1) / TILE) + cell.x / TILE;
  return ivec2(index % uAcross, index / uAcross) * TILE + cell % TILE;
}
void look(ivec2 cell, bool passed, inout vec4 sum, inout float seen) {
  if (uPainted) {
    vec4 paint = passed ? texelFetch(uNow, cell, 0) : texelFetch(uOld, cell, 0);
    seen += paint.a > 0.0 ? 1.0 : 0.0;
    if (paint.a > 0.75) sum += vec4(paint.rgb, 1.0);
    return;
  }
  vec2 tile = texelFetch(uTiles, cell / TILE, 0).rg;
  bool old = tile.g > 0.0;
  float read = old ? 1.0 : tile.r;
  if (read == 0.0) return;
  float value = old ? texelFetch(uOld, texel(cell), 0).r : texelFetch(uNow, texel(cell), 0).r;
  seen += read;
  if (value < MISSING) sum += vec4(tint(old ? 1 : 0, value), 1.0) * (old ? uFade : read);
}
vec4 lay(vec4 under, vec3 rgb, float a) { return vec4(rgb * a, a) + under * (1.0 - a); }
float hatched() {
  vec2 at = vec2(gl_FragCoord.x, uHeight - gl_FragCoord.y) / uRatio;
  float along = mod(at.x + at.y, uHatchSize);
  return clamp((0.5 - min(along, uHatchSize - along) * 0.70711) * uRatio + 0.5, 0.0, 1.0) * uHatch.a;
}

void main() {
  vec2 px = vec2(length(vec2(dFdx(vCell.x), dFdy(vCell.x))), length(vec2(dFdx(vCell.y), dFdy(vCell.y)))), whole = vCell + vec2(uBase);
  if (vKnown < 0.999) discard;
  float edge = clamp(min(min(vMesh.x, 1.0 - vMesh.x) / uMargin.x, min(vMesh.y, 1.0 - vMesh.y) / uMargin.y), 0.0, 1.0);
  float slope = clamp((vLight - 1.0) * 1.5, -1.0, 1.0);
  vec3 land = slope < 0.0 ? mix(uRelief[1], uRelief[0], -slope) : mix(uRelief[1], uRelief[2], slope), ground = mix(uField, land, uUp);
  vec4 all = uRaised ? vec4(land, 1.0) * smoothstep(0.0, 1.0, edge) * uUp : vec4(0.0);
  ivec2 cell = uBase + ivec2(floor(vCell));
  if (cell.x >= 0 && cell.y >= 0 && cell.x < uSize.x && cell.y < uSize.y) {
    float seen = 0.0, line = hatched();
    vec4 sum = vec4(0.0), inside = all;
    bool passed = uFront.z < 0.0 || distance(whole * vec2(1.0, uAspect), uFront.xy) <= uFront.z;
    int taps = int(clamp(ceil(max(px.x, px.y) - 0.01), 1.0, float(TAPS)));
    if (taps == 1) look(cell, passed, sum, seen);
    else {
      for (int y = 0; y < taps; y++) for (int x = 0; x < taps; x++) look(clamp(uBase + ivec2(floor(vCell + ((vec2(x, y) + 0.5) / float(taps) - 0.5) * px)), ivec2(0), uSize - 1), passed, sum, seen);
      sum /= float(taps * taps);
      seen /= float(taps * taps);
    }
    if (uPictured) { vec4 picture = texture(uPicture, whole / vec2(uSize)); inside = lay(inside, uHatch.rgb, line); inside = picture + inside * (1.0 - picture.a); }
    inside = lay(lay(inside, ground, seen), uHatch.rgb, line * seen);
    sum.rgb *= mix(1.0, clamp(vLight, 0.2, 1.0), 0.36 * uUp);
    inside = sum + inside * (1.0 - sum.a);
    vec2 within = fract(vCell), side = min(within, 1.0 - within) / px;
    float cover = uGap > 0.0 ? clamp(min(side.x, side.y) - uGap * 0.5 + 0.5, 0.0, 1.0) : 1.0;
    if (uCorner > 0.0) { vec2 middle = vec2(uSize) * 0.5, beyond = (abs(whole - middle) - middle) / px + uCorner; cover *= clamp(uCorner - length(max(beyond, 0.0)) + 0.5, 0.0, 1.0); }
    all = uRaised ? mix(all, inside, cover) : inside * cover;
  }
  if (uRaised) { vec2 far = (abs(whole - vec2(uSize) * 0.5) - vec2(uSize) * 0.5) / px; all = lay(all, uInk, clamp(uRatio * 0.75 + 0.5 - abs(max(far.x, far.y)), 0.0, 1.0) * uUp); }
  colour = all;
}`
