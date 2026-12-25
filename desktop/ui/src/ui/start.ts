import { begin, calm } from './morph'

/** 첫 장면은 index.html에 있다. 앱의 코드를 읽기 전에 창과 함께 보인다. */
const scene = document.getElementById('start')!
/** 표시를 다 그리기 전에는 넘어가지 않는다. 창이 열린 때부터 잰다. */
const LEAST = 900, PICTURES = 600

const wait = (ms: number) => new Promise((done) => setTimeout(done, ms))
export const say = (text: string) => { scene.querySelector('p')!.textContent = text }
/** 첫 화면의 그림까지 풀어 둔 다음 넘어간다. 넘어가는 도중에 그림이 하나씩 끼어들지 않는다. */
export async function reveal(pictures: string[], change: () => void) {
  const decoded = pictures.map((src) => { const image = new Image(); image.src = src; return image.decode().catch(() => {}) })
  await Promise.all([wait(LEAST - performance.now()), document.fonts.ready, Promise.race([Promise.all(decoded), wait(PICTURES)])])
  await calm()
  begin(() => { scene.remove(); change() })
}
