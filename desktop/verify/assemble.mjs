// 확인할 앱 폴더를 정한다. SATSONAR_DIST가 있으면 그 해제본을, 없으면 이 작업본의 artifacts/engine으로 임시 폴더에 만든 앱을 쓴다.
// 여기서 만드는 폴더는 배포본이 아니다. 배포본은 루트 Build.ps1만 만든다.
// 언제나 임시 위치에 새 폴더를 만들고 출력 경로를 받지 않으므로, 기존 폴더를 지우거나 덮어쓸 수 없다.
import { execFileSync, spawn, spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

export const root = resolve(fileURLToPath(new URL('../..', import.meta.url)))
const contract = join(root, 'contracts', 'studio-v1.schema.json')
const made = new Set()
let janitor
/** 이 프로세스가 어떻게 끝나든 남은 폴더와 앱을 치울 프로세스에 알린다. */
export function tell(what, value) {
  if (!janitor) { janitor = spawn(process.execPath, [fileURLToPath(new URL('janitor.mjs', import.meta.url))], { detached: true, windowsHide: true, stdio: ['pipe', 'ignore', 'ignore'] }); janitor.unref(); janitor.stdin.unref?.(); janitor.stdin.on('error', () => {}) }
  janitor.stdin.write(`${what} ${value}\n`)
}
/** 이 프로세스가 방금 만든 폴더만 기억하고, 그 폴더만 지울 수 있다. */
export function fresh(prefix) { const path = mkdtempSync(join(tmpdir(), prefix)); made.add(path); tell('폴더', path); return path }
export function discard(path) {
  if (!made.has(path)) throw new Error(`이 실행이 만든 폴더가 아닙니다: ${path}`)
  // WebView2가 앱보다 조금 늦게 파일을 놓는다.
  rmSync(path, { recursive: true, force: true, maxRetries: 20, retryDelay: 300 })
  made.delete(path)
  tell('치움', path)
}

const hash = (path) => createHash('sha256').update(readFileSync(path)).digest('hex')
const plain = (bytes) => bytes.toString('utf8').replace(/\r\n/g, '\n').trimEnd()
/** 엔진이 말하는 규격이 저장소의 계약과 다르면 어떤 확인도 시작하지 않는다. */
function agreed(exe) {
  const spoken = spawnSync(exe, ['--schema'], { input: '', maxBuffer: 64 << 20, timeout: 60_000, windowsHide: true })
  if (spoken.error || spoken.status !== 0) throw new Error(`엔진이 규격을 말하지 못했습니다: ${exe}\n${spoken.error?.message ?? `종료 코드 ${spoken.status}`} ${plain(spoken.stderr ?? Buffer.alloc(0)).slice(-600)}`)
  if (plain(spoken.stdout) !== plain(readFileSync(contract))) throw new Error(`엔진의 규격이 저장소의 계약과 다릅니다.\n엔진 ${exe}\n계약 ${contract}`)
  return exe
}

let chosen
/** 화면과 직접 호출이 함께 쓰는 엔진 하나. 찾지 못했을 때 다른 엔진으로 바꾸지 않는다. */
export function enginePath() {
  if (chosen) return chosen
  const dist = process.env.SATSONAR_DIST && resolve(process.env.SATSONAR_DIST)
  const exe = dist ? join(dist, 'engine', 'SatSonar.Engine.exe') : join(root, 'artifacts', 'engine', 'SatSonar.Engine.exe')
  if (!existsSync(exe)) throw new Error(dist ? `SATSONAR_DIST에 엔진이 없습니다: ${exe}`
    : `확인할 엔진이 없습니다. 루트에서 pwsh ./Build.ps1 -Destination <새 폴더> 를 실행한 다음\nSATSONAR_DIST=<새 폴더>\\SatSonar 로 다시 실행하세요.`)
  agreed(exe)
  console.log(`엔진 ${exe}\n     SatSonar.Engine.exe ${hash(exe)}\n     SatSonar.Engine.dll ${hash(join(exe, '..', 'SatSonar.Engine.dll'))}\n계약 ${hash(contract)}`)
  return chosen = exe
}

/** 제공된 검증 자료. 읽기만 한다. */
export function testInput(...names) {
  const folder = join(root, 'artifacts', 'test-input'), missing = names.map((name) => join(folder, name)).filter((path) => !existsSync(path))
  if (missing.length) throw new Error(`검증 자료가 없습니다: ${missing[0]}${missing.length > 1 ? ` 외 ${missing.length - 1}개` : ''}\n루트에서 dotnet run --project tools/ReviewInputs -c Release 를 한 번 실행하세요.`)
  return folder
}

export function assemble() {
  const engine = join(enginePath(), '..')
  execFileSync('cmd', ['/d', '/c', 'npm.cmd', 'run', 'build'], { cwd: join(root, 'desktop', 'ui'), stdio: ['ignore', 'ignore', 'inherit'] })
  const folder = fresh('SatSonar 개발 검증 '), publish = join(folder, '.publish'), app = join(folder, 'app')
  execFileSync('dotnet', ['publish', join(root, 'desktop', 'host', 'SatSonar.csproj'), '-c', 'Release', '-r', 'win-x64', '--self-contained', 'true', '-p:RestoreLockedMode=true', `-p:ArtifactsPath=${join(folder, '.work')}`, '-o', publish, '--nologo', '-v', 'quiet'], { stdio: ['ignore', 'inherit', 'inherit'] })
  mkdirSync(join(app, 'contracts'), { recursive: true })
  cpSync(join(publish, 'SatSonar.exe'), join(app, 'SatSonar.exe'))
  cpSync(engine, join(app, 'engine'), { recursive: true })
  cpSync(contract, join(app, 'contracts', 'studio-v1.schema.json'))
  for (const name of ['field.csv', 'network']) cpSync(join(root, 'examples', name), join(app, 'examples', name), { recursive: true })
  writeFileSync(join(app, '개발 검증용, 배포본 아님.txt'), '이 폴더는 desktop/verify 가 확인용으로 만들었습니다. 전달하거나 설치하지 마세요. 배포본은 루트 Build.ps1 이 만듭니다.\n')
  for (const extra of ['.publish', '.work']) rmSync(join(folder, extra), { recursive: true, force: true })
  return { folder, app }
}
