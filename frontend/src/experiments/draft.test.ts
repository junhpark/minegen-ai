/**
 * Phase 24D — the draft of a new experiment and the request it makes. The
 * request is what the server is sent, so it is pinned here field by field:
 * what was looked at (the revisions) travels with what was chosen, and one
 * request has one key however often it is sent.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import type { AnalysisSources } from '@/types/analysis'
import type { DesignCandidatesView } from '@/types/experiments'
import {
  designRequest,
  draftReducer,
  INITIAL_DRAFT,
  MAX_AXES,
  MAX_LISTED,
  prepared,
  RequestKeys,
  stepProblems,
  whatIfRequest,
  type CandidateCheck,
  type Draft,
  type DraftAction,
  type MineCheck,
} from './draft'
import { FACTOR_KEYS } from './model'

const fixture = JSON.parse(readFileSync(join(__dirname, 'experiments.fixture.json'), 'utf8')) as {
  candidates: DesignCandidatesView
}
const view = fixture.candidates
const eligible = view.candidates.filter((c) => c.eligible).map((c) => c.candidateId)
const [first, second, third] = eligible as [string, string, string]

const SOURCES: AnalysisSources = {
  scenarioRevision: 'rev-scenario',
  networkRevision: 'rev-network',
  productionRevision: 'rev-production',
  timelineRevision: 'rev-timeline',
  economicsRevision: null,
}

function play(actions: DraftAction[], from: Draft = INITIAL_DRAFT): Draft {
  return actions.reduce(draftReducer, from)
}

const READY: MineCheck = {
  state: 'READY',
  id: 'mine',
  name: 'Mine',
  method: 'LONGHOLE_OPEN_STOPING',
  sources: SOURCES,
  economics: 'AVAILABLE',
  currency: 'USD',
  problem: null,
}
const CANDIDATES: CandidateCheck = { state: 'READY', view, problem: null }

describe('a what-if draft', () => {
  it('starts as the 3 × 3 grid of the two schedule rates', () => {
    const made = whatIfRequest(play([{ type: 'KIND', kind: 'WHAT_IF' }]), SOURCES)
    expect(made.problems).toEqual([])
    expect(made.cases).toHaveLength(9)
    expect(made.request).toEqual({
      kind: 'WHAT_IF',
      expectedScenarioRevision: 'rev-scenario',
      expectedSources: {
        networkRevision: 'rev-network',
        productionRevision: 'rev-production',
        timelineRevision: 'rev-timeline',
        // "there is none" is said, never left out
        economicsRevision: null,
      },
      axes: [
        { key: 'developmentRate', values: [0.8, 1, 1.2] },
        { key: 'miningRate', values: [0.8, 1, 1.2] },
      ],
    })
  })

  it('a name is sent trimmed, and only when there is one', () => {
    const named = play([{ type: 'NAME', name: '  Rates  ' }])
    expect(whatIfRequest(named, SOURCES).request).toMatchObject({ name: 'Rates' })
    expect(whatIfRequest(INITIAL_DRAFT, SOURCES).request).not.toHaveProperty('name')
    const long = play([{ type: 'NAME', name: 'x'.repeat(121) }])
    expect(whatIfRequest(long, SOURCES).problems.map((p) => p.text)).toEqual([
      'The name is longer than 120 characters',
    ])
  })

  it('says which factor a bad value belongs to, and makes no request', () => {
    const bad = play([{ type: 'AXIS_TEXT', index: 1, text: '0.8, x' }])
    const made = whatIfRequest(bad, SOURCES)
    expect(made.request).toBeNull()
    expect(made.problems.map((p) => [p.factor, p.text])).toEqual([
      ['miningRate', '"{value}" is not a number'],
      [
        undefined,
        'Exactly one case must leave every factor at 1 — the baseline. Give 1 once on every axis.',
      ],
    ])
    expect(whatIfRequest(INITIAL_DRAFT, null).request).toBeNull()
  })

  it('axes are added with a factor not yet used — one per factor, as the server accepts — and one always stays', () => {
    const three = play([{ type: 'AXIS_ADD' }])
    expect(three.axes.map((a) => a.key)).toEqual([
      'developmentRate',
      'miningRate',
      'grossRevenuePerMinedTonne',
    ])
    // every factor may be an axis; a tenth axis has no factor left
    const all = play(Array.from({ length: 12 }, () => ({ type: 'AXIS_ADD' }) as const))
    expect(MAX_AXES).toBe(FACTOR_KEYS.length)
    expect(all.axes).toHaveLength(FACTOR_KEYS.length)
    expect(new Set(all.axes.map((a) => a.key))).toEqual(new Set(FACTOR_KEYS))
    const one = play([
      { type: 'AXIS_REMOVE', index: 0 },
      { type: 'AXIS_REMOVE', index: 0 },
    ])
    expect(one.axes.map((a) => a.key)).toEqual(['miningRate'])
    expect(play([{ type: 'AXIS_KEY', index: 0, key: 'discountRate' }]).axes[0]?.key).toBe(
      'discountRate',
    )
  })
})

describe('a what-if written as a list of cases', () => {
  it('the worked examples are definitions a person can change', () => {
    const d120 = whatIfRequest(play([{ type: 'PRESET', preset: 'BASE_D120' }]), SOURCES)
    expect(d120.problems).toEqual([])
    expect(d120.request).toMatchObject({
      kind: 'WHAT_IF',
      cases: [
        { label: 'BASE', factors: {} },
        { label: 'D120', factors: { developmentRate: 1.2 } },
      ],
    })
    expect(d120.request).not.toHaveProperty('axes')
    expect(d120.cases.map((c) => [c.ordinal, c.baseline, c.label])).toEqual([
      [1, true, 'BASE'],
      [2, false, 'D120'],
    ])
    const cost = whatIfRequest(play([{ type: 'PRESET', preset: 'DEVELOPMENT_COST_120' }]), SOURCES)
    expect(cost.request).toMatchObject({
      cases: [
        { label: 'BASE', factors: {} },
        { label: 'C120', factors: { developmentCost: 1.2 } },
      ],
    })
    const grid = whatIfRequest(
      play([
        { type: 'PRESET', preset: 'BASE_D120' },
        { type: 'PRESET', preset: 'GRID_3X3' },
      ]),
      SOURCES,
    )
    expect(grid.request).toHaveProperty('axes')
    expect(grid.request).not.toHaveProperty('cases')
    expect(grid.cases).toHaveLength(9)
  })

  it('the baseline is always case 1, and a written case is never a second baseline or a repeat', () => {
    const list = play([
      { type: 'MODE', mode: 'LIST' },
      { type: 'CASE_ADD' },
      { type: 'CASE_LABEL', index: 1, label: ' both ' },
      { type: 'CASE_FACTOR_TEXT', index: 1, factor: 0, text: '0.9' },
      { type: 'CASE_FACTOR_ADD', index: 1 },
      { type: 'CASE_FACTOR_KEY', index: 1, factor: 1, key: 'discountRate' },
      { type: 'CASE_FACTOR_TEXT', index: 1, factor: 1, text: '1.2' },
    ])
    expect(whatIfRequest(list, SOURCES).request).toMatchObject({
      cases: [
        { label: 'BASE', factors: {} },
        { label: 'D120', factors: { developmentRate: 1.2 } },
        { label: 'both', factors: { developmentRate: 0.9, discountRate: 1.2 } },
      ],
    })
    const second = play([{ type: 'CASE_FACTOR_TEXT', index: 1, factor: 0, text: '1' }], list)
    // a factor written as 1 is a factor left out
    expect(whatIfRequest(second, SOURCES).request).toMatchObject({
      cases: [{}, {}, { factors: { discountRate: 1.2 } }],
    })
    const baseline = play(
      [
        { type: 'CASE_FACTOR_REMOVE', index: 1, factor: 1 },
        { type: 'CASE_FACTOR_TEXT', index: 1, factor: 0, text: '1' },
      ],
      list,
    )
    expect(whatIfRequest(baseline, SOURCES).problems.map((p) => [p.text, p.vars?.n])).toEqual([
      ['Case {n} leaves every factor at 1: that is the baseline, which is already case 1', 3],
    ])
    const repeat = play(
      [
        { type: 'CASE_FACTOR_REMOVE', index: 1, factor: 1 },
        { type: 'CASE_FACTOR_TEXT', index: 1, factor: 0, text: '1.2' },
      ],
      list,
    )
    expect(whatIfRequest(repeat, SOURCES).problems.map((p) => p.text)).toEqual([
      'Case {n} repeats the factors of an earlier case',
    ])
    const bad = play([{ type: 'CASE_FACTOR_TEXT', index: 0, factor: 0, text: '1.2, 1.3' }], list)
    expect(whatIfRequest(bad, SOURCES).problems.map((p) => [p.factor, p.text])).toEqual([
      ['developmentRate', 'Case {n}: one multiplier is needed, more than 0 and at most 10'],
    ])
    expect(whatIfRequest(bad, SOURCES).request).toBeNull()
    // one case always stays beside the baseline
    expect(play([{ type: 'CASE_REMOVE', index: 0 }]).cases).toHaveLength(1)
    expect(play([{ type: 'CASE_REMOVE', index: 0 }], list).cases.map((c) => c.label)).toEqual([
      ' both ',
    ])
  })
})

describe('a design draft', () => {
  const pick = (id: string): DraftAction => ({ type: 'CANDIDATE', candidateId: id, picked: true })

  it('compares exactly two candidates, one of them the baseline', () => {
    const none = play([{ type: 'KIND', kind: 'LAYOUT_CANDIDATE' }])
    expect(designRequest(none, view).problems.map((p) => p.text)).toEqual([
      'Pick exactly two candidates to compare.',
      'Choose which of the two candidates is the baseline.',
    ])
    const two = play([pick(first), pick(second)], none)
    // the first pick is the baseline until another is chosen
    expect(two.baselineCandidateId).toBe(first)
    expect(designRequest(two, view).request).toEqual({
      kind: 'LAYOUT_CANDIDATE',
      expectedScenarioRevision: view.scenarioRevision,
      expectedLayoutRevision: view.layoutRevision,
      candidateIds: [first, second],
      baselineCandidateId: first,
    })
    const other = play([{ type: 'BASELINE', candidateId: second }], two)
    expect(designRequest(other, view).request).toMatchObject({ baselineCandidateId: second })
  })

  it('a third pick replaces the one that is not the baseline', () => {
    const two = play([pick(first), pick(second), { type: 'BASELINE', candidateId: second }])
    const three = play([pick(third)], two)
    expect(three.candidateIds).toEqual([second, third])
    expect(three.baselineCandidateId).toBe(second)
    // taking the baseline out moves the baseline to what is left
    const less = play([{ type: 'CANDIDATE', candidateId: second, picked: false }], three)
    expect(less.candidateIds).toEqual([third])
    expect(less.baselineCandidateId).toBe(third)
    // a candidate that is not picked cannot be the baseline
    expect(play([{ type: 'BASELINE', candidateId: first }], less).baselineCandidateId).toBe(third)
  })

  it('a candidate the catalogue does not offer for comparison is refused before the server is asked', () => {
    const ineligible = view.candidates.find((c) => !c.eligible)
    expect(ineligible).toBeDefined()
    if (ineligible === undefined) return
    const draft = play([pick(first), pick(ineligible.candidateId)])
    const made = designRequest(draft, view)
    expect(made.request).toBeNull()
    expect(made.problems.map((p) => [p.text, p.vars?.candidate])).toEqual([
      ['{candidate} cannot be compared', ineligible.candidateId],
    ])
    const unsupported = designRequest(play([pick(first), pick(second)]), {
      ...view,
      supported: false,
      reasons: ['SHAFTS_DECLARED'],
    })
    expect(unsupported.request).toBeNull()
    expect(unsupported.problems.map((p) => p.text)).toEqual(['SHAFTS_DECLARED'])
  })
})

describe('moving through the flow', () => {
  const at = (step: Draft['step'], more: DraftAction[] = []): Draft =>
    play([{ type: 'STEP', step }, ...more])

  it('nothing is defined without an editable mine that has been read', () => {
    const none: MineCheck = { ...READY, state: 'NONE', id: null, sources: null }
    expect(stepProblems({ draft: INITIAL_DRAFT, mine: none, candidates: CANDIDATES })).toEqual([
      { text: 'Open a mine to define an experiment on it.' },
    ])
    const demo: MineCheck = { ...READY, state: 'DEMO', sources: null }
    expect(stepProblems({ draft: INITIAL_DRAFT, mine: demo, candidates: CANDIDATES })).toEqual([
      { text: 'A demo mine is read-only: no experiment is defined on it.' },
    ])
    const failed: MineCheck = {
      ...READY,
      state: 'FAILED',
      sources: null,
      problem: 'HTTP_ERROR: 500',
    }
    expect(stepProblems({ draft: INITIAL_DRAFT, mine: failed, candidates: CANDIDATES })).toEqual([
      { text: 'HTTP_ERROR: 500' },
    ])
    expect(stepProblems({ draft: INITIAL_DRAFT, mine: READY, candidates: CANDIDATES })).toEqual([])
  })

  it('each step holds until its own decision is made', () => {
    expect(
      stepProblems({ draft: at('KIND'), mine: READY, candidates: CANDIDATES }).map((p) => p.text),
    ).toEqual(['Choose what to compare.'])
    const design = at('KIND', [{ type: 'KIND', kind: 'LAYOUT_CANDIDATE' }])
    expect(stepProblems({ draft: design, mine: READY, candidates: CANDIDATES })).toEqual([])
    const pending: CandidateCheck = { state: 'PENDING', view: null, problem: null }
    expect(
      stepProblems({ draft: design, mine: READY, candidates: pending }).map((p) => p.text),
    ).toEqual(['The layout candidates are being read.'])
    const unsupported: CandidateCheck = {
      state: 'READY',
      view: { ...view, supported: false, reasons: ['CATALOGUE_NOT_SUCCESS'] },
      problem: null,
    }
    expect(
      stepProblems({ draft: design, mine: READY, candidates: unsupported }).map((p) => p.text),
    ).toEqual(['CATALOGUE_NOT_SUCCESS'])
    // a what-if does not wait for the layout candidates
    const factors = at('EDIT', [{ type: 'KIND', kind: 'WHAT_IF' }])
    expect(stepProblems({ draft: factors, mine: READY, candidates: pending })).toEqual([])
    expect(prepared(factors, SOURCES, null).request).not.toBeNull()
    expect(prepared(INITIAL_DRAFT, SOURCES, view).request).toBeNull()
  })

  it('RESET is the first draft again', () => {
    const used = play([
      { type: 'KIND', kind: 'WHAT_IF' },
      { type: 'STEP', step: 'REVIEW' },
      { type: 'NAME', name: 'n' },
    ])
    expect(play([{ type: 'RESET' }], used)).toEqual(INITIAL_DRAFT)
  })
})

describe('request keys', () => {
  it('the same request has the same key; a different request has another', () => {
    let made = 0
    const keys = new RequestKeys(() => `key-${String(++made)}`)
    const body = { scenarioId: 'a', request: { kind: 'WHAT_IF', axes: [1, 2] } }
    expect(keys.keyFor(body)).toBe('key-1')
    // sent again after a lost answer: nothing is made twice
    expect(keys.keyFor({ scenarioId: 'a', request: { kind: 'WHAT_IF', axes: [1, 2] } })).toBe(
      'key-1',
    )
    expect(keys.keyFor({ ...body, scenarioId: 'b' })).toBe('key-2')
    // an answered request is over: the same words again are a new request
    keys.settle()
    expect(keys.keyFor({ ...body, scenarioId: 'b' })).toBe('key-3')
    expect(made).toBe(3)
  })

  it('a run asked for after another run is another request, also with the same body', () => {
    let made = 0
    const keys = new RequestKeys(() => `key-${String(++made)}`)
    // "start": the answer is lost, and it is sent again as it was — one run
    const first = { experimentId: 'e', body: {}, after: null }
    expect(keys.keyFor(first)).toBe('key-1')
    expect(keys.keyFor({ experimentId: 'e', body: {}, after: null })).toBe('key-1')
    // the page has since SEEN the run that key made (it was read again by hand):
    // "run again" is the run after it — never the lost request once more
    expect(keys.keyFor({ experimentId: 'e', body: {}, after: 'run_1' })).toBe('key-2')
    // a retry of that run is yet another request
    expect(keys.keyFor({ experimentId: 'e', body: { retryOf: 'run_1' }, after: 'run_1' })).toBe(
      'key-3',
    )
  })

  it('an explicit list holds as many cases as the server accepts by default', () => {
    expect(MAX_LISTED).toBe(100)
    const many = play([
      { type: 'MODE', mode: 'LIST' },
      ...Array.from({ length: 120 }, () => ({ type: 'CASE_ADD' }) as const),
    ])
    // the baseline is one of the hundred
    expect(many.cases.length + 1).toBe(MAX_LISTED)
  })
})
