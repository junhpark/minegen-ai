/**
 * Acceptance A3 — the production-support verdict as words: what stays
 * available, what is closed and why, and what can be chosen. The verdicts are
 * the backend's (`GET /mining/production-support`); the fixtures below are its
 * answer for the registry of this version.
 */
import { describe, expect, it } from 'vitest'
import type { ProductionSupport, ProductionSupportTable } from '@/types/scene'
import {
  dependentStageNotice,
  orebodyScopeNotice,
  productionSupportChoice,
  productionSupportNotice,
  wordedText,
  type Worded,
} from './productionSupport'

const METHODS: [string, string, boolean][] = [
  ['LONGHOLE_OPEN_STOPING', 'Longhole Open Stoping', true],
  ['CUT_AND_FILL', 'Cut & Fill', true],
  ['ROOM_AND_PILLAR', 'Room & Pillar', true],
  ['SUBLEVEL_CAVING', 'Sublevel Caving', false],
  ['SHRINKAGE_STOPING', 'Shrinkage Stoping', false],
]

function verdict(orebodyType: string, method: string): ProductionSupport {
  const [, methodName, implemented] = METHODS.find((m) => m[0] === method)!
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
    methodName,
    supportedOrebodyTypes: implemented ? ['TABULAR'] : [],
    blockedStages: supported ? [] : ['PRODUCTION', 'SCHEDULE'],
    message: supported ? '' : 'the backend sentence',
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
  rows: ['TABULAR', 'ELLIPSOID', 'PIPE', 'LENS', 'WARPED_VEIN'].flatMap((kind) =>
    METHODS.map(([method]) => verdict(kind, method)),
  ),
}

/** the sentence as an English reader gets it */
const english = (text: string, vars?: Record<string, string>) =>
  text.replace(/\{(\w+)\}/g, (m, k: string) => vars?.[k] ?? m)
const complete = (w: Worded | null) => (w === null ? null : wordedText(w, english))

describe('the production controls', () => {
  it('say nothing for a supported combination or without a verdict', () => {
    expect(productionSupportNotice(verdict('TABULAR', 'CUT_AND_FILL'))).toBeNull()
    expect(productionSupportNotice(undefined)).toBeNull()
    expect(dependentStageNotice(verdict('TABULAR', 'CUT_AND_FILL'), 'SCHEDULE')).toBeNull()
    expect(productionSupportChoice(verdict('TABULAR', 'CUT_AND_FILL'), TABLE, (p) => p)).toBeNull()
  })

  it('say what the orebody supports and where the method generates production', () => {
    expect(complete(productionSupportNotice(verdict('WARPED_VEIN', 'CUT_AND_FILL')))).toBe(
      'This orebody (WARPED_VEIN) supports the layout and the level design. Cut & Fill production geometry can be generated for TABULAR orebodies only.',
    )
    expect(complete(productionSupportNotice(verdict('ELLIPSOID', 'ROOM_AND_PILLAR')))).toBe(
      'This orebody (ELLIPSOID) supports the layout and the level design. Room & Pillar production geometry can be generated for TABULAR orebodies only.',
    )
  })

  it('keep the reserved-method sentence for a method that is not implemented', () => {
    expect(complete(productionSupportNotice(verdict('TABULAR', 'SUBLEVEL_CAVING')))).toBe(
      'Sublevel Caving production is not implemented in this version: no production geometry is generated and nothing is substituted from another method.',
    )
  })

  it('tell the schedule why it has nothing to schedule — only when the verdict closes it', () => {
    const closed = verdict('WARPED_VEIN', 'CUT_AND_FILL')
    expect(complete(dependentStageNotice(closed, 'SCHEDULE'))).toBe(
      'The schedule is built from the production plan, and Cut & Fill has none for this orebody (WARPED_VEIN).',
    )
    expect(dependentStageNotice(closed, 'NETWORK')).toBeNull()
    expect(
      dependentStageNotice({ ...closed, blockedStages: ['PRODUCTION'] }, 'SCHEDULE'),
    ).toBeNull()
  })

  it('offer the presets whose orebody the method does generate production for', () => {
    const label = (p: string) =>
      ({ BASELINE: 'Baseline', RANDOM_TABULAR: 'Random tabular' })[p] ?? p
    expect(
      complete(productionSupportChoice(verdict('WARPED_VEIN', 'CUT_AND_FILL'), TABLE, label)),
    ).toBe(
      'To plan production, create a mine from a preset with such an orebody: Baseline, Random tabular.',
    )
    // not before the table is there, and not for a reserved method
    expect(productionSupportChoice(verdict('WARPED_VEIN', 'CUT_AND_FILL'), null, label)).toBeNull()
    expect(productionSupportChoice(verdict('TABULAR', 'SUBLEVEL_CAVING'), TABLE, label)).toBeNull()
  })
})

describe('choosing a preset', () => {
  it('says nothing for an orebody every implemented method supports', () => {
    expect(orebodyScopeNotice(TABLE, 'TABULAR')).toBeNull()
    expect(orebodyScopeNotice(null, 'WARPED_VEIN')).toBeNull()
    expect(orebodyScopeNotice(TABLE, null)).toBeNull()
  })

  it('says what a non-tabular mine will be able to do, before it exists', () => {
    expect(complete(orebodyScopeNotice(TABLE, 'WARPED_VEIN'))).toBe(
      'An orebody of this type (WARPED_VEIN) supports the layout, the level design, the network and the excavation. Production and the schedule are not available for it: every mining method of this version generates production geometry for TABULAR orebodies only.',
    )
    expect(complete(orebodyScopeNotice(TABLE, 'ELLIPSOID'))).toContain(
      'An orebody of this type (ELLIPSOID)',
    )
  })

  it('names the methods when only some of them generate production for the orebody', () => {
    const some: ProductionSupportTable = {
      ...TABLE,
      rows: TABLE.rows.map((r) =>
        r.orebodyType === 'ELLIPSOID' && r.method === 'LONGHOLE_OPEN_STOPING'
          ? { ...r, supported: true, code: 'SUPPORTED', blockedStages: [] }
          : r,
      ),
    }
    expect(complete(orebodyScopeNotice(some, 'ELLIPSOID'))).toBe(
      'An orebody of this type (ELLIPSOID) supports the layout, the level design, the network and the excavation. Production and the schedule are available with these mining methods only: Longhole Open Stoping.',
    )
  })
})

describe("the sentence in the reader's language", () => {
  it('translates the sentence and each of its values', () => {
    const korean: Record<string, string> = {
      'This orebody ({orebody}) supports the layout and the level design. {method} production geometry can be generated for {supported} orebodies only.':
        '현재 이 광체({orebody})는 배치와 레벨 설계를 지원합니다. {method}의 생산 형상은 {supported} 광체에서만 생성할 수 있습니다.',
      WARPED_VEIN: '굴곡 맥상',
      'Cut & Fill': '충전 채광법',
      TABULAR: '판상',
    }
    const translate = (text: string, vars?: Record<string, string>) =>
      (korean[text] ?? text).replace(/\{(\w+)\}/g, (m, k: string) => vars?.[k] ?? m)
    expect(
      wordedText(productionSupportNotice(verdict('WARPED_VEIN', 'CUT_AND_FILL'))!, translate),
    ).toBe(
      '현재 이 광체(굴곡 맥상)는 배치와 레벨 설계를 지원합니다. 충전 채광법의 생산 형상은 판상 광체에서만 생성할 수 있습니다.',
    )
  })
})
