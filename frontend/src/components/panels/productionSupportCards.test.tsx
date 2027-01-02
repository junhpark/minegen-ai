/**
 * Acceptance A3 — the Mining controls read the backend's production-support
 * verdict: a WARPED_VEIN mine keeps its method card and everything before
 * production, and the Production and Schedule cards say — before anything is
 * asked for — that the method generates no production for this orebody.
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type {
  LevelsPayload,
  MiningMethodSummary,
  ProductionSupport,
  ProductionSupportTable,
} from '@/types/scene'
import { DesignPanelBody, type DesignPanelBodyProps } from './DesignPanel'
import { CUT_FILL_DEFAULTS, LONGHOLE, METHOD_TABLE } from './miningMethod.fixture'
import { MiningMethodCard } from './MiningMethodCard'

/** the registry's answer for one method on `orebodyType` (this version:
 * the three implemented methods generate production for TABULAR only) */
function verdict(orebodyType: string, method: string): ProductionSupport {
  const row = METHOD_TABLE.find((m) => m.method === method)!
  const implemented = row.implementationStatus === 'IMPLEMENTED'
  const supported = implemented && orebodyType === 'TABULAR'
  return {
    supported,
    code: !implemented
      ? 'UNSUPPORTED_METHOD'
      : supported
        ? 'SUPPORTED'
        : 'PRODUCTION_UNSUPPORTED_FOR_OREBODY',
    orebodyType,
    method,
    methodName: row.displayName,
    supportedOrebodyTypes: implemented ? ['TABULAR'] : [],
    blockedStages: supported ? [] : ['PRODUCTION', 'SCHEDULE'],
    message: '',
  }
}

/** a Cut & Fill scenario on an orebody of `orebodyType`, as the scene reports it */
function cutFill(orebodyType: string): MiningMethodSummary {
  return {
    ...LONGHOLE,
    method: 'CUT_AND_FILL',
    displayName: 'Cut & Fill',
    productionKind: 'CUT_FILL',
    methodParameters: CUT_FILL_DEFAULTS,
    productionSupport: verdict(orebodyType, 'CUT_AND_FILL'),
    availableMethods: METHOD_TABLE.map((m) => ({
      ...m,
      productionSupport: verdict(orebodyType, m.method),
    })),
  }
}

const TABLE: ProductionSupportTable = {
  blockedStages: ['PRODUCTION', 'SCHEDULE'],
  presetOrebodyTypes: {
    BASELINE: 'TABULAR',
    RANDOM_TABULAR: 'TABULAR',
    RANDOM_ELLIPSOID: 'ELLIPSOID',
    RANDOM_WARPED_VEIN: 'WARPED_VEIN',
  },
  rows: [],
}

function props(over: Partial<DesignPanelBodyProps> = {}): DesignPanelBodyProps {
  return {
    view: 'MINING',
    rampSource: 'LAYOUT_V2',
    candidateId: 'SPIRAL-n1-CW-e+0-g0.120',
    rampReady: true,
    levels: { status: 'SUCCESS' } as unknown as LevelsPayload,
    levelsPending: false,
    levelsEnabled: true,
    onGenerateLevels: () => undefined,
    developmentMesh: null,
    developmentMeshJob: null,
    developmentMeshBusy: false,
    developmentMeshEnabled: false,
    onGenerateDevelopmentMesh: () => undefined,
    tunnel: null,
    tunnelJob: null,
    tunnelBusy: false,
    tunnelEnabled: true,
    onGenerateTunnel: () => undefined,
    shafts: null,
    shaftSpecCount: 0,
    shaftsPending: false,
    shaftsEnabled: false,
    onGenerateShafts: () => undefined,
    shaftMesh: null,
    shaftMeshPending: false,
    shaftMeshEnabled: false,
    onGenerateShaftMesh: () => undefined,
    network: null,
    networkPending: false,
    networkEnabled: false,
    onGenerateNetwork: () => undefined,
    capabilityGraph: null,
    capabilityPending: false,
    capabilityEnabled: false,
    onGenerateCapabilityGraph: () => undefined,
    miningMethod: cutFill('WARPED_VEIN'),
    scenarioIdentity: 'scenario-a:1',
    methodPending: false,
    methodEnabled: true,
    onApplyMethod: () => undefined,
    production: null,
    productionPending: false,
    // what the container computes for a closed production
    productionEnabled: false,
    onGenerateProduction: () => undefined,
    timeline: null,
    timelinePending: false,
    timelineEnabled: false,
    onGenerateTimeline: () => undefined,
    developError: null,
    networkError: null,
    miningError: null,
    ...over,
  }
}

const render = (over: Partial<DesignPanelBodyProps> = {}) =>
  renderToStaticMarkup(<DesignPanelBody {...props(over)} />)

describe('a mine whose method generates no production for its orebody', () => {
  it('says so on the Production card, with the reason, before anything is asked for', () => {
    const html = render()
    expect(html).toMatch(
      /data-testid="production-support-notice"[^>]*data-code="PRODUCTION_UNSUPPORTED_FOR_OREBODY"/,
    )
    expect(html).toContain(
      'This orebody (WARPED_VEIN) supports the layout and the level design. Cut &amp; Fill production geometry can be generated for TABULAR orebodies only.',
    )
    // the action cannot be taken, and is named for what it is — not "Not implemented"
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Not available for this orebody<\/button>/)
    expect(html).not.toMatch(/<button[^>]*>Not implemented<\/button>/)
    // the notice forecasts no phase and says nothing about the legacy layout
    const notice = /data-testid="production-support-notice"[^>]*>([^<]*)</.exec(html)?.[1] ?? ''
    expect(notice.length).toBeGreaterThan(40)
    expect(notice).not.toMatch(/Phase \d|legacy/i)
  })

  it('offers the presets production can be planned with once the table is there', () => {
    expect(render()).not.toContain('To plan production')
    const html = render({ productionSupportTable: TABLE })
    expect(html).toContain(
      'To plan production, create a mine from a preset with such an orebody: Baseline (fixed reference mine), Randomized · tabular orebody.',
    )
  })

  it('tells the Schedule card why there is nothing to schedule', () => {
    const html = render()
    expect(html).toContain('data-testid="schedule-support-notice"')
    expect(html).toContain(
      'The schedule is built from the production plan, and Cut &amp; Fill has none for this orebody (WARPED_VEIN).',
    )
  })

  it('keeps the method card whole: the method can still be chosen and applied', () => {
    const html = render()
    expect(html).toContain('data-testid="mining-method-select"')
    expect(html).not.toMatch(/<select[^>]*data-testid="mining-method-select"[^>]*disabled=""/)
    // the selected (stored) method is closed for this orebody: said in the card too
    expect(html).toMatch(
      /data-testid="method-production-support"[^>]*data-code="PRODUCTION_UNSUPPORTED_FOR_OREBODY"/,
    )
  })
})

describe('a tabular mine', () => {
  it('shows no support notice anywhere and its own production action', () => {
    const html = render({ miningMethod: cutFill('TABULAR'), productionEnabled: true })
    expect(html).not.toContain('production-support-notice')
    expect(html).not.toContain('schedule-support-notice')
    expect(html).not.toContain('method-production-support')
    expect(html).not.toContain('Not available for this orebody')
  })

  it('a scene without the verdict (an older answer) reads as before', () => {
    const html = render({ miningMethod: { ...LONGHOLE }, productionEnabled: true })
    expect(html).not.toContain('production-support-notice')
    expect(html).not.toContain('Not available for this orebody')
  })
})

describe('a reserved method keeps its own sentence', () => {
  it('is "not implemented", never "not available for this orebody"', () => {
    const reserved: MiningMethodSummary = {
      ...cutFill('TABULAR'),
      method: 'SUBLEVEL_CAVING',
      displayName: 'Sublevel Caving',
      implementationStatus: 'UNSUPPORTED_METHOD',
      productionKind: null,
      methodParameters: null,
      productionSupport: verdict('TABULAR', 'SUBLEVEL_CAVING'),
    }
    const html = render({ miningMethod: reserved })
    expect(html).toContain(
      'Sublevel Caving production is not implemented in this version: no production geometry is generated and nothing is substituted from another method.',
    )
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Not implemented<\/button>/)
    expect(html).not.toContain('Not available for this orebody')
  })
})

describe('the method card alone', () => {
  it('says nothing for a method the orebody supports', () => {
    const html = renderToStaticMarkup(
      <MiningMethodCard
        summary={cutFill('TABULAR')}
        identity="a:1"
        pending={false}
        enabled
        onApply={() => undefined}
      />,
    )
    expect(html).not.toContain('method-production-support')
  })
})
