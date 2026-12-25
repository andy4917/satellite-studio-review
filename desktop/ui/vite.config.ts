import react from '@vitejs/plugin-react'
import { lstatSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'

// 빌드는 dist를 비우고 다시 채운다. 다른 곳으로 연결된 폴더라면 남의 파일을 지우게 되므로 멈춘다.
if (lstatSync(fileURLToPath(new URL('dist', import.meta.url)), { throwIfNoEntry: false })?.isSymbolicLink()) throw new Error('ui/dist가 연결된 폴더입니다. 연결을 없앤 뒤 다시 빌드하세요.')

/** "할 수 / 없습니다"처럼 갈라지면 뜻이 늦게 읽힌다. 문장마다 챙기지 않고 모든 글에서 한 덩어리로 묶는다. */
const together = { name: 'together', enforce: 'pre' as const, transform: (code: string, id: string) => /[\\/]src[\\/].*\.tsx?$/.test(id) ? { code: code.replace(/수 (?=[있없])/g, '수\u00a0'), map: null } : null }

export default defineConfig({
  base: '/',
  plugins: [together, react()],
  build: { target: 'chrome140', assetsInlineLimit: 0, chunkSizeWarningLimit: 1200, sourcemap: false }
})
