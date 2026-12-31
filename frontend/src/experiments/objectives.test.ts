/**
 * Phase 24E (rule 239) — the presentation logic of the objectives view, held
 * against what the BACKEND answered (`objectives.fixture.json`: made by
 * `backend/tests/objectives_fixture.py`, held against the backend by a
 * backend test, never edited by hand).
 *
 * What is proved: the browser decides nothing about which case is better.
 * The question it sends is the text that was typed, read strictly; an answer
 * is shown only as the answer to the question it says it answers; sorting,
 * searching and hiding rows never touch the answer; a point is drawn where
 * the stored numbers are; every case at one place can be reached.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import type { ObjectivesQuestion, ObjectivesView } from '@/types/experiments'
import {
  answersQuestion,
  axisScale,
  DEFAULT_QUESTION,
  dominatorsOf,
  formOf,
  INITIAL_OBJECTIVES,
  isDirty,
  listedObjectiveRows,
  markOf,
  nextInStack,
  objectiveScatter,
  objectivesFilename,
  objectivesKey,
  objectivesRefusalText,
  objectivesWhileRun,
  pairOf,
  NO_ECONOMICS_REFUSAL,
  parseBound,
  questionOf,
  rowTitle,
  sameQuestion,
  withAxis,
  type ObjectiveMark,
  type ObjectivesState,
} from './objectives'

type Answers = Record<string, ObjectivesView>
interface Fixture {
  c1Like: Answers
  hundred: Answers
  costs: Answers
  rates: Answers
  damaged: Answers
  cancelled: Answers
  design: Answers
}
const fixture = JSON.parse(
  readFileSync(join(__dirname, 'objectives.fixture.json'), 'utf8'),
) as Fixture
const every: [string, ObjectivesView][] = Object.entries(fixture)
  .filter(([name]) => name !== 'note')
  .flatMap(([name, answers]) =>
    Object.entries(answers as Answers).map(
      ([question, view]) => [`${name}.${question}`, view] as [string, ObjectivesView],
    ),
  )
const c1 = fixture.c1Like.earlyValue as ObjectivesView
const hundred = fixture.hundred.earlyValue as ObjectivesView

/** the question an answer says it answers, as the text that would ask it */
function questionOfAnswer(view: ObjectivesView): ObjectivesQuestion {
  const text = (bound: { value: number } | null): string | null =>
    bound === null ? null : String(bound.value)
  return {
    x: view.x.key,
    y: view.y.key,
    minPlanningNpv: text(view.constraints.minPlanningNpv),
    maxFirstProductionDay: text(view.constraints.maxFirstProductionDay),
  }
}

describe('the question: what is typed, and what is sent', () => {
  it('an empty bound is no condition, and 0 is a condition', () => {
    expect(parseBound('', 'AMOUNT')).toEqual({ value: null, problem: null })
    expect(parseBound('   ', 'DAYS')).toEqual({ value: null, problem: null })
    expect(parseBound('0', 'AMOUNT')).toEqual({ value: '0', problem: null })
    expect(parseBound('0', 'DAYS')).toEqual({ value: '0', problem: null })
  })

  it('one number has one spelling: what is sent names the question', () => {
    for (const typed of ['400', ' 400 ', '400.0', '4e2', '4E2', '400.000'])
      expect(parseBound(typed, 'DAYS').value, typed).toBe('400')
    expect(parseBound('-0', 'AMOUNT').value).toBe('0')
    expect(parseBound('-0.0', 'DAYS')).toEqual({ value: '0', problem: null })
    expect(parseBound('-5e6', 'AMOUNT').value).toBe('-5000000') // a bound below zero is a bound
    expect(parseBound('0.1', 'AMOUNT').value).toBe('0.1')
    expect(parseBound('697172.9880322252', 'AMOUNT').value).toBe('697172.9880322252')
    expect(parseBound('1e21', 'AMOUNT').value).toBe('1e+21')
  })

  it('a text that is not one finite number is said, and nothing is sent for it', () => {
    for (const typed of [
      '1,000',
      '1_000',
      '+4',
      '.5',
      '400.',
      '0x10',
      'four',
      'NaN',
      'Infinity',
      '-Infinity',
      '1e999',
      '1 2',
      '--1',
      'true',
      '400d',
    ]) {
      const parsed = parseBound(typed, 'AMOUNT')
      expect(parsed.value, typed).toBeNull()
      expect(parsed.problem?.text, typed).toBe(
        '"{value}" is not a number. Write digits only, with a point for decimals.',
      )
    }
    expect(parseBound('-1', 'DAYS')).toEqual({
      value: null,
      problem: { text: 'A number of days cannot be negative.' },
    })
    expect(parseBound('-1', 'AMOUNT').value).toBe('-1')
  })

  it('a bound written as a number that is not 0 is never the condition 0', () => {
    // Independent review 71-01: a double holds each of these as 0. Given the
    // one spelling of a number first, `-1e-400` was sent as the condition 0
    // (the server refuses the text itself with 422) and `1e-400` was "the
    // same question" as an applied 0. The text is judged AS IT IS TYPED.
    const tiny = [
      '1e-400',
      '-1e-400',
      '-2e-324',
      '2e-324',
      '0.1e-323',
      '1E-9999',
      '-0.0001e-320',
      ' 1e-400 ',
      '9.99e-400',
    ]
    for (const kind of ['DAYS', 'AMOUNT'] as const)
      for (const typed of tiny)
        expect(parseBound(typed, kind), `${kind} ${typed}`).toEqual({
          value: null,
          problem: {
            text: '"{value}" is written as a number that is not 0, and is too small to be told from 0 here. Write 0, or a number that is not this small.',
            vars: { value: typed.trim() },
          },
        })
    // 0 however it is written is the condition 0 …
    for (const kind of ['DAYS', 'AMOUNT'] as const)
      for (const typed of ['0', '-0', '0.0', '-0.0e-400', '0e0', '0E+5', '0.000e-999', '-0e400'])
        expect(parseBound(typed, kind), `${kind} ${typed}`).toEqual({ value: '0', problem: null })
    // … and a number a double does hold is itself, however small
    expect(parseBound('5e-324', 'AMOUNT').value).toBe('5e-324')
    expect(parseBound('-5e-324', 'AMOUNT').value).toBe('-5e-324')
    expect(parseBound('1e-320', 'DAYS').value).toBe('1e-320')
    expect(parseBound('0.01', 'DAYS').value).toBe('0.01')
    expect(parseBound('-25.5', 'AMOUNT').value).toBe('-25.5')
    // the form: no question — and NOT the applied one, also when 0 is applied
    for (const [bound, text] of [
      ['maxFirstProductionDay', 'maxDayText'],
      ['minPlanningNpv', 'minNpvText'],
    ] as const) {
      const applied: ObjectivesQuestion = { ...DEFAULT_QUESTION, [bound]: '0' }
      expect(isDirty(formOf(applied), applied)).toBe(false)
      for (const typed of ['1e-400', '-1e-400', '-2e-324']) {
        const form = { ...formOf(applied), [text]: typed }
        const made = questionOf(form)
        expect(made.question, `${bound} ${typed}`).toBeNull()
        expect(made.problems[bound]?.vars, `${bound} ${typed}`).toEqual({ value: typed })
        expect(isDirty(form, applied), `${bound} ${typed}`).toBe(true)
      }
      // written as 0 it IS the applied question
      expect(isDirty({ ...formOf(applied), [text]: '-0.0e-400' }, applied)).toBe(false)
    }
  })

  it('the form is a question only when both bounds read and the objectives differ', () => {
    const form = formOf(DEFAULT_QUESTION)
    expect(questionOf(form).question).toEqual(DEFAULT_QUESTION)
    expect(questionOf({ ...form, minNpvText: '0', maxDayText: '400.0' }).question).toEqual({
      ...DEFAULT_QUESTION,
      minPlanningNpv: '0',
      maxFirstProductionDay: '400',
    })
    const bad = questionOf({ ...form, minNpvText: 'x', maxDayText: '-3' })
    expect(bad.question).toBeNull()
    expect(bad.problems.minPlanningNpv).not.toBeNull()
    expect(bad.problems.maxFirstProductionDay).not.toBeNull()
    expect(questionOf({ ...form, y: form.x }).question).toBeNull()
  })

  it('choosing the other axis’s objective exchanges the two', () => {
    const form = formOf(DEFAULT_QUESTION)
    expect(withAxis(form, 'x', 'planningNpv')).toMatchObject({
      x: 'planningNpv',
      y: 'firstProductionDay',
    })
    expect(withAxis(form, 'y', 'firstProductionDay')).toMatchObject({
      x: 'planningNpv',
      y: 'firstProductionDay',
    })
    expect(withAxis(form, 'y', 'mineDurationDays')).toMatchObject({
      x: 'firstProductionDay',
      y: 'mineDurationDays',
    })
    for (const key of ['planningIrr', 'undiscountedNetCashflow'] as const)
      for (const axis of ['x', 'y'] as const) {
        const made = withAxis(form, axis, key)
        expect(made.x).not.toBe(made.y)
      }
  })

  it('the form is dirty exactly while it is another question than the applied one', () => {
    const applied: ObjectivesQuestion = { ...DEFAULT_QUESTION, maxFirstProductionDay: '400' }
    expect(isDirty(formOf(applied), applied)).toBe(false)
    // another spelling of the same number is the same question
    expect(isDirty({ ...formOf(applied), maxDayText: ' 400.0 ' }, applied)).toBe(false)
    expect(isDirty({ ...formOf(applied), maxDayText: '401' }, applied)).toBe(true)
    expect(isDirty({ ...formOf(applied), maxDayText: '' }, applied)).toBe(true)
    expect(isDirty({ ...formOf(applied), minNpvText: '0' }, applied)).toBe(true)
    expect(isDirty(withAxis(formOf(applied), 'x', 'planningNpv'), applied)).toBe(true)
    // a form that is no question is not the applied question either
    expect(isDirty({ ...formOf(applied), maxDayText: 'soon' }, applied)).toBe(true)
    expect(INITIAL_OBJECTIVES.open).toBe(false) // the view is opened by the person
    expect(isDirty(INITIAL_OBJECTIVES.form, INITIAL_OBJECTIVES.applied)).toBe(false)
  })
})

describe('an answer is read under the whole question, and only as its answer', () => {
  it('the key is the experiment, the run, the axes in their order and every condition', () => {
    const base = objectivesKey('e1', 'r1', DEFAULT_QUESTION)
    expect(base.slice(0, 2)).toEqual(['experiments', 'objectives'])
    const others: ObjectivesQuestion[] = [
      { ...DEFAULT_QUESTION, x: 'planningNpv', y: 'firstProductionDay' }, // the axes exchanged
      { ...DEFAULT_QUESTION, y: 'undiscountedNetCashflow' },
      { ...DEFAULT_QUESTION, minPlanningNpv: '0' }, // 0 is not "no condition"
      { ...DEFAULT_QUESTION, maxFirstProductionDay: '0' },
      { ...DEFAULT_QUESTION, minPlanningNpv: '0', maxFirstProductionDay: '0' },
      { ...DEFAULT_QUESTION, maxFirstProductionDay: '400' },
    ]
    const keys = [
      base,
      objectivesKey('e2', 'r1', DEFAULT_QUESTION),
      objectivesKey('e1', 'r2', DEFAULT_QUESTION),
      ...others.map((question) => objectivesKey('e1', 'r1', question)),
    ].map((key) => JSON.stringify(key))
    expect(new Set(keys).size).toBe(keys.length)
    expect(objectivesKey('e1', 'r1', { ...DEFAULT_QUESTION })).toEqual(base)
    expect(sameQuestion(DEFAULT_QUESTION, { ...DEFAULT_QUESTION })).toBe(true)
    for (const other of others) expect(sameQuestion(DEFAULT_QUESTION, other)).toBe(false)
  })

  it.each(every)('%s answers its own question and no other', (_name, view) => {
    const { experimentId, runId } = view.source
    const asked = questionOfAnswer(view)
    expect(answersQuestion(view, experimentId, runId, asked)).toBe(true)
    expect(answersQuestion(view, experimentId, `${runId}x`, asked)).toBe(false)
    expect(answersQuestion(view, `${experimentId}x`, runId, asked)).toBe(false)
    expect(answersQuestion(view, experimentId, null, asked)).toBe(false)
    expect(answersQuestion(view, experimentId, runId, { ...asked, x: asked.y, y: asked.x })).toBe(
      false,
    )
    // a condition more, a condition less or another bound is another question
    for (const key of ['minPlanningNpv', 'maxFirstProductionDay'] as const) {
      const other = asked[key] === null ? '1' : null
      expect(answersQuestion(view, experimentId, runId, { ...asked, [key]: other })).toBe(false)
      if (asked[key] !== null) {
        const moved = String(Number(asked[key]) + 1)
        expect(answersQuestion(view, experimentId, runId, { ...asked, [key]: moved })).toBe(false)
      }
    }
  })

  it('a saved analysis is named after the run and the question', () => {
    expect(objectivesFilename('e1', 'r1', DEFAULT_QUESTION)).toBe(
      'experiment-e1-run-r1-objectives-firstProductionDay-planningNpv.json',
    )
    expect(
      objectivesFilename('e1', 'r1', {
        x: 'mineDurationDays',
        y: 'undiscountedNetCashflow',
        minPlanningNpv: '-5000000',
        maxFirstProductionDay: '1e+21',
      }),
    ).toBe(
      'experiment-e1-run-r1-objectives-mineDurationDays-undiscountedNetCashflow-npv-min--5000000-day-max-1e_21.json',
    )
  })
})

describe('what a row is: the backend’s answer, named', () => {
  it.each(every)('%s: the states of the rows are the counts the backend gave', (_name, view) => {
    const count = (mark: ObjectiveMark): number =>
      view.rows.filter((row) => markOf(view, row) === mark).length
    expect(count('UNAVAILABLE')).toBe(view.coverage.unavailable)
    expect(count('OUTSIDE')).toBe(view.coverage.outside)
    expect(count('NON_DOMINATED') + count('DOMINATED') + count('UNJUDGED')).toBe(
      view.coverage.eligible,
    )
    if (view.state === 'READY') {
      expect(count('NON_DOMINATED')).toBe(view.coverage.nonDominated)
      expect(count('DOMINATED')).toBe(view.coverage.dominated)
      expect(count('UNJUDGED')).toBe(0)
      expect(
        view.rows.filter((row) => markOf(view, row) === 'NON_DOMINATED').map((row) => row.caseId),
      ).toEqual(view.frontCaseIds)
    } else {
      // nothing is judged: no row is called non-dominated or dominated
      expect(count('NON_DOMINATED') + count('DOMINATED')).toBe(0)
      expect(count('UNJUDGED')).toBe(view.coverage.eligible)
    }
  })

  it('a row is called by its label, its candidate or its position', () => {
    expect(rowTitle(c1.rows[0]!)).toBe(c1.rows[0]!.label)
    const candidate = fixture.design.earlyValue!.rows[0]!
    expect(candidate.label).toBeNull()
    expect(rowTitle(candidate)).toBe(candidate.candidate?.candidateId)
    expect(rowTitle({ ...candidate, candidate: null })).toBe(`#${String(candidate.ordinal)}`)
  })
})

describe('listing: what is shown, never what is answered', () => {
  it.each(every)('%s: no filter, sort or search changes the answer', (_name, view) => {
    const before = JSON.stringify(view)
    const frozen = structuredClone(view)
    for (const filter of [
      'ALL',
      'NON_DOMINATED',
      'DOMINATED',
      'UNJUDGED',
      'OUTSIDE',
      'UNAVAILABLE',
    ] as const)
      for (const sort of ['ORDER', 'X', 'Y'] as const)
        for (const search of ['', '#1', 'no such case']) {
          const listed = listedObjectiveRows(frozen, { filter, sort, search })
          // rows of the answer themselves, each at most once
          expect(listed.every((row) => frozen.rows.includes(row))).toBe(true)
          expect(new Set(listed).size).toBe(listed.length)
          if (filter !== 'ALL')
            expect(listed.every((row) => markOf(frozen, row) === filter)).toBe(true)
        }
    expect(JSON.stringify(frozen)).toBe(before)
    expect(listedObjectiveRows(view, { filter: 'ALL', sort: 'ORDER', search: '' })).toEqual(
      view.rows,
    )
  })

  it('a sort lists the stored values upward and a row without one last', () => {
    const view = fixture.costs.returnValue as ObjectivesView
    const listed = listedObjectiveRows(view, { filter: 'ALL', sort: 'X', search: '' })
    const rates = listed.map((row) => row.values.planningIrr)
    const known = rates.filter((rate): rate is number => rate !== null)
    expect(known).toEqual([...known].sort((a, b) => a - b))
    expect(rates.slice(known.length).every((rate) => rate === null)).toBe(true)
    expect(known.length).toBe(4)
    // rows that tie keep the order of the run
    const tied = listedObjectiveRows(fixture.costs.earlyValue as ObjectivesView, {
      filter: 'ALL',
      sort: 'X',
      search: '',
    })
    expect(tied.map((row) => row.ordinal)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9])
  })

  it('a search finds a case by its name, its position, its candidate or its reason', () => {
    const find = (view: ObjectivesView, search: string): number[] =>
      listedObjectiveRows(view, { filter: 'ALL', sort: 'ORDER', search }).map((row) => row.ordinal)
    expect(find(c1, 'developmentrate=1.2')).toEqual([7, 8, 9])
    expect(find(c1, '#5')).toEqual([5])
    expect(find(fixture.design.earlyValue as ObjectivesView, 'spiral-c')).toEqual([2])
    expect(find(fixture.costs.returnValue as ObjectivesView, 'no_sign_change').length).toBe(5)
    expect(find(fixture.cancelled.earlyValue as ObjectivesView, 'not_run').length).toBe(7)
  })
})

describe('who dominates a row: every case the backend named', () => {
  it('the dominators are rows of the answer, in the order of the run', () => {
    for (const [, view] of every)
      for (const row of view.rows) {
        const dominators = dominatorsOf(view, row)
        expect(dominators.map((other) => other.caseId)).toEqual(row.dominatedByCaseIds)
        const ordinals = dominators.map((other) => other.ordinal)
        expect(ordinals).toEqual([...ordinals].sort((a, b) => a - b))
      }
    // found whatever a filter lists: the first row of the C1-like run has five
    expect(dominatorsOf(c1, c1.rows[0]!).map((row) => row.ordinal)).toEqual([2, 3, 5, 6, 9])
  })

  it('a pair is a row beside ONE case the backend says dominates it — and nothing else', () => {
    const row = c1.rows[0]! // (486.3 d, −9.0 M)
    const second = c1.rows[1]! // the same day, a larger value
    const pair = pairOf(c1, row, second.caseId)
    expect(pair?.other.caseId).toBe(second.caseId)
    expect(pair?.lines.map((line) => [line.axis.key, line.mine, line.theirs, line.same])).toEqual([
      ['firstProductionDay', 486.3, 486.3, true],
      ['planningNpv', -9.0e6, -8.5e6, false],
    ])
    // a case the backend did not name is not put beside the row as its dominator
    expect(pairOf(c1, second, row.caseId)).toBeNull()
    expect(pairOf(c1, row, row.caseId)).toBeNull()
    expect(pairOf(c1, row, 'case_unknown')).toBeNull()
    expect(pairOf(c1, row, null)).toBeNull()
    expect(pairOf(c1, c1.rows[2]!, second.caseId)).toBeNull() // a non-dominated row has none
  })

  it('wherever the two numbers of a pair differ, they are two numbers', () => {
    for (const [, view] of every)
      for (const row of view.rows)
        for (const otherId of row.dominatedByCaseIds) {
          const pair = pairOf(view, row, otherId)
          expect(pair).not.toBeNull()
          // a case that dominates differs in at least one of the two objectives
          expect(pair?.lines.some((line) => line.same === false)).toBe(true)
          expect(pair?.lines.every((line) => line.same !== null)).toBe(true)
        }
  })
})

describe('the plot: a point where the stored numbers are', () => {
  it.each(every)(
    '%s: every compared or left-out row with both numbers is ONE point',
    (_n, view) => {
      const scatter = objectiveScatter(view)
      const drawable = view.rows.filter(
        (row) =>
          row.eligibility !== 'UNAVAILABLE' &&
          row.values[view.x.key] !== null &&
          row.values[view.y.key] !== null,
      )
      expect(scatter.points.map((point) => point.row.caseId)).toEqual(
        drawable.map((row) => row.caseId),
      )
      expect(scatter.points.length + scatter.undrawn.length).toBe(view.rows.length)
      for (const point of scatter.points) {
        // the stored numbers themselves, inside the axes
        expect(point.x).toBe(point.row.values[view.x.key])
        expect(point.y).toBe(point.row.values[view.y.key])
        expect(point.x).toBeGreaterThanOrEqual(scatter.x.low)
        expect(point.x).toBeLessThanOrEqual(scatter.x.high)
        expect(point.y).toBeGreaterThanOrEqual(scatter.y.low)
        expect(point.y).toBeLessThanOrEqual(scatter.y.high)
        expect(point.mark).toBe(markOf(view, point.row))
        expect(point.stack).toContain(point.row.caseId)
      }
      // both axes run the way the numbers do, whichever way is better
      expect(scatter.x.high).toBeGreaterThan(scatter.x.low)
      expect(scatter.y.high).toBeGreaterThan(scatter.y.low)
      expect(scatter.x.ticks).toEqual([...scatter.x.ticks].sort((a, b) => a - b))
    },
  )

  it('cases at the same place are each a point, and each can be reached', () => {
    const scatter = objectiveScatter(hundred)
    const stacked = scatter.points.filter((point) => point.stack.length > 1)
    expect(stacked.length).toBeGreaterThanOrEqual(6)
    for (const point of stacked) {
      const twins = scatter.points.filter((other) => other.x === point.x && other.y === point.y)
      expect(twins.map((twin) => twin.row.caseId)).toEqual(point.stack)
    }
    const stack = stacked[0]!.stack
    // a click on the place goes through all of them, then round again
    let selected: string | null = null
    const visited: string[] = []
    for (let i = 0; i < stack.length + 1; i += 1) {
      selected = nextInStack(stack, selected)
      visited.push(selected)
    }
    expect(visited).toEqual([...stack, stack[0]])
    expect(nextInStack(stack, 'case_elsewhere')).toBe(stack[0])
    expect(nextInStack(['only'], 'only')).toBe('only')
  })

  it('an axis through zero says so; one value alone still has an axis; none has none', () => {
    expect(objectiveScatter(hundred).y.zero).toBe(true)
    expect(objectiveScatter(c1).y.zero).toBe(false) // every value is below zero
    const flat = objectiveScatter(fixture.costs.earlyValue as ObjectivesView)
    expect(flat.x.high).toBeGreaterThan(flat.x.low) // every case on the same day
    const none = objectiveScatter(fixture.c1Like.nonNegative as ObjectivesView)
    expect(none.points.length).toBe(9) // outside a condition: drawn, as left out
    expect(none.points.every((point) => point.mark === 'OUTSIDE')).toBe(true)
    const empty = objectiveScatter({ ...c1, rows: [] })
    expect(empty.points).toEqual([])
    expect(empty.x.ticks).toEqual([0, 1])
    const one = objectiveScatter(fixture.rates.earlyValue as ObjectivesView)
    expect(one.points.length).toBe(1)
    expect(one.undrawn.length).toBe(8)
  })

  it('an axis shows days as they are, an amount in millions and a rate in percent', () => {
    expect(axisScale('DAYS')).toBe(1)
    expect(axisScale('CURRENCY')).toBe(1e6)
    expect(axisScale('FRACTION_PER_YEAR')).toBe(0.01)
  })
})

describe('the browser decides nothing about which case is better', () => {
  it('no module of the view reads which way an objective is better, except to say it', () => {
    for (const file of [
      'objectives.ts',
      'objectivesPlot.tsx',
      'ObjectivesView.tsx',
      'readouts.ts',
    ]) {
      const source = readFileSync(join(__dirname, file), 'utf8')
      const uses = source.split('\n').filter((line) => /\.direction\b/.test(line))
      // the only reading of a direction is its label — or whether there is one
      for (const use of uses) {
        const rest = use
          .replace(/DIRECTION_LABEL\[[\w.?]*\.direction\]/g, '')
          .replace(/[\w.?]*\.direction === null/g, '')
        expect(rest, `${file}: ${use.trim()}`).not.toMatch(/\.direction\b/)
      }
      expect(source).not.toMatch(/dominates\s*\(/)
    }
  })

  it('a refusal is explained by its code and reason, and an unknown one by the server alone', () => {
    expect(
      objectivesRefusalText('EXPERIMENT_OBJECTIVES_UNAVAILABLE', 'CONTRACT_UNSUPPORTED'),
    ).toMatch(/contract this version does not read/)
    expect(
      objectivesRefusalText('EXPERIMENT_OBJECTIVES_UNAVAILABLE', 'CURRENCY_NOT_ESTABLISHED'),
    ).toMatch(/currency of its amounts is not known/)
    expect(objectivesRefusalText('EXPERIMENT_OBJECTIVES_UNAVAILABLE', null)).toMatch(
      /can still be read and exported/,
    )
    // (independent review 71-02) a run kept on inputs without economic
    // assumptions: the cause, what cannot be asked — and what can
    const bare = objectivesRefusalText(
      'EXPERIMENT_OBJECTIVES_UNAVAILABLE',
      'ECONOMICS_NOT_CONFIGURED',
    )
    expect(bare).toBe(NO_ECONOMICS_REFUSAL)
    expect(bare).toMatch(/hold no planning economics assumptions/)
    expect(bare).toMatch(/stores no amount and has no currency/)
    expect(bare).toMatch(/Choose first production and mine duration as the objectives/)
    expect(bare).toMatch(/leave the planning-NPV bound empty/)
    expect(bare).toMatch(/can still be read and exported/)
    expect(bare).not.toBe(
      objectivesRefusalText('EXPERIMENT_OBJECTIVES_UNAVAILABLE', 'CURRENCY_NOT_ESTABLISHED'),
    )
    expect(objectivesRefusalText('EXPERIMENT_RUN_NOT_FINISHED', null)).toMatch(/has not ended/)
    expect(objectivesRefusalText('EXPERIMENT_RECORD_DAMAGED', null)).toMatch(/no analysis file/)
    expect(objectivesRefusalText('VALIDATION_ERROR', null)).toBe(
      'The server refused this question.',
    )
    // (independent review (24E) F7) "did not answer" is said of NO answer only:
    // a 404 or a 500 is something the server answered
    expect(objectivesRefusalText('NO_ANSWER', null)).toMatch(/did not answer this question/)
    for (const code of ['EXPERIMENT_RUN_NOT_FOUND', 'EXPERIMENT_NOT_FOUND', 'HTTP_ERROR', 'X']) {
      expect(objectivesRefusalText(code, null)).toMatch(/answered with a problem/)
      expect(objectivesRefusalText(code, null)).not.toMatch(/did not answer/)
    }
  })

  it('the view is open on an ended run only, and nothing opens it but the person', () => {
    // independent review (24E) F2: left open, the view came up by itself — and
    // asked — the moment a run that was started afterwards ended
    const open: ObjectivesState = { ...INITIAL_OBJECTIVES, open: true, pairCaseId: 'case_x' }
    expect(objectivesWhileRun(open, true)).toBe(open) // an ended run: as it is
    expect(objectivesWhileRun(open, null)).toBe(open) // the run is not known yet
    const going = objectivesWhileRun(open, false)
    expect(going.open).toBe(false)
    expect(going.pairCaseId).toBeNull()
    expect(going.applied).toBe(open.applied) // the question is the person's: kept
    // … and once that run has ended, it is still closed
    expect(objectivesWhileRun(going, true)).toBe(going)
    expect(objectivesWhileRun(INITIAL_OBJECTIVES, false)).toBe(INITIAL_OBJECTIVES)
  })

  it('a new experiment starts without the comparison that was open in another', () => {
    const container = readFileSync(join(__dirname, 'ExperimentsWorkspace.tsx'), 'utf8')
    const created = container.slice(container.indexOf('api.postExperiment('))
    const success = created.slice(created.indexOf('onSuccess'), created.indexOf('onError'))
    expect(success).toMatch(
      /setObjectives\(INITIAL_OBJECTIVES\)[\s\S]*openExperiment\(payload\.experimentId\)/,
    )
    // … and the same when one is opened from the history
    expect(container).toMatch(/if \(experimentId !== openId\) setObjectives\(INITIAL_OBJECTIVES\)/)
    expect(container).toContain('objectivesWhileRun(state, runData === null ? null : runEnded)')
    // a run that was just registered closes it at once — also one that has
    // ended before the page reads it for the first time
    const registered = container.slice(container.indexOf('api.postExperimentRun('))
    expect(registered.slice(0, registered.indexOf('onError'))).toMatch(
      /objectivesWhileRun\(state, false\)[\s\S]*setChosenRunId\(payload\.runId\)/,
    )
  })
})
