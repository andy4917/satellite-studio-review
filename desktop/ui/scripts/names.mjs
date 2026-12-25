import { readFileSync, writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

const [places, spellings] = process.argv.slice(2)
if (!places || !spellings) throw new Error('NAMES_SOURCE_REQUIRED: node scripts/names.mjs <GeoNames KR.txt> <GeoNames alternatenames KR.txt>')
const table = (file) => readFileSync(file, 'utf8').split('\n').map((line) => line.split('\t'))
const spelled = new Map()
for (const [, id, language, text, preferred, short, colloquial, historic] of table(spellings)) {
  if (language !== 'ko' || colloquial || historic || !/^[가-힣0-9·]+$/.test(text)) continue
  const worth = (preferred ? 4 : 0) + (short ? 0 : 2) + (/^[냐녀뇨뉴니랴려례료류리림련력룡]/.test(text) ? 0 : 1)
  if (!(spelled.get(id)?.worth >= worth)) spelled.set(id, { text, worth })
}
const known = table(places).filter((row) => row.length > 18 && spelled.has(row[0])).map((row) => ({ text: spelled.get(row[0]).text, code: `${row[6]}.${row[7]}`, y: Number(row[4]), x: Number(row[5]), people: Number(row[14]), height: Number(row[16]), told: row[18] }))
const pick = (code, text) => known.filter((entry) => code.test(entry.code) && text.test(entry.text))
const rank = (order) => (a, b) => order.findIndex((end) => a.text.endsWith(end)) - order.findIndex((end) => b.text.endsWith(end)) || b.people - a.people || a.text.localeCompare(b.text, 'ko')
/** 같은 자리에 옛 이름과 새 이름이 함께 있으면 나중에 고친 것만 남긴다. */
const once = (list, apart) => {
  const kept = []
  for (const entry of list.toSorted((a, b) => b.told.localeCompare(a.told))) if (!kept.some((other) => Math.hypot(other.x - entry.x, other.y - entry.y) < (other.text === entry.text ? 0.05 : apart))) kept.push(entry)
  return kept
}
const seats = pick(/^P\.PPL/, /./)
const seated = (entry) => { const name = entry.text.replace(/(특별자치시|특별시|광역시|시)$/, ''), seat = seats.filter(({ text, x, y }) => text.replace(/시$/, '') === name && Math.hypot(x - entry.x, y - entry.y) < 0.3).toSorted((a, b) => b.people - a.people)[0]; return seat ? { ...entry, x: seat.x, y: seat.y } : entry }
const kinds = {
  metro: once(pick(/^A\.ADM1$/, /시$/).map(seated), 0).map((entry) => ({ ...entry, text: entry.text.replace(/(특별자치시|특별시|광역시)$/, '') })).toSorted((a, b) => b.people - a.people),
  city: once([...pick(/^A\.ADM2$/, /시$/).map(seated), ...pick(/^A\.ADM2$/, /군$/)], 0).toSorted(rank(['시', '군'])),
  district: once(pick(/^A\.ADM2$/, /구$/), 0).toSorted(rank(['구'])),
  town: once(pick(/^A\.ADM[34]$/, /[읍면동]$/), 0.006).toSorted(rank(['읍', '면', '동'])),
  isle: once(pick(/^T\.ISL$/, /[도섬]$/), 0.004).toSorted(rank(['도', '섬'])),
  river: once(pick(/^H\.STM$/, /[강천]$/), 0.004).toSorted(rank(['강', '천'])),
  peak: once(pick(/^T\.(MT|PK)$/, /[산봉대]$/), 0.004).toSorted((a, b) => b.height - a.height),
  village: once(pick(/^A\.ADM4$/, /리$/), 0.004).toSorted(rank(['리'])),
}
const file = { source: 'GeoNames, CC BY 4.0, https://www.geonames.org', names: Object.fromEntries(Object.entries(kinds).map(([kind, list]) => [kind, list.flatMap(({ text, x, y }) => [text, Math.round(x * 1e4), Math.round(y * 1e4)])])) }
writeFileSync(fileURLToPath(new URL('../src/data/names.json', import.meta.url)), `${JSON.stringify(file)}\n`)
console.log(Object.entries(kinds).map(([kind, list]) => `${kind} ${list.length}`).join(', '))
