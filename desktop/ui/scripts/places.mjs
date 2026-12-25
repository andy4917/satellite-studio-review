import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { parseArgs } from 'node:util'

const { values: { country, bounds, tolerance }, positionals: [folder] } = parseArgs({ allowPositionals: true, options: { country: { type: 'string', default: 'KOR' }, bounds: { type: 'string', default: '124.4,33,131.2,38.7' }, tolerance: { type: 'string', default: '0.004' } } })
if (!folder) throw new Error('PLACES_SOURCE_REQUIRED: node scripts/places.mjs <Natural Earth 10m GeoJSON 폴더>')
const [west, south, east, north] = bounds.split(',').map(Number), near = Number(tolerance)
const read = (name) => JSON.parse(readFileSync(join(folder, `${name}.json`), 'utf8')).features
const round = (value) => Number(value.toFixed(3)), inside = ([x, y]) => x >= west - 1 && x <= east + 1 && y >= south - 1 && y <= north + 1

function thin(line) {
  if (line.length < 3) return line
  const [a, b] = [line[0], line.at(-1)], [dx, dy] = [b[0] - a[0], b[1] - a[1]], long = Math.hypot(dx, dy)
  let far = 0, at = 0
  for (let i = 1; i < line.length - 1; i++) {
    const [x, y] = [line[i][0] - a[0], line[i][1] - a[1]], off = long ? Math.abs(x * dy - y * dx) / long : Math.hypot(x, y)
    if (off > far) [far, at] = [off, i]
  }
  return far <= near ? [a, b] : [...thin(line.slice(0, at + 1)), ...thin(line.slice(at)).slice(1)]
}
const lines = (name) => read(name).flatMap(({ geometry }) => geometry.type === 'LineString' ? [geometry.coordinates] : geometry.coordinates)
  .flatMap((line) => line.reduce((parts, point) => { if (inside(point)) parts.at(-1).push(point); else if (parts.at(-1).length) parts.push([]); return parts }, [[]]))
  .filter((line) => line.length > 1).map((line) => thin(line).flatMap(([x, y]) => [round(x), round(y)]))
const cities = read('ne_10m_populated_places').filter(({ properties }) => properties.ADM0_A3 === country)
  .map(({ properties, geometry: { coordinates: [x, y] } }) => ({ name: properties.NAME_KO.replace(/(특별시|광역시|시|군)$/, ''), x: round(x), y: round(y), rank: properties.SCALERANK }))
  .sort((a, b) => a.name.localeCompare(b.name, 'ko'))
const target = fileURLToPath(new URL('../src/data/places.json', import.meta.url))
mkdirSync(fileURLToPath(new URL('../src/data', import.meta.url)), { recursive: true })
writeFileSync(target, `${JSON.stringify({ source: 'Natural Earth 5.1.2, 1:10m, public domain', bounds: { west, south, east, north }, cities, coast: lines('ne_10m_coastline'), border: lines('ne_10m_admin_0_boundary_lines_land') })}\n`)
console.log(`도시 ${cities.length}곳`)
