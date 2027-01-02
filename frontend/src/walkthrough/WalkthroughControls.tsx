import { useEffect, useMemo, useRef } from 'react'
import { createInputGate } from './inputGate'
import { type InspectTrigger } from './interactionRay'
import { type KeyState } from './movement'
import { type WalkthroughNavigationMode } from './navigation'
import { createWalkKeyHandlers, type WalkInputActions } from './walkInput'

/**
 * Keyboard-only walkthrough input lifecycle (hotfix §2/§5, PR-4 third
 * person): WASD moves, J/L/I/K orbit the chase camera, R resets, E inspects
 * (STATIC_FINAL only), 1/2/3 switch the mode, V cycles the truck class and
 * F toggles the chase / cab camera view (PR-6). No pointer lock and no mouse
 * involvement — listeners are active for the whole runtime mount. R, E, V
 * and F are edge-triggered (one physical press → one action; auto-repeat
 * never re-fires). Shortcuts are ignored while an
 * input/textarea/select/contenteditable is focused. Window blur, unmount,
 * mode switch and scenario invalidation clear every transient key state.
 *
 * Acceptance A2 — nothing is acted on before the entry is READY
 * (`walkReadiness.ts`), and a key that went down before then is not acted on
 * later either (`inputGate.ts`): movement starts with a press made when the
 * entry is ready. `onHeldKeys` tells the HUD that such a key is being held,
 * so it can say "release it and press again". The listeners are bound to the
 * key state and the readiness only — a re-render that hands in new callback
 * identities does not rebind them and therefore never drops a held key. What
 * a key event DOES is `walkInput.ts` (no DOM, tested on its own).
 */
export function WalkthroughControls({
  keyState,
  inspectTrigger,
  allowInspect,
  ready = true,
  attached,
  onHeldKeys,
  onReset,
  onInspect,
  onNavigationMode,
  onCycleVehiclePreset,
  onToggleCameraView,
}: {
  keyState: KeyState
  inspectTrigger: InspectTrigger
  allowInspect: boolean
  /** acceptance A2: this entry is ready to be walked */
  ready?: boolean
  /** follow-up A2: true while the key listeners of this entry are attached —
   * one of the things an entry needs before it is called ready */
  attached?: { current: boolean }
  /** a movement key is (no longer) held that went down before the entry was ready */
  onHeldKeys?: (held: boolean) => void
  onReset: () => void
  onInspect: () => void
  onNavigationMode: (mode: WalkthroughNavigationMode) => void
  onCycleVehiclePreset?: () => void
  /** PR-6: F — chase ⇄ cab (first-person) camera view */
  onToggleCameraView?: () => void
}) {
  // the newest callbacks, read by listeners that are NOT rebound when they change
  const latest = useRef<WalkInputActions>({
    allowInspect,
    onHeldKeys,
    onReset,
    onInspect,
    onNavigationMode,
    onCycleVehiclePreset,
    onToggleCameraView,
  })
  useEffect(() => {
    latest.current = {
      allowInspect,
      onHeldKeys,
      onReset,
      onInspect,
      onNavigationMode,
      onCycleVehiclePreset,
      onToggleCameraView,
    }
  })
  // one gate per key state: a mode / body change starts with nothing held
  const gate = useMemo(() => {
    void keyState
    return createInputGate()
  }, [keyState])
  useEffect(() => {
    const handlers = createWalkKeyHandlers({
      keyState,
      inspectTrigger,
      gate,
      ready,
      actions: () => latest.current,
    })
    window.addEventListener('keydown', handlers.down)
    window.addEventListener('keyup', handlers.up)
    window.addEventListener('blur', handlers.blur)
    if (attached) attached.current = true
    return () => {
      if (attached) attached.current = false
      window.removeEventListener('keydown', handlers.down)
      window.removeEventListener('keyup', handlers.up)
      window.removeEventListener('blur', handlers.blur)
      // the entry became ready (or stopped being it), the key state changed
      // or the runtime unmounted
      handlers.dispose()
    }
  }, [inspectTrigger, keyState, gate, ready, attached])
  return null
}
