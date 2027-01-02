/**
 * Acceptance A2 — what Walk does with a key event (no DOM, no React).
 *
 * `WalkthroughControls` binds these handlers to the window; they are a unit
 * of their own so the rules can be tested without a browser:
 *  - nothing is acted on before the entry is READY, and a key that went down
 *    before then is not acted on later either (`inputGate.ts`);
 *  - R, E, V and F are edge-triggered (one physical press → one action);
 *  - shortcuts are ignored while an input / textarea / select /
 *    contenteditable has the focus;
 *  - a key that is Walk's own never scrolls the page, acted on or not;
 *  - blur and disposal clear every transient key state.
 *
 * The actions are read through `actions()` at the moment of the event, so a
 * re-render that hands in new callback identities needs no new handlers —
 * and therefore never drops a key that is being held.
 */
import type { InputGate } from './inputGate'
import { WALK_KEY_CODES } from './inputGate'
import { clearTransientInput, createInspectTrigger, type InspectTrigger } from './interactionRay'
import { isEditableTarget, type KeyState } from './movement'
import type { WalkthroughNavigationMode } from './navigation'

/** the part of a `KeyboardEvent` the handlers read */
export interface WalkKeyEvent {
  code: string
  repeat: boolean
  target: unknown
  preventDefault: () => void
}

export interface WalkInputActions {
  allowInspect: boolean
  /** a movement key is (no longer) held that went down before the entry was ready */
  onHeldKeys?: ((held: boolean) => void) | undefined
  onReset: () => void
  onInspect: () => void
  onNavigationMode: (mode: WalkthroughNavigationMode) => void
  onCycleVehiclePreset?: (() => void) | undefined
  onToggleCameraView?: (() => void) | undefined
}

export interface WalkKeyHandlers {
  down: (e: WalkKeyEvent) => void
  up: (e: Pick<WalkKeyEvent, 'code'>) => void
  /** the window lost the focus: nothing is held any more */
  blur: () => void
  /** the handlers are replaced or removed: what is pressed now is not input
   * of what follows. The gate keeps which keys are down, so a key held
   * across the change stays "held from before" until it is released. */
  dispose: () => void
}

export function createWalkKeyHandlers({
  keyState,
  inspectTrigger,
  gate,
  ready,
  actions,
}: {
  keyState: KeyState
  inspectTrigger: InspectTrigger
  gate: InputGate
  /** this entry is ready to be walked */
  ready: boolean
  /** the newest actions, read at the moment of the event */
  actions: () => WalkInputActions
}): WalkKeyHandlers {
  const inspect = inspectTrigger
  const reset = createInspectTrigger() // same edge-trigger mechanism for R
  const cycle = createInspectTrigger() // …and for V
  const view = createInspectTrigger() // …and for F
  const reportHeld = () => actions().onHeldKeys?.(gate.held)
  return {
    down(e) {
      if (isEditableTarget(e.target)) return
      if (WALK_KEY_CODES.has(e.code)) {
        const decision = gate.down(e.code, e.repeat, ready)
        reportHeld()
        if (decision !== 'ACT') {
          // the key is Walk's own (incl. Space): the page must not scroll on it
          e.preventDefault()
          return
        }
      } else if (!ready) {
        return // R, E, V, F, 1/2/3: nothing is acted on before the entry is ready
      }
      const now = actions()
      if (e.code === 'KeyR') {
        if (!e.repeat && reset.press()) now.onReset()
        return
      }
      if (e.code === 'KeyV') {
        if (!e.repeat && cycle.press()) now.onCycleVehiclePreset?.()
        return
      }
      if (e.code === 'KeyF') {
        if (!e.repeat && view.press()) now.onToggleCameraView?.()
        return
      }
      if (e.code === 'Digit1' || e.code === 'Digit2' || e.code === 'Digit3') {
        if (!e.repeat) {
          now.onNavigationMode(
            e.code === 'Digit1' ? 'PERSON' : e.code === 'Digit2' ? 'VEHICLE' : 'DRONE',
          )
        }
        return
      }
      if (e.code === 'KeyE') {
        if (now.allowInspect && !e.repeat && inspect.press()) now.onInspect()
        return
      }
      if (keyState.handleKey(e.code, true)) e.preventDefault() // incl. Space scroll
    },
    up(e) {
      if (WALK_KEY_CODES.has(e.code)) {
        gate.up(e.code)
        reportHeld()
      }
      if (e.code === 'KeyR') {
        reset.release()
        return
      }
      if (e.code === 'KeyE') {
        inspect.release()
        return
      }
      if (e.code === 'KeyV') {
        cycle.release()
        return
      }
      if (e.code === 'KeyF') {
        view.release()
        return
      }
      keyState.handleKey(e.code, false)
    },
    blur() {
      clearTransientInput(keyState, inspect)
      reset.clear()
      cycle.clear()
      view.clear()
      gate.clear()
      reportHeld()
    },
    dispose() {
      clearTransientInput(keyState, inspect)
      reset.clear()
      cycle.clear()
      view.clear()
    },
  }
}
