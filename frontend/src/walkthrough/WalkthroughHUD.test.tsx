/**
 * Keyboard-only HUD contract (hotfix §2/§6): no pointer-lock affordances
 * remain, the legend teaches WASD/IJKL/R (+E only in STATIC_FINAL) and
 * the temporal snapshot label survives.
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { WalkthroughHUD } from './WalkthroughHUD'
import type { TeleportTarget } from './teleport'

const BASE = { navigationMode: 'PERSON' as const, onNavigationMode: () => {} }
const TARGETS: TeleportTarget[] = [
  { kind: 'RAMP', id: 'PORTAL', label: 'Portal', chainageM: 0 },
  { kind: 'RAMP', id: 'N:L1', label: 'Level L1', chainageM: 52 },
  {
    kind: 'LEVEL_ENTRY',
    id: 'LEVEL_ENTRY:L02',
    label: 'Level L02 entry',
    levelId: 'L02',
    elevation: 1230.4,
    chainageM: 140,
  },
]

describe('walkthrough HUD (keyboard-only)', () => {
  it('shows the keyboard legend and no pointer-lock remnants', () => {
    const html = renderToStaticMarkup(<WalkthroughHUD {...BASE} focusedKind={null} />)
    for (const label of ['WASD', 'IJKL', 'Reset', 'Inspect']) expect(html).toContain(label)
    for (const gone of ['Click to enter', 'Mouse', 'ESC', 'Release']) {
      expect(html).not.toContain(gone)
    }
  })

  it('temporal variant keeps the snapshot label and drops E Inspect', () => {
    const html = renderToStaticMarkup(
      <WalkthroughHUD {...BASE} focusedKind={null} snapshotDay={420.5} />,
    )
    expect(html).toContain('Day 420.5')
    expect(html).toContain('Timeline snapshot')
    expect(html).toContain('Completed excavation only')
    expect(html).toContain('Return to 4D to change time')
    expect(html).not.toContain('Inspect')
  })

  it('focus cue renders the asset kind with the E prompt in static mode', () => {
    const html = renderToStaticMarkup(<WalkthroughHUD {...BASE} focusedKind="MESH_ROUTER" />)
    expect(html).toContain('MESH_ROUTER')
    expect(html).toContain('E Inspect')
  })
})

describe('third-person mode selector (PR-4 W2)', () => {
  it('names the modes and offers the truck-class select only in VEHICLE mode', () => {
    const person = renderToStaticMarkup(<WalkthroughHUD {...BASE} focusedKind={null} />)
    expect(person).toContain('1 Person')
    expect(person).toContain('2 Vehicle')
    expect(person).toContain('3 Drone')
    expect(person).not.toContain('Truck class')
    const vehicle = renderToStaticMarkup(
      <WalkthroughHUD
        {...BASE}
        navigationMode="VEHICLE"
        vehiclePreset="UG_ADT_60T"
        onVehiclePreset={() => {}}
        focusedKind={null}
      />,
    )
    expect(vehicle).toContain('Truck class')
    expect(vehicle).toContain('UG ADT 60 t · 11.6 × 3.6 × 3.4 m')
    expect(vehicle).toContain('not a specification')
    for (const key of ['W/S', 'A/D', 'IJKL', 'Camera']) expect(vehicle).toContain(key)
  })
})

describe('level teleport select (hotfix 2)', () => {
  it('renders Go to… with the offered stations', () => {
    const html = renderToStaticMarkup(
      <WalkthroughHUD
        {...BASE}
        focusedKind={null}
        teleportTargets={TARGETS}
        onTeleport={() => {}}
      />,
    )
    expect(html).toContain('Go to')
    expect(html).toContain('Portal')
    expect(html).toContain('Level L1')
    expect(html).toContain('CH 52 m')
    // PR-4 W3: a level entry reads its RL, not a ramp chainage
    expect(html).toContain('Level L02 entry · RL 1230 m')
  })

  it('renders no select without targets', () => {
    const html = renderToStaticMarkup(<WalkthroughHUD {...BASE} focusedKind={null} />)
    expect(html).not.toContain('Go to')
  })
})

describe('chase / cab view toggle (PR-6)', () => {
  it('offers the F toggle with the body-specific label and legend; the truck note says the chased body is translucent', () => {
    const chase = renderToStaticMarkup(
      <WalkthroughHUD
        {...BASE}
        navigationMode="VEHICLE"
        vehiclePreset="UG_ADT_45T"
        onVehiclePreset={() => {}}
        cameraView="CHASE"
        onCameraView={() => {}}
        focusedKind={null}
      />,
    )
    expect(chase).toContain('F Cab view')
    expect(chase).toContain('aria-pressed="false"')
    expect(chase).toContain('Cab / Chase')
    expect(chase).toContain('body drawn translucent in the chase view')
    const cab = renderToStaticMarkup(
      <WalkthroughHUD
        {...BASE}
        navigationMode="VEHICLE"
        vehiclePreset="UG_ADT_45T"
        onVehiclePreset={() => {}}
        cameraView="CAB"
        onCameraView={() => {}}
        focusedKind={null}
      />,
    )
    expect(cab).toContain('F Cab view')
    expect(cab).toContain('aria-pressed="true"')
    expect(cab).not.toContain('translucent')
    const person = renderToStaticMarkup(
      <WalkthroughHUD {...BASE} cameraView="CHASE" onCameraView={() => {}} focusedKind={null} />,
    )
    expect(person).toContain('F First person')
    expect(person).toContain('First person / Chase')
    expect(person).not.toContain('Cab view')
  })

  it('renders no view toggle without a handler (the legend keeps no F row either)', () => {
    const html = renderToStaticMarkup(<WalkthroughHUD {...BASE} focusedKind={null} />)
    expect(html).not.toContain('F First person')
    // the legend still teaches F: the key is wired by the runtime
    expect(html).toContain('First person / Chase')
  })
})

describe('an entry that is not ready yet (acceptance A2)', () => {
  it('shows the stage it is in and no position, and says keys are not acted on', () => {
    const html = renderToStaticMarkup(
      <WalkthroughHUD
        {...BASE}
        focusedKind={null}
        ready={false}
        preparingStage="PHYSICS"
        teleportTargets={TARGETS}
        onTeleport={() => {}}
      />,
    )
    expect(html).toContain('data-testid="walk-hud"')
    expect(html).toContain('data-walk-ready="false"')
    expect(html).toMatch(/data-testid="walk-preparing"[^>]*data-walk-stage="PHYSICS"/)
    expect(html).toContain('Preparing Walk')
    // every stage is listed: done, current, still to come
    expect(html).toContain('✓ Loading the Walk runtime and the mesh files')
    expect(html).toContain('▸ Building the collision geometry')
    expect(html).toContain('· Placing the body at the start point')
    expect(html).toContain('Keys pressed now are not acted on')
    // nowhere to go to yet
    expect(html).toMatch(/<select[^>]*aria-label="Teleport to level"[^>]*disabled=""/)
    expect(html).not.toContain('data-testid="walk-held-keys"')
  })

  it('a ready entry shows no preparing panel', () => {
    const html = renderToStaticMarkup(
      <WalkthroughHUD
        {...BASE}
        focusedKind={null}
        ready
        teleportTargets={TARGETS}
        onTeleport={() => {}}
      />,
    )
    expect(html).toContain('data-walk-ready="true"')
    expect(html).not.toContain('data-testid="walk-preparing"')
    expect(html).not.toMatch(/<select[^>]*aria-label="Teleport to level"[^>]*disabled=""/)
  })

  it('asks for a key held from before to be released and pressed again — once ready', () => {
    const waiting = renderToStaticMarkup(
      <WalkthroughHUD {...BASE} focusedKind={null} ready={false} preparingStage="SPAWN" heldKeys />,
    )
    expect(waiting).not.toContain('data-testid="walk-held-keys"')
    const ready = renderToStaticMarkup(
      <WalkthroughHUD {...BASE} focusedKind={null} ready heldKeys />,
    )
    expect(ready).toContain('data-testid="walk-held-keys"')
    expect(ready).toContain('Release the key and press it again to move')
  })

  it('says when only the ramp can be walked', () => {
    const rampOnly = renderToStaticMarkup(<WalkthroughHUD {...BASE} focusedKind={null} rampOnly />)
    expect(rampOnly).toMatch(/data-testid="walk-scope"[^>]*data-walk-scope="RAMP_ONLY"/)
    expect(rampOnly).toContain('the openings onto the levels are closed')
    const full = renderToStaticMarkup(<WalkthroughHUD {...BASE} focusedKind={null} />)
    expect(full).not.toContain('data-testid="walk-scope"')
  })
})
