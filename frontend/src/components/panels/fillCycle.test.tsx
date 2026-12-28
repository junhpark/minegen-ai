/**
 * E1 (rule 232) — the Cut & Fill fill cycle in the method card: the per-cut
 * cycle stays the default and is the ABSENCE of `fillCycle`; the per-panel
 * and-lift cycle is an explicit choice whose two numbers are user input only
 * (never a frontend default), and an incomplete input cannot be applied.
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import { useLocaleStore } from '@/i18n/locale'
import { translate } from '@/i18n/t'
import type { CutFillParameters, MiningConfig } from '@/types/api'
import type { MiningMethodSummary } from '@/types/scene'
import {
  FILL_CYCLE_LABEL,
  fillCycleDraftProblem,
  fillCycleModeOf,
  miningDraftIsDirty,
  persistedMining,
  withFillCycleMode,
  withFillCycleValue,
} from './miningDraft'
import { CUT_FILL_DEFAULTS, LONGHOLE } from './miningMethod.fixture'
import { MiningMethodCard } from './MiningMethodCard'

const V1: CutFillParameters = { ...CUT_FILL_DEFAULTS }
const FILL = { mode: 'PANEL_LIFT_V2', preparationDaysPerCycle: 5, maxCycleStrikeM: 50 } as const
const V2: CutFillParameters = { ...CUT_FILL_DEFAULTS, fillCycle: FILL }

function summaryOf(mp: CutFillParameters): MiningMethodSummary {
  return {
    ...LONGHOLE,
    method: 'CUT_AND_FILL',
    displayName: 'Cut & Fill',
    productionKind: 'CUT_FILL',
    methodParameters: mp,
  }
}

function card(mp: CutFillParameters): string {
  return renderToStaticMarkup(
    <MiningMethodCard
      summary={summaryOf(mp)}
      identity="cf:1"
      pending={false}
      enabled
      onApply={() => undefined}
    />,
  )
}

afterEach(() => useLocaleStore.getState().setLocale('en'))

describe('fill cycle of the draft (pure helpers)', () => {
  it('absence is the per-cut cycle; the registry default carries no fill cycle', () => {
    expect(fillCycleModeOf(V1)).toBe('PER_CUT_V1')
    expect('fillCycle' in CUT_FILL_DEFAULTS).toBe(false)
    expect(fillCycleModeOf(V2)).toBe('PANEL_LIFT_V2')
  })

  it('a first PANEL_LIFT_V2 selection leaves BOTH numbers unset — no frontend default', () => {
    const picked = withFillCycleMode(V1, 'PANEL_LIFT_V2')
    expect(picked.fillCycle?.mode).toBe('PANEL_LIFT_V2')
    expect(Number.isNaN(picked.fillCycle?.preparationDaysPerCycle)).toBe(true)
    expect(Number.isNaN(picked.fillCycle?.maxCycleStrikeM)).toBe(true)
    // `fillCycle` is the LAST key, as the backend serializes it
    expect(Object.keys(picked).at(-1)).toBe('fillCycle')
    const draft: MiningConfig = { ...persistedMining(summaryOf(V1)), methodParameters: picked }
    expect(fillCycleDraftProblem(draft)).toBe(
      'Enter the preparation time per cycle (days, greater than 0).',
    )
    const prep = withFillCycleValue(picked, 'preparationDaysPerCycle', 5)
    expect(fillCycleDraftProblem({ ...draft, methodParameters: prep })).toBe(
      'Enter the strike length limit of a cycle (m, greater than 0).',
    )
    const both = withFillCycleValue(prep, 'maxCycleStrikeM', 50)
    expect(fillCycleDraftProblem({ ...draft, methodParameters: both })).toBeNull()
    expect(both).toEqual(V2)
  })

  it.each([0, -1, Number.NaN, Number.POSITIVE_INFINITY])(
    'refuses %s for either number (nothing is clamped or corrected)',
    (bad) => {
      const base = persistedMining(summaryOf(V2))
      for (const key of ['preparationDaysPerCycle', 'maxCycleStrikeM'] as const) {
        const mp = withFillCycleValue(V2, key, bad)
        expect(fillCycleDraftProblem({ ...base, methodParameters: mp })).not.toBeNull()
        // the value is kept exactly as typed
        expect(Object.is(mp.fillCycle?.[key], bad)).toBe(true)
      }
    },
  )

  it('switching back to the per-cut cycle REMOVES the key and restores the persisted draft', () => {
    const persisted = persistedMining(summaryOf(V1))
    const picked = withFillCycleMode(V1, 'PANEL_LIFT_V2')
    expect(miningDraftIsDirty({ ...persisted, methodParameters: picked }, persisted)).toBe(true)
    const back = withFillCycleMode(picked, 'PER_CUT_V1')
    expect('fillCycle' in back).toBe(false)
    expect(back).toEqual(V1)
    expect(miningDraftIsDirty({ ...persisted, methodParameters: back }, persisted)).toBe(false)
  })

  it('re-selecting PANEL_LIFT_V2 keeps the values already in the draft', () => {
    expect(withFillCycleMode(V2, 'PANEL_LIFT_V2')).toEqual(V2)
    const persisted = persistedMining(summaryOf(V2))
    expect(miningDraftIsDirty({ ...persisted, methodParameters: V2 }, persisted)).toBe(false)
    // V2 → V1 is a real change of a V2 scenario
    expect(
      miningDraftIsDirty(
        { ...persisted, methodParameters: withFillCycleMode(V2, 'PER_CUT_V1') },
        persisted,
      ),
    ).toBe(true)
  })

  it('a method without Cut & Fill parameters has no fill-cycle problem', () => {
    expect(fillCycleDraftProblem(persistedMining(LONGHOLE))).toBeNull()
  })
})

describe('MiningMethodCard — fill cycle', () => {
  it('offers both cycles; the per-cut cycle shows no V2 field and no V2 caveat', () => {
    const html = card(V1)
    expect(html).toContain('data-testid="fill-cycle-select"')
    expect(html).toContain(`<option value="PER_CUT_V1" selected="">${FILL_CYCLE_LABEL.PER_CUT_V1}`)
    expect(html).toContain(`<option value="PANEL_LIFT_V2">${FILL_CYCLE_LABEL.PANEL_LIFT_V2}`)
    expect(html).not.toContain('fill-cycle-preparationDaysPerCycle')
    expect(html).not.toContain('fill-cycle-maxCycleStrikeM')
    expect(html).not.toContain('data-testid="fill-cycle-caveats"')
    expect(html).toContain('data-testid="fill-cycle-note"')
    expect(html).toContain('every cut is prepared, filled and cured on its own')
    // the persisted readout names the cycle too
    expect(html).toContain('Fill per cut (existing)')
  })

  it('PANEL_LIFT_V2 shows its two fields, scope and caveats, and the persisted values', () => {
    const html = card(V2)
    expect(html).toContain('<option value="PANEL_LIFT_V2" selected="">')
    const prep = html.slice(html.indexOf('data-testid="fill-cycle-preparationDaysPerCycle"'))
    expect(prep.slice(0, 300)).toContain('value="5"')
    const limit = html.slice(html.indexOf('data-testid="fill-cycle-maxCycleStrikeM"'))
    expect(limit.slice(0, 300)).toContain('value="50"')
    expect(html).toContain('data-testid="fill-cycle-caveats"')
    expect(html).not.toContain('data-testid="fill-cycle-note"')
    expect(html).not.toContain('data-testid="fill-cycle-problem"')
    for (const text of [
      'Research scenario',
      'one lift of one panel is one fill cycle',
      'the per-cut stope preparation of the schedule is not used in this mode',
      'not an unsupported span or a stability criterion',
      'nothing is split or raised',
      'Not modelled',
    ]) {
      expect(html, text).toContain(text)
    }
    expect(html).toContain('5 days')
    expect(html).toContain('50 m')
    // an unchanged V2 scenario is not dirty
    const button = html.slice(html.indexOf('Apply method') - 400, html.indexOf('Apply method'))
    expect(button).toContain('disabled=""')
  })

  it('the Korean UI uses the reviewed option labels', () => {
    expect(translate(FILL_CYCLE_LABEL.PER_CUT_V1, 'ko')).toBe('구간별 충전(기존)')
    expect(translate(FILL_CYCLE_LABEL.PANEL_LIFT_V2, 'ko')).toBe('패널·리프트별 충전(연구용)')
    useLocaleStore.getState().setLocale('ko')
    const html = card(V2)
    expect(html).toContain('충전 주기')
    expect(html).toContain('패널·리프트별 충전(연구용)')
    expect(html).toContain('구간별 충전(기존)')
    expect(html).toContain('주기당 준비 (일)')
    expect(html).toContain('주기 주향 길이 상한 (m)')
    expect(html).toContain('무지보 허용 경간이나 안정성 판정값이 아닙니다')
    expect(html).toContain('연구용 시나리오')
    // the test ids are locale-independent
    expect(html).toContain('data-testid="fill-cycle-select"')
  })
})
