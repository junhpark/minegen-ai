/**
 * Acceptance A2 — what Walk does with a key: nothing before the entry is
 * ready, nothing later for a key that was already down, and everything for a
 * press made when it is ready.
 */
import { describe, expect, it } from 'vitest'
import { createInputGate, WALK_KEY_CODES } from './inputGate'
import { createInspectTrigger } from './interactionRay'
import { createKeyState } from './movement'
import { createWalkKeyHandlers, type WalkInputActions } from './walkInput'

function setup(ready: boolean, shared?: { gate: ReturnType<typeof createInputGate> }) {
  const keyState = createKeyState()
  const gate = shared?.gate ?? createInputGate()
  const log: string[] = []
  const held: boolean[] = []
  const actions: WalkInputActions = {
    allowInspect: true,
    onHeldKeys: (h) => held.push(h),
    onReset: () => log.push('reset'),
    onInspect: () => log.push('inspect'),
    onNavigationMode: (m) => log.push(`mode:${m}`),
    onCycleVehiclePreset: () => log.push('cycle'),
    onToggleCameraView: () => log.push('view'),
  }
  const current = { actions }
  const handlers = createWalkKeyHandlers({
    keyState,
    inspectTrigger: createInspectTrigger(),
    gate,
    ready,
    actions: () => current.actions,
  })
  let prevented = 0
  const key = (code: string, repeat = false, target: unknown = null) => ({
    code,
    repeat,
    target,
    preventDefault: () => {
      prevented += 1
    },
  })
  return { keyState, gate, log, held, handlers, key, current, prevented: () => prevented }
}

describe('the input gate', () => {
  it('acts on a press made when ready, and on its own auto-repeats', () => {
    const gate = createInputGate()
    expect(gate.down('KeyW', false, true)).toBe('ACT')
    expect(gate.down('KeyW', true, true)).toBe('ACT')
    expect(gate.held).toBe(false)
  })

  it('does not act before the entry is ready, and not later on the same hold', () => {
    const gate = createInputGate()
    expect(gate.down('KeyW', false, false)).toBe('NOT_READY')
    expect(gate.down('KeyW', true, false)).toBe('NOT_READY')
    expect(gate.held).toBe(true)
    // the entry became ready while the key is still down: its repeats are not a press
    expect(gate.down('KeyW', true, true)).toBe('HELD_FROM_BEFORE')
    expect(gate.held).toBe(true)
    gate.up('KeyW')
    expect(gate.held).toBe(false)
    expect(gate.down('KeyW', false, true)).toBe('ACT')
  })

  it('a key that went down before the gate existed is held from before', () => {
    const gate = createInputGate()
    expect(gate.down('KeyD', true, true)).toBe('HELD_FROM_BEFORE')
    expect(gate.held).toBe(true)
  })

  it('forgets every key when the focus leaves', () => {
    const gate = createInputGate()
    gate.down('KeyW', false, false)
    gate.down('KeyA', false, true)
    gate.clear()
    expect(gate.held).toBe(false)
    // after the focus came back the key is either pressed anew or still repeating
    expect(gate.down('KeyW', true, true)).toBe('HELD_FROM_BEFORE')
    expect(gate.down('KeyA', false, true)).toBe('ACT')
  })

  it('covers every key the key state moves, looks or acts with', () => {
    const keyState = createKeyState()
    for (const code of WALK_KEY_CODES) expect(keyState.handleKey(code, true)).toBe(true)
    for (const code of ['KeyR', 'KeyE', 'KeyV', 'KeyF', 'Digit1', 'Enter']) {
      expect(WALK_KEY_CODES.has(code)).toBe(false)
    }
  })
})

describe('keys before the entry is ready', () => {
  it('move nothing, trigger nothing and do not scroll the page', () => {
    const t = setup(false)
    t.handlers.down(t.key('KeyW'))
    t.handlers.down(t.key('Space'))
    for (const code of ['KeyR', 'KeyE', 'KeyV', 'KeyF', 'Digit2']) t.handlers.down(t.key(code))
    expect(t.keyState.keys.forward).toBe(false)
    expect(t.keyState.actions.up).toBe(false)
    expect(t.log).toEqual([])
    expect(t.prevented()).toBe(2) // W and Space are Walk's own keys
    expect(t.held.at(-1)).toBe(true)
  })

  it('a key still held when the entry becomes ready does not move the body', () => {
    const before = setup(false)
    before.handlers.down(before.key('KeyW'))
    before.handlers.dispose() // the entry became ready: new handlers, the same gate
    const after = setup(true, { gate: before.gate })
    after.handlers.down(after.key('KeyW', true))
    after.handlers.down(after.key('KeyW', true))
    expect(after.keyState.keys.forward).toBe(false)
    expect(after.held.at(-1)).toBe(true)
    // released and pressed again: now it moves
    after.handlers.up(after.key('KeyW'))
    expect(after.held.at(-1)).toBe(false)
    after.handlers.down(after.key('KeyW'))
    expect(after.keyState.keys.forward).toBe(true)
    after.handlers.up(after.key('KeyW'))
    expect(after.keyState.keys.forward).toBe(false)
  })
})

describe('keys of a ready entry', () => {
  it('move while held and stop on release', () => {
    const t = setup(true)
    t.handlers.down(t.key('KeyW'))
    t.handlers.down(t.key('KeyW', true))
    expect(t.keyState.keys.forward).toBe(true)
    expect(t.prevented()).toBe(2)
    t.handlers.up(t.key('KeyW'))
    expect(t.keyState.keys.forward).toBe(false)
    expect(t.held.every((h) => h === false)).toBe(true)
  })

  it('R, E, V and F act once per physical press; 1/2/3 pick the mode', () => {
    const t = setup(true)
    for (const code of ['KeyR', 'KeyE', 'KeyV', 'KeyF']) {
      t.handlers.down(t.key(code))
      t.handlers.down(t.key(code, true))
      t.handlers.down(t.key(code)) // a second key-down without a key-up
      t.handlers.up(t.key(code))
    }
    t.handlers.down(t.key('Digit2'))
    t.handlers.down(t.key('Digit3'))
    expect(t.log).toEqual(['reset', 'inspect', 'cycle', 'view', 'mode:VEHICLE', 'mode:DRONE'])
  })

  it('E does nothing where inspection is not allowed', () => {
    const t = setup(true)
    t.current.actions = { ...t.current.actions, allowInspect: false }
    t.handlers.down(t.key('KeyE'))
    expect(t.log).toEqual([])
  })

  it('reads the newest actions: a re-render needs no new handlers and drops no held key', () => {
    const t = setup(true)
    t.handlers.down(t.key('KeyW'))
    const log2: string[] = []
    // a re-render handed in new callback identities — the handlers are the same
    t.current.actions = { ...t.current.actions, onReset: () => log2.push('reset-2') }
    expect(t.keyState.keys.forward).toBe(true)
    t.handlers.down(t.key('KeyW', true))
    expect(t.keyState.keys.forward).toBe(true)
    t.handlers.down(t.key('KeyR'))
    expect(log2).toEqual(['reset-2'])
    expect(t.log).toEqual([])
  })

  it('leaves a focused input, textarea, select or contenteditable alone', () => {
    const t = setup(true)
    for (const target of [
      { tagName: 'INPUT' },
      { tagName: 'TEXTAREA' },
      { tagName: 'SELECT' },
      { tagName: 'DIV', isContentEditable: true },
    ]) {
      t.handlers.down(t.key('KeyW', false, target))
      t.handlers.down(t.key('KeyR', false, target))
    }
    expect(t.keyState.keys.forward).toBe(false)
    expect(t.log).toEqual([])
    expect(t.prevented()).toBe(0)
  })

  it('a lost focus clears everything that was held', () => {
    const t = setup(true)
    t.handlers.down(t.key('KeyW'))
    t.handlers.down(t.key('ShiftLeft'))
    t.handlers.down(t.key('KeyR'))
    t.handlers.blur()
    expect(t.keyState.keys.forward).toBe(false)
    expect(t.keyState.actions.boost).toBe(false)
    expect(t.gate.held).toBe(false)
    // W is still physically down: its repeats after the focus came back move nothing
    t.handlers.down(t.key('KeyW', true))
    expect(t.keyState.keys.forward).toBe(false)
    expect(t.held.at(-1)).toBe(true)
    // R was cleared too: the next press resets again
    t.handlers.down(t.key('KeyR'))
    expect(t.log).toEqual(['reset', 'reset'])
  })

  it('disposal clears the key state but remembers which keys are down', () => {
    const t = setup(true)
    t.handlers.down(t.key('KeyW'))
    t.handlers.dispose()
    expect(t.keyState.keys.forward).toBe(false)
    const next = setup(true, { gate: t.gate })
    // the same hold continues under the new handlers: it is its own press
    next.handlers.down(next.key('KeyW', true))
    expect(next.keyState.keys.forward).toBe(true)
  })
})
