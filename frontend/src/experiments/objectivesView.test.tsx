/**
 * Phase 24E (rule 239) — what the objectives view SHOWS, rendered from what
 * the backend answered (`objectives.fixture.json`: made and held by the
 * backend, never edited by hand). Pure bodies rendered to markup.
 *
 * A state is a word and a shape, not a colour alone; a case left out by a
 * condition is told apart from a case without data; with fewer than two
 * comparable cases nothing is judged; every case that dominates a row can be
 * found whatever the table lists; the numbers of a pair are shown as they
 * are stored; and while the form is not the question that was asked, that is
 * said and the analysis cannot be saved.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import { KO } from '@/i18n/ko'
import { useLocaleStore } from '@/i18n/locale'
import type { ExperimentView, ObjectivesView, RunView } from '@/types/experiments'
import { INITIAL_COMPARE } from './compareState'
import { ExperimentDetailBody, type DetailProps } from './ExperimentDetail'
import {
  DIRECTION_LABEL,
  formOf,
  INITIAL_OBJECTIVES,
  MARK_LABEL,
  NO_ECONOMICS_NOTE,
  NO_ECONOMICS_REFUSAL,
  OBJECTIVE_LABEL,
  objectivesRefusalText,
  UNSUPPORTED_LABEL,
  type ObjectivesState,
} from './objectives'
import { ObjectivesBody, type ObjectivesProps } from './ObjectivesView'

type Answers = Record<string, ObjectivesView>
interface Fixture {
  c1Like: Answers
  hundred: Answers
  costs: Answers
  rates: Answers
  damaged: Answers
  cancelled: Answers
  design: Answers
  noAssumptions: Answers
}
const fixture = JSON.parse(
  readFileSync(join(__dirname, 'objectives.fixture.json'), 'utf8'),
) as Fixture
const runs = JSON.parse(readFileSync(join(__dirname, 'experiments.fixture.json'), 'utf8')) as {
  whatIf: { experiment: ExperimentView; run: RunView }
}
const every: [string, ObjectivesView][] = Object.entries(fixture)
  .filter(([name]) => name !== 'note')
  .flatMap(([name, answers]) =>
    Object.entries(answers as Answers).map(
      ([question, view]) => [`${name}.${question}`, view] as [string, ObjectivesView],
    ),
  )
const c1 = fixture.c1Like.earlyValue as ObjectivesView
const noop = () => undefined

afterEach(() => useLocaleStore.getState().setLocale('en'))

/** the question an answer says it answers, as the form that asked it */
function stateFor(view: ObjectivesView, patch: Partial<ObjectivesState> = {}): ObjectivesState {
  const text = (bound: { value: number } | null): string | null =>
    bound === null ? null : String(bound.value)
  const applied = {
    x: view.x.key,
    y: view.y.key,
    minPlanningNpv: text(view.constraints.minPlanningNpv),
    maxFirstProductionDay: text(view.constraints.maxFirstProductionDay),
  }
  return { ...INITIAL_OBJECTIVES, open: true, applied, form: formOf(applied), ...patch }
}

function props(
  view: ObjectivesView | null,
  patch: Partial<ObjectivesProps> = {},
  state: Partial<ObjectivesState> = {},
): ObjectivesProps {
  return {
    experimentId: view?.source.experimentId ?? 'e1',
    runId: view?.source.runId ?? 'r1',
    mineName: 'Test mine',
    currency: 'USD',
    answer: view,
    pending: false,
    refreshing: false,
    problem: null,
    state: view === null ? { ...INITIAL_OBJECTIVES, open: true, ...state } : stateFor(view, state),
    onChange: noop,
    onApply: noop,
    onResetConditions: noop,
    onSave: noop,
    onAsk: noop,
    ...patch,
  }
}

function body(
  view: ObjectivesView | null,
  patch: Partial<ObjectivesProps> = {},
  state: Partial<ObjectivesState> = {},
): string {
  return renderToStaticMarkup(<ObjectivesBody {...props(view, patch, state)} />)
}

/** every `data-testid="x"` element's opening tag */
function tags(html: string, testId: string): string[] {
  return html.match(new RegExp(`<[^>]*data-testid="${testId}"[^>]*>`, 'g')) ?? []
}
/** the text of the first element with a test id (its tags taken out) */
function textOf(html: string, testId: string): string {
  const at = html.indexOf(`data-testid="${testId}"`)
  if (at < 0) return ''
  const open = html.lastIndexOf('<', at)
  const tag = /^<(\w+)/.exec(html.slice(open))?.[1] ?? 'p'
  const end = html.indexOf(`</${tag}>`, at)
  return html
    .slice(html.indexOf('>', at) + 1, end)
    .replace(/<[^>]+>/g, ' ')
    .replace(/&#x27;/g, "'")
    .replace(/&amp;/g, '&')
    .replace(/\s+/g, ' ')
    .trim()
}
const attribute = (tag: string, name: string): string | null =>
  new RegExp(`${name}="([^"]*)"`).exec(tag)?.[1] ?? null
/** a real `disabled` attribute — never the word inside a class name */
const isDisabled = (tag: string | undefined): boolean => / disabled=""/.test(tag ?? '')
const countCards = (html: string): Record<string, string> =>
  Object.fromEntries(
    tags(html, 'objectives-count').map((tag) => {
      const id = attribute(tag, 'data-count') ?? ''
      const at = html.indexOf(tag)
      const value = /class="readout[^"]*">([^<]*)</.exec(html.slice(at))?.[1] ?? ''
      return [id, value]
    }),
  )

describe('an answer: counts, states and the question it answers', () => {
  it('three non-dominated cases of nine, every planning NPV below zero', () => {
    const html = body(c1)
    expect(attribute(tags(html, 'objectives')[0]!, 'data-state')).toBe('READY')
    expect(countCards(html)).toEqual({
      total: '9',
      unavailable: '0',
      outside: '0',
      eligible: '9',
      nonDominated: '3',
    })
    const rows = tags(html, 'objectives-row')
    expect(rows.length).toBe(9)
    expect(rows.map((tag) => attribute(tag, 'data-mark'))).toEqual([
      'DOMINATED',
      'DOMINATED',
      'NON_DOMINATED',
      'DOMINATED',
      'DOMINATED',
      'NON_DOMINATED',
      'DOMINATED',
      'DOMINATED',
      'NON_DOMINATED',
    ])
    // the state is a WORD beside its shape — in the table and in the legend
    const marks = tags(html, 'objectives-row-mark')
    expect(marks.length).toBe(9)
    expect(html.match(/>Non-dominated</g)?.length).toBeGreaterThanOrEqual(4)
    expect(textOf(html, 'objectives-legend')).toBe('Non-dominated Dominated Baseline Selected case')
    // the baseline is the run's own: marked once in the table, never a state
    expect(rows.filter((tag) => attribute(tag, 'data-baseline') === 'true').length).toBe(1)
    expect(attribute(rows[4]!, 'data-baseline')).toBe('true')
    expect(textOf(html, 'objectives-help')).toContain('The baseline of this run is #5')
    // every compared NPV is negative: said once for the run, and on each non-dominated row
    expect(textOf(html, 'objectives-negative-npv')).toBe(
      'The planning NPV of every compared case is negative.',
    )
    expect(html.match(/The planning NPV is negative\./g)?.length).toBe(3)
    expect(textOf(html, 'objectives-question')).toBe(
      'X: First production (days) · lower is better · Y: Planning NPV (million USD) · higher is better · No condition is set',
    )
    // a what-if: results of changed assumptions, and which inputs change
    expect(textOf(html, 'objectives-assumptions')).toBe(
      'These are results of changed assumptions. Whether a design can be achieved on site needs a separate review. ' +
        'Inputs that vary: Development rate × 0.8 – 1.2 (0.8, 1, 1.2) · Mining rate × 0.8 – 1.2 (0.8, 1, 1.2)',
    )
    expect(textOf(html, 'objectives-help')).toContain(
      'Non-dominated: no other compared case is better in one of the two chosen objectives and at least as good in the other.',
    )
    expect(tags(html, 'objectives-partial')).toEqual([])
    expect(tags(html, 'objectives-insufficient')).toEqual([])
    expect(tags(html, 'objectives-dirty')).toEqual([])
    expect(isDisabled(tags(html, 'objectives-save')[0])).toBe(false)
    expect(textOf(html, 'objectives-currency')).toBe('USD')
  })

  it('a condition that leaves nothing: nothing is judged, and each row says what left it out', () => {
    const view = fixture.c1Like.nonNegative as ObjectivesView
    const html = body(view)
    expect(countCards(html)).toEqual({
      total: '9',
      unavailable: '0',
      outside: '9',
      eligible: '0',
      nonDominated: 'Not judged',
    })
    expect(textOf(html, 'objectives-insufficient')).toBe(
      'Fewer than two cases can be compared, so nothing is judged: no case is called non-dominated or dominated.',
    )
    const rows = tags(html, 'objectives-row')
    expect(rows.every((tag) => attribute(tag, 'data-mark') === 'OUTSIDE')).toBe(true)
    expect(html).not.toMatch(/data-mark="(NON_DOMINATED|DOMINATED)"/)
    expect(textOf(html, 'objectives-row-why')).toBe(
      'Planning NPV -9,000,000 USD is below the minimum 0 USD',
    )
    expect(textOf(html, 'objectives-question')).toContain('Conditions: Planning NPV ≥ 0 USD')
    // left out by a condition is drawn as left out — it is not "no data"
    expect(tags(html, 'objectives-point').length).toBe(9)
    expect(textOf(html, 'objectives-legend')).toBe('Outside the conditions Baseline Selected case')
    expect(tags(html, 'objectives-negative-npv')).toEqual([])
    // an answer that judges nothing is still an answer: it can be saved
    expect(isDisabled(tags(html, 'objectives-save')[0])).toBe(false)
  })

  it('first production by day 400: three cases are outside, two are not dominated', () => {
    const html = body(fixture.c1Like.by400 as ObjectivesView)
    expect(countCards(html)).toMatchObject({ outside: '3', eligible: '6', nonDominated: '2' })
    expect(textOf(html, 'objectives-question')).toContain('Conditions: First production ≤ 400 d')
    const outside = tags(html, 'objectives-row').filter(
      (tag) => attribute(tag, 'data-mark') === 'OUTSIDE',
    )
    expect(outside.map((tag) => attribute(tag, 'data-ordinal'))).toEqual(['1', '2', '3'])
    expect(html).toContain('First production on day 486.3 is after day 400')
  })

  it('a condition whose quantity is on neither axis gets its own column', () => {
    const view = fixture.costs.lifeCashBounded as ObjectivesView
    const html = body(view)
    const head = /<thead[^>]*>(.*?)<\/thead>/s.exec(
      html.slice(html.indexOf('data-testid="objectives-table"')),
    )
    const columns = (head?.[1] ?? '')
      .replace(/<\/th>/g, '|')
      .replace(/<[^>]+>/g, '')
      .split('|')
      .filter((cell) => cell !== '')
    expect(columns).toEqual([
      'Case',
      'In this comparison',
      'X · Mine duration',
      'Y · Undiscounted net cashflow',
      'Planning NPV',
      'Dominated by',
      'Reason',
    ])
    // a shorter mine life is an objective here because it was chosen
    expect(textOf(html, 'objectives-life-note')).toMatch(/only because it was chosen/)
    expect(tags(body(c1), 'objectives-life-note')).toEqual([])
  })

  it('an objective that is the same in every compared case is said', () => {
    const html = body(fixture.costs.earlyValue as ObjectivesView)
    expect(textOf(html, 'objectives-constant')).toBe(
      'Every compared case has the same First production: it tells no two of them apart.',
    )
    expect(tags(body(c1), 'objectives-constant')).toEqual([])
  })
})

describe('a case without a number says why — as it was stored', () => {
  it('a rate that is not defined is no rate, and never 0 %', () => {
    const view = fixture.costs.returnValue as ObjectivesView
    const html = body(view)
    expect(countCards(html)).toMatchObject({ unavailable: '5', eligible: '4', nonDominated: '1' })
    const without = tags(html, 'objectives-row').filter(
      (tag) => attribute(tag, 'data-mark') === 'UNAVAILABLE',
    )
    expect(without.length).toBe(5)
    expect(html.match(/Planning IRR: Not defined · NO_SIGN_CHANGE/g)?.length).toBe(5)
    expect(html).not.toContain('0 %<')
    // the five are not drawn, and the plot says so; the table has all nine
    expect(tags(html, 'objectives-point').length).toBe(4)
    expect(textOf(html, 'objectives-plot-note')).toContain(
      '5 case(s) lack a number this question needs and are not drawn; the table lists them with the reason.',
    )
    expect(textOf(html, 'objectives-plot-x-title')).toBe('Planning IRR (%) · higher is better')
  })

  it('a run that ended in part: said first, with what is compared of what was asked', () => {
    const rates = body(fixture.rates.earlyValue as ObjectivesView)
    expect(textOf(rates, 'objectives-partial')).toMatch(
      /^Partial results: this run did not end with every case evaluated \(Partly succeeded\)\. 1 of its 9 cases are compared\./,
    )
    expect(countCards(rates).nonDominated).toBe('Not judged')
    expect(rates.match(/Not available · /g)?.length).toBe(8)
    const cancelled = body(fixture.cancelled.earlyValue as ObjectivesView)
    expect(textOf(cancelled, 'objectives-partial')).toContain('(Cancelled). 2 of its 9 cases')
    expect(textOf(cancelled, 'objectives-partial')).toContain('CANCELLED_BY_REQUEST')
    // the baseline was never run: it is a row without data, and stays the baseline
    const baseline = tags(cancelled, 'objectives-row').find(
      (tag) => attribute(tag, 'data-baseline') === 'true',
    )
    expect(attribute(baseline!, 'data-mark')).toBe('UNAVAILABLE')
    expect(cancelled.match(/>Not run</g)?.length).toBe(7)
    expect(countCards(cancelled)).toMatchObject({ eligible: '2', nonDominated: '1' })
  })

  it('a damaged result is a row without a number; the run’s own warnings are kept', () => {
    const view = fixture.damaged.earlyValue as ObjectivesView
    const html = body(view)
    const damaged = tags(html, 'objectives-row').find(
      (tag) => attribute(tag, 'data-mark') === 'UNAVAILABLE',
    )
    expect(attribute(damaged!, 'data-baseline')).toBe('true')
    expect(html).toContain('Stored result damaged')
    expect(tags(html, 'objectives-warning').length).toBe(2)
    expect(countCards(html)).toMatchObject({ unavailable: '1', eligible: '8' })
  })
})

describe('the plot is the table in a picture', () => {
  it('every mark is one case, a button a keyboard reaches; nothing joins two marks', () => {
    const html = body(c1)
    const points = tags(html, 'objectives-point')
    expect(points.length).toBe(9)
    for (const point of points) {
      expect(attribute(point, 'role')).toBe('button')
      expect(attribute(point, 'tabindex')).toBe('0')
      expect(attribute(point, 'aria-label')).toMatch(/^#\d /)
    }
    expect(points.map((tag) => attribute(tag, 'data-case')).sort()).toEqual(
      c1.rows.map((row) => row.caseId).sort(),
    )
    const svg = html.slice(html.indexOf('data-testid="objectives-plot"'), html.indexOf('</svg>'))
    expect(svg).not.toMatch(/<polyline|<line /)
    // the only paths are grid lines (horizontal) — no path runs from one mark to another
    for (const path of svg.match(/<path d="[^"]*"/g) ?? [])
      expect(path).toMatch(/d="M[\d. ]+H[\d.]+"/)
    expect(attribute(tags(html, 'objectives-plot')[0]!, 'aria-describedby')).toBe(
      'objectives-table',
    )
    expect(html).toContain('id="objectives-table"')
    expect(tags(html, 'objectives-point-baseline').length).toBe(1)
    expect(textOf(html, 'objectives-plot-note')).toContain(
      'Every mark is one row of the table below. No line joins two cases',
    )
  })

  it('a mark answers a pointer at its own place only: a ring, a frame or a label takes no click', () => {
    // (two cases 14 px apart: the unseen selection ring of one lay over the
    // centre of the other and took its click — found in a real browser)
    const html = body(c1, {}, { selectedCaseId: c1.rows[0]!.caseId })
    const svg = html.slice(html.indexOf('data-testid="objectives-plot"'), html.indexOf('</svg>'))
    const hits = tags(svg, 'objectives-point-hit')
    expect(hits.length).toBe(9)
    for (const hit of hits) {
      expect(Number(attribute(hit, 'r'))).toBeLessThanOrEqual(10)
      expect(attribute(hit, 'fill')).toBe('transparent')
      expect(hit).not.toContain('pointer-events')
    }
    // everything of a point that reaches further than its mark …
    const layer = svg.indexOf('data-testid="objectives-selection"')
    const buttons = svg.slice(svg.indexOf('data-testid="objectives-point"'), layer)
    const rings = buttons.match(/<circle[^>]*r="14"[^>]*>/g) ?? []
    expect(rings.length).toBe(9)
    for (const ring of rings) expect(attribute(ring, 'pointer-events')).toBe('none')
    for (const frame of tags(svg, 'objectives-point-baseline'))
      expect(attribute(frame, 'pointer-events')).toBe('none')
    const labels = buttons.match(/<text[^>]*>/g) ?? []
    expect(labels.length).toBeGreaterThan(0)
    for (const label of labels) expect(attribute(label, 'pointer-events')).toBe('none')
    // … and the whole of what shows the selection
    const selection = tags(svg, 'objectives-selection')
    expect(selection.length).toBe(1)
    expect(attribute(selection[0]!, 'pointer-events')).toBe('none')
  })

  it('a point keeps its place among the buttons whatever is selected', () => {
    // independent review (24E) F4: the selected point was drawn last so that
    // its ring lay over its neighbours — and so it moved to the end of the
    // Tab order each time a case was chosen with the keyboard
    const order = (html: string): string[] =>
      tags(html, 'objectives-point').map((tag) => attribute(tag, 'data-case') ?? '')
    const inRunOrder = c1.rows.map((row) => row.caseId)
    expect(order(body(c1))).toEqual(inRunOrder)
    for (const row of [c1.rows[0]!, c1.rows[4]!, c1.rows[8]!]) {
      const html = body(c1, {}, { selectedCaseId: row.caseId })
      expect(order(html)).toEqual(inRunOrder)
      // what shows the selection is no button, is not read out twice, and
      // comes after every point: it is over all of them
      const svg = html.slice(html.indexOf('data-testid="objectives-plot"'), html.indexOf('</svg>'))
      const selection = tags(svg, 'objectives-selection')[0]!
      expect(attribute(selection, 'data-case')).toBe(row.caseId)
      expect(attribute(selection, 'aria-hidden')).toBe('true')
      expect(selection).not.toContain('role=')
      expect(selection).not.toContain('tabindex')
      expect(svg.indexOf('data-testid="objectives-selection"')).toBeGreaterThan(
        svg.lastIndexOf('data-testid="objectives-point"'),
      )
      expect(svg.slice(svg.indexOf('data-testid="objectives-selection"'))).toContain(
        `#${String(row.ordinal)} `,
      )
    }
    expect(tags(body(c1), 'objectives-selection')).toEqual([])
  })

  it('a tick is labelled with the value it stands at, on every axis of every answer', () => {
    // independent review (24E) F1: 157.5 | 160 | 162.5 was labelled 158 | 160 | 163
    let steps25 = 0
    const answered = (Object.values(fixture) as Record<string, unknown>[])
      .flatMap((answers) => Object.values(answers))
      .filter(
        (view): view is ObjectivesView =>
          typeof view === 'object' &&
          view !== null &&
          (view as { format?: unknown }).format === 'experiment-objectives-v1',
      )
    expect(answered.length).toBeGreaterThan(10)
    {
      for (const view of answered) {
        const html = body(view)
        for (const axis of ['x', 'y'] as const) {
          const ticks = tags(html, `objectives-tick-${axis}`)
          const texts = [
            ...html.matchAll(
              new RegExp(`data-testid="objectives-tick-${axis}"[^>]*>([^<]*)<`, 'g'),
            ),
          ].map((match) => match[1] ?? '')
          expect(texts.length).toBe(ticks.length)
          ticks.forEach((tick, at) => {
            const stands = Number(attribute(tick, 'data-value'))
            const says = Number((texts[at] ?? '').replace(/,/g, ''))
            expect(Math.abs(says - stands)).toBeLessThanOrEqual(
              1e-9 * Math.max(1, Math.abs(stands)),
            )
          })
          if (texts.some((text) => /\.5$/.test(text))) steps25 += 1
        }
      }
    }
    // the two candidates of the fixture are such an axis (157.5 … 172.5 million)
    const design = body(fixture.design.earlyValue as ObjectivesView)
    expect(design).toMatch(/data-testid="objectives-tick-y"[^>]*>157\.5</)
    expect(steps25).toBeGreaterThan(0)
  })

  it('both axes run the way the numbers do; which way is better is in the title', () => {
    const html = body(c1)
    expect(textOf(html, 'objectives-plot-x-title')).toBe(
      'First production (days) · lower is better',
    )
    expect(textOf(html, 'objectives-plot-y-title')).toBe(
      'Planning NPV (million USD) · higher is better',
    )
    const place = (tag: string): [number, number] => {
      const at = html.indexOf(tag)
      const circle = /<circle cx="([\d.]+)" cy="([\d.]+)"/.exec(html.slice(at))
      return [Number(circle?.[1]), Number(circle?.[2])]
    }
    const byCase = new Map(
      tags(html, 'objectives-point').map((tag) => [attribute(tag, 'data-case'), place(tag)]),
    )
    const [first, last] = [c1.rows[0]!, c1.rows[8]!]
    // a later day is further RIGHT although an earlier one is better
    expect(first.values.firstProductionDay!).toBeGreaterThan(last.values.firstProductionDay!)
    expect(byCase.get(first.caseId)![0]).toBeGreaterThan(byCase.get(last.caseId)![0])
    // a larger value is further UP (a smaller y on the page)
    const [low, high] = [c1.rows[6]!, c1.rows[8]!]
    expect(high.values.planningNpv!).toBeGreaterThan(low.values.planningNpv!)
    expect(byCase.get(high.caseId)![1]).toBeLessThan(byCase.get(low.caseId)![1])
  })

  it('a hundred cases: every one listed, the cases at one place counted and each reachable', () => {
    const view = fixture.hundred.earlyValue as ObjectivesView
    const html = body(view)
    expect(tags(html, 'objectives-row').length).toBe(100)
    const points = tags(html, 'objectives-point')
    expect(points.length).toBe(view.coverage.eligible + view.coverage.outside)
    const stacked = points.filter((tag) => attribute(tag, 'data-stack') === '2')
    expect(stacked.length).toBeGreaterThanOrEqual(6)
    // one count per place, and a button for each case at it
    expect(tags(html, 'objectives-point-stack').length).toBe(stacked.length / 2)
    expect(stacked.every((tag) => attribute(tag, 'tabindex') === '0')).toBe(true)
    expect(html).toContain('2 cases at this place')
    expect(tags(html, 'objectives-plot-zero-y').length).toBe(1) // the values cross zero
    expect(textOf(html, 'objectives-negative-npv')).toMatch(
      /^The planning NPV is negative in \d+ of the \d+ compared cases where it is known\.$/,
    )
    expect(textOf(html, 'objectives-listed-count')).toBe('100 of 100 listed')
  })

  it('no case with both numbers: nothing is drawn, and it is said', () => {
    const none = body({
      ...c1,
      rows: c1.rows.map((row) => ({ ...row, eligibility: 'UNAVAILABLE' })),
    })
    expect(tags(none, 'objectives-plot')).toEqual([])
    expect(textOf(none, 'objectives-plot-empty')).toBe(
      'No case of this run has every number this question needs, so there is nothing to plot.',
    )
  })
})

describe('a selection, and the cases that dominate it', () => {
  const first = c1.rows[0]!
  const second = c1.rows[1]!

  it('the same case is selected in the table, the plot and the detail', () => {
    const html = body(c1, {}, { selectedCaseId: first.caseId })
    const selectedRows = tags(html, 'objectives-row').filter(
      (tag) => attribute(tag, 'data-selected') === 'true',
    )
    expect(selectedRows.map((tag) => attribute(tag, 'data-case'))).toEqual([first.caseId])
    const selectedPoints = tags(html, 'objectives-point').filter(
      (tag) => attribute(tag, 'data-selected') === 'true',
    )
    expect(selectedPoints.map((tag) => attribute(tag, 'data-case'))).toEqual([first.caseId])
    expect(attribute(tags(html, 'objectives-selected')[0]!, 'data-case')).toBe(first.caseId)
    // a selection is not the baseline: the baseline row keeps its mark, unselected
    const baseline = tags(html, 'objectives-row').find(
      (tag) => attribute(tag, 'data-baseline') === 'true',
    )
    expect(attribute(baseline!, 'data-selected')).toBe('false')
    // the stored numbers, rounded for the eye AND as they are stored
    const values = html.slice(html.indexOf('data-testid="objectives-selected-values"'))
    expect(values).toContain('USD -9,000,000')
    expect(values).toContain('-9000000 USD')
    expect(values).toContain('486.3 d')
    expect(textOf(body(c1), 'objectives-selected')).toBe('Select a case in the plot or the table.')
  })

  it('EVERY case that dominates the selected one is listed, whatever the table lists', () => {
    const html = body(c1, {}, { selectedCaseId: first.caseId, filter: 'NON_DOMINATED', search: '' })
    // the table lists the three non-dominated cases only
    expect(tags(html, 'objectives-row').length).toBe(3)
    expect(textOf(html, 'objectives-listed-count')).toBe('3 of 9 listed')
    // the selected case is hidden by the filter: said, with the way back
    expect(textOf(html, 'objectives-selected-hidden')).toMatch(
      /^The selected case is not in the list as it is filtered\. It is still selected/,
    )
    expect(tags(html, 'objectives-show-selected').length).toBe(1)
    // its five dominators — two of them not listed either — are all in the detail
    const dominators = tags(html, 'objectives-dominator')
    expect(dominators.map((tag) => attribute(tag, 'data-case'))).toEqual(first.dominatedByCaseIds)
    expect(dominators.length).toBe(5)
    expect(textOf(html, 'objectives-selected-dominators')).toContain('Dominated by 5 case(s)')
    // the counts are the answer's, not the list's
    expect(countCards(html)).toMatchObject({ total: '9', eligible: '9', nonDominated: '3' })
    // listed and selected: nothing is hidden, nothing is said
    expect(
      tags(body(c1, {}, { selectedCaseId: first.caseId }), 'objectives-selected-hidden'),
    ).toEqual([])
  })

  it('the table names the first dominators of a row and counts the rest', () => {
    const html = body(c1)
    const row = html.slice(html.indexOf(`data-testid="objectives-row" data-case="${first.caseId}"`))
    const cell = row.slice(0, row.indexOf('</tr>'))
    expect(
      tags(cell, 'objectives-row-dominator').map((tag) => attribute(tag, 'data-case')),
    ).toEqual(first.dominatedByCaseIds.slice(0, 3))
    expect(textOf(cell, 'objectives-row-more')).toBe('and 2 more')
    expect(attribute(tags(cell, 'objectives-row-dominator')[0]!, 'aria-label')).toBe(
      'Show #1 beside #2, which dominates it',
    )
  })

  it('a pair: the two stored numbers of each objective, and where they are the same number', () => {
    const html = body(c1, {}, { selectedCaseId: first.caseId, pairCaseId: second.caseId })
    const pair = tags(html, 'objectives-pair')
    expect(pair.length).toBe(1)
    expect(attribute(pair[0]!, 'data-other')).toBe(second.caseId)
    expect(attribute(pair[0]!, 'tabindex')).toBe('-1') // the keyboard is put into it
    const lines = tags(html, 'objectives-pair-line')
    expect(
      lines.map((tag) => [attribute(tag, 'data-metric'), attribute(tag, 'data-same')]),
    ).toEqual([
      ['firstProductionDay', 'true'],
      ['planningNpv', 'false'],
    ])
    const text = textOf(html, 'objectives-pair')
    expect(text).toContain('The same value')
    expect(text).toContain('#2 is better')
    // as stored, beside the rounded text
    expect(text).toContain('-9000000 USD')
    expect(text).toContain('-8500000 USD')
    expect(text).toContain('two values that read the same when rounded can still differ')
    // a case the backend did not name is not shown as a dominator
    const wrong = body(c1, {}, { selectedCaseId: second.caseId, pairCaseId: first.caseId })
    expect(tags(wrong, 'objectives-pair')).toEqual([])
    // a non-dominated case has no dominators to list
    const front = body(c1, {}, { selectedCaseId: c1.rows[2]!.caseId })
    expect(tags(front, 'objectives-selected-dominators')).toEqual([])
    expect(textOf(front, 'objectives-selected-negative')).toBe('The planning NPV is negative.')
  })

  it('two values that round to the same text are shown as they are stored', () => {
    const near = structuredClone(fixture.c1Like.nonNegative as ObjectivesView)
    const row = near.rows[0]!
    row.reasons[0]!.actual = -0.4
    const html = body(near, {}, { selectedCaseId: row.caseId })
    expect(textOf(html, 'objectives-selected-reasons')).toBe(
      'Planning NPV -0.4 USD is below the minimum 0 USD',
    )
    // a day a hair over the bound is not shown as the bound
    const late = structuredClone(fixture.c1Like.by400 as ObjectivesView)
    late.rows[0]!.reasons[0]!.actual = 400.0000001
    expect(
      textOf(
        body(late, {}, { selectedCaseId: late.rows[0]!.caseId }),
        'objectives-selected-reasons',
      ),
    ).toBe('First production on day 400.0000001 is after day 400')
  })

  it('two candidates: the candidate, its rank and its family beside the stored numbers', () => {
    const view = fixture.design.earlyValue as ObjectivesView
    const html = body(view, {}, { selectedCaseId: view.rows[1]!.caseId })
    expect(html).toContain('>Design candidate comparison<')
    expect(tags(html, 'objectives-assumptions')).toEqual([]) // no factor varies: candidates do
    const detail = textOf(html, 'objectives-detail')
    expect(detail).toContain('SPIRAL-C')
    expect(detail).toContain('Rank')
    expect(detail).toContain('Candidate ID')
    expect(tags(html, 'objectives-dominator').length).toBe(1)
    const one = body(fixture.design.by400 as ObjectivesView)
    expect(countCards(one)).toMatchObject({
      outside: '1',
      eligible: '1',
      nonDominated: 'Not judged',
    })
    // one case alone is not made the better one
    expect(one).not.toMatch(/data-mark="NON_DOMINATED"/)
    expect(tags(one, 'objectives-row').map((tag) => attribute(tag, 'data-mark'))).toEqual([
      'UNJUDGED',
      'OUTSIDE',
    ])
  })
})

describe('the question on screen is the question that was asked — or it is said', () => {
  it('a changed form is not the answer below: said, and the analysis is not saved', () => {
    const dirty = body(c1, {}, { form: { ...formOf(stateFor(c1).applied), minNpvText: '0' } })
    expect(attribute(tags(dirty, 'objectives')[0]!, 'data-dirty')).toBe('true')
    expect(textOf(dirty, 'objectives-dirty')).toMatch(
      /^The question was changed and is not applied yet\./,
    )
    expect(isDisabled(tags(dirty, 'objectives-save')[0])).toBe(true)
    expect(attribute(tags(dirty, 'objectives-save')[0]!, 'title')).toBe(
      'Apply the question first: the file is the answer to the question that was applied.',
    )
    expect(isDisabled(tags(dirty, 'objectives-apply')[0])).toBe(false)
    // the answer shown is still the applied one — its own question line says which
    expect(textOf(dirty, 'objectives-question')).toContain('No condition is set')
    // applied: nothing to apply, the analysis can be saved
    const clean = body(c1)
    expect(isDisabled(tags(clean, 'objectives-apply')[0])).toBe(true)
    expect(isDisabled(tags(clean, 'objectives-save')[0])).toBe(false)
    expect(isDisabled(tags(clean, 'objectives-reset-conditions')[0])).toBe(true)
    const bounded = body(fixture.c1Like.by400 as ObjectivesView)
    expect(isDisabled(tags(bounded, 'objectives-reset-conditions')[0])).toBe(false)
    expect(attribute(tags(bounded, 'objectives-maxFirstProductionDay')[0]!, 'value')).toBe('400')
  })

  it('a bound that is not a number is said where it was typed, and cannot be applied', () => {
    const form = { ...formOf(stateFor(c1).applied), minNpvText: '1,000', maxDayText: '-3' }
    const html = body(c1, {}, { form })
    const problems = tags(html, 'objectives-bound-problem')
    expect(problems.length).toBe(2)
    expect(html).toContain('&quot;1,000&quot; is not a number.')
    expect(html).toContain('A number of days cannot be negative.')
    expect(isDisabled(tags(html, 'objectives-apply')[0])).toBe(true)
    expect(isDisabled(tags(html, 'objectives-save')[0])).toBe(true)
    expect(attribute(tags(html, 'objectives-minPlanningNpv')[0]!, 'aria-invalid')).toBe('true')
  })

  it('a bound too small to be told from 0 is a problem — never the condition 0', () => {
    // Independent review 71-01. The answer below is the one applied BEFORE:
    // said, not saved, and nothing can be applied — also when the applied
    // bound is 0, where `1e-400` used to pass for the same question.
    const tiny =
      '"{value}" is written as a number that is not 0, and is too small to be told from 0 here. Write 0, or a number that is not this small.'
    // (markup: a quotation mark is written &quot;)
    const said = (typed: string): string => tiny.replace('{value}', typed).replaceAll('"', '&quot;')
    const byDay = fixture.c1Like.by400 as ObjectivesView
    for (const typed of ['-1e-400', '1e-400', '-2e-324']) {
      const html = body(
        byDay,
        {},
        { form: { ...formOf(stateFor(byDay).applied), maxDayText: typed } },
      )
      expect(tags(html, 'objectives-bound-problem').length, typed).toBe(1)
      expect(textOf(html, 'objectives-bound-problem'), typed).toBe(said(typed))
      expect(attribute(tags(html, 'objectives-maxFirstProductionDay')[0]!, 'aria-invalid')).toBe(
        'true',
      )
      expect(isDisabled(tags(html, 'objectives-apply')[0]), typed).toBe(true)
      expect(isDisabled(tags(html, 'objectives-save')[0]), typed).toBe(true)
      expect(attribute(tags(html, 'objectives')[0]!, 'data-dirty')).toBe('true')
      expect(textOf(html, 'objectives-dirty')).toMatch(/answer to the question applied before/)
      // what is shown is still the answer to day 400
      expect(textOf(html, 'objectives-question')).toContain('400')
    }
    const atZero = fixture.c1Like.nonNegative as ObjectivesView
    expect(stateFor(atZero).applied.minPlanningNpv).toBe('0')
    expect(isDisabled(tags(body(atZero), 'objectives-save')[0])).toBe(false)
    for (const typed of ['1e-400', '-1e-400']) {
      const html = body(
        atZero,
        {},
        { form: { ...formOf(stateFor(atZero).applied), minNpvText: typed } },
      )
      expect(textOf(html, 'objectives-bound-problem'), typed).toBe(said(typed))
      expect(isDisabled(tags(html, 'objectives-apply')[0]), typed).toBe(true)
      expect(isDisabled(tags(html, 'objectives-save')[0]), typed).toBe(true)
      expect(attribute(tags(html, 'objectives')[0]!, 'data-dirty'), typed).toBe('true')
    }
    // 0 written another way is the applied question: nothing to apply, and it is saved
    const same = body(
      atZero,
      {},
      { form: { ...formOf(stateFor(atZero).applied), minNpvText: '-0.0e-400' } },
    )
    expect(tags(same, 'objectives-bound-problem')).toEqual([])
    expect(isDisabled(tags(same, 'objectives-save')[0])).toBe(false)
    expect(attribute(tags(same, 'objectives')[0]!, 'data-dirty')).toBe('false')
  })

  it('a run kept without economic assumptions: the cause is said, and what can be asked', () => {
    // Independent review 71-02. An ANSWER of such a run (two schedule
    // objectives) says why no amount is offered …
    const schedule = fixture.noAssumptions.schedule as ObjectivesView
    expect(schedule.source.currencyCode).toBeNull()
    const answered = body(schedule, { currency: null })
    expect(textOf(answered, 'objectives-no-economics')).toBe(NO_ECONOMICS_NOTE)
    expect(textOf(answered, 'objectives-currency')).toBe('—')
    expect(attribute(tags(answered, 'objectives')[0]!, 'data-state')).toBe('READY')
    expect(countCards(answered)).toMatchObject({ total: '2', eligible: '2' })
    expect(isDisabled(tags(answered, 'objectives-save')[0])).toBe(false)
    // … its rate is answered row by row, as it was stored …
    const rate = body(fixture.noAssumptions.rate as ObjectivesView, { currency: null })
    expect(textOf(rate, 'objectives-no-economics')).toBe(NO_ECONOMICS_NOTE)
    expect(attribute(tags(rate, 'objectives')[0]!, 'data-state')).toBe('INSUFFICIENT')
    expect(rate).toContain('Planning IRR: Not configured')
    // … and an answer WITH a currency says no such thing
    expect(tags(body(c1), 'objectives-no-economics')).toEqual([])
    // A question that names an amount is refused: the cause and the way on,
    // not "no value". The form above stays usable.
    const refusal = {
      code: 'EXPERIMENT_OBJECTIVES_UNAVAILABLE',
      reasonCode: 'ECONOMICS_NOT_CONFIGURED',
      message: 'this question is not answered for run r1',
    }
    const refused = body(null, { currency: null, problem: refusal })
    expect(attribute(tags(refused, 'objectives')[0]!, 'data-state')).toBe('REFUSED')
    const said = textOf(refused, 'objectives-problem')
    expect(said).toContain(NO_ECONOMICS_REFUSAL)
    expect(said).toContain('EXPERIMENT_OBJECTIVES_UNAVAILABLE / ECONOMICS_NOT_CONFIGURED')
    expect(tags(refused, 'objectives-problem')[0]).toContain('border-warn')
    expect(tags(refused, 'objectives-table')).toEqual([])
    expect(isDisabled(tags(refused, 'objectives-save')[0])).toBe(true)
    expect(isDisabled(tags(refused, 'objectives-x')[0])).toBe(false)
    expect(isDisabled(tags(refused, 'objectives-y')[0])).toBe(false)
    expect(isDisabled(tags(refused, 'objectives-minPlanningNpv')[0])).toBe(false)
    expect(isDisabled(tags(refused, 'objectives-apply')[0])).toBe(true) // nothing changed yet
    // the person chooses two schedule objectives: that is a question, and it can be applied
    const chosen = body(
      null,
      { currency: null, problem: refusal },
      { form: { ...formOf(INITIAL_OBJECTIVES.applied), y: 'mineDurationDays' } },
    )
    expect(isDisabled(tags(chosen, 'objectives-apply')[0])).toBe(false)
    // (no answer is below: the sentence about "the answer applied before" is not said)
    expect(textOf(chosen, 'objectives-dirty')).toBe(
      'The question was changed and is not applied yet.',
    )
    // any other refusal keeps its own tone and text
    const unread = body(null, {
      problem: { ...refusal, reasonCode: 'CURRENCY_NOT_ESTABLISHED' },
    })
    expect(tags(unread, 'objectives-problem')[0]).toContain('border-danger')
    expect(textOf(unread, 'objectives-problem')).not.toContain(NO_ECONOMICS_REFUSAL)
  })

  it('the objectives are offered with the direction the SERVER gave — none before it answered', () => {
    const answered = body(c1)
    const options = answered.slice(answered.indexOf('data-testid="objectives-x"'))
    expect(options).toContain('>First production · lower is better<')
    expect(options).toContain('>Planning NPV · higher is better<')
    expect(options).toContain('>Mine duration · lower is better<')
    const waiting = body(null, { pending: true })
    expect(waiting).toContain('>First production<')
    expect(waiting).not.toMatch(/is better/)
  })

  it('on its way, refused, or not answered: no earlier answer is shown in its place', () => {
    const waiting = body(null, { pending: true })
    expect(textOf(waiting, 'objectives-pending')).toBe('Loading…')
    expect(attribute(tags(waiting, 'objectives')[0]!, 'data-state')).toBe('PENDING')
    expect(isDisabled(tags(waiting, 'objectives-save')[0])).toBe(true)
    for (const testId of ['objectives-table', 'objectives-plot', 'objectives-counts'])
      expect(tags(waiting, testId)).toEqual([])
    const refused = body(null, {
      problem: {
        code: 'EXPERIMENT_OBJECTIVES_UNAVAILABLE',
        reasonCode: 'CONTRACT_UNSUPPORTED',
        message: 'the objectives of run r1 are not compared here',
      },
    })
    expect(attribute(tags(refused, 'objectives')[0]!, 'data-state')).toBe('REFUSED')
    const said = textOf(refused, 'objectives-problem')
    expect(said).toContain('recorded under a contract this version does not read')
    expect(said).toContain('EXPERIMENT_OBJECTIVES_UNAVAILABLE / CONTRACT_UNSUPPORTED')
    expect(tags(refused, 'objectives-ask-again').length).toBe(1)
    expect(isDisabled(tags(refused, 'objectives-save')[0])).toBe(true)
    expect(tags(refused, 'objectives-table')).toEqual([])
    const unanswered = body(null, {
      problem: { code: 'NO_ANSWER', reasonCode: null, message: 'Failed to fetch' },
    })
    expect(textOf(unanswered, 'objectives-problem')).toContain(
      'The server did not answer this question. Nothing is shown in its place.',
    )
    // (independent review (24E) F7) what the server ANSWERED is never "no answer"
    const gone = body(null, {
      problem: {
        code: 'EXPERIMENT_RUN_NOT_FOUND',
        reasonCode: null,
        message: 'run x is not there',
      },
    })
    expect(textOf(gone, 'objectives-problem')).toContain(
      'The server answered with a problem instead of a comparison.',
    )
    expect(textOf(gone, 'objectives-problem')).not.toContain('did not answer')
    expect(textOf(gone, 'objectives-problem')).toContain(
      'EXPERIMENT_RUN_NOT_FOUND: run x is not there',
    )
    // the same question asked again: what is shown is not saved until it is answered
    const again = body(c1, { refreshing: true })
    expect(isDisabled(tags(again, 'objectives-save')[0])).toBe(true)
    expect(attribute(tags(again, 'objectives-save')[0]!, 'title')).toBe(
      'The question is being asked again.',
    )
  })
})

describe('opened by the person, for a run that has ended', () => {
  const { experiment, run } = runs.whatIf
  const detail = (patch: Partial<DetailProps>): string =>
    renderToStaticMarkup(
      <ExperimentDetailBody
        experiment={experiment}
        run={run}
        runId={run.runId}
        runPending={false}
        onSelectRun={noop}
        onStartRun={noop}
        onCancelRun={noop}
        onExport={noop}
        starting={false}
        cancelling={false}
        exporting={false}
        problem={null}
        rereadProblem={null}
        compare={{ ...INITIAL_COMPARE, selectedCaseId: run.cases[0]?.caseId ?? null }}
        onCompare={noop}
        objectives={null}
        onObjectivesOpen={noop}
        layout="WIDE"
        {...patch}
      />,
    )

  it('the results of a run are what opens; the objectives are one press away', () => {
    const html = detail({})
    expect(attribute(tags(html, 'experiment-view-switch')[0]!, 'data-view')).toBe('RESULTS')
    expect(attribute(tags(html, 'experiment-view-results')[0]!, 'aria-pressed')).toBe('true')
    expect(isDisabled(tags(html, 'experiment-view-objectives')[0])).toBe(false)
    expect(tags(html, 'experiment-compare').length).toBe(1)
    expect(tags(html, 'objectives')).toEqual([]) // nothing of it is rendered — or asked for
    // everything the run had before is still there
    for (const testId of ['experiment-runbar', 'experiment-export-csv', 'experiment-export-json'])
      expect(tags(html, testId).length).toBe(1)
  })

  it('opened: the objectives take the place of the comparison, the run bar stays', () => {
    const html = detail({ objectives: props(c1) })
    expect(attribute(tags(html, 'experiment-view-switch')[0]!, 'data-view')).toBe('OBJECTIVES')
    expect(attribute(tags(html, 'experiment-view-objectives')[0]!, 'aria-pressed')).toBe('true')
    expect(tags(html, 'objectives').length).toBe(1)
    expect(tags(html, 'experiment-compare')).toEqual([])
    expect(tags(html, 'experiment-runbar').length).toBe(1)
    expect(isDisabled(tags(html, 'experiment-export-json')[0])).toBe(false) // the run's own file
  })

  it('a run that has not ended has no objectives view, whatever was open before', () => {
    const going = { ...run, status: 'RUNNING' as const, finishedAt: null }
    const html = detail({ run: going, objectives: props(c1) })
    expect(isDisabled(tags(html, 'experiment-view-objectives')[0])).toBe(true)
    expect(attribute(tags(html, 'experiment-view-objectives')[0]!, 'title')).toBe(
      'The objectives of a run are compared once it has ended',
    )
    expect(attribute(tags(html, 'experiment-view-switch')[0]!, 'data-view')).toBe('RESULTS')
    expect(tags(html, 'objectives')).toEqual([])
    expect(tags(html, 'experiment-compare').length).toBe(1)
  })
})

describe('Korean', () => {
  const korean = (view: ObjectivesView | null, patch: Partial<ObjectivesProps> = {}): string => {
    useLocaleStore.getState().setLocale('ko')
    return body(view, patch, view === null ? {} : { selectedCaseId: view.rows[0]!.caseId })
  }

  it('the words of the directive, on the screen', () => {
    const html = korean(c1)
    for (const word of [
      '목적 지표 비교',
      '분석 JSON 저장',
      '적용',
      '조건 초기화',
      '전체 케이스',
      '자료 부족',
      '조건 제외',
      '적격',
      '비지배',
      '지배됨',
      '계획 NPV가 음수입니다.',
      '적격 케이스의 계획 NPV가 모두 음수입니다.',
      '가정 변화에 따른 결과입니다. 현장에서 달성 가능한 설계인지는 별도 검토가 필요합니다.',
      '비지배: 선택한 두 지표에서 이 케이스보다 한쪽은 더 좋고 다른 쪽은 적어도 같은 케이스가 없습니다.',
      '작을수록 좋음',
      '클수록 좋음',
    ])
      expect(html, word).toContain(word)
    const none = korean(fixture.c1Like.nonNegative as ObjectivesView)
    expect(countCards(none).nonDominated).toBe('판정 보류')
    expect(korean(fixture.rates.earlyValue as ObjectivesView)).toContain('일부 결과:')
  })

  it.each(every)(
    '%s: a non-dominated case is never called the best, a pick or safe',
    (_n, view) => {
      const html = korean(view)
      for (const word of ['최적안', '최적', '추천', '안전성 검증 완료', '우수안', '권장']) {
        expect(html, word).not.toContain(word)
      }
      useLocaleStore.getState().setLocale('en')
      const english = body(view, {}, { selectedCaseId: view.rows[0]!.caseId })
      expect(english).not.toMatch(/\b(optimal|optimum|best|recommended|recommendation|winner)\b/i)
    },
  )

  it('every label of the objectives view has a Korean entry', () => {
    const labels = [
      ...Object.values(OBJECTIVE_LABEL),
      ...Object.values(DIRECTION_LABEL),
      ...Object.values(MARK_LABEL),
      ...Object.values(UNSUPPORTED_LABEL),
      'Planning NPV at least',
      'First production by day',
      'There is no answer to save.',
      'Apply the question first: the file is the answer to the question that was applied.',
      'The question is being asked again.',
      'Eligible',
      'selected',
      'and',
      NO_ECONOMICS_NOTE,
      NO_ECONOMICS_REFUSAL,
      'The question was changed and is not applied yet.',
      '"{value}" is written as a number that is not 0, and is too small to be told from 0 here. Write 0, or a number that is not this small.',
      ...[
        ['EXPERIMENT_OBJECTIVES_UNAVAILABLE', 'CONTRACT_UNSUPPORTED'],
        ['EXPERIMENT_OBJECTIVES_UNAVAILABLE', 'CURRENCY_NOT_ESTABLISHED'],
        ['EXPERIMENT_OBJECTIVES_UNAVAILABLE', 'ECONOMICS_NOT_CONFIGURED'],
        ['EXPERIMENT_OBJECTIVES_UNAVAILABLE', null],
        ['EXPERIMENT_RUN_NOT_FINISHED', null],
        ['EXPERIMENT_RECORD_DAMAGED', null],
        ['VALIDATION_ERROR', null],
      ].map(([code, reason]) => objectivesRefusalText(code as string, reason as string | null)),
    ]
    expect(labels.filter((label) => label === null || KO[label] === undefined)).toEqual([])
    // every objective the server may list as unsupported has a name here
    const listed = c1.metrics.filter((metric) => !metric.supported).map((metric) => metric.key)
    expect(listed.filter((key) => UNSUPPORTED_LABEL[key] === undefined)).toEqual([])
    expect(listed.length).toBe(11)
  })
})
