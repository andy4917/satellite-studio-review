import { TILE } from './atlas'
import { SPLIT } from './ground'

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
#define WATER 0.86
`

const TURNED = 'vec2 turned(vec2 at) { return vec2(at.x * uAngle.x - at.y * uAngle.y, at.x * uAngle.y + at.y * uAngle.x); }'

export const VERTEX = `${HEAD}
uniform vec2 uScreen, uPivot, uCentre;
uniform float uScale, uAspect;
uniform vec4 uAngle;
uniform bool uRaised;
uniform vec4 uQuad;
uniform sampler2D uLand;
uniform vec3 uLandAt;
uniform vec3 uRise;
uniform bool uWall;
uniform float uFloor;
out vec2 vCell;
out vec2 vMesh;
out float vDeep;
out float vKnown;

float metres(ivec2 at, float otherwise) {
  float value = texelFetch(uLand, clamp(at, ivec2(0), textureSize(uLand, 0) - 1), 0).r;
  return value < MISSING ? value : otherwise;
}
${TURNED}
/** 땅 모형의 둘레를 한 바퀴 도는 점. 짝수는 땅 위, 홀수는 바닥이다. */
ivec2 around(ivec2 size) {
  ivec2 most = size - 1;
  int at = (gl_VertexID / 2) % (2 * (most.x + most.y));
  if (at < most.x) return ivec2(at, 0);
  if ((at -= most.x) < most.y) return ivec2(most.x, at);
  if ((at -= most.y) < most.x) return ivec2(most.x - at, most.y);
  return ivec2(0, most.y - (at - most.x));
}

void main() {
  float z = 0.0;
  vKnown = 1.0;
  vDeep = 0.0;
  vMesh = vec2(0.5);
  if (uRaised) {
    ivec2 size = textureSize(uLand, 0), at = uWall ? around(size) : ivec2(gl_VertexID % size.x, gl_VertexID / size.x);
    float own = metres(at, MISSING);
    vKnown = own < MISSING ? 1.0 : 0.0;
    if (own >= MISSING) own = uRise.x;
    z = (own - uRise.x) * uRise.y;
    if (uWall && (gl_VertexID & 1) == 1) { z = uFloor; vDeep = 1.0; }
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
in float vDeep;
in float vKnown;
uniform ivec2 uSize, uBase;
uniform int uAcross;
uniform float uAspect, uRatio, uHeight;
uniform bool uRaised, uPainted, uPictured, uWall;
uniform vec4 uAngle;
uniform sampler2D uSlope, uSky;
uniform float uSteep;
uniform vec3 uSide[2];
uniform sampler2D uNow, uOld, uPicture, uNowAt, uOldAt;
uniform ivec2 uHeld;
uniform vec3 uStops[STOPS * 2], uOver[4];
uniform ivec2 uCount, uKind;
uniform vec2 uLimit;
uniform float uGap, uCorner, uHatchSize, uUp;
uniform vec3 uFront;
uniform vec3 uField, uInk, uTone, uRelief[3];
uniform sampler2D uEarth;
uniform vec4 uEarthAt;
uniform vec2 uEarthOn;
uniform float uDepth, uEdge;
uniform vec4 uHatch;
out vec4 colour;

${TURNED}
vec3 tint(int set, float value) {
  int from = set * STOPS, last = uCount[set] - 1;
  if (uKind[set] == 2) return int(value) <= last ? uStops[from + int(value)] : vec3(128.0 / 255.0);
  if (abs(value) > uLimit[set] && uOver[set * 2].r >= 0.0) return uOver[set * 2 + (value < 0.0 ? 0 : 1)];
  float at = clamp(uKind[set] == 0 ? 0.5 + value / (2.0 * uLimit[set]) : value / uLimit[set], 0.0, 1.0) * float(last);
  int stop = min(last - 1, int(at));
  return mix(uStops[from + stop], uStops[from + stop + 1], at - float(stop));
}
float readValue(ivec2 cell, sampler2D page, sampler2D sheet) {
  vec2 entry = texelFetch(page, cell / TILE, 0).rg;
  if (entry.x < 0.0) return entry.y;
  int slot = int(entry.x);
  ivec2 at = ivec2(slot % uAcross, slot / uAcross) * TILE + cell % TILE;
  return texelFetch(sheet, at, 0).r;
}
void look(ivec2 cell, bool passed, inout vec4 sum, inout float seen) {
  if (uPainted) {
    vec4 paint = passed ? texelFetch(uNow, cell, 0) : texelFetch(uOld, cell, 0);
    seen += paint.a > 0.0 ? 1.0 : 0.0;
    if (paint.a > 0.75) sum += vec4(paint.rgb, 1.0);
    return;
  }
  if ((passed ? uHeld.x : uHeld.y) == 0) return;
  float value = passed ? readValue(cell, uNowAt, uNow) : readValue(cell, uOldAt, uOld);
  seen += 1.0;
  if (value < MISSING) sum += vec4(tint(passed ? 0 : 1, value), 1.0);
}
vec4 lay(vec4 under, vec3 rgb, float a) { return vec4(rgb * a, a) + under * (1.0 - a); }
float hatched() {
  vec2 at = vec2(gl_FragCoord.x, uHeight - gl_FragCoord.y) / uRatio;
  float along = mod(at.x + at.y, uHatchSize);
  return clamp((0.5 - min(along, uHatchSize - along) * 0.70711) * uRatio + 0.5, 0.0, 1.0) * uHatch.a;
}

/** 모서리가 둥근 자료의 끝까지 남은 거리. 안쪽이 음수다. */
float beyond(vec2 whole, vec2 px) {
  vec2 middle = vec2(uSize) * 0.5, rest = (abs(whole - middle) - middle) / px + uCorner;
  return length(max(rest, 0.0)) + min(max(rest.x, rest.y), 0.0) - uCorner;
}

void main() {
  vec2 px = vec2(length(vec2(dFdx(vCell.x), dFdy(vCell.x))), length(vec2(dFdx(vCell.y), dFdy(vCell.y)))), whole = vCell + vec2(uBase);
  if (vKnown < 0.999) discard;
  if (uWall) {
    if (gl_FrontFacing) discard;
    vec2 along = turned(vec2(dFdx(vCell.x), dFdx(vCell.y) * uAspect)), facing = normalize(along.x > 0.0 ? vec2(-along.y, along.x) : vec2(along.y, -along.x));
    vec3 face = mix(uSide[0], uSide[1], vDeep) * (1.0 - 0.16 * facing.x);
    colour = vec4(face, 1.0) * uUp;
    return;
  }
  float light = 1.0, sky = 1.0, rim = 0.0;
  if (uRaised) {
    vec2 steep = texture(uSlope, vMesh).rg * uSteep;
    // 가파른 곳도 밝기가 한쪽 끝에 몰리지 않게 기울기를 누른다.
    steep /= 1.0 + length(steep);
    vec3 sun = normalize(vec3(-1.0, -1.0, 1.3));
    light = dot(normalize(vec3(-turned(steep), 1.0)), sun) / sun.z;
    sky = texture(uSky, vMesh).r;
    vec2 brink = min(vMesh, 1.0 - vMesh) / fwidth(vMesh);
    rim = clamp(uRatio + 0.5 - min(brink.x, brink.y), 0.0, 1.0) * uUp;
  }
  float slope = clamp((light - 1.0) * 1.5, -1.0, 1.0);
  vec4 earth = uEarthOn.x > 0.0 ? texture(uEarth, (vCell - uEarthAt.xy) * uEarthAt.zw) * uEarthOn.x : vec4(0.0);
  float ink = pow(1.0 - earth.a + earth.r, uDepth);
  vec3 land = (slope < 0.0 ? mix(uRelief[1], uRelief[0], -slope) : mix(uRelief[1], uRelief[2], slope)) * mix(1.0, sky, 0.7) * ink, plain = mix(uField, uTone * ink, earth.a), ground = mix(plain, land, uUp);
  vec4 all = uRaised ? vec4(land, 1.0) * uUp : vec4(plain, 1.0) * earth.a;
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
    sum.rgb *= mix(1.0, clamp(1.0 + (light - 1.0) * 0.5, 0.66, 1.08) * mix(1.0, sky, 0.4), uUp) * ink;
    inside = sum + inside * (1.0 - sum.a);
    vec2 within = fract(vCell), side = min(within, 1.0 - within) / px;
    float cover = uGap > 0.0 ? clamp(min(side.x, side.y) - uGap * 0.5 + 0.5, 0.0, 1.0) : 1.0;
    if (uCorner > 0.0) cover *= clamp(0.5 - beyond(whole, px), 0.0, 1.0);
    all = mix(all, inside, cover);
  }
  all = lay(all, uInk, clamp(uRatio * 0.5 + 0.5 - abs(beyond(whole, px)), 0.0, 1.0) * uEdge);
  all = lay(all, uInk, rim * 0.4);
  float name = earth.b * uEarthOn.y;
  colour = all * (1.0 - name) + vec4(vec3(uDepth > 1.0 ? earth.b - earth.g : earth.g) * uEarthOn.y, name);
}`

export const SHEET = `${HEAD}
void main() { gl_Position = vec4(gl_VertexID == 1 ? 3.0 : -1.0, gl_VertexID == 2 ? 3.0 : -1.0, 0.0, 1.0); }`
/** 칸마다 하늘이 트인 정도. 골짜기는 어둡고 산마루는 밝다. 돌려 보아도 달라지지 않는다. */
export const SKY = `${HEAD}
uniform sampler2D uLand;
uniform float uTall;
out vec4 colour;
void main() {
  ivec2 at = ivec2(gl_FragCoord.xy), most = textureSize(uLand, 0) - 1;
  float own = texelFetch(uLand, at, 0).r, open = 0.0;
  for (int i = 0; i < 16; i++) {
    float angle = float(i) * 0.392699, high = 0.0, far = 1.5;
    vec2 way = vec2(cos(angle), sin(angle));
    for (int n = 0; n < 8; n++, far *= 1.9) {
      float value = texelFetch(uLand, clamp(at + ivec2(round(way * far)), ivec2(0), most), 0).r;
      if (value < MISSING) high = max(high, (value - own) * uTall / far);
    }
    open += 1.0 - high / sqrt(1.0 + high * high);
  }
  colour = vec4(own < MISSING ? open / 16.0 : 1.0);
}`

export const LAY = `${HEAD}
uniform vec2 uSpots[${(SPLIT + 1) ** 2}];
uniform vec4 uRegion;
out vec2 vAt;
void main() {
  vec2 at = (uSpots[gl_VertexID] - uRegion.xy) * uRegion.zw;
  vAt = vec2(gl_VertexID % ${SPLIT + 1}, gl_VertexID / ${SPLIT + 1}) / ${SPLIT}.0;
  gl_Position = vec4(at * 2.0 - 1.0, 0.0, 1.0);
}`
/** 땅의 밝기는 빨강에, 이름의 밝기와 불투명도는 초록과 파랑에 적는다. 푸른 곳은 물이므로 한 가지 옅은 색으로 고른다. */
export const LAID = `${HEAD}
in vec2 vAt;
uniform sampler2D uPatch;
uniform bool uNames;
out vec4 colour;
void main() {
  vec4 seen = texture(uPatch, vAt);
  colour = uNames ? vec4(0.0, dot(seen.rgb, vec3(0.299, 0.587, 0.114)) * seen.a, seen.a, 0.0) : vec4(mix(seen.r, WATER, smoothstep(0.02, 0.05, seen.b - seen.r)), 0.0, 0.0, 1.0);
}`
