/**
 * Acceptance A2 — which key presses of a Walk entry are acted on (pure).
 *
 * Two rules, both about a key that went down BEFORE the entry was ready:
 *  - it is not acted on then (there is no body to move), and
 *  - it is not acted on LATER either. A held key keeps sending auto-repeat
 *    key-downs; acting on one of those would move the body some time after
 *    the entry became ready, in a direction chosen while nothing could move.
 *    Movement starts with a press made when the entry is ready; a key still
 *    held from before has to be released and pressed again, and the HUD says
 *    so (`held`).
 *
 * A press is "made when ready" when its first, non-repeating key-down arrives
 * while the entry is ready. Its own auto-repeats are then ordinary input.
 */
export type GateDecision =
  /** act on the key-down */
  | 'ACT'
  /** the entry is not ready: nothing is acted on */
  | 'NOT_READY'
  /** an auto-repeat of a key held since before the entry was ready */
  | 'HELD_FROM_BEFORE'

export interface InputGate {
  down: (code: string, repeat: boolean, ready: boolean) => GateDecision
  up: (code: string) => void
  /** focus left the window, the mode changed, the entry ended: nothing is held */
  clear: () => void
  /** a key is down that was pressed before the entry was ready */
  readonly held: boolean
}

export function createInputGate(): InputGate {
  /** keys whose press was made while ready */
  const fresh = new Set<string>()
  /** keys that are down and were pressed before the entry was ready */
  const stale = new Set<string>()
  return {
    down(code, repeat, ready) {
      if (!ready) {
        fresh.delete(code)
        stale.add(code)
        return 'NOT_READY'
      }
      if (repeat && !fresh.has(code)) {
        stale.add(code)
        return 'HELD_FROM_BEFORE'
      }
      stale.delete(code)
      fresh.add(code)
      return 'ACT'
    },
    up(code) {
      fresh.delete(code)
      stale.delete(code)
    },
    clear() {
      fresh.clear()
      stale.clear()
    },
    get held() {
      return stale.size > 0
    },
  }
}

/** the keys Walk moves, looks and acts with (`movement.ts::createKeyState`) */
export const WALK_KEY_CODES: ReadonlySet<string> = new Set([
  'KeyW',
  'KeyA',
  'KeyS',
  'KeyD',
  'KeyJ',
  'KeyL',
  'KeyI',
  'KeyK',
  'ShiftLeft',
  'ShiftRight',
  'Space',
  'KeyC',
])
