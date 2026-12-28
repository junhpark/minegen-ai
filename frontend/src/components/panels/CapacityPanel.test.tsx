/**
 * E2 (rule 234) — Analysis → Schedule → Production capacity.
 *
 * The body is a pure display of the backend responses: the fixture is the
 * API's own serialization of the backend tests' hand mine
 * (`capacity.fixture.json`, pinned by `backend/tests/test_capacity_builder.py`),
 * so every figure asserted here is a backend value rendered as given. The
 * container is asserted on its source, like the Analysis container
 * (`analysisIsolation.test.ts`): the live requests are observed in the
 * browser acceptance run.
 */
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import { KO } from '@/i18n/ko'
import { useLocaleStore } from '@/i18n/locale'
import type { CapacityBaselinePayload, CapacityPayload } from '@/types/analysis'
import { CAPACITY_LABEL, CAPACITY_POLICY } from '@/types/analysis'
import { AnalysisPanelBody } from './AnalysisPanel'
import { CONFIG, FULL, H3_BODY_PROPS } from './analysis.fixture'
import { CapacityBody, type CapacityBodyProps } from './CapacityPanel'
import {
  BASELINE_MOVED,
  draftOf,
  EMPTY_CAPACITY_DRAFT,
  parseDraft,
  type CapacityDraft,
} from './capacityRun'

const read = (p: string) => readFileSync(join(__dirname, p), 'utf8')
const fixture = JSON.parse(read('capacity.fixture.json')) as {
  baseline: CapacityBaselinePayload
  binding: CapacityPayload
  example: CapacityPayload
  withoutEconomics: CapacityPayload
  notAvailable: CapacityPayload
}
const ONE = { preparation: 1, stoping: 1, mucking: 1, backfill: 1 }

function props(over: Partial<CapacityBodyProps> = {}): CapacityBodyProps {
  const draft: CapacityDraft = over.draft ?? EMPTY_CAPACITY_DRAFT
  return {
    baseline: fixture.baseline,
    baselineError: null,
    baselineLoading: false,
    draft,
    parsed: parseDraft(draft, fixture.baseline.limitMin, fixture.baseline.limitMax),
    pending: false,
    result: null,
    resultLimits: null,
    freshness: 'NONE',
    error: null,
    onEdit: () => undefined,
    onLoadExample: () => undefined,
    onRun: () => undefined,
    onReset: () => undefined,
    ...over,
  }
}
const render = (over: Partial<CapacityBodyProps> = {}) =>
  renderToStaticMarkup(<CapacityBody {...props(over)} />)
const compared = (over: Partial<CapacityBodyProps> = {}) =>
  render({
    draft: draftOf(ONE),
    result: fixture.binding,
    resultLimits: ONE,
    freshness: 'CURRENT',
    ...over,
  })
/** an answer WITH the baseline it was computed from (the same files): the
 * only pair the panel ever draws together (PR #67 review B1) */
const under = (result: CapacityPayload): Partial<CapacityBodyProps> => ({
  baseline: { ...fixture.baseline, sources: result.sources },
  result,
})
/** the cells of one comparison row, tags stripped */
const row = (html: string, id: string): string[] => {
  const start = html.indexOf(`data-compare="${id}"`)
  expect(start, id).toBeGreaterThan(-1)
  const tr = html.slice(start, html.indexOf('</tr>', start))
  return [...tr.matchAll(/<td[^>]*>(.*?)<\/td>/g)].map((m) => (m[1] ?? '').replace(/<[^>]+>/g, ''))
}
const button = (html: string, text: string): string => {
  const end = html.indexOf(`>${text}</button>`)
  expect(end, text).toBeGreaterThan(-1)
  return html.slice(html.lastIndexOf('<button', end), end)
}

afterEach(() => useLocaleStore.getState().setLocale('en'))

describe('before a comparison is run', () => {
  it('shows the mine, the method, the rates and the baseline concurrency — and no result', () => {
    const html = render()
    expect(html).toContain('data-testid="capacity"')
    expect(html).toContain('>Production capacity<')
    expect(html).toContain('Longhole')
    expect(html).toContain('1,000 t/d')
    expect(html).toContain('1,500 t/d')
    expect(html).toContain('500 m³/d')
    // the hand mine prepares, stopes and mucks two stopes at once, fills one
    const concurrent = [...html.matchAll(/data-baseline-concurrent="(\w+)">([^<]*)</g)].map((m) => [
      m[1],
      m[2],
    ])
    expect(concurrent).toEqual([
      ['preparation', '2'],
      ['stoping', '2'],
      ['mucking', '2'],
      ['backfill', '1'],
    ])
    expect(html).toContain('Baseline: schedule ends')
    expect(html).toContain('95 d')
    expect(html).toContain('data-testid="capacity-not-run"')
    expect(html).toContain('No comparison has been run.')
    expect(html).not.toContain('data-testid="capacity-result"')
    // the baseline, the 4D view and the exports are said to be untouched
    expect(html).toContain('the baseline schedule, the 4D view and the exports are not changed')
  })

  it('starts with four empty inputs: nothing is pre-filled and Compare is disabled', () => {
    const html = render()
    const inputs = [...html.matchAll(/<input[^>]*>/g)].map((m) => m[0])
    expect(inputs).toHaveLength(4)
    for (const input of inputs) {
      expect(input).toContain('value=""')
      expect(input).toContain('inputMode="numeric"')
      expect(input).not.toContain(' disabled=""')
    }
    expect(button(html, 'Compare (not saved)')).toContain(' disabled=""')
    // the example is offered, with its values in the label, and is not applied
    expect(button(html, 'Load example (2 / 2 / 2 / 1)')).not.toContain(' disabled=""')
    // an untouched form shows no error; the range is stated once, with the server's bound
    expect(html).not.toContain('data-limit-problem')
    expect(html).toContain('Each limit is a whole number from 1 to 1,000,000.')
    expect(html).toContain('There is no &quot;unlimited&quot; value')
    expect(button(html, 'Clear comparison')).toContain(' disabled=""')
  })

  it('names what is wrong beside the input that is wrong', () => {
    const html = render({
      draft: { preparation: '2', stoping: '0', mucking: '1.5', backfill: '' },
    })
    const problems: Record<string, string> = {}
    for (const m of html.matchAll(/data-limit-problem="(\w+)">([^<]*)</g))
      problems[m[1] ?? ''] = m[2] ?? ''
    expect(problems).toEqual({
      stoping: 'Must be from 1 to 1,000,000.',
      mucking: 'Whole numbers only — no sign, fraction or exponent.',
      backfill: 'Enter a whole number.',
    })
    expect(html.match(/aria-invalid="true"/g)).toHaveLength(3)
    expect(button(html, 'Compare (not saved)')).toContain(' disabled=""')
    expect(button(html, 'Clear comparison')).not.toContain(' disabled=""')
    // four limits: Compare is available
    expect(button(render({ draft: draftOf(ONE) }), 'Compare (not saved)')).not.toContain(
      ' disabled=""',
    )
  })

  it('blocks a second run and the inputs while a comparison is computed', () => {
    const html = render({ draft: draftOf(ONE), pending: true })
    expect(button(html, 'Comparing…')).toContain(' disabled=""')
    expect(button(html, 'Load example (2 / 2 / 2 / 1)')).toContain(' disabled=""')
    expect(html.match(/<input[^>]*disabled=""/g)).toHaveLength(4)
    expect(html).toContain('Computing the comparison…')
    expect(button(html, 'Clear comparison')).not.toContain(' disabled=""')
  })

  it('reports a baseline that cannot be read or is not available, and offers no inputs', () => {
    const refused = render({ baseline: null, baselineError: 'ANALYSIS_SOURCE_INCONSISTENT: x' })
    expect(refused).toContain('role="alert"')
    expect(refused).toContain('ANALYSIS_SOURCE_INCONSISTENT: x')
    expect(refused).not.toContain('<input')
    const missing = render({
      baseline: {
        ...fixture.baseline,
        status: 'NOT_AVAILABLE',
        reason: 'SOURCE_NOT_AVAILABLE: requires schedule (timeline.json not generated)',
        groups: [],
      },
    })
    expect(missing).toContain('data-testid="capacity-unavailable"')
    expect(missing).toContain('timeline.json not generated')
    expect(missing).not.toContain('<input')
    expect(render({ baseline: null, baselineLoading: true })).toContain(
      'Reading the baseline schedule…',
    )
  })
})

describe('a comparison', () => {
  it('shows baseline, with limits and the difference side by side, as the backend gave them', () => {
    const html = compared()
    expect(html).toContain(`>${CAPACITY_LABEL}<`)
    expect(html).toContain('data-freshness="CURRENT"')
    expect(html).toContain('Computed with: Preparation 1 · Stoping 1 · Mucking 1 · Backfill 1')
    expect(row(html, 'lastMuckingEnd')).toEqual(['Last mucking ends', '75 d', '85 d', '+10 d'])
    expect(row(html, 'endDay')).toEqual(['Schedule ends', '95 d', '105 d', '+10 d'])
    expect(row(html, 'daysAfterLastMucking')).toEqual([
      'From the last mucking to the end',
      '20 d',
      '20 d',
      '0 d',
    ])
    expect(row(html, 'maxUnfilledVolumeM3')).toEqual([
      'Most unfilled volume at once',
      '1,200 m³',
      '1,200 m³',
      '0 m³',
    ])
    expect(row(html, 'maxUnfilledObjects')).toEqual(['Most unfilled stopes at once', '1', '1', '0'])
    expect(row(html, 'npv')).toEqual(['Planning NPV', 'USD 4,343', 'USD 4,276', '−USD 66'])
    expect(row(html, 'fixedOperatingCost')).toEqual([
      'Fixed operating cost',
      'USD 950',
      'USD 1,050',
      '+USD 100',
    ])
    // no fill cycles under Longhole: the row is absent, not a zero
    expect(html).not.toContain('data-compare="maxUnfilledCycles"')
    expect(html).toContain('4,000 t stoped, 4,000 t mucked, 1,600 m³ filled')
    expect(html).toContain('it is not an investment recommendation')
    expect(html).not.toContain('data-testid="capacity-stale"')
    expect(html).not.toContain('data-testid="capacity-not-run"')
  })

  it('shows the use of each limit and the task that waited longest', () => {
    const html = compared()
    const start = html.indexOf('data-group="stoping"')
    const cells = [
      ...html.slice(start, html.indexOf('</tr>', start)).matchAll(/<td[^>]*>(.*?)<\/td>/g),
    ].map((m) => (m[1] ?? '').replace(/<[^>]+>/g, ''))
    expect(cells).toEqual([
      'Stoping',
      '1',
      '2 → 1',
      '1 t/d',
      '25',
      '41.67 %',
      '1 / 2',
      '5 / 5',
      'TASK:STOPING:STOPE:B',
    ])
    expect(html).toContain('60 days from the first production preparation')
    expect(html).toContain('never a machine utilization')
    // what ends the schedule: B's chain behind A's stoping
    expect(html).toContain('ends on day 105 with TASK:CURE:STOPE:B')
    expect(html).toContain(
      'Development 45 d + Preparation 5 d + Stoping 25 d + Mucking 10 d + Backfill 10 d + Cure 10 d',
    )
    expect(html).toContain('Steps that followed the task holding their unit: Stoping × 1.')
    expect(html).toContain('Independent re-check of the result: 8 checks hold.')
    expect(html).toContain('Quantities per 365-day year (1 years)')
    for (const line of fixture.binding.notModelled)
      expect(html).toContain(line.replace(/'/g, '&#x27;'))
  })

  it('says so when no limit bound: the chain is the original one', () => {
    const html = compared({
      draft: draftOf({ preparation: 2, stoping: 2, mucking: 2, backfill: 1 }),
      result: fixture.example,
      resultLimits: { preparation: 2, stoping: 2, mucking: 2, backfill: 1 },
    })
    expect(row(html, 'endDay')).toEqual(['Schedule ends', '95 d', '95 d', '0 d'])
    expect(row(html, 'npv')[3]).toBe('±USD 0')
    expect(html).toContain('No step of this chain waited for a unit')
  })

  it('marks the figures STALE when the inputs were edited after the run', () => {
    const html = compared({
      draft: { ...draftOf(ONE), backfill: '2' },
      freshness: 'STALE',
    })
    expect(html).toContain('data-freshness="STALE"')
    expect(html).toContain('data-testid="capacity-stale"')
    expect(html).toContain('The inputs were changed after this comparison.')
    // the limits printed with the figures are the ones they were computed with
    expect(html).toContain('Computed with: Preparation 1 · Stoping 1 · Mucking 1 · Backfill 1')
    expect(html).toContain('value="2"')
  })

  it('draws no table under a baseline made of other files — not a stale one either (PR #67 review B1)', () => {
    const sources = fixture.baseline.sources
    for (const key of [
      'scenarioRevision',
      'networkRevision',
      'productionRevision',
      'timelineRevision',
      'economicsRevision',
    ] as const) {
      // the baseline was read again and one of its files is another one
      const baseline = { ...fixture.baseline, sources: { ...sources, [key]: 'regenerated' } }
      for (const freshness of ['CURRENT', 'STALE'] as const) {
        const html = compared({ baseline, freshness, error: BASELINE_MOVED })
        expect(html, key).not.toContain('data-testid="capacity-result"')
        expect(html, key).not.toContain('data-testid="capacity-stale"')
        expect(html, key).not.toContain('data-compare=')
        expect(html, key).not.toContain('105 d') // no figure of the other baseline's answer
        // the new baseline, the kept inputs and the reason are what is on screen
        expect(html, key).toContain('data-testid="capacity-baseline"')
        expect(html, key).toContain('data-testid="capacity-not-run"')
        expect(html, key).toContain('value="1"')
        expect(html, key).toContain('data-testid="capacity-run-error"')
        expect(html, key).toContain('The comparison was discarded')
      }
    }
    // the same files: the answer is drawn, as before
    expect(compared()).toContain('data-testid="capacity-result"')
  })

  it('compares the schedule without economics and never invents a number for the money', () => {
    const html = compared(under(fixture.withoutEconomics))
    expect(row(html, 'endDay')).toEqual(['Schedule ends', '95 d', '105 d', '+10 d'])
    expect(row(html, 'npv')).toEqual(['Planning NPV', 'Not configured'])
    expect(html).not.toContain('data-compare="fixedOperatingCost"')
    expect(html).not.toContain('USD')
  })

  it('shows a refused comparison as its reason, with no figures', () => {
    const html = compared(under(fixture.notAvailable))
    expect(html).toContain('data-testid="capacity-refused"')
    expect(html).toContain('SOURCE_NOT_AVAILABLE')
    expect(html).not.toContain('data-testid="capacity-comparison"')
    const failed = render({ draft: draftOf(ONE), error: 'READ_SNAPSHOT_CHANGED: moved' })
    expect(failed).toContain('data-testid="capacity-run-error"')
    expect(failed).toContain('READ_SNAPSHOT_CHANGED: moved')
    expect(failed).not.toContain('data-testid="capacity-result"')
  })

  it('a method without backfill keeps the input and says the limit applies to nothing', () => {
    // Room & Pillar as the backend reports it: no BACKFILL task, no fill quantity
    const baseline: CapacityBaselinePayload = {
      ...fixture.baseline,
      method: 'ROOM_AND_PILLAR',
      unitKind: 'ROOM_EXTRACTION',
      backlog: null,
      groups: fixture.baseline.groups.map((r) =>
        r.group === 'backfill'
          ? { ...r, applicable: false, taskCount: 0, baselineMaxConcurrent: 0 }
          : r,
      ),
    }
    const result: CapacityPayload = {
      ...fixture.binding,
      method: 'ROOM_AND_PILLAR',
      unitKind: 'ROOM_EXTRACTION',
      baseline: fixture.binding.baseline && { ...fixture.binding.baseline, backlog: null },
      constrained: fixture.binding.constrained && { ...fixture.binding.constrained, backlog: null },
      groups: fixture.binding.groups.map((r) =>
        r.group === 'backfill' ? { ...r, applicable: false, taskCount: 0, occupancy: null } : r,
      ),
    }
    const html = compared({ baseline, result })
    expect(html).toContain('data-limit-note="backfill"')
    expect(html).toContain('required, applies to nothing here')
    expect(html.match(/<input/g)).toHaveLength(4)
    expect(row(html, 'backlog')).toEqual([
      'Unfilled backlog',
      'This method schedules no backfill: no fill quantity is defined.',
    ])
    const fill = html.slice(html.indexOf('data-group="backfill"'))
    expect(fill.slice(0, fill.indexOf('</tr>'))).toContain(
      'This method schedules no such task: the limit applies to nothing.',
    )
  })

  it('keeps the planning vocabulary: no resource, reserve or optimum wording in either language', () => {
    for (const locale of ['en', 'ko'] as const) {
      useLocaleStore.getState().setLocale(locale)
      for (const html of [render(), compared(), compared(under(fixture.withoutEconomics))]) {
        const text = html.toLowerCase()
        for (const word of [
          'resource',
          'reserve',
          'recoverable',
          'proven',
          'economic grade',
          'optimi',
        ])
          expect(text, `${locale}: ${word}`).not.toContain(word)
      }
    }
    expect(JSON.stringify(fixture).toLowerCase()).not.toContain('resource')
  })

  it('never renders task rows: the response carries a summary, not a schedule', () => {
    const html = compared()
    expect(html.match(/<tr/g)?.length ?? 0).toBeLessThan(40)
    expect(JSON.stringify(fixture.binding)).not.toContain('"tasks"')
    expect(fixture.binding.policy).toBe(CAPACITY_POLICY)
  })
})

describe('Korean', () => {
  it('renders the same structure in Korean with the reviewed terms', () => {
    useLocaleStore.getState().setLocale('ko')
    const html = compared()
    expect(html).toContain('>생산능력 비교<')
    for (const term of ['준비', '채광', '적재', '충전', '기준', '한도 적용', '차이'])
      expect(html, term).toContain(term)
    expect(row(html, 'endDay')).toEqual(['전체 종료', '95 d', '105 d', '+10 d'])
    expect(html).toContain('적용 한도: 준비 1 · 채광 1 · 적재 1 · 충전 1')
    expect(html).toContain('data-compare="npv"')
    expect(html).toContain('data-group="stoping"')
    // the backend's label is a typed constant and stays as emitted
    expect(html).toContain(CAPACITY_LABEL)
    const empty = render()
    expect(empty).toContain('아직 비교를 실행하지 않았습니다.')
    expect(empty).toContain('>예시 불러오기 (2 / 2 / 2 / 1)</button>')
  })

  it('has a Korean entry for every text of the panel and of the backend list it shows', () => {
    const sources = read('CapacityPanel.tsx') + read('capacityRun.ts')
    const keys = new Set<string>()
    // tr('…') / tr("…") literals, and the string tables passed to tr()
    for (const m of sources.matchAll(/tr\(\s*'((?:[^'\\]|\\.)*)'/g))
      keys.add((m[1] ?? '').replace(/\\'/g, "'"))
    for (const m of sources.matchAll(/tr\(\s*"((?:[^"\\]|\\.)*)"/g)) keys.add(m[1] ?? '')
    for (const table of ['GROUP_LABEL', 'UNIT_NOUN', 'PROBLEM_TEXT', 'PATH_LABEL']) {
      const start = sources.indexOf(`const ${table}`)
      expect(start, table).toBeGreaterThan(-1)
      const body = sources.slice(start, sources.indexOf('\n}', start))
      for (const m of body.matchAll(/:\s*'((?:[^'\\]|\\.)*)'/g)) keys.add(m[1] ?? '')
    }
    for (const name of ['SOURCES_MOVED', 'BASELINE_MOVED']) {
      const moved = new RegExp(`${name} =\\s*'([^']*)'`).exec(sources)
      expect(moved, name).not.toBeNull()
      keys.add(moved?.[1] ?? '')
    }
    for (const line of fixture.binding.notModelled) keys.add(line)
    expect(keys.size).toBeGreaterThan(70)
    const missing = [...keys].filter((k) => k.trim() !== '' && KO[k] === undefined)
    expect(missing).toEqual([])
  })
})

describe('the container', () => {
  const panel = read('CapacityPanel.tsx')
  const analysis = read('AnalysisPanel.tsx')

  it('makes one read and one explicit POST, keyed like every analysis query', () => {
    expect([...new Set(panel.match(/api\.[a-zA-Z0-9]+/g) ?? [])].sort()).toEqual([
      'api.getCapacityBaseline',
      'api.getEconomicsConfig',
      'api.postCapacity',
    ])
    expect((panel.match(/api\.postCapacity/g) ?? []).length).toBe(1)
    // one request at a time is decided on the store's state, read at the
    // click — never on what the last render happened to show
    const run = panel.slice(
      panel.indexOf('const run = () => {'),
      panel.indexOf('api.postCapacity('),
    )
    expect(run).toContain('if (useCapacityStore.getState().run?.pending) return')
    expect(run.indexOf('getState().run?.pending) return')).toBeLessThan(
      run.indexOf("type: 'START'"),
    )
    expect(panel).toContain("queryKey: ['economics-config', epoch, scenarioId]")
    const key = panel.slice(
      panel.indexOf("'analysis-capacity',"),
      panel.indexOf('queryFn: () => api.getCapacityBaseline'),
    )
    for (const part of [
      'epoch',
      'scenarioId',
      '...assessmentKey(scene)',
      'timelineRevision',
      'revision',
    ])
      expect(key, part).toContain(part)
    // the identity a comparison belongs to is made of the same parts
    expect(panel).toContain(
      'JSON.stringify([epoch, scenarioId, ...assessmentKey(scene), timelineRevision])',
    )
    expect(panel).toContain('{ mine, economics: revision }')
  })

  it("keeps the baseline's files in the comparison's lifetime, in the store (PR #67 review B1)", () => {
    // no ref of one mounted component decides what an answer is compared
    // with: the next mount of the panel would never see it
    expect(panel).not.toMatch(/useRef|onScreen/)
    // every render derives the state of the identity AND the baseline on
    // screen, and draws an answer only under the baseline it was computed from
    expect(panel).toContain('capacityRunOnScreen(')
    expect(panel).toContain('const shown = resultUnder(state, baselineSources)')
    expect(panel).toContain('result={shown?.payload ?? null}')
    expect(panel).toContain("freshness={shown === null ? 'NONE' : resultFreshness(state, parsed)}")
    expect(panel).toContain('sameSources(p.result.sources, b.sources)')
    // the store is brought to what is on screen on every change and before
    // every event — the request included
    const sync = panel.slice(
      panel.indexOf('const sync = useCallback('),
      panel.indexOf('const limitMin'),
    )
    expect(sync).toContain("send({ type: 'IDENTITY', identity }, identity)")
    expect(sync).toContain("send({ type: 'BASELINE', sources: baselineSources }, identity)")
    expect(sync).toContain('useEffect(sync, [sync])')
    const run = panel.slice(
      panel.indexOf('const run = () => {'),
      panel.indexOf('if (scenarioId === null || !enabled) return null'),
    )
    expect(run.indexOf('sync()')).toBeGreaterThan(-1)
    expect(run.indexOf('sync()')).toBeLessThan(run.indexOf("type: 'START'"))
    // the request carries the sources the STORE recorded when it started
    expect(run).toContain('const { sequence, sources: asked } = started')
    expect(run).toContain('if (!sameSources(asked, payload.sources))')
    expect(run).toContain("send({ type: 'RESOLVED', sequence, identity: at, payload }, at)")
    expect((panel.match(/sync\(\)/g) ?? []).length).toBe(4) // run, edit, example, reset
  })

  it('keeps the answer out of every cache and writes nothing', () => {
    expect(panel).not.toContain('setQueryData')
    expect(panel).not.toContain('useMutation')
    expect(panel).not.toContain('useScenarioStore.setState')
    // the comparison lives in ONE in-memory store: no persistence middleware,
    // no browser storage, and nothing but this panel reads or writes it
    const store = read('../../stores/capacityStore.ts')
    for (const source of [panel, store, read('capacityRun.ts')])
      expect(source).not.toMatch(/localStorage|sessionStorage|indexedDB|persist\(/)
    expect(store).toContain('capacityRunReducer(s.run ?? initialCapacityRun(identity), event)')
    const users = readdirSync(join(__dirname, '../..'), { recursive: true, encoding: 'utf8' })
      .filter((f) => /\.tsx?$/.test(f) && !/\.test\./.test(f))
      .filter((f) => readFileSync(join(__dirname, '../..', f), 'utf8').includes('useCapacityStore'))
      .sort()
    expect(users).toEqual(['components/panels/CapacityPanel.tsx', 'stores/capacityStore.ts'])
    // the one invalidation re-reads this panel's own baseline
    expect(panel.match(/invalidateQueries\([^)]*\)/g)).toEqual([
      "invalidateQueries({ queryKey: ['analysis-capacity'] })",
    ])
    // the 4D view, the scene and the exports never import it
    for (const other of ['SchedulePanel.tsx', 'ExportPanel.tsx', 'SimulationResultsPanel.tsx'])
      expect(read(other), other).not.toMatch(/CapacityPanel|capacityRun|postCapacity/)
  })

  it('is mounted by the Analysis container on the Schedule tab only, and the Analysis container is unchanged', () => {
    expect(analysis).toContain(
      "enabled={view === 'SCHEDULE' && scene?.timeline?.status === 'SUCCESS'}",
    )
    expect((analysis.match(/<CapacitySection/g) ?? []).length).toBe(1)
    expect(analysis).not.toMatch(/api\.(getCapacityBaseline|postCapacity)/)
    // rendered through the body: present on Schedule, absent elsewhere
    const body = (view: 'SCHEDULE' | 'OVERVIEW' | 'ECONOMICS' | 'SENSITIVITY') =>
      renderToStaticMarkup(
        <AnalysisPanelBody
          view={view}
          scenarioId="scn-a"
          analysis={FULL}
          analysisError={null}
          loading={false}
          levels={null}
          assessment={null}
          assessmentError={null}
          assessmentLoading={false}
          layoutComparison={null}
          layoutComparisonError={null}
          layoutComparisonLoading={false}
          economicsConfig={{ configured: true, revision: 'e', config: CONFIG }}
          economicsError={null}
          activeMethod="LONGHOLE_OPEN_STOPING"
          saving={false}
          saveError={null}
          onSave={() => undefined}
          {...H3_BODY_PROPS}
          capacity={<CapacityBody {...props()} />}
        />,
      )
    const schedule = body('SCHEDULE')
    expect(schedule).toContain('data-testid="capacity"')
    // under the baseline figures it is compared with, above the series
    expect(schedule.indexOf('data-testid="capacity"')).toBeGreaterThan(
      schedule.indexOf('Baseline schedule'),
    )
    expect(schedule.indexOf('data-testid="capacity"')).toBeLessThan(
      schedule.indexOf('data-testid="schedule-series"'),
    )
    for (const view of ['OVERVIEW', 'ECONOMICS', 'SENSITIVITY'] as const)
      expect(body(view), view).not.toContain('data-testid="capacity"')
  })
})
