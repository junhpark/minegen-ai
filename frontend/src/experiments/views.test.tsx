/**
 * Phase 24D — what the experiment screens SHOW, rendered from what the
 * backend answered (`experiments.fixture.json`) and from copies of it put
 * into each state of the directive's state table. Pure bodies rendered to
 * markup: the baseline is marked in words, a selection is a different mark,
 * a missing number says why, a Planning IRR that is not defined is never
 * 0 %, and every state that limits the numbers is said before them.
 */
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import { KO } from '@/i18n/ko'
import { useLocaleStore } from '@/i18n/locale'
import type {
  DesignCandidatesView,
  DesignRunView,
  ExperimentPage,
  ExperimentView,
  RunView,
  WhatIfRunView,
} from '@/types/experiments'
import { CompareView } from './CompareView'
import { INITIAL_COMPARE, type CompareState } from './compareState'
import {
  INITIAL_DRAFT,
  draftReducer,
  type CandidateCheck,
  type Draft,
  type MineCheck,
} from './draft'
import { ExperimentDetailBody, type DetailProps } from './ExperimentDetail'
import { HistoryBody, type HistoryProps } from './History'
import {
  EXECUTION_LABEL,
  FACTOR_LABEL,
  heatmapOf,
  KIND_LABEL,
  REFUSAL_TEXT,
  rowsOf,
  RUN_STATUS_LABEL,
  type Layout,
} from './model'
import { NewExperimentBody, type WizardProps } from './NewExperiment'
import { RunStatusBadge } from './parts'
import { irrCell, irrPointsText } from './readouts'

interface Fixture {
  candidates: DesignCandidatesView
  list: ExperimentPage
  whatIf: { experiment: ExperimentView; run: WhatIfRunView }
  design: { experiment: ExperimentView; run: DesignRunView }
}
const fixture = JSON.parse(
  readFileSync(join(__dirname, 'experiments.fixture.json'), 'utf8'),
) as Fixture
const { whatIf, design } = fixture
const noop = () => undefined

afterEach(() => useLocaleStore.getState().setLocale('en'))

function compare(
  experiment: ExperimentView,
  run: RunView,
  state: Partial<CompareState> = {},
  layout: Layout = 'WIDE',
): string {
  return renderToStaticMarkup(
    <CompareView
      definition={experiment.definition}
      rows={rowsOf(run)}
      currency={experiment.units.currency}
      budgetUnit={run.budget.unit}
      state={{ ...INITIAL_COMPARE, ...state }}
      onChange={noop}
      layout={layout}
    />,
  )
}

function detail(patch: Partial<DetailProps> = {}): string {
  const props: DetailProps = {
    experiment: whatIf.experiment,
    run: whatIf.run,
    runId: whatIf.run.runId,
    runPending: false,
    onSelectRun: noop,
    onStartRun: noop,
    onCancelRun: noop,
    onExport: noop,
    starting: false,
    cancelling: false,
    exporting: false,
    problem: null,
    rereadProblem: null,
    compare: { ...INITIAL_COMPARE, selectedCaseId: whatIf.run.cases[0]?.caseId ?? null },
    onCompare: noop,
    objectives: null,
    onObjectivesOpen: noop,
    layout: 'WIDE',
    ...patch,
  }
  return renderToStaticMarkup(<ExperimentDetailBody {...props} />)
}

/** every `data-testid="x"` element's opening tag */
function tags(html: string, testId: string): string[] {
  return html.match(new RegExp(`<[^>]*data-testid="${testId}"[^>]*>`, 'g')) ?? []
}

/** a real `disabled` attribute — never the word inside a class name */
function isDisabled(tag: string | undefined): boolean {
  return tag !== undefined && / disabled=""/.test(tag)
}

describe('the comparison of a what-if', () => {
  const ninth = whatIf.run.cases[8]
  const html = compare(whatIf.experiment, whatIf.run, { selectedCaseId: ninth?.caseId ?? null })

  it('is a grid of nine cells, one per case, with the baseline said in words', () => {
    const cells = tags(html, 'experiment-heat-cell')
    expect(cells).toHaveLength(9)
    expect(cells.map((c) => /data-case="([^"]+)"/.exec(c)?.[1])).toEqual(
      whatIf.run.cases.map((c) => c.caseId),
    )
    expect(cells.filter((c) => c.includes('aria-pressed="true"'))).toHaveLength(1)
    expect(cells[8]).toContain('aria-pressed="true"')
    // the baseline is a WORD in its cell — a selection is an outline, never the same mark
    expect(html).toMatch(/data-ordinal="5"[^>]*>.*?Baseline/s)
    expect(cells[4]).not.toContain('outline-lamp')
    expect(cells[8]).toContain('outline-lamp')
  })

  it('lists every case, and the selected row is marked apart from the baseline row', () => {
    const rows = tags(html, 'experiment-row')
    expect(rows).toHaveLength(9)
    expect(rows.filter((r) => r.includes('data-selected="true"'))).toHaveLength(1)
    expect(rows.filter((r) => r.includes('data-baseline="true"'))).toHaveLength(1)
    expect(rows[8]).toContain('data-selected="true"')
    expect(rows[4]).toContain('data-baseline="true"')
    expect(rows[4]).not.toContain('data-selected="true"')
    // the two factors that vary are the two columns; the seven others are not shown
    expect(html).toContain('Development rate ×')
    expect(html).toContain('Mining rate ×')
    expect(html).not.toContain('Discount rate ×')
  })

  it('shows the stored difference, in the units of the summary', () => {
    const stored = ninth?.difference?.planningNpv ?? 0
    expect(stored).toBeGreaterThan(0)
    expect(html).toContain(`vs baseline +${(stored / 1e6).toFixed(2)}`)
    expect(html).toContain('million USD')
    // and the baseline is said to be the baseline, not "+0"
    const base = compare(whatIf.experiment, whatIf.run, {
      selectedCaseId: whatIf.run.baselineCaseId,
    })
    expect(base).toContain('This is the baseline')
    expect(base).not.toContain('vs baseline +')
  })

  it('a Planning IRR that is not defined is "Not defined" with its reason — never 0 %', () => {
    expect(ninth?.outcome?.planningIrr.status).toBe('NOT_DEFINED')
    expect(html).toContain('Not defined · MULTIPLE_SIGN_CHANGES')
    expect(html).not.toMatch(/\b0(\.0+)? %/)
    const irr = ninth?.outcome?.planningIrr
    if (irr === undefined) throw new Error('fixture')
    expect(irrCell({ ...irr, status: 'DEFINED', annualRate: 0.1234, reason: null })).toBe('12.34 %')
    // a difference of two rates is in percentage POINTS
    expect(irrPointsText(0.015)).toBe('+1.5 %p')
    expect(irrPointsText(-0.02)).toBe('−2 %p')
    expect(irrPointsText(null)).toBe('—')
  })

  it('a sort or a filter changes the list, not the plot or the baseline', () => {
    const sorted = compare(whatIf.experiment, whatIf.run, { sort: 'NPV_DESC' })
    const order = tags(sorted, 'experiment-row').map((r) => /data-ordinal="(\d+)"/.exec(r)?.[1])
    expect(order).toEqual(['9', '8', '7', '6', '5', '4', '3', '2', '1'])
    expect(
      tags(sorted, 'experiment-heat-cell').map((c) => /data-ordinal="(\d+)"/.exec(c)?.[1]),
    ).toEqual(['1', '2', '3', '4', '5', '6', '7', '8', '9'])
    const none = compare(whatIf.experiment, whatIf.run, { search: 'nothing like this' })
    expect(tags(none, 'experiment-row')).toHaveLength(0)
    expect(none).toContain('No case matches what is shown. The run still has 9 case(s).')
    expect(tags(none, 'experiment-heat-cell')).toHaveLength(9)
  })

  it('a case without a number is an empty cell and a row that says why', () => {
    const run: RunView = {
      ...whatIf.run,
      cases: whatIf.run.cases.map((c) =>
        c.ordinal === 3
          ? {
              ...c,
              execution: 'ERROR',
              outcome: null,
              difference: null,
              error: {
                code: 'EVALUATION_BUDGET_EXCEEDED',
                stage: 'EVALUATE',
                needed: 30,
                limit: 18,
                scope: 'CASE',
              },
            }
          : c,
      ),
    }
    const shown = compare(whatIf.experiment, run, { selectedCaseId: run.cases[2]?.caseId ?? null })
    expect(shown).toContain('EVALUATE: EVALUATION_BUDGET_EXCEEDED')
    expect(shown).toContain('Execution error')
    expect(tags(shown, 'experiment-heat-cell')[2]).toContain('no number')
    expect(shown).toContain('data-testid="experiment-selected-reason"')
  })

  it('the detail is a column where there is room and a drawer where there is not', () => {
    expect(html).toContain('data-detail="column"')
    const narrow = compare(whatIf.experiment, whatIf.run, {}, 'NARROW')
    expect(narrow).toContain('data-detail="closed"')
    expect(narrow).toContain('data-testid="experiment-detail-open"')
    const opened = compare(whatIf.experiment, whatIf.run, { detail: 'OPEN' }, 'NARROW')
    expect(opened).toContain('data-detail="drawer"')
    expect(opened).toContain('role="dialog"')
    // the drawer can take the keyboard itself (Escape works before anything in it is reached)
    expect(tags(opened, 'experiment-detail-drawer')[0]).toContain('tabindex="-1"')
    const hidden = compare(whatIf.experiment, whatIf.run, { detail: 'CLOSED' }, 'WIDE')
    expect(hidden).toContain('data-detail="closed"')
  })
})

describe('the comparison of two design candidates', () => {
  const other = design.run.cases[1]
  const html = compare(design.experiment, design.run, { selectedCaseId: other?.caseId ?? null })

  it('is a scatter of the two candidates — no grid is made up for it', () => {
    expect(html).toContain('data-plot="SCATTER"')
    expect(tags(html, 'experiment-heat-cell')).toHaveLength(0)
    const points = tags(html, 'experiment-scatter-point')
    expect(points.map((p) => /data-case="([^"]+)"/.exec(p)?.[1])).toEqual(
      design.run.cases.map((c) => c.caseId),
    )
    expect(points.every((p) => p.includes('role="button"') && p.includes('tabindex="0"'))).toBe(
      true,
    )
    expect(html).not.toContain('data-testid="experiment-plot-kind"')
  })

  it('names each candidate, its rank and its gradient, and what the design took', () => {
    for (const c of design.run.cases) expect(html).toContain(c.candidateId)
    expect(html).toContain('#1')
    expect(html).toContain('#3')
    expect(html).toContain('12 %')
    expect(html).toContain('data-testid="experiment-selected-stages"')
    for (const stage of ['RESTORE', 'ACTIVATE', 'LEVELS', 'NETWORK', 'TIMELINE', 'EVALUATE']) {
      expect(html).toContain(stage)
    }
    expect(html).toContain('Private work space used')
  })

  it('shows the stored candidate − baseline difference with its sign', () => {
    const stored = other?.difference?.planningNpv ?? 0
    expect(stored).toBeLessThan(0)
    expect(html).toContain('−USD 26')
    expect(html).toContain('data-testid="experiment-selected-difference"')
  })

  it('a candidate whose design failed is listed with the stage, and is no point', () => {
    const run: DesignRunView = {
      ...design.run,
      status: 'PARTIAL',
      cases: design.run.cases.map((c) =>
        c.ordinal === 2
          ? {
              ...c,
              execution: 'ERROR',
              outcome: null,
              difference: null,
              error: {
                code: 'STAGE_FAILED',
                stage: 'LEVELS',
                needed: null,
                limit: null,
                scope: null,
              },
            }
          : c,
      ),
    }
    const shown = compare(design.experiment, run, { selectedCaseId: run.cases[1]?.caseId ?? null })
    expect(tags(shown, 'experiment-scatter-point')).toHaveLength(1)
    expect(shown).toContain('1 case(s) are not plotted because they have no number:')
    expect(shown).toContain('LEVELS: STAGE_FAILED')
  })
})

describe('one experiment: the states that limit its numbers', () => {
  it('a sound experiment says nothing before its numbers', () => {
    const html = detail()
    expect(html).toContain('data-testid="experiment-detail"')
    expect(html).toContain('Schedule rates 3 x 3')
    for (const id of ['integrity', 'inputs', 'source', 'newruns', 'cancel', 'run']) {
      expect(html, id).not.toContain(`data-testid="experiment-notice-${id}"`)
    }
    expect(html).toContain('data-testid="experiment-export-csv"')
    expect(html).toContain('data-testid="experiment-export-json"')
    expect(html).toContain('9 with numbers · 0 not available')
  })

  it('damaged records, damaged inputs and a mine that changed are said', () => {
    const experiment: ExperimentView = {
      ...whatIf.experiment,
      integrity: { state: 'DAMAGED', problems: ['run.json does not match its digest'] },
      inputs: {
        state: 'DAMAGED',
        checked: 'PRESENCE_AND_SIZE',
        problems: ['arrays.npz is missing'],
      },
      source: {
        ...whatIf.experiment.source,
        relation: 'CHANGED',
        differences: [
          {
            file: 'scenario.json',
            recorded: { name: 'scenario.json', present: true, revision: 'a' },
            current: { name: 'scenario.json', present: true, revision: 'b' },
          },
        ],
      },
    }
    const html = detail({ experiment })
    expect(html).toContain('run.json does not match its digest')
    expect(html).toContain('arrays.npz is missing')
    expect(html).toContain('The mine has changed since these inputs were kept.')
    expect(html).toContain('scenario.json')
    expect(tags(html, 'experiment-notice-integrity')[0]).toContain('role="alert"')
  })

  it('a refused re-read is said beside the last answer; nothing is said when there is none', () => {
    expect(detail()).not.toContain('experiment-reread-problem')
    const html = detail({
      rereadProblem: 'EXPERIMENT_RECORD_DAMAGED: the record of this experiment cannot be read',
    })
    const notice = tags(html, 'experiment-reread-problem')[0] ?? ''
    expect(notice).toContain('role="alert"')
    expect(html).toContain('This experiment could not be read again.')
    expect(html).toContain(
      'EXPERIMENT_RECORD_DAMAGED: the record of this experiment cannot be read',
    )
    // what was read before is still there, under the notice
    expect(html.indexOf('experiment-reread-problem')).toBeLessThan(
      html.indexOf('experiment-runbar'),
    )
  })

  it('a deleted mine and an unknown relation are told apart', () => {
    const gone = detail({
      experiment: {
        ...whatIf.experiment,
        source: { ...whatIf.experiment.source, relation: 'DELETED' },
      },
    })
    expect(gone).toContain('The mine these inputs were taken from no longer exists.')
    const unknown = detail({
      experiment: {
        ...whatIf.experiment,
        source: {
          ...whatIf.experiment.source,
          relation: 'UNKNOWN',
          reason: 'the mine could not be read',
        },
        inputs: { state: 'UNKNOWN', checked: 'PRESENCE_AND_SIZE', problems: ['store busy'] },
      },
    })
    expect(unknown).toContain(
      'Whether the mine still matches the kept inputs could not be determined.',
    )
    expect(unknown).toContain('the mine could not be read')
    expect(unknown).toContain('The kept inputs could not be checked.')
  })

  it('an unsupported contract is readable and exportable, and cannot be run again', () => {
    const html = detail({
      experiment: {
        ...whatIf.experiment,
        newRuns: {
          ...whatIf.experiment.newRuns,
          allowed: false,
          code: 'EXPERIMENT_CONTRACT_UNSUPPORTED',
          reasons: ['evaluation contract fixed-inputs-v0'],
        },
      },
    })
    expect(html).toContain(REFUSAL_TEXT.EXPERIMENT_CONTRACT_UNSUPPORTED)
    expect(html).toContain('evaluation contract fixed-inputs-v0')
    expect(isDisabled(tags(html, 'experiment-start-run')[0])).toBe(true)
    expect(html).toContain('data-testid="experiment-export-csv"')
    expect(tags(html, 'experiment-row')).toHaveLength(9)
  })

  it('a run that waits or runs shows where it is, can be stopped, and offers no file', () => {
    const queued: RunView = {
      ...whatIf.run,
      status: 'QUEUED',
      finishedAt: null,
      cases: whatIf.run.cases.map((c) => ({
        ...c,
        execution: 'PENDING',
        outcome: null,
        difference: null,
      })),
    }
    const waiting = detail({ run: queued })
    expect(waiting).toContain('data-status="QUEUED"')
    expect(waiting).toContain('Waiting')
    expect(waiting).toContain('0 of 9 cases done')
    expect(waiting).toContain('data-testid="experiment-cancel-run"')
    // a file is made only from a run that has ended: offered, and not yet possible
    expect(isDisabled(tags(waiting, 'experiment-export-csv')[0])).toBe(true)
    expect(isDisabled(tags(waiting, 'experiment-export-json')[0])).toBe(true)
    expect(isDisabled(tags(detail(), 'experiment-export-csv')[0])).toBe(false)
    const running: DesignRunView = {
      ...design.run,
      status: 'RUNNING',
      finishedAt: null,
      current: {
        ordinal: 2,
        caseId: design.run.cases[1]?.caseId ?? '',
        candidateId: design.run.cases[1]?.candidateId ?? '',
        stage: 'NETWORK',
      },
      cases: design.run.cases.map((c) =>
        c.ordinal === 2 ? { ...c, execution: 'PENDING', outcome: null, difference: null } : c,
      ),
    }
    const going = detail({ experiment: design.experiment, run: running, runId: running.runId })
    expect(going).toContain('In progress')
    expect(going).toContain('1 of 2 cases done')
    expect(going).toContain('candidate 2 · NETWORK')
    // a run of this experiment has not ended: no second one is registered
    expect(isDisabled(tags(going, 'experiment-start-run')[0])).toBe(true)
  })

  it('"stop accepted" is not "cancelled"', () => {
    const asked: RunView = {
      ...whatIf.run,
      status: 'RUNNING',
      finishedAt: null,
      cancelRequested: true,
    }
    const accepted = detail({ run: asked })
    expect(accepted).toContain('The request to stop was accepted.')
    expect(accepted).toContain('Stop requested')
    expect(accepted).toContain('data-status="RUNNING"')
    expect(accepted).not.toContain('This run was cancelled.')
    const cancelled: RunView = {
      ...whatIf.run,
      status: 'CANCELLED',
      reasonCode: 'CANCELLED_BY_REQUEST',
      cancelRequested: true,
      cases: whatIf.run.cases.map((c) =>
        c.ordinal > 2 ? { ...c, execution: 'NOT_RUN', outcome: null, difference: null } : c,
      ),
    }
    const ended = detail({ run: cancelled })
    expect(ended).toContain('data-status="CANCELLED"')
    expect(ended).toContain('This run was cancelled.')
    expect(ended).toContain('CANCELLED_BY_REQUEST')
    expect(ended).not.toContain('The request to stop was accepted.')
    expect(ended).not.toContain('data-testid="experiment-cancel-run"')
    expect(ended).toContain('Retry this run')
  })

  it("a refusal is shown in the server's words with what it means", () => {
    for (const [code, message] of [
      ['EXPERIMENT_STORE_UNAVAILABLE', 'another process owns the store'],
      ['EXPERIMENT_STORAGE_INSUFFICIENT', 'needs 12 MB, 3 MB free'],
      ['EXPERIMENT_REQUEST_KEY_CONFLICT', 'the key names another request'],
    ] as const) {
      const html = detail({ problem: { code, message, action: 'RUN' } })
      expect(html).toContain(REFUSAL_TEXT[code])
      expect(html).toContain(`${code}: ${message}`)
    }
    const other = detail({
      problem: { code: 'NO_ANSWER', message: 'Failed to fetch', action: 'RUN' },
    })
    expect(other).toContain('The server refused the request.')
    expect(other).toContain('NO_ANSWER: Failed to fetch')
  })

  it('an experiment that was never run has its inputs and one emphasised action', () => {
    const html = detail({
      experiment: { ...whatIf.experiment, runs: [] },
      run: null,
      runId: null,
    })
    expect(html).toContain('data-testid="experiment-no-run"')
    expect(tags(html, 'experiment-start-run')[0]).toContain('data-emphasis="emphasis"')
    expect(html).toContain('Start the run')
    expect(html).not.toContain('data-testid="experiment-compare"')
    // never the shell's primary: the workflow keeps its one primary action
    expect(html).not.toContain('data-variant="primary"')
  })
})

describe('the history', () => {
  const base: HistoryProps = {
    items: fixture.list.items,
    mine: { id: 'mine', name: 'Mine' },
    scope: 'MINE',
    onScope: noop,
    selectedId: null,
    onOpen: noop,
    onNew: noop,
    newBlocked: null,
    hasMore: false,
    onMore: noop,
    pending: false,
    loadingMore: false,
    problem: null,
    emphasiseNew: true,
    search: '',
    onSearch: noop,
  }

  it('lists the kept experiments with their kind and the state of their latest run', () => {
    const html = renderToStaticMarkup(<HistoryBody {...base} />)
    const items = tags(html, 'experiment-history-item')
    expect(items.map((i) => /data-experiment="([^"]+)"/.exec(i)?.[1])).toEqual(
      fixture.list.items.map((i) => i.experimentId),
    )
    expect(html).toContain('Rank 1 against rank 3')
    expect(html).toContain('Design candidate comparison')
    expect(html).toContain('Factor experiment')
    expect(tags(html, 'experiment-run-status')).toHaveLength(2)
    expect(tags(html, 'experiment-new')[0]).toContain('data-emphasis="emphasis"')
  })

  it("works with no mine open: every mine's experiments, and no new one", () => {
    const html = renderToStaticMarkup(
      <HistoryBody
        {...base}
        mine={null}
        newBlocked="Open a mine to define an experiment on it."
        emphasiseNew={false}
      />,
    )
    expect(html).toContain('No mine is open: the kept experiments of every mine are listed')
    expect(tags(html, 'experiment-history-item')).toHaveLength(2)
    expect(html).toContain(fixture.list.items[0]?.scenarioId ?? 'missing')
    expect(isDisabled(tags(html, 'experiment-new')[0])).toBe(true)
    expect(html).not.toContain('data-testid="experiments-scope-mine"')
  })

  it('says when nothing is kept, when a damaged one is listed, and when there are more', () => {
    const empty = renderToStaticMarkup(<HistoryBody {...base} items={[]} />)
    expect(empty).toContain('No experiment is kept for this mine yet.')
    const first = fixture.list.items[0]
    if (first === undefined) throw new Error('fixture')
    const html = renderToStaticMarkup(
      <HistoryBody
        {...base}
        items={[{ ...first, integrity: 'DAMAGED', latestRun: null }]}
        hasMore
        problem="EXPERIMENT_STORE_UNAVAILABLE: another process owns the store"
      />,
    )
    expect(html).toContain('Damaged')
    expect(html).toContain('Not run yet')
    expect(html).toContain('data-testid="experiments-more"')
    expect(html).toContain('EXPERIMENT_STORE_UNAVAILABLE: another process owns the store')
  })
})

describe('defining a new experiment', () => {
  const READY: MineCheck = {
    state: 'READY',
    id: 'mine',
    name: 'Mine',
    method: 'LONGHOLE_OPEN_STOPING',
    currency: 'USD',
    sources: {
      scenarioRevision: 'rev-scenario',
      networkRevision: 'n',
      productionRevision: 'p',
      timelineRevision: 't',
      economicsRevision: 'e',
    },
    economics: 'AVAILABLE',
    problem: null,
  }
  const CANDIDATES: CandidateCheck = { state: 'READY', view: fixture.candidates, problem: null }
  const wizard = (draft: Draft, patch: Partial<WizardProps> = {}): string =>
    renderToStaticMarkup(
      <NewExperimentBody
        draft={draft}
        dispatch={noop}
        mine={READY}
        candidates={CANDIDATES}
        onFreeze={noop}
        freezing={false}
        problem={null}
        onClose={noop}
        {...patch}
      />,
    )
  const at = (...actions: Parameters<typeof draftReducer>[1][]): Draft =>
    actions.reduce(draftReducer, INITIAL_DRAFT)

  it('starts by showing the mine that will be copied, and what a copy means', () => {
    const html = wizard(INITIAL_DRAFT)
    expect(html).toContain('data-step="MINE"')
    expect(html).toContain('rev-scenario')
    expect(html).toContain('This experiment does not change the source mine.')
    expect(html).toContain('LONGHOLE_OPEN_STOPING')
    expect(isDisabled(tags(html, 'experiment-wizard-next')[0])).toBe(false)
    expect(html).not.toContain('data-testid="experiment-freeze"')
    const steps = html.match(/data-state="(done|current|ahead)"/g) ?? []
    expect(steps).toEqual([
      'data-state="current"',
      'data-state="ahead"',
      'data-state="ahead"',
      'data-state="ahead"',
    ])
  })

  it('without an editable mine nothing can be defined — and says why', () => {
    const none = wizard(INITIAL_DRAFT, {
      mine: { ...READY, state: 'NONE', id: null, name: null, sources: null },
    })
    expect(none).toContain('Open a mine to define an experiment on it.')
    expect(isDisabled(tags(none, 'experiment-wizard-next')[0])).toBe(true)
    const demo = wizard(INITIAL_DRAFT, { mine: { ...READY, state: 'DEMO', sources: null } })
    expect(demo).toContain('A demo mine is read-only: no experiment is defined on it.')
  })

  it('offers the two kinds, and says why a design comparison is not possible on a mine', () => {
    const html = wizard(at({ type: 'STEP', step: 'KIND' }))
    expect(html).toContain('data-testid="experiment-kind-WHAT_IF"')
    expect(html).toContain('data-testid="experiment-kind-LAYOUT_CANDIDATE"')
    expect(isDisabled(tags(html, 'experiment-wizard-next')[0])).toBe(true)
    const blocked = wizard(at({ type: 'STEP', step: 'KIND' }), {
      candidates: {
        state: 'READY',
        view: { ...fixture.candidates, supported: false, reasons: ['SHAFTS_DECLARED'] },
        problem: null,
      },
    })
    expect(blocked).toContain('Not possible on this mine:')
    expect(blocked).toContain('SHAFTS_DECLARED')
    expect(isDisabled(tags(blocked, 'experiment-kind-LAYOUT_CANDIDATE')[0])).toBe(true)
    expect(isDisabled(tags(blocked, 'experiment-kind-WHAT_IF')[0])).toBe(false)
  })

  it('edits factors with what is wrong said beside them', () => {
    const good = wizard(at({ type: 'KIND', kind: 'WHAT_IF' }, { type: 'STEP', step: 'EDIT' }))
    expect(good).toContain('data-testid="experiment-axis-values-0"')
    expect(good).toContain('9 cases')
    expect(good).not.toContain('data-testid="experiment-wizard-problems"')
    const bad = wizard(
      at(
        { type: 'KIND', kind: 'WHAT_IF' },
        { type: 'STEP', step: 'EDIT' },
        { type: 'AXIS_TEXT', index: 0, text: '0.8, 12' },
      ),
    )
    expect(bad).toContain('Development rate: 12 is outside the range: more than 0, at most 10')
    expect(isDisabled(tags(bad, 'experiment-wizard-next')[0])).toBe(true)
  })

  it('picks two eligible candidates; the others are counted, not offered', () => {
    const eligible = fixture.candidates.candidates.filter((c) => c.eligible)
    const [a, b] = eligible as [(typeof eligible)[number], (typeof eligible)[number]]
    const html = wizard(
      at(
        { type: 'KIND', kind: 'LAYOUT_CANDIDATE' },
        { type: 'STEP', step: 'EDIT' },
        { type: 'CANDIDATE', candidateId: a.candidateId, picked: true },
        { type: 'CANDIDATE', candidateId: b.candidateId, picked: true },
      ),
    )
    const options = tags(html, 'experiment-candidate-option').filter((o) =>
      o.includes('data-eligible="true"'),
    )
    // the others are listed too, with why — and cannot be picked
    const others = tags(html, 'experiment-candidate-option').filter((o) =>
      o.includes('data-eligible="false"'),
    )
    expect(others).toHaveLength(fixture.candidates.candidates.length - eligible.length)
    expect(html).toContain('Cannot be compared:')
    expect(options).toHaveLength(eligible.length)
    expect(options.filter((o) => o.includes('data-picked="true"'))).toHaveLength(2)
    expect(html).toContain(
      `${String(fixture.candidates.candidates.length - eligible.length)} other candidate(s) of the catalogue cannot be compared`,
    )
    expect(html).toContain('Selected in the mine')
    expect(isDisabled(tags(html, 'experiment-wizard-next')[0])).toBe(false)
  })

  it('the review shows exactly what will be kept, and keeping is the one action', () => {
    const html = wizard(
      at(
        { type: 'KIND', kind: 'WHAT_IF' },
        { type: 'STEP', step: 'REVIEW' },
        { type: 'NAME', name: 'Rates' },
      ),
    )
    expect(
      (html.match(/data-baseline="(true|false)"/g) ?? []).filter((m) => m.includes('true')),
    ).toHaveLength(1)
    expect(html.match(/data-baseline=/g)).toHaveLength(9)
    expect(html).toContain('developmentRate ×0.8, miningRate ×0.8')
    expect(tags(html, 'experiment-freeze')[0]).toContain('data-emphasis="emphasis"')
    expect(html).toContain('Keep the inputs')
    expect(html).not.toContain('data-testid="experiment-wizard-next"')
    const refused = wizard(
      at({ type: 'KIND', kind: 'WHAT_IF' }, { type: 'STEP', step: 'REVIEW' }),
      {
        problem: { code: 'ANALYSIS_SOURCES_CHANGED', message: 'the mine changed', action: 'RUN' },
        freezing: true,
      },
    )
    expect(refused).toContain('ANALYSIS_SOURCES_CHANGED: the mine changed')
    expect(refused).toContain('Keeping the inputs…')
    expect(isDisabled(tags(refused, 'experiment-freeze')[0])).toBe(true)
  })
})

describe('Korean', () => {
  /** the English strings the experiment screens pass to tr(), from their source */
  function sourceStrings(): string[] {
    const dir = __dirname
    const found = new Set<string>()
    const literal = /'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)"/g
    for (const name of readdirSync(dir)) {
      if (!/\.tsx?$/.test(name) || name.includes('.test.')) continue
      const text = readFileSync(join(dir, name), 'utf8')
      // every literal inside a tr( … ) call
      let at = 0
      for (;;) {
        at = text.indexOf('tr(', at)
        if (at < 0) break
        const before = text[at - 1] ?? ' '
        if (/[\w.]/.test(before)) {
          at += 3
          continue
        }
        let depth = 0
        let end = at + 2
        for (; end < text.length; end++) {
          const ch = text[end]
          if (ch === '(') depth++
          else if (ch === ')' && --depth === 0) break
          else if (ch === "'" || ch === '"') {
            literal.lastIndex = end
            const m = literal.exec(text)
            if (m !== null && m.index === end) end = literal.lastIndex - 1
          }
        }
        for (const m of text.slice(at, end).matchAll(new RegExp(literal.source, 'g')))
          found.add((m[1] ?? m[2] ?? '').replace(/\\'/g, "'"))
        at = end
      }
      // labels handed to <Field>, <SummaryCard> and <Identifier>, and problems
      for (const m of text.matchAll(/\blabel="([^"]+)"/g)) found.add(m[1] ?? '')
      for (const m of text.matchAll(/\btext:\s*'((?:[^'\\]|\\.)*)'/g))
        found.add((m[1] ?? '').replace(/\\'/g, "'"))
    }
    return [...found]
  }

  it('every string of the experiment screens has a Korean entry', () => {
    const labels = [
      ...Object.values(FACTOR_LABEL),
      ...Object.values(RUN_STATUS_LABEL),
      ...Object.values(EXECUTION_LABEL),
      ...Object.values(KIND_LABEL),
      ...Object.values(REFUSAL_TEXT),
      'Available',
      'Not available',
      'Evaluation failed',
      'The Experiments workspace could not be loaded',
      'Experiments',
      'Compare',
      'Candidate ID',
    ]
    // a UI string has a space or starts with a capital; the rest are identifiers and values
    const strings = sourceStrings().filter(
      (s) => /[a-z]/.test(s) && (/\s/.test(s) || /^[A-Z][a-z]/.test(s)),
    )
    expect(strings.length).toBeGreaterThan(120)
    const missing = [...new Set([...labels, ...strings])].filter((s) => KO[s] === undefined)
    expect(missing).toEqual([])
    // the lower-case single words the screens show
    for (const word of ['days', 'million', 'ended', 'absent']) expect(KO[word], word).toBeDefined()
  })

  it("the run states are the glossary's words, and the Walk key is left alone", () => {
    expect(KO.Waiting).toBe('대기 중')
    expect(KO['In progress']).toBe('실행 중')
    expect(KO['Not defined']).toBe('미정의')
    expect(KO['Ramp gradient']).toBe('램프 구배')
    expect(KO.Run).toBe('달리기')
    useLocaleStore.getState().setLocale('ko')
    expect(renderToStaticMarkup(<RunStatusBadge status="QUEUED" />)).toContain('대기 중')
    expect(renderToStaticMarkup(<RunStatusBadge status="RUNNING" />)).toContain('실행 중')
    const html = compare(whatIf.experiment, whatIf.run, {
      selectedCaseId: whatIf.run.cases[8]?.caseId ?? null,
    })
    expect(html).toContain('미정의 · MULTIPLE_SIGN_CHANGES')
    expect(html).toContain('기준 대비')
    expect(html).toContain('굴진 속도 ×')
    expect(html).toContain('백만 USD')
    expect(html).not.toContain('달리기')
  })
})

describe('what the directive asks of the table and the plot', () => {
  it('lists a hundred cases in the experiment order, with the baseline where it was defined', () => {
    const first = whatIf.run.cases[0]
    if (first === undefined) throw new Error('fixture')
    const cases = Array.from({ length: 100 }, (_, index) => ({
      ...first,
      caseId: `case_${String(index + 1).padStart(4, '0')}`,
      ordinal: index + 1,
      label: `L${String(index + 1)}`,
      baseline: index === 41,
    }))
    const run: RunView = {
      ...whatIf.run,
      baselineCaseId: 'case_0042',
      cases,
      counts: { ...whatIf.run.counts, total: 100, available: 100 },
    }
    const definition = {
      ...whatIf.experiment.definition,
      axes: null,
    } as ExperimentView['definition']
    const html = compare({ ...whatIf.experiment, definition }, run, { selectedCaseId: 'case_0100' })
    const rows = tags(html, 'experiment-row')
    expect(rows).toHaveLength(100)
    expect(rows.map((r) => /data-ordinal="(\d+)"/.exec(r)?.[1])).toEqual(
      Array.from({ length: 100 }, (_, index) => String(index + 1)),
    )
    expect(rows[41]).toContain('data-baseline="true"')
    expect(rows[99]).toContain('data-selected="true"')
    expect(html).toContain('100 of 100 listed')
    // an explicit list is a table and a scatter: no grid is made up for it
    expect(html).toContain('data-plot="SCATTER"')
    expect(tags(html, 'experiment-heat-cell')).toHaveLength(0)
    expect(tags(html, 'experiment-scatter-point')).toHaveLength(100)
    expect(html).toContain('data-testid="experiment-goto-baseline"')
    expect(isDisabled(tags(html, 'experiment-reset-view')[0])).toBe(true)
    const moved = compare({ ...whatIf.experiment, definition }, run, { sort: 'NPV_DESC' })
    expect(isDisabled(tags(moved, 'experiment-reset-view')[0])).toBe(false)
  })

  it('the table carries the end day, the reason and the order number of every case', () => {
    const html = compare(whatIf.experiment, whatIf.run)
    for (const heading of ['State', 'Planning IRR', 'End day', 'Reason']) {
      expect(html).toContain(`>${heading}</th>`)
    }
    const ninth = whatIf.run.cases[8]
    expect(html).toContain(`${(ninth?.outcome?.endDay ?? 0).toFixed(1)} d`)
    expect(html).toContain('#9')
    expect(html).toContain('Rows: Development rate. Columns: Mining rate.')
    expect(html).toMatch(/A brighter cell is a larger value: [\d.]+ to [\d.]+ million USD\./)
  })

  it('a budget refusal says what was needed, the limit, its scope and its unit', () => {
    const run: RunView = {
      ...whatIf.run,
      cases: whatIf.run.cases.map((c) =>
        c.ordinal === 3
          ? {
              ...c,
              execution: 'ERROR',
              outcome: null,
              difference: null,
              error: {
                code: 'EVALUATION_BUDGET_EXCEEDED',
                stage: 'EVALUATE',
                needed: 30000,
                limit: 20000,
                scope: 'CASE',
              },
            }
          : c,
      ),
    }
    const html = compare(whatIf.experiment, run, { selectedCaseId: run.cases[2]?.caseId ?? null })
    expect(html).toContain(
      'Needed 30,000, the limit is 20,000 (for one case, unit CASHFLOW_BUCKETS).',
    )
    // the cases after it were evaluated as ever
    expect(
      tags(html, 'experiment-row').filter((r) => r.includes('data-execution="COMPLETED"')),
    ).toHaveLength(8)
  })

  it('a baseline without numbers empties the differences and says why — nothing is made up', () => {
    const run: RunView = {
      ...whatIf.run,
      cases: whatIf.run.cases.map((c) =>
        c.baseline
          ? {
              ...c,
              execution: 'DAMAGED',
              outcome: null,
              difference: null,
              problem: 'digest mismatch',
            }
          : {
              ...c,
              difference:
                c.difference === null
                  ? null
                  : {
                      ...c.difference,
                      planningNpv: null,
                      mineDurationDays: null,
                      firstProductionDay: null,
                      endDay: null,
                      planningIrrAnnualRate: null,
                      reason: 'BASELINE_NOT_AVAILABLE',
                    },
            },
      ),
    }
    const html = compare(whatIf.experiment, run, { selectedCaseId: run.cases[8]?.caseId ?? null })
    expect(html).toContain('BASELINE_NOT_AVAILABLE')
    expect(html).toContain('Stored result damaged')
    expect(html).toContain('digest mismatch')
    // the case's own numbers are still its own; no difference is shown as a number
    expect(html).toContain(
      `USD ${Math.round(run.cases[8]?.outcome?.planningNpv ?? 0).toLocaleString('en-US')}`,
    )
    expect(html).not.toMatch(/vs baseline [+−±]\d/)
    expect(html).not.toMatch(/[+−]USD/)
  })

  it('three axes are shown as a slice, and the slice says where it is cut', () => {
    const definition = whatIf.experiment.definition
    if (definition.kind !== 'WHAT_IF' || definition.axes === null) throw new Error('fixture')
    const third = { key: 'discountRate' as const, values: [0.8, 1], unit: 'FACTOR' as const }
    const cases = whatIf.run.cases.flatMap((c) =>
      third.values.map((value, k) => ({
        ...c,
        caseId: `${c.caseId}_${String(k)}`,
        baseline: c.baseline && value === 1,
        factors: { ...c.factors, discountRate: value },
      })),
    )
    const run: RunView = { ...whatIf.run, cases: cases.map((c, i) => ({ ...c, ordinal: i + 1 })) }
    const experiment: ExperimentView = {
      ...whatIf.experiment,
      definition: { ...definition, axes: [...definition.axes, third] },
    }
    const rows = rowsOf(run)
    // held at 1 — the baseline's value — until another is chosen
    const resting = heatmapOf(experiment.definition, rows, 'planningNpv')
    expect(resting?.fixed).toEqual([{ key: 'discountRate', values: [0.8, 1], index: 1 }])
    expect(resting?.cells.flat().every((cell) => cell.row.factors?.discountRate === 1)).toBe(true)
    const other = heatmapOf(experiment.definition, rows, 'planningNpv', [0])
    expect(other?.cells.flat().every((cell) => cell.row.factors?.discountRate === 0.8)).toBe(true)
    expect(other?.cells[2]?.[1]?.row.factors).toMatchObject({ developmentRate: 1.2, miningRate: 1 })
    const html = compare(experiment, run)
    expect(html).toContain('data-testid="experiment-slice"')
    expect(html).toContain('A slice of the experiment at')
    expect(tags(html, 'experiment-heat-cell')).toHaveLength(9)
    expect(tags(html, 'experiment-row')).toHaveLength(18)
  })

  it('the history is narrowed by a search without asking the server', () => {
    const base: HistoryProps = {
      items: fixture.list.items,
      mine: null,
      scope: 'ALL',
      onScope: noop,
      selectedId: null,
      onOpen: noop,
      onNew: noop,
      newBlocked: null,
      hasMore: false,
      onMore: noop,
      pending: false,
      loadingMore: false,
      problem: null,
      emphasiseNew: false,
      search: 'rank 1',
      onSearch: noop,
    }
    const html = renderToStaticMarkup(<HistoryBody {...base} />)
    expect(tags(html, 'experiment-history-item')).toHaveLength(1)
    expect(html).toContain('1 of 2 listed')
  })

  it('the worked examples and the two ways of writing a what-if are offered', () => {
    const draft = [
      { type: 'KIND', kind: 'WHAT_IF' } as const,
      { type: 'STEP', step: 'EDIT' } as const,
      { type: 'PRESET', preset: 'BASE_D120' } as const,
    ].reduce(draftReducer, INITIAL_DRAFT)
    const html = renderToStaticMarkup(
      <NewExperimentBody
        draft={draft}
        dispatch={noop}
        mine={{
          state: 'READY',
          id: 'mine',
          name: 'Mine',
          method: 'LONGHOLE_OPEN_STOPING',
          currency: 'USD',
          sources: {
            scenarioRevision: 'r',
            networkRevision: 'n',
            productionRevision: 'p',
            timelineRevision: 't',
            economicsRevision: 'e',
          },
          economics: 'AVAILABLE',
          problem: null,
        }}
        candidates={{ state: 'READY', view: fixture.candidates, problem: null }}
        onFreeze={noop}
        freezing={false}
        problem={null}
        onClose={noop}
      />,
    )
    for (const preset of ['BASE_D120', 'GRID_3X3', 'DEVELOPMENT_COST_120']) {
      expect(html).toContain(`data-testid="experiment-preset-${preset}"`)
    }
    expect(tags(html, 'experiment-mode-LIST')[0]).toContain('aria-pressed="true"')
    expect(html).toContain('data-testid="experiment-case-list"')
    expect(html).toContain('BASE')
    expect(html).toContain('value="D120"')
    expect(html).toContain('2 cases')
    expect(html).toContain('it is not percentage points')
  })
})
