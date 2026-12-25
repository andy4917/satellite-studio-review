import { strict as assert } from 'node:assert'
import { registerHooks } from 'node:module'
import { mock } from 'node:test'

function traces() {
  const all = []
  function add(path) {
    if (path) all.push(path)
    if (path.length < 5) for (const event of '012345') add(path + event)
  }
  add('')
  let seed = 4917
  for (let i = 0; i < 4; i++) all.push(Array.from({ length: 1024 }, () => (seed = seed * 48271 % 2147483647) % 6).join(''))
  return all
}

let defer, writes
export function host(name, args) {
  assert.equal(name, 'settings.save')
  writes.push(args.ground ? 2 : 1)
  return defer?.promise ?? Promise.resolve(null)
}

async function load() {
  const file = new URL('../ui/src/state/app.ts', import.meta.url).href
  const imports = {
    '../engine/host': 'export { host } from ' + JSON.stringify(import.meta.url) + '; export const onHost=()=>{}',
    '../engine/client': 'export const call=null, asError=null, connect=null, disconnect=null, EngineError=null'
  }
  const hooks = registerHooks({ resolve(name, context, next) {
    if (context.parentURL !== file || !Object.hasOwn(imports, name)) return next(name, context)
    return { shortCircuit: true, url: 'data:text/javascript,' + encodeURIComponent(imports[name]) }
  } })
  const external = 'location' in globalThis
  if (!external) globalThis.location = { hash: '' }
  try { return await import(file) } finally {
    hooks.deregister()
    if (!external) delete globalThis.location
  }
}

export async function compareGround(lean, sound) {
  const input = traces(), model = await lean('Ground', input.join('\n') + '\n')
  assert(sound(model, ['waits', 'disables', 'revoked', 'refused', 'only_latest']), model.error?.message)
  const expected = model.stdout.trim().split(/\r?\n/).filter(line => !line.startsWith("'Ground."))
  const { layGround, useApp } = await load()
  const initial = useApp.getInitialState()
  let step = 0
  mock.timers.enable({ apis: ['setTimeout'] })
  try {
    for (const path of input) {
      useApp.setState(initial, true)
      const pending = []
      for (let i = 0; i < path.length; i++) {
        const action = Number(path[i])
        writes = []
        useApp.setState({ toasts: [] })
        if (action === 0) {
          defer = Promise.withResolvers()
          pending.push({ ...defer, done: layGround(true) })
          defer = null
        } else if (action === 1) await layGround(false)
        else if (pending.length) {
          const next = action < 4 ? pending.pop() : pending.shift()
          if (action % 2) next.reject(new Error('SETTINGS_IO'))
          else next.resolve(null)
          await next.done
        }
        const { settings, toasts } = useApp.getState()
        assert(writes.length <= 1)
        const actual = [Number(!!settings.ground), pending.length, writes[0] ?? 0, toasts.length]
        assert.equal(actual.join(), expected[step++], path.slice(0, i + 1))
      }
      await layGround(false)
      for (const call of pending) { call.resolve(null); await call.done }
      assert.equal(useApp.getState().settings.ground, false)
    }
  } finally { mock.timers.reset() }
  assert.equal(step, expected.length)
  return step
}
