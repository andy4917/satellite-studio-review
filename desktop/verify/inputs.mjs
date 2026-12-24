import { execFileSync } from 'node:child_process'
import { mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { fresh, root } from './assemble.mjs'

/** 확인용 입력 파일을 임시 폴더에 새로 만든다. large는 저장 한도와 읽기 한도를 넘는 자료까지 만든다. */
export function inputs(...more) {
  const work = fresh('satsonar 입력 '), folder = join(work, '입력 자료')
  mkdirSync(folder)
  execFileSync('dotnet', ['run', '--project', join(root, 'desktop', 'verify', 'fixtures', 'Fixtures.csproj'), '--artifacts-path', join(work, '.build'), '--', folder, ...more], { stdio: ['ignore', 'ignore', 'inherit'] })
  return { work, folder }
}
export function decoy(target) {
  execFileSync(join(process.env.SystemRoot, 'Microsoft.NET', 'Framework64', 'v4.0.30319', 'csc.exe'), ['/nologo', `/out:${target}`, join(root, 'desktop', 'verify', 'decoy', 'Decoy.cs')], { stdio: 'inherit' })
}
