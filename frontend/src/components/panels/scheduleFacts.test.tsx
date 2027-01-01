/**
 * Acceptance B1 + B2 — what the Schedule tab and the Overview show of the
 * stored schedule, and the fill-cycle comparison. Presentation only: every
 * figure on screen is a value of the backend payload.
 */
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import { useLocaleStore } from '@/i18n/locale'
import {
  FillCycleComparisonBody,
  type FillCycleComparisonBodyProps,
} from './FillCycleComparisonBody'
import { parseCompareDraft, type FillCycleCompareDraft } from '@/stores/fillCycleCompare'
import { ScheduleFactsView, ScheduleMilestonesView } from './ScheduleFactsView'
import { chainRows, milestoneRows, overlapSentence } from './scheduleFactsText'
import {
  LONGHOLE_FACTS,
  V1_CHOICE,
  V2_CHOICE,
  comparison,
  factsOf,
  factsPayload,
  sideOf,
} from './scheduleFacts.fixture'

afterEach(() => useLocaleStore.getState().setLocale('en'))

const text = (html: string) => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ')

describe('milestones — development is not the mine life', () => {
  it('names every milestone apart, and says that development and production overlap', () => {
    const facts = factsOf('PER_CUT_V1')
    const rows = Object.fromEntries(milestoneRows(facts.milestones).map((r) => [r.label, r.value]))
    expect(rows).toEqual({
      'First production (first stoping starts)': '400 d',
      'Last development task complete': '1,000 d',
      'Last stoping complete': '2,960 d',
      'Last mucking complete': '2,970 d',
      'Last backfill placed': '2,993 d',
      'Last backfill cured': '3,000 d',
      'Schedule end': '3,000 d · 8.2 yr (3,000 d)',
    })
    expect(overlapSentence(facts.milestones)).toBe(
      'Development and production overlap: production starts on day 400 while development continues until day 1,000. Neither is the length of the schedule.',
    )
  })

  it('a milestone the schedule does not have is "Not applicable", never day 0', () => {
    const rows = Object.fromEntries(
      milestoneRows(LONGHOLE_FACTS.milestones).map((r) => [r.label, r.value]),
    )
    expect(rows['Last backfill placed']).toBe('Not applicable')
    expect(rows['Last backfill cured']).toBe('Not applicable')
    expect(rows['Last mucking complete']).toBe('820 d')
    // development complete BEFORE production starts is said as that
    expect(overlapSentence(LONGHOLE_FACTS.milestones)).toContain(
      'Development is complete on day 250, before production starts on day 300.',
    )
    expect(overlapSentence({ ...LONGHOLE_FACTS.milestones, firstProductionDay: null })).toBeNull()
  })

  it('the Overview shows the milestones and, for Cut & Fill, the cycles behind the end day', () => {
    const html = renderToStaticMarkup(
      <ScheduleMilestonesView payload={factsPayload()} error={null} loading={false} />,
    )
    expect(html).toContain('data-testid="overview-milestones"')
    expect(text(html)).toContain('Last development task complete 1,000 d')
    expect(text(html)).toContain(
      'Fill per cut (existing): 40 fill cycles over 40 cuts. The chain that ends the schedule carries 600 d of preparation and 1,400 d of cure.',
    )
    const longhole = renderToStaticMarkup(
      <ScheduleMilestonesView
        payload={factsPayload({ facts: LONGHOLE_FACTS })}
        error={null}
        loading={false}
      />,
    )
    expect(longhole).not.toContain('overview-fill-cycles')
  })
})

describe('the chain that ends the schedule', () => {
  it('lists the task types it passes through, longest first, and the others apart', () => {
    const { on, off } = chainRows(factsOf('PER_CUT_V1').criticalPath)
    expect(on.map(([kind]) => kind)).toEqual([
      'CURE_BACKFILL',
      'STOPE_PREPARATION',
      'DEVELOP_RAMP',
      'BACKFILL',
      'MUCKING',
      'STOPING',
    ])
    expect(off).toEqual(['DEVELOP_CROSSCUT'])
  })

  it('says what the end day is the sum of, and whether the chain is the only one', () => {
    const html = renderToStaticMarkup(
      <ScheduleFactsView payload={factsPayload()} error={null} loading={false} />,
    )
    const shown = text(html)
    expect(shown).toContain(
      'The end day is the sum of one chain of 105 tasks, each starting when the one before it ends: 3,000 d of tasks + 0 d of waiting = 3,000 d.',
    )
    expect(shown).toContain('Cure 1,400')
    expect(shown).toContain('Preparation 600')
    expect(shown).toContain('Not on this chain: Crosscut.')
    expect(shown).toContain('this is the one longest chain')
    expect(shown).toContain('the sum of all task durations is not a mine life')
    expect(html).toContain('data-ties="0"')
    expect(html).not.toContain('Waiting after a predecessor ended')

    const tied = factsOf('PER_CUT_V1')
    tied.criticalPath = { ...tied.criticalPath, tiedChoices: 3, gapDays: 12, taskDays: 2988 }
    const other = text(
      renderToStaticMarkup(
        <ScheduleFactsView payload={factsPayload({ facts: tied })} error={null} loading={false} />,
      ),
    )
    expect(other).toContain(
      'At 3 steps another task ended on the same day: other chains of the same length exist, so this chain is not the only one that ends the schedule.',
    )
    expect(other).toContain('Waiting after a predecessor ended 12')
    expect(other).toContain('2,988 d of tasks + 12 d of waiting = 3,000 d')
  })

  it('a chain that does not add up is said to be wrong, not shown as an answer', () => {
    const broken = factsOf('PER_CUT_V1')
    broken.criticalPath = { ...broken.criticalPath, reconciles: false }
    const html = renderToStaticMarkup(
      <ScheduleFactsView payload={factsPayload({ facts: broken })} error={null} loading={false} />,
    )
    expect(html).toContain('The chain does not add up to the length of the schedule.')
  })
})

describe('fill cycles and panels at the same time', () => {
  it('shows the counts, the durations the tasks carry and occupied beside stoped', () => {
    const html = renderToStaticMarkup(
      <ScheduleFactsView payload={factsPayload()} error={null} loading={false} />,
    )
    const shown = text(html)
    expect(html).toContain('data-mode="PER_CUT_V1"')
    expect(shown).toContain('Fill cycles (one preparation and one cure each) 40')
    expect(shown).toContain('of which cemented sill mats 8')
    expect(shown).toContain('Preparation per cycle 40 × 15 d')
    expect(shown).toContain('Cure per cycle 32 × 7 d')
    expect(shown).toContain('Cure of a cemented sill mat 8 × 28 d')
    expect(shown).toContain('Concurrent panels allowed (declared) 2')
    expect(shown).toContain('Most panels occupied at once 2 (first on day 410)')
    expect(shown).toContain('Most panels being stoped at once 2 (first on day 425)')
    expect(shown).toContain('Panel-days occupied 5,200')
    expect(shown).toContain('Panel-days being stoped 640')
    // what is counted, and that a sequencing rule is not a crew count
    expect(shown).toContain('(Preparation, Stoping, Mucking, Backfill, Cure)')
    expect(shown).toContain('not a count of crews or equipment')
    // the per-cut cycle declares no strike limit
    expect(shown).not.toContain('Cycle strike length limit (declared)')
  })

  it('the per-panel-and-lift cycle shows its declared numbers; Longhole has no fill cycles', () => {
    const v2 = text(
      renderToStaticMarkup(
        <ScheduleFactsView
          payload={factsPayload({ facts: factsOf('PANEL_LIFT_V2') })}
          error={null}
          loading={false}
        />,
      ),
    )
    expect(v2).toContain('Cycle strike length limit (declared) 60 m')
    expect(v2).toContain('Preparation per cycle 10 × 5 d')
    const longhole = renderToStaticMarkup(
      <ScheduleFactsView
        payload={factsPayload({ facts: LONGHOLE_FACTS })}
        error={null}
        loading={false}
      />,
    )
    expect(longhole).not.toContain('schedule-fill-cycles')
    expect(longhole).toContain('schedule-critical-path')
  })

  it('a missing schedule, a refusal and a read in flight each say what they are', () => {
    const missing = renderToStaticMarkup(
      <ScheduleFactsView
        payload={factsPayload({
          availability: 'NOT_AVAILABLE',
          reason: 'SOURCE_NOT_AVAILABLE: requires schedule',
          facts: null,
        })}
        error={null}
        loading={false}
      />,
    )
    expect(missing).toContain('SOURCE_NOT_AVAILABLE: requires schedule')
    expect(missing).not.toContain('schedule-milestones')
    const refused = renderToStaticMarkup(
      <ScheduleFactsView payload={null} error="ARTIFACT_MALFORMED: …" loading={false} />,
    )
    expect(refused).toContain('role="alert"')
    const reading = renderToStaticMarkup(<ScheduleFactsView payload={null} error={null} loading />)
    expect(reading).toContain('Reading the schedule…')
  })

  it('is written in Korean under the Korean locale', () => {
    useLocaleStore.getState().setLocale('ko')
    const shown = text(
      renderToStaticMarkup(
        <ScheduleFactsView payload={factsPayload()} error={null} loading={false} />,
      ),
    )
    expect(shown).toContain('마지막 굴진 작업 완료')
    expect(shown).toContain('종료일을 결정한 경로')
    expect(shown).toContain('동시에 점유된 패널 최대 수')
    expect(shown).toContain('(준비, 채광, 적재, 충전, 양생)')
  })
})

// --------------------------------------------------------------------------- //
// B2 — the comparison
// --------------------------------------------------------------------------- //
const TYPED: FillCycleCompareDraft = {
  mode: 'PANEL_LIFT_V2',
  preparationDaysPerCycle: '5',
  maxCycleStrikeM: '60',
}

function body(over: Partial<FillCycleComparisonBodyProps> = {}): string {
  const draft = over.draft ?? TYPED
  const stored = over.stored ?? V1_CHOICE
  return renderToStaticMarkup(
    <FillCycleComparisonBody
      stored={stored}
      draft={draft}
      parsed={parseCompareDraft(draft, stored)}
      pending={false}
      result={null}
      resultChoice={null}
      freshness="NONE"
      error={null}
      handoffBlock="NO_RESULT"
      ready
      onMode={() => undefined}
      onNumber={() => undefined}
      onRun={() => undefined}
      onCancel={() => undefined}
      onHandoff={() => undefined}
      {...over}
    />,
  )
}

const button = (html: string, label: string): string => {
  const match = new RegExp(`<button[^>]*>${label}</button>`).exec(html)
  if (!match) throw new Error(`no button ${label}`)
  return match[0]
}

/** the button carries the `disabled` attribute (its class names do not count) */
const disabled = (html: string, label: string): boolean => / disabled=""/.test(button(html, label))

describe('the fill-cycle comparison — inputs', () => {
  it('starts empty: nothing is pre-filled and nothing can be compared yet', () => {
    const html = body({
      draft: { mode: 'PANEL_LIFT_V2', preparationDaysPerCycle: '', maxCycleStrikeM: '' },
    })
    expect(html).toMatch(/data-testid="fill-compare-preparationDaysPerCycle"[^>]*value=""/)
    expect(html).toMatch(/data-testid="fill-compare-maxCycleStrikeM"[^>]*value=""/)
    expect(disabled(html, 'Compare fill cycles')).toBe(true)
    expect(html).toContain('no value is assumed or pre-filled')
    expect(html).not.toContain('role="alert"') // an empty field is not an error yet
    expect(html).toContain('No comparison has been run.')
    expect(text(html)).toContain('Stored fill cycle: Fill per cut (existing)')
  })

  it('a mine stored per cut is compared with the per-panel-and-lift cycle only', () => {
    const html = body()
    expect(html).not.toContain('<option value="PER_CUT_V1"')
    expect(html).toContain('<option value="PANEL_LIFT_V2"')
    expect(disabled(html, 'Compare fill cycles')).toBe(false)
  })

  it('a mine stored per panel and lift is compared both ways', () => {
    const back = body({
      stored: V2_CHOICE,
      draft: { mode: 'PER_CUT_V1', preparationDaysPerCycle: '', maxCycleStrikeM: '' },
    })
    expect(back).toContain('<option value="PER_CUT_V1"')
    expect(back).toContain('with other numbers')
    expect(back).not.toContain('fill-compare-preparationDaysPerCycle')
    expect(back).toContain('The per-cut cycle has no number of its own.')
    expect(disabled(back, 'Compare fill cycles')).toBe(false)
    expect(text(back)).toContain(
      'Stored fill cycle: Fill per panel and lift (research) — preparation 5 d per cycle, cycle strike limit 60 m (declared)',
    )
    // the stored numbers typed again are not a comparison
    const same = body({ stored: V2_CHOICE, draft: TYPED })
    expect(same).toContain('This is the fill cycle the mine is stored with')
    expect(disabled(same, 'Compare fill cycles')).toBe(true)
  })

  it('says what is wrong with a number and does not compare with it', () => {
    const html = body({ draft: { ...TYPED, maxCycleStrikeM: '-60' } })
    expect(html).toContain('Enter a plain number (digits, one decimal point).')
    expect(html).toMatch(/data-testid="fill-compare-maxCycleStrikeM"[^>]*aria-invalid="true"/)
    expect(disabled(html, 'Compare fill cycles')).toBe(true)
    expect(body({ draft: { ...TYPED, preparationDaysPerCycle: '0' } })).toContain(
      'Enter a value greater than 0.',
    )
  })

  it('while it runs: no second run, and it can be cancelled', () => {
    const html = body({ pending: true })
    expect(disabled(html, 'Comparing…')).toBe(true)
    expect(disabled(html, 'Cancel')).toBe(false)
    expect(html).toContain('The stored mine is not touched.')
    expect(html).toMatch(/data-testid="fill-compare-mode"[^>]*disabled/)
    expect(body()).not.toContain('>Cancel<')
    // the schedule on screen has not been read yet: nothing to compare with
    expect(disabled(body({ ready: false }), 'Compare fill cycles')).toBe(true)
  })
})

describe('the fill-cycle comparison — result', () => {
  const compared = (over: Partial<FillCycleComparisonBodyProps> = {}) =>
    body({
      result: comparison(),
      resultChoice: V2_CHOICE,
      freshness: 'CURRENT',
      handoffBlock: null,
      ...over,
    })
  const row = (html: string, key: string): string => {
    const match = new RegExp(`<tr[^>]*data-row="${key}"[^>]*>(.*?)</tr>`).exec(html)
    if (!match) throw new Error(`no row ${key}`)
    return text(match[1] ?? '').trim()
  }

  it('puts both sides and the backend differences side by side', () => {
    const html = compared()
    expect(html).toContain('data-outcome="COMPARED"')
    expect(row(html, 'fill-cycles')).toBe('Fill cycles 40 10 −30')
    expect(row(html, 'first-production')).toBe('First production day 400 d 400 d 0 d')
    expect(row(html, 'last-development')).toBe('Last development day 1,000 d 1,000 d 0 d')
    expect(row(html, 'end')).toBe('Schedule end day 3,000 d 1,400 d −1,600 d')
    expect(row(html, 'preparation')).toBe(
      'Preparation days on the chain that ends the schedule 600 d 50 d −550 d',
    )
    expect(row(html, 'cure')).toBe(
      'Cure days on the chain that ends the schedule 1,400 d 350 d −1,050 d',
    )
    expect(row(html, 'tonnes')).toBe('Planned mined tonnes 64,000 t 64,000 t same cuts')
    expect(row(html, 'backfill')).toBe('Backfill placed 22,000 m³ 22,000 m³ same cuts')
    expect(row(html, 'npv')).toBe('Planning NPV USD -1,600,000 USD -1,300,000 +USD 300,000')
    expect(row(html, 'net')).toBe(
      'Undiscounted net cashflow USD -6,000,000 USD -4,400,000 +USD 1,600,000',
    )
    expect(row(html, 'fixed')).toBe(
      'Fixed operating cost USD 3,000,000 USD 1,400,000 −USD 1,600,000',
    )
    const shown = text(html)
    expect(shown).toContain(
      'The Planning NPV difference in its two parts: +USD 120,000 from the fixed operating cost of a schedule of another length, and +USD 180,000 from WHEN the same revenue and the other costs fall.',
    )
    expect(shown).toContain('A negative NPV is a result of these planning assumptions')
    expect(shown).toContain(
      'Alternative compared: Fill per panel and lift (research) — preparation 5 d per cycle, cycle strike limit 60 m (declared)',
    )
  })

  it('lists the same-mine checks, and offers the alternative to the method card', () => {
    const html = compared()
    expect(html).toContain('data-equivalent="true"')
    expect((html.match(/data-same="true"/g) ?? []).length).toBe(7)
    expect(disabled(html, 'Take the alternative to the method card')).toBe(false)
    expect(html).toContain('Comparing changed nothing.')
    expect(html).toContain('as an unapplied draft')
  })

  it('without economics the schedules are compared and no money is shown', () => {
    const bare = comparison()
    const none = {
      availability: 'NOT_CONFIGURED' as const,
      reason: 'Planning economics is not configured.',
      currencyCode: null,
      planningNpv: null,
      undiscountedNetCashflow: null,
      fixedOperatingCost: null,
      discountedFixedOperatingCost: null,
      totalCost: null,
      totalRevenue: null,
    }
    const html = compared({
      result: {
        ...bare,
        baseline: { ...bare.baseline!, economics: none },
        alternative: { ...bare.alternative!, economics: none },
      },
    })
    expect(row(html, 'end')).toBe('Schedule end day 3,000 d 1,400 d −1,600 d')
    expect(html).not.toContain('data-row="npv"')
    expect(html).not.toContain('USD')
    expect(html).toContain('No money is shown: Planning economics is not configured.')
  })

  it('an alternative that cannot be generated keeps the stored schedule and offers nothing', () => {
    const html = compared({
      result: comparison({
        alternative: {
          ...sideOf('IN_MEMORY', V2_CHOICE, null),
          status: 'FAILED',
          failureReason: 'FILL_CYCLE_STRIKE_LIMIT_EXCEEDED: 10 of 10 fill cycles exceed 1.0 m',
          facts: null,
        },
        sameMine: null,
        differences: null,
      }),
      handoffBlock: 'ALTERNATIVE_FAILED',
    })
    expect(html).toContain('data-outcome="ALTERNATIVE_FAILED"')
    expect(html).toContain('FILL_CYCLE_STRIKE_LIMIT_EXCEEDED: 10 of 10 fill cycles exceed 1.0 m')
    expect(html).toContain('The stored schedule is unchanged')
    expect(html).not.toContain('fill-compare-table')
    expect(html).not.toContain('Take the alternative to the method card')
  })

  it('withholds a comparison whose other side is not the same mine, and names what differs', () => {
    const html = compared({
      result: comparison({
        alternative: null,
        differences: null,
        sameMine: {
          ...comparison().sameMine!,
          equivalent: false,
          cutTonnes: false,
          differences: ['the tonnes or the volume of a cut'],
        },
      }),
      handoffBlock: 'NOT_THE_SAME_MINE',
    })
    expect(html).toContain('data-outcome="NOT_THE_SAME_MINE"')
    expect(html).toContain('What differs: the tonnes or the volume of a cut.')
    expect(html).toMatch(/data-check="cutTonnes" data-same="false"/)
    expect(html).not.toContain('fill-compare-table')
  })

  it('a stored mine the engine does not reproduce is not compared', () => {
    const html = compared({
      result: comparison({
        availability: 'NOT_AVAILABLE',
        reason:
          'the stored production plan and timeline are not what the stored scenario generates',
        baselineReproduced: false,
        alternative: null,
        sameMine: null,
        differences: null,
      }),
      handoffBlock: 'NOT_AVAILABLE',
    })
    expect(html).toContain('data-outcome="NOT_AVAILABLE"')
    expect(html).toContain('are not what the stored scenario generates')
  })

  it('says when the inputs were edited since, and why nothing is handed over then', () => {
    const html = compared({
      draft: { ...TYPED, maxCycleStrikeM: '70' },
      freshness: 'STALE',
      handoffBlock: 'INPUTS_EDITED',
    })
    expect(html).toContain('data-testid="fill-compare-stale"')
    expect(text(html)).toContain('It shows what was compared: Fill per panel and lift (research)')
    expect(disabled(html, 'Take the alternative to the method card')).toBe(true)
    expect(html).toContain('compare again before handing the alternative over')
  })

  it('a demo is compared and never handed over', () => {
    const html = compared({ handoffBlock: 'DEMO' })
    expect(html).toContain('data-outcome="COMPARED"')
    expect(disabled(html, 'Take the alternative to the method card')).toBe(true)
    expect(html).toContain('A demo mine is read-only')
  })

  it('is written in Korean under the Korean locale', () => {
    useLocaleStore.getState().setLocale('ko')
    const shown = text(compared())
    expect(shown).toContain('충전 주기 비교')
    expect(shown).toContain('일정 종료일')
    expect(shown).toContain('대안을 채광법 카드로 가져가기')
    expect(shown).toContain('합계가 아니라 양쪽을 항목별로 대조했습니다')
  })
})
