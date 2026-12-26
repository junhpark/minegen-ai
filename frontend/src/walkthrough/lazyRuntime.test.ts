/**
 * R0 review B2 — the Walk runtime loader as a unit: every entry is a new
 * import attempt, a failure is recorded and shown but never retried by the
 * loader itself, and the notice clears when the runtime arrives. The stand-in
 * import replaces the real chunk; what a real browser does with a refused
 * chunk is observed in the failure-injection browser test.
 */
import { describe, expect, it } from 'vitest'
import { createWalkRuntimeLoader, type WalkRuntimeModule } from './lazyRuntime'

const Runtime: WalkRuntimeModule['WalkthroughRuntime'] = () => null

/** an import whose outcome each call takes from a script (`true` = arrives) */
function scripted(outcomes: boolean[]) {
  let calls = 0
  const importRuntime = (): Promise<WalkRuntimeModule> => {
    const ok = outcomes[Math.min(calls, outcomes.length - 1)]
    calls += 1
    return ok
      ? Promise.resolve({ WalkthroughRuntime: Runtime })
      : Promise.reject(new TypeError('Failed to fetch dynamically imported module: /assets/x.js'))
  }
  return { importRuntime, calls: () => calls }
}

const settle = () => new Promise<void>((resolve) => setTimeout(resolve, 0))

describe('Walk runtime loader (R0 review B2)', () => {
  it('a failed entry is recorded with the browser reason, re-thrown and not retried', async () => {
    const net = scripted([false])
    const loader = createWalkRuntimeLoader(net.importRuntime)
    await expect(loader.enter()).rejects.toThrow('Failed to fetch')
    expect(loader.status.getState().failure).toEqual({
      attempts: 1,
      detail: 'Failed to fetch dynamically imported module: /assets/x.js',
    })
    expect(loader.loaded()).toBeNull()
    await settle()
    await settle()
    // nothing asked again on its own
    expect(net.calls()).toBe(1)
  })

  it('every entry is a NEW import attempt — a second entry is never the first failure again', async () => {
    const net = scripted([false, false, true])
    const loader = createWalkRuntimeLoader(net.importRuntime)
    await expect(loader.enter()).rejects.toThrow()
    await expect(loader.enter()).rejects.toThrow()
    expect(net.calls()).toBe(2)
    expect(loader.status.getState().failure?.attempts).toBe(2)
    // the network is back: the next entry asks again and gets the runtime
    await expect(loader.enter()).resolves.toBe(Runtime)
    expect(net.calls()).toBe(3)
    expect(loader.loaded()).toBe(Runtime)
    expect(loader.status.getState().failure).toBeNull()
  })

  it('a failed prefetch is silent; the entry after it makes its own attempt', async () => {
    const net = scripted([false, true])
    const loader = createWalkRuntimeLoader(net.importRuntime)
    loader.prefetch()
    await settle()
    expect(net.calls()).toBe(1)
    expect(loader.status.getState().failure).toBeNull()
    await expect(loader.enter()).resolves.toBe(Runtime)
    expect(net.calls()).toBe(2)
  })

  it('a prefetch that arrives clears the notice of an earlier failed entry', async () => {
    const net = scripted([false, true])
    const loader = createWalkRuntimeLoader(net.importRuntime)
    await expect(loader.enter()).rejects.toThrow()
    expect(loader.status.getState().failure).not.toBeNull()
    loader.prefetch()
    await settle()
    expect(loader.status.getState().failure).toBeNull()
    expect(loader.loaded()).toBe(Runtime)
  })

  it('prefetches share one request and stop once the runtime is loaded', async () => {
    const net = scripted([true])
    const loader = createWalkRuntimeLoader(net.importRuntime)
    loader.prefetch()
    loader.prefetch()
    expect(net.calls()).toBe(1)
    await settle()
    loader.prefetch()
    expect(net.calls()).toBe(1)
  })

  it('dismissing the notice hides it and keeps the count of failed entries', async () => {
    const net = scripted([false])
    const loader = createWalkRuntimeLoader(net.importRuntime)
    await expect(loader.enter()).rejects.toThrow()
    loader.dismiss()
    expect(loader.status.getState().failure).toBeNull()
    await expect(loader.enter()).rejects.toThrow()
    expect(loader.status.getState().failure?.attempts).toBe(2)
  })
})
