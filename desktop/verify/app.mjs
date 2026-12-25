// 실제 SatSonar.exe를 새 자료 폴더로 띄우고 WebView2 디버그 포트로 조작한다. 띄운 프로세스만 PID로 정리한다.
import { execFileSync, spawn } from 'node:child_process'
import { createRequire } from 'node:module'
import { existsSync, mkdirSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:net'
import { dirname, join, resolve } from 'node:path'
import { keepFrames } from './frames.mjs'
import { discard, enginePath, fresh, root, tell } from './assemble.mjs'
import { fileURLToPath } from 'node:url'

const { chromium } = createRequire(fileURLToPath(new URL('../ui/package.json', import.meta.url)))('playwright-core')
export { root }
export const dist = process.env.SATSONAR_DIST
if (!dist) throw new Error('SATSONAR_DIST에 확인할 앱 폴더를 지정하거나 node desktop/verify/run.mjs 를 쓰세요.')
// 화면을 띄우기 전에 그 앱의 엔진이 저장소의 계약과 맞는지 확인하고, 어느 엔진인지 남긴다.
const engineExe = enginePath()
export const shots = process.env.SATSONAR_SHOTS ?? join(root, 'artifacts', 'screenshots')
mkdirSync(shots, { recursive: true })

const freePort = () => new Promise((done) => { const server = createServer().listen(0, '127.0.0.1', () => { const { port } = server.address(); server.close(() => done(port)) }) })
export const sleep = (ms) => new Promise((done) => setTimeout(done, ms))
export const alive = (pid) => { try { process.kill(pid, 0); return true } catch { return false } }
/** 우리가 띄운 앱의 자식 엔진만 찾는다. */
export function children(pid) {
  const out = execFileSync('powershell', ['-NoProfile', '-Command', `[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process -Filter 'ParentProcessId=${pid}' | ForEach-Object { "$($_.ProcessId)|$($_.Name)|$($_.ExecutablePath)" }`], { encoding: 'utf8' })
  return out.trim().split(/\r?\n/).filter(Boolean).map((line) => { const [id, name, path] = line.split('|'); return { pid: Number(id), name, path } })
}
/** 화면이 실제로 띄운 엔진이 직접 호출에 쓰는 엔진과 같은 파일인지 본다. */
export const sameEngine = (pid) => children(pid).some((item) => item.path?.toLowerCase() === resolve(engineExe).toLowerCase())
export const folder = (name = '자료 폴더') => join(fresh('satsonar 확인 '), name)

export async function launch({ data = folder(), env = {}, args = [], flags = '', exe = join(dist, 'SatSonar.exe') } = {}) {
  mkdirSync(data, { recursive: true })
  // 저장 창은 늘 이번 확인의 임시 폴더에서 열린다. 이름을 잘못 적어도 다른 곳에 파일이 생기지 않는다.
  const out = join(dirname(data), '저장'), settings = join(data, 'SatSonar.settings.json')
  mkdirSync(out, { recursive: true })
  if (!existsSync(settings)) writeFileSync(settings, JSON.stringify({ exports: out }))
  const port = await freePort()
  const child = spawn(exe, ['--data-dir', data, ...args], { env: { ...process.env, SATSONAR_ENGINE_PATH: '', WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${port} ${flags}`, ...env }, stdio: 'ignore' })
  tell('앱', child.pid)
  // 강제로 끝낸 프로세스에는 종료 코드가 없고 신호만 남는다.
  const over = () => child.exitCode !== null || child.signalCode !== null
  child.once('exit', () => tell('닫힘', child.pid))
  let browser
  for (let i = 0; !browser; i++) {
    if (child.exitCode !== null) throw new Error(`app exited early (${child.exitCode})`)
    try { browser = await chromium.connectOverCDP(`http://127.0.0.1:${port}`) } catch (error) { if (i > 80) throw error; await sleep(250) }
  }
  let page
  for (let i = 0; !page && i < 80; i++) { page = browser.contexts()[0]?.pages().find((item) => item.url().startsWith('https://satsonar.app/')); if (!page) await sleep(100) }
  await page.addInitScript(keepFrames)
  await page.evaluate(keepFrames)
  const errors = []
  page.on('pageerror', (error) => errors.push(String(error)))
  page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()) })
  // 화면이 통째로 무너지면 까닭을 남긴다. 앱이 스스로 다시 읽어도 검사는 통과하지 않는다.
  const watch = await browser.newBrowserCDPSession()
  watch.on('Target.targetCrashed', ({ status, errorCode }) => errors.push(`화면이 무너짐 (${status}, ${errorCode})`))
  await watch.send('Target.setDiscoverTargets', { discover: true })
  const metrics = () => page.evaluate(() => [innerWidth, innerHeight, devicePixelRatio])
  let emulated = false
  const app = {
    page, data, out, pid: child.pid, errors, browser,
    /** 창 오른쪽 위 닫기 단추와 Alt+F4가 보내는 것과 같은 신호(WM_SYSCOMMAND, SC_CLOSE)를 실제 창에 보낸다. */
    closeWindow() { execFileSync('powershell', ['-NoProfile', '-Command', `$p = Get-Process -Id ${child.pid} -ErrorAction SilentlyContinue; if ($p) { Add-Type -Name W -Namespace S -MemberDefinition '[DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint m, IntPtr w, IntPtr l);'; [void][S.W]::PostMessage($p.MainWindowHandle, 0x112, [IntPtr]0xF060, [IntPtr]::Zero) }`]) },
    async ended(ms = 20000) { for (let t = 0; t < ms; t += 100) { if (over()) return true; await sleep(100) } return false },
    async close() {
      try {
        if (over()) return
        await page.evaluate(() => window.chrome.webview.postMessage(JSON.stringify({ id: -1, name: 'app.exit', args: {} })))
        if (!await this.ended()) throw new Error('APP_EXIT_TIMEOUT')
        if (child.exitCode !== 0) throw new Error('APP_EXIT_FAILED ' + (child.exitCode ?? child.signalCode))
      } finally {
        if (!over()) child.kill()
        await browser.close().catch(() => {})
      }
    },
    kill() { child.kill() },
    /** 이 PC의 사용자 폴더가 적힌 곳은 회색으로 덮어 찍는다. 화면의 글은 바꾸지 않는다. */
    async shot(name) {
      const before = emulated ? await metrics() : null
      await page.evaluate(() => { const own = /[A-Za-z]:\\Users\\/i; for (const e of document.querySelectorAll('body *')) if (own.test(e.value ?? '') || [...e.childNodes].some((node) => node.nodeType === 3 && own.test(node.data))) e.setAttribute('data-private', '') })
      const path = join(shots, `${name}.png`), mask = page.locator('[data-private]')
      try {
        if (!emulated || await mask.count()) return await page.screenshot({ path, mask: [mask], maskColor: '#c8c8c8' })
        // A different CDP session can reset WebView2 to the monitor's native scale.
        const { data } = await this.session.send('Page.captureScreenshot', { format: 'png', captureBeyondViewport: false })
        const frame = Buffer.from(data, 'base64')
        mkdirSync(shots, { recursive: true })
        writeFileSync(path, frame)
        return frame
      } finally {
        await page.evaluate(() => document.querySelectorAll('[data-private]').forEach((e) => e.removeAttribute('data-private')))
        if (before) {
          const [w, h, scale] = before, after = await metrics()
          if (after[0] !== w || after[1] !== h) throw new Error('SCREENSHOT_SIZE_CHANGED')
          if (after[2] !== scale) {
            await this.session.send('Emulation.clearDeviceMetricsOverride')
            await this.view(w, h, scale)
            if ((await metrics()).some((value, i) => value !== before[i])) throw new Error('SCREENSHOT_SCALE_CHANGED')
          }
        }
      }
    },
    /** 창 크기와 배율을 흉내 낸다. */
    async view(width, height, scale = 1) { const session = this.session ??= await page.context().newCDPSession(page); await session.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: scale, mobile: false }); emulated = true }
  }
  return app
}
/** folder()가 이번 실행에서 만든 폴더만 지운다. */
export async function clean(data) {
  for (let i = 0; ; i++) try { return discard(dirname(data)) } catch (error) { if (error.code !== 'EPERM' && error.code !== 'EBUSY') throw error; if (i > 20) return console.log(`임시 폴더가 남았습니다: ${dirname(data)}`); await sleep(500) }
}

export { check, finish, plan } from './checks.mjs'
