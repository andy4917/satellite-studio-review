// 검사가 끝나거나, 실패하거나, 강제로 멈춰도 그 검사가 만든 것만 치운다.
// 검사가 만든 폴더와 띄운 앱의 PID를 한 줄씩 받아 두었다가, 검사 프로세스가 사라져 입력이 닫히면 남은 것을 정리한다.
import { rmSync } from 'node:fs'
import readline from 'node:readline'

const folders = new Set(), apps = new Set()
readline.createInterface({ input: process.stdin }).on('line', (line) => {
  const [what, value] = [line.slice(0, line.indexOf(' ')), line.slice(line.indexOf(' ') + 1)]
  if (what === '폴더') folders.add(value); else if (what === '치움') folders.delete(value)
  else if (what === '앱') apps.add(Number(value)); else if (what === '닫힘') apps.delete(Number(value))
}).on('close', async () => {
  for (const pid of apps) try { process.kill(pid) } catch { /* 이미 끝났다. */ }
  // WebView2가 앱보다 조금 늦게 파일을 놓는다.
  for (let i = 0; folders.size && i < 60; i++) {
    for (const path of folders) try { rmSync(path, { recursive: true, force: true }); folders.delete(path) } catch { /* 아직 쓰는 중이다. */ }
    if (folders.size) await new Promise((done) => setTimeout(done, 500))
  }
})
