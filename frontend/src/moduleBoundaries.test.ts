/**
 * A1 — the frontend's module boundaries, and the checker that reads them.
 *
 * `moduleBoundaries.support.ts` builds the import graph of `src` with the
 * TypeScript compiler and holds it against `moduleBoundaries.policy.json`:
 * one owner per file, the direction rules (FE-01: shared types, pure helpers
 * and the API client import nothing above them, and each layer only what is
 * below it), FE-02 (a comparison-only result never reaches the baseline 4D,
 * the scene or the exports, and never changes them), FE-03 (the physics
 * engine and the charts stay behind their dynamic imports), no runtime
 * cycle, and no product import of a test, fixture or checker file.
 *
 * The first tests are the real tree. Every other test plants ONE thing in a
 * copy of it or in a virtual tree of a few files and holds it through the
 * same `check`: it fails with the rule and the path of exactly that thing and
 * passes once it is taken out. A specifier that cannot be placed is reported
 * as that, never as a rule found.
 */
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterAll, describe, expect, it, vi } from 'vitest'
import {
  check,
  cycles,
  evidence,
  isOutside,
  scan,
  staticReach,
  summary,
  type Exception,
  type Policy,
} from './moduleBoundaries.support'

// A test that names the real tree reads all of `src` with the TypeScript
// compiler, once or twice: about 0.6 s a reading on an idle machine, and
// three times that beside the rest of the suite on a loaded runner (measured:
// 3.7 s for two readings). The runner's default of 5 s is no measure of that
// — this is the time budget of this file. It bounds a hang; no test asserts
// on time.
vi.setConfig({ testTimeout: 30_000 })

const SRC = dirname(fileURLToPath(import.meta.url))
const POLICY = JSON.parse(readFileSync(join(SRC, 'moduleBoundaries.policy.json'), 'utf8')) as Policy

const made: string[] = []
afterAll(() => {
  for (const dir of made) rmSync(dir, { recursive: true, force: true })
})

function temporary(): string {
  const dir = mkdtempSync(join(tmpdir(), 'minegen-boundaries-'))
  made.push(dir)
  return dir
}

/** a copy of the real sources, to plant one thing in */
function copyOfSrc(): string {
  const dir = join(temporary(), 'src')
  cpSync(SRC, dir, { recursive: true })
  return dir
}

function append(root: string, file: string, text: string): void {
  writeFileSync(join(root, file), `${readFileSync(join(root, file), 'utf8')}\n${text}`)
}

/** a virtual source tree */
function tree(files: Record<string, string>): string {
  const root = join(temporary(), 'src')
  for (const [file, text] of Object.entries(files)) {
    mkdirSync(dirname(join(root, file)), { recursive: true })
    writeFileSync(join(root, file), text)
  }
  return root
}

const VIRTUAL: Policy = {
  owners: [
    { owner: 'types', role: 'shared', include: ['types/**'] },
    { owner: 'utils', role: 'shared', include: ['utils/**'] },
    { owner: 'api', role: 'client', include: ['api/**'] },
    { owner: 'stores', role: 'state', include: ['stores/**'] },
    { owner: 'timeline', role: 'logic', include: ['timeline/**'] },
    { owner: 'scene', role: 'view', include: ['scene/**'] },
    { owner: 'components', role: 'screen', include: ['components/**'] },
    { owner: 'experiments', role: 'screen', include: ['experiments/**'] },
    { owner: 'app', role: 'assembly', include: ['main.tsx', 'App.tsx'] },
  ],
  allowed: POLICY.allowed,
  comparison: {
    modules: ['components/Compare.tsx', 'stores/compareStore.ts'],
    reserved: ['experiments/**'],
    mountedBy: ['components/Analysis.tsx'],
    mayNotBeImportedBy: ['components/FourD.tsx', 'scene/**', 'timeline/**'],
  },
  // the real entries; the virtual trees have no module of the real store, so a
  // state member is judged by how it is USED (called, or not)
  forbiddenCalls: POLICY.forbiddenCalls.map(
    (entry) =>
      Object.fromEntries(Object.entries(entry).filter(([key]) => key !== 'module')) as typeof entry,
  ),
  entry: 'main.tsx',
  deferredPackages: ['recharts', '@react-three/rapier'],
  exceptions: [],
  cycles: [],
}

const BASE: Record<string, string> = {
  'main.tsx': "import { App } from './App'\nexport const start = () => App\n",
  'App.tsx':
    "import { Analysis } from '@/components/Analysis'\nimport { Scene } from '@/scene/Scene'\n" +
    'export const App = () => [Analysis, Scene]\n',
  'types/model.ts': 'export interface Model {\n  id: string\n}\nexport const EMPTY = { id: "" }\n',
  'utils/format.ts': 'export const fmt = (v: number) => String(v)\n',
  'api/client.ts':
    "import type { Model } from '@/types/model'\nexport const api = { get: (): Model | null => null }\n",
  'stores/compareStore.ts': 'export const useCompareStore = { run: null as unknown }\n',
  'timeline/evaluate.ts': "import { EMPTY } from '@/types/model'\nexport const at = () => EMPTY\n",
  'scene/Scene.tsx': "import { at } from '@/timeline/evaluate'\nexport const Scene = () => at()\n",
  'components/Screen.tsx':
    "import { fmt } from '@/utils/format'\nexport const Screen = () => fmt(1)\nexport interface ScreenProps {\n  a: number\n}\n",
  'components/index.ts': "export { Screen } from './Screen'\n",
  'components/barrel.ts': "export * from './Screen'\n",
  'components/Compare.tsx':
    "import { useCompareStore } from '@/stores/compareStore'\nexport const Compare = () => useCompareStore.run\n",
  'components/Analysis.tsx':
    "import { Compare } from './Compare'\nexport const Analysis = () => Compare\n",
  'components/FourD.tsx':
    "import { at } from '@/timeline/evaluate'\nexport const FourD = () => at()\n",
}

const problems = (root: string, policy: Policy = VIRTUAL): string[] => check(root, policy).problems

describe('the real frontend', () => {
  const report = check(SRC, POLICY)

  it('satisfies its boundaries', () => {
    expect(report.problems).toEqual([])
    const counts = summary(report)
    // anchored on this file: an empty scan never passes as `[] == []`
    expect(counts.files).toBeGreaterThanOrEqual(200)
    expect(counts.outside).toBeGreaterThanOrEqual(100)
    expect(counts.unresolved).toBe(0)
    expect(counts.runtimeCycles).toBe(0)
    expect(report.owners.size).toBe(report.graph.files.length)
  })

  it('records exactly the exceptions the tree contains, each with its reason', () => {
    const key = (x: { rule: string; from: string; to: string; kind: string }) =>
      `${x.rule} ${x.from} ${x.to} ${x.kind}`
    expect(report.violations.map(key).sort()).toEqual(POLICY.exceptions.map(key).sort())
    expect(POLICY.exceptions).toHaveLength(8)
    for (const x of POLICY.exceptions)
      for (const needed of [x.reason, x.since, x.resolveWhen]) expect(needed.trim()).not.toBe('')
    expect(POLICY.cycles).toEqual([])
  })

  it('shared types, pure helpers and the API client import nothing above them', () => {
    const roleOf = new Map(POLICY.owners.map((o) => [o.owner, o.role]))
    const role = (file: string) => roleOf.get(report.owners.get(file) ?? '') ?? ''
    const product = new Set(report.graph.files)
    const upward = report.graph.edges.filter(
      (e) =>
        product.has(e.from) &&
        product.has(e.to) &&
        e.kind !== 'type' &&
        ['shared', 'client'].includes(role(e.from)) &&
        !POLICY.allowed[role(e.from)]?.roles.includes(role(e.to)),
    )
    expect(upward).toEqual([])
    // and no exception was needed for them
    expect(
      POLICY.exceptions.filter((x) => /^(types|utils|geometry|i18n|api)\//.test(x.from)),
    ).toEqual([])
  })

  it('mounts the capacity comparison in one place; the 4D, the scene and the exports never read it', () => {
    const comparison = new Set(POLICY.comparison.modules)
    const importers = report.graph.edges
      .filter((e) => comparison.has(e.to) && !comparison.has(e.from) && !isOutside(e.from))
      .map((e) => `${e.from} → ${e.to} [${e.kind}]`)
    // acceptance B2: the fill-cycle comparison is a comparison too, mounted by
    // the same ONE container — and the method card, which takes its
    // alternative as a draft, reads the hand-over store, never the comparison
    expect(importers).toEqual([
      'components/panels/AnalysisPanel.tsx → components/panels/CapacityPanel.tsx [static]',
      'components/panels/AnalysisPanel.tsx → components/panels/ScheduleFactsSection.tsx [static]',
    ])
    expect(POLICY.comparison.modules).toEqual([
      'components/panels/CapacityPanel.tsx',
      'components/panels/FillCycleComparisonBody.tsx',
      'components/panels/ScheduleFactsSection.tsx',
      'components/panels/capacityRun.ts',
      'stores/capacityStore.ts',
      'stores/fillCycleCompare.ts',
      'stores/fillCycleCompareStore.ts',
    ])
    expect(comparison.has('stores/fillCycleOfferStore.ts')).toBe(false)
    const offerReaders = report.graph.edges
      .filter((e) => e.to === 'stores/fillCycleOfferStore.ts' && !isOutside(e.from))
      .map((e) => e.from)
    expect(offerReaders).toEqual([
      'components/panels/DesignPanel.tsx',
      'components/panels/ScheduleFactsSection.tsx',
    ])
  })

  it('keeps the physics engine and the charts behind their dynamic imports', () => {
    const reach = staticReach(report.graph, POLICY.entry)
    expect(reach.modules.size).toBeGreaterThan(100)
    for (const name of POLICY.deferredPackages) expect(reach.packages.has(name), name).toBe(false)
    for (const name of ['react', 'three', 'zustand'])
      expect(reach.packages.has(name), name).toBe(true)
    const dynamic = report.graph.edges
      .filter((e) => e.kind === 'dynamic' && !isOutside(e.from))
      .map((e) => `${e.from} → ${e.to}`)
    expect(dynamic).toEqual([
      'components/layout/LeftPanel.tsx → components/layout/AnalysisWorkspace.tsx',
      'components/layout/RightPanel.tsx → components/timeline/FourDResults.tsx',
      // Phase 24D: the experiment workspace is asked for when its tab is first opened
      'components/panels/ExperimentsMount.tsx → experiments/ExperimentsWorkspace.tsx',
      'walkthrough/lazyRuntime.ts → walkthrough/WalkthroughRuntime.tsx',
    ])
  })

  it('writes the sorted evidence where MODULE_BOUNDARIES_REPORT says (never into the tree)', () => {
    const target = process.env.MODULE_BOUNDARIES_REPORT
    const text = `${JSON.stringify(evidence(report), null, 1)}\n`
    expect(text).not.toContain(SRC)
    expect(JSON.stringify(evidence(check(SRC, POLICY)), null, 1)).toBe(text.trimEnd())
    if (target !== undefined && target !== '') {
      expect(target.startsWith(SRC)).toBe(false)
      writeFileSync(target, text)
    }
  })

  it('no product module imports a test, a fixture or this checker', () => {
    const outside = new Set(report.graph.outside)
    expect(outside.has('moduleBoundaries.support.ts')).toBe(true)
    expect(outside.has('moduleBoundaries.test.ts')).toBe(true)
    const product = new Set(report.graph.files)
    expect(report.graph.edges.filter((e) => product.has(e.from) && outside.has(e.to))).toEqual([])
  })
})

describe('A1-01 (frontend) — the scan itself', () => {
  it('is the same from a copy somewhere else, and names no path of this machine', () => {
    const here = scan(SRC)
    const there = scan(copyOfSrc())
    expect(JSON.stringify(there.edges)).toBe(JSON.stringify(here.edges))
    expect(there.files).toEqual(here.files)
    expect(JSON.stringify(here.edges)).not.toContain(SRC)
  })

  it('fails loudly on a missing root and on an empty one', () => {
    expect(() => scan(join(temporary(), 'nowhere'))).toThrow(/SCAN: no source directory/)
    const empty = join(temporary(), 'src')
    mkdirSync(empty)
    expect(() => scan(empty)).toThrow(/SCAN: no TypeScript files/)
  })

  it('reports a specifier it cannot place, and a computed import(), as that', () => {
    const root = tree({
      ...BASE,
      'utils/odd.ts':
        "import { gone } from '@/utils/nothing'\nconst name = './format'\nexport const load = () => import(name)\nexport const g = gone\n",
    })
    expect(problems(root)).toEqual([
      'UNRESOLVED: utils/odd.ts:3: import(name) (dynamic)',
      'UNRESOLVED: utils/odd.ts:1: @/utils/nothing (no such module under the scanned root)',
    ])
  })

  it('a file without an owner, or with two, is a problem', () => {
    expect(problems(tree({ ...BASE, 'newthing/tool.ts': 'export const x = 1\n' }))).toEqual([
      'UNCLASSIFIED: newthing/tool.ts belongs to no owner of the policy',
    ])
    const twice: Policy = {
      ...VIRTUAL,
      owners: [...VIRTUAL.owners, { owner: 'fmt', role: 'shared', include: ['utils/format.ts'] }],
    }
    expect(problems(tree(BASE), twice)).toEqual([
      'AMBIGUOUS: utils/format.ts is claimed by fmt and utils',
    ])
  })
})

describe('A1-04 — a forbidden direction, however it is spelled', () => {
  const spelled: Record<string, [string, string[]]> = {
    'the @/ alias': [
      "import { Screen } from '@/components/Screen'\nexport const use = Screen\n",
      [
        'FE-01: types/reach.ts:1 → components/Screen.tsx (Screen) [static] — types (shared) → components (screen)',
      ],
    ],
    'a relative path': [
      "import { Screen } from '../components/Screen'\nexport const use = Screen\n",
      [
        'FE-01: types/reach.ts:1 → components/Screen.tsx (Screen) [static] — types (shared) → components (screen)',
      ],
    ],
    'an index re-export': [
      "import { Screen } from '@/components'\nexport const use = Screen\n",
      [
        'FE-01: types/reach.ts:1 → components/Screen.tsx (Screen) [static] — types (shared) → components (screen), re-exported through components/index.ts',
        'FE-01: types/reach.ts:1 → components/index.ts (Screen) [static] — types (shared) → components (screen)',
      ],
    ],
    'export *': [
      "import { Screen } from '@/components/barrel'\nexport const use = Screen\n",
      [
        'FE-01: types/reach.ts:1 → components/Screen.tsx (Screen) [static] — types (shared) → components (screen), re-exported through components/barrel.ts',
        'FE-01: types/reach.ts:1 → components/barrel.ts (Screen) [static] — types (shared) → components (screen)',
      ],
    ],
    'a re-export of its own': [
      "export { Screen } from '@/components/Screen'\n",
      [
        'FE-01: types/reach.ts:1 → components/Screen.tsx (Screen) [static] — types (shared) → components (screen)',
      ],
    ],
    'a dynamic import': [
      "export const later = () => import('@/components/Screen')\n",
      [
        'FE-01: types/reach.ts:1 → components/Screen.tsx (*) [dynamic] — types (shared) → components (screen)',
      ],
    ],
    'a mixed type and value import': [
      "import { type ScreenProps, Screen } from '@/components/Screen'\nexport const use = (p: ScreenProps) => [Screen, p]\n",
      [
        'FE-01: types/reach.ts:1 → components/Screen.tsx (Screen) [static] — types (shared) → components (screen)',
      ],
    ],
    'a side-effect import': [
      "import '@/components/Screen'\nexport const x = 1\n",
      [
        'FE-01: types/reach.ts:1 → components/Screen.tsx [static] — types (shared) → components (screen)',
      ],
    ],
  }

  for (const [name, [text, expected]] of Object.entries(spelled))
    it(`shared types cannot reach a screen through ${name}`, () => {
      expect(problems(tree(BASE))).toEqual([])
      const root = tree({ ...BASE, 'types/reach.ts': text })
      expect(problems(root).sort()).toEqual([...expected].sort())
      // taken out again: the same checker passes
      rmSync(join(root, 'types/reach.ts'))
      expect(problems(root)).toEqual([])
    })

  it('a type-only look upward is not a runtime edge, in every spelling of it', () => {
    const root = tree({
      ...BASE,
      'types/typed.ts':
        "import type { ScreenProps } from '@/components/Screen'\n" +
        "import { type ScreenProps as P2 } from '@/components/Screen'\n" +
        // no `type` keyword, but used as a type only: the compiler erases it
        "import { ScreenProps as P3 } from '@/components/Screen'\n" +
        "export type { ScreenProps as P4 } from '@/components/Screen'\n" +
        'export const f = (a: ScreenProps, b: P2, c: P3) => [a, b, c]\n',
    })
    expect(problems(root)).toEqual([])
    const kinds = scan(root)
      .edges.filter((e) => e.from === 'types/typed.ts')
      .map((e) => e.kind)
    expect(kinds).toEqual(['type', 'type', 'type', 'type'])
  })

  it('what is allowed stays allowed: downward, sideways and a lazy screen', () => {
    const root = tree({
      ...BASE,
      'components/Lazy.tsx':
        "import { api } from '@/api/client'\nimport { at } from '@/timeline/evaluate'\n" +
        "export const Lazy = () => [api, at, import('./Screen')]\n",
      'stores/viewStore.ts': "import { at } from '@/timeline/evaluate'\nexport const view = at\n",
    })
    expect(problems(root)).toEqual([])
  })

  it('a store, a logic module and a view may not reach upward either', () => {
    const root = tree({
      ...BASE,
      'stores/bad.ts': "import { Scene } from '@/scene/Scene'\nexport const s = Scene\n",
      'timeline/bad.ts': "import { Screen } from '@/components/Screen'\nexport const t = Screen\n",
      'scene/bad.ts': "import { Screen } from '@/components/Screen'\nexport const v = Screen\n",
    })
    expect(problems(root)).toEqual([
      'FE-01: scene/bad.ts:1 → components/Screen.tsx (Screen) [static] — scene (view) → components (screen)',
      'FE-01: stores/bad.ts:1 → scene/Scene.tsx (Scene) [static] — stores (state) → scene (view)',
      'FE-01: timeline/bad.ts:1 → components/Screen.tsx (Screen) [static] — timeline (logic) → components (screen)',
    ])
  })

  it('on the real tree: the API client importing a panel is caught', () => {
    const root = copyOfSrc()
    expect(check(root, POLICY).problems).toEqual([])
    append(
      root,
      'api/client.ts',
      "import { PanelSection } from '@/components/layout/PanelSection'\nexport const leak = PanelSection\n",
    )
    const found = check(root, POLICY).problems
    expect(found).toHaveLength(1)
    expect(found[0]).toMatch(
      /^FE-01: api\/client\.ts:\d+ → components\/layout\/PanelSection\.tsx \(PanelSection\) \[static\] — api \(client\) → components \(screen\)$/,
    )
  })

  it('a cycle that is not recorded fails, with one closed path', () => {
    const root = tree({
      ...BASE,
      'utils/a.ts': "import { b } from './b'\nexport const a = () => b\n",
      'utils/b.ts': "import { c } from './c'\nexport const b = () => c\n",
      'utils/c.ts': "import { a } from './a'\nexport const c = () => a\n",
    })
    expect(problems(root)).toEqual([
      'CYCLE-NEW: 3 modules, e.g. utils/a.ts → utils/b.ts → utils/c.ts → utils/a.ts',
    ])
    expect(cycles(scan(root))).toEqual([['utils/a.ts', 'utils/b.ts', 'utils/c.ts']])
    // the same loop through a type is no runtime cycle
    const typed = tree({
      ...BASE,
      'utils/a.ts': "import { b } from './b'\nexport const a = () => b\nexport type A = number\n",
      'utils/b.ts': "import type { A } from './a'\nexport const b = (x: A) => x\n",
    })
    expect(problems(typed)).toEqual([])
  })
})

describe('A1-05 — the initial load', () => {
  const CHARTS: Record<string, string> = {
    'components/charts.tsx':
      "import { LineChart } from 'recharts'\nexport const Chart = () => LineChart\n",
  }

  it('a chart reached statically through a middle module and a barrel is caught, with its path', () => {
    const root = tree({
      ...BASE,
      ...CHARTS,
      'components/middle.ts': "export * from './charts'\n",
      'components/Analysis.tsx':
        "import { Compare } from './Compare'\nimport { Chart } from './middle'\nexport const Analysis = () => [Compare, Chart]\n",
    })
    expect(problems(root)).toEqual([
      'FE-03: recharts is loaded with the entry: main.tsx → App.tsx → components/Analysis.tsx → components/charts.tsx → pkg:recharts',
    ])
  })

  it('the same chart behind a dynamic import is not', () => {
    const root = tree({
      ...BASE,
      ...CHARTS,
      'components/Analysis.tsx':
        "import { Compare } from './Compare'\nexport const Analysis = () => [Compare, import('./charts')]\n",
    })
    expect(problems(root)).toEqual([])
    expect(staticReach(scan(root), 'main.tsx').packages.has('recharts')).toBe(false)
  })

  it('on the real tree: one static import of the walk runtime puts the physics engine back', () => {
    const root = copyOfSrc()
    append(
      root,
      'scene/MineCanvas.tsx',
      "import { WalkthroughRuntime } from '@/walkthrough/WalkthroughRuntime'\nexport const eager = WalkthroughRuntime\n",
    )
    const found = check(root, POLICY).problems.filter((p) => p.startsWith('FE-03'))
    expect(found.length).toBeGreaterThanOrEqual(1)
    expect(found.join('\n')).toMatch(
      /FE-03: @react-three\/rapier is loaded with the entry: main\.tsx → .*scene\/MineCanvas\.tsx → walkthrough\/WalkthroughRuntime\.tsx/,
    )
  })
})

describe('A1-08 — a comparison stays a comparison', () => {
  it('the baseline 4D, the scene and the timeline may not read it; its mount may', () => {
    expect(problems(tree(BASE))).toEqual([])
    const root = tree({
      ...BASE,
      'components/FourD.tsx':
        "import { useCompareStore } from '@/stores/compareStore'\nexport const FourD = () => useCompareStore.run\n",
      'scene/Scene.tsx':
        "import { Compare } from '@/components/Compare'\nexport const Scene = () => Compare\n",
      'components/Other.tsx':
        "import { Compare } from './Compare'\nexport const Other = () => Compare\n",
    })
    expect(problems(root)).toEqual([
      'FE-02: components/FourD.tsx:1 → stores/compareStore.ts (useCompareStore) [static] — components → stores: the baseline 4D, the scene and the exports never read a comparison',
      'FE-02: components/Other.tsx:1 → components/Compare.tsx (Compare) [static] — components → components: a comparison-only module is mounted in one place',
      'FE-02: scene/Scene.tsx:1 → components/Compare.tsx (Compare) [static] — scene → components: the baseline 4D, the scene and the exports never read a comparison',
    ])
  })

  it('a comparison may read the client and the stores, and may not change what it compares', () => {
    const reading =
      "import { api } from '@/api/client'\nimport { useCompareStore } from '@/stores/compareStore'\n" +
      'declare const useScenarioStore: (f: (s: { scene: unknown }) => unknown) => unknown\n' +
      'export const Compare = () => [api.get(), useCompareStore.run, useScenarioStore((s) => s.scene)]\n'
    expect(problems(tree({ ...BASE, 'components/Compare.tsx': reading }))).toEqual([])
    const changing = tree({
      ...BASE,
      'components/Compare.tsx':
        `${reading}declare const client: { putEconomicsConfig(a: string): void; postWhatIf(a: string): void; postCapacity(a: string): void }\n` +
        'const api2 = client\n' +
        'export const save = () => api.putEconomicsConfig("a")\n' +
        'export const other = () => api.postWhatIf("a")\n' +
        'export const fine = () => api.postCapacity("a")\n' +
        'export const swap = () => useScenarioStore.setState({ scene: null })\n' +
        'export const open = () => useScenarioStore.getState().setScene(null)\n' +
        'export const keep = () => localStorage.setItem("c", "1")\n' +
        'export const unused = api2\n',
    })
    expect(problems(changing).map((p) => p.replace(/:\d+ (calls|uses) /, ' $1 '))).toEqual([
      'FE-02: components/Compare.tsx calls api.putEconomicsConfig — a comparison never writes through the API',
      `FE-02: components/Compare.tsx calls api.postWhatIf — ${ONE_POST}`,
      'FE-02: components/Compare.tsx calls useScenarioStore.setState — a comparison never replaces the active scenario or the baseline scene',
      'FE-02: components/Compare.tsx calls useScenarioStore.getState().setScene — a comparison never replaces the active scenario or the baseline scene',
      'FE-02: components/Compare.tsx uses localStorage — a comparison is never persisted',
    ])
    // the same calls in a module that is NOT a comparison are its own business
    const editor = tree({
      ...BASE,
      'components/Editor.tsx':
        'declare const api: { putEconomicsConfig(a: string): void }\nexport const save = () => api.putEconomicsConfig("a")\n',
    })
    expect(problems(editor)).toEqual([])
  })

  it('an experiment module (reserved) is a comparison too: the scene may not read it', () => {
    const root = tree({
      ...BASE,
      'experiments/runs.ts': 'export const runs: number[] = []\n',
      'scene/Scene.tsx':
        "import { runs } from '@/experiments/runs'\nexport const Scene = () => runs\n",
      'stores/scenarioStore.ts':
        "import { runs } from '@/experiments/runs'\nexport const owned = runs\n",
    })
    expect(problems(root)).toEqual([
      'FE-02: scene/Scene.tsx:1 → experiments/runs.ts (runs) [static] — scene → experiments: the baseline 4D, the scene and the exports never read a comparison',
      'FE-02: stores/scenarioStore.ts:1 → experiments/runs.ts (runs) [static] — stores → experiments: a comparison-only module is mounted in one place',
    ])
  })

  it('on the real tree: the 4D results reading the capacity store, and the panel replacing the scene', () => {
    const root = copyOfSrc()
    append(
      root,
      'components/timeline/FourDResults.tsx',
      "import { useCapacityStore } from '@/stores/capacityStore'\nexport const leak = useCapacityStore\n",
    )
    expect(check(root, POLICY).problems).toEqual([
      expect.stringMatching(
        /^FE-02: components\/timeline\/FourDResults\.tsx:\d+ → stores\/capacityStore\.ts \(useCapacityStore\) \[static\] — components → stores: the baseline 4D, the scene and the exports never read a comparison$/,
      ),
    ])
    const other = copyOfSrc()
    append(
      other,
      'components/panels/CapacityPanel.tsx',
      'export const swap = () => useScenarioStore.setState({ scene: null })\n',
    )
    expect(check(other, POLICY).problems).toEqual([
      expect.stringMatching(
        /^FE-02: components\/panels\/CapacityPanel\.tsx:\d+ calls useScenarioStore\.setState — a comparison never replaces the active scenario or the baseline scene$/,
      ),
    ])
    // the explicit economics editor keeps its PUT
    expect(readFileSync(join(SRC, 'components/panels/AnalysisPanel.tsx'), 'utf8')).toContain(
      'api.putEconomicsConfig',
    )
  })
})

/** the 1-based line of the one line that ends with `mark` */
function lineOf(root: string, file: string, mark: string): number {
  const lines = readFileSync(join(root, file), 'utf8').split('\n')
  const found = lines.flatMap((text, index) => (text.trimEnd().endsWith(mark) ? [index + 1] : []))
  expect(found, mark).toHaveLength(1)
  return found[0] ?? 0
}

const NEVER_REPLACES = 'a comparison never replaces the active scenario or the baseline scene'
const NEVER_WRITES = 'a comparison never writes through the API'
const NEVER_MOVES = 'a comparison never moves the baseline 4D'
const NEVER_CACHED = 'a comparison is never written into a cache another view reads'
const NEVER_PERSISTED = 'a comparison is never persisted'
const ONE_POST =
  "a comparison POSTs only the read-only capacity comparison, the read-only fill-cycle comparison and the experiment store's own requests"
const CLIENT_ONLY = 'a comparison reaches the server through the API client only'

/** what the review planted, and the same thing written every other way a
 * module can write it: [the planted source, what is reported for the line
 * marked `// <key>`, why] */
const R3_PLANTED: Record<string, [string, string, string]> = {
  // the review's (a): the action destructured out of the state
  destructured: [
    'export const viaGetState = () => {\n' +
      '  const { setScene, epoch } = useScenarioStore.getState() // destructured\n' +
      '  setScene(null, epoch)\n}\n',
    'takes { setScene } = useScenarioStore.getState() [useScenarioStore.getState().setScene]',
    NEVER_REPLACES,
  ],
  // the review's (b): the action obtained through a selector
  selector: [
    'export function useViaSelector() {\n' +
      '  const setScene = useScenarioStore((s) => s.setScene) // selector\n' +
      '  const epoch = useScenarioStore((s) => s.epoch)\n' +
      '  return () => setScene(null, epoch)\n}\n',
    'takes s.setScene [useScenarioStore.getState().setScene]',
    NEVER_REPLACES,
  ],
  // the review's (c): the client under a local name
  alias: [
    'const client = api\n' +
      'export const viaAlias = (id: string) =>\n' +
      '  client.putEconomicsConfig(id, {} as never) // alias\n',
    'calls client.putEconomicsConfig [api.putEconomicsConfig]',
    NEVER_WRITES,
  ],
  direct: [
    'export const swapState = () => useScenarioStore.setState({ scene: null }) // direct\n',
    'calls useScenarioStore.setState',
    NEVER_REPLACES,
  ],
  'state alias': [
    'export const viaState = () => {\n' +
      '  const state = useScenarioStore.getState()\n' +
      '  state.replaceScenarioDocument({} as never) // state alias\n}\n',
    'calls state.replaceScenarioDocument [useScenarioStore.getState().replaceScenarioDocument]',
    NEVER_REPLACES,
  ],
  'import alias': [
    "import { useScenarioStore as scenarioHook } from '@/stores/scenarioStore'\n" +
      'export const renamed = () => scenarioHook.getState().setScenario(null) // import alias\n',
    'calls scenarioHook.getState().setScenario [useScenarioStore.getState().setScenario]',
    NEVER_REPLACES,
  ],
  'whole state': [
    'export function useWholeState() {\n' +
      '  const { applyScene } = useScenarioStore() // whole state\n' +
      '  return applyScene\n}\n',
    'takes { applyScene } = useScenarioStore() [useScenarioStore.getState().applyScene]',
    NEVER_REPLACES,
  ],
  'selector object': [
    'export const usePicked = () =>\n' +
      '  useScenarioStore((s) => ({ scene: s.scene, set: s.setJob })) // selector object\n',
    'takes s.setJob [useScenarioStore.getState().setJob]',
    NEVER_REPLACES,
  ],
  'handed on': [
    'export const mutation = { mutationFn: api.putEconomicsConfig } // handed on\n',
    'takes api.putEconomicsConfig',
    NEVER_WRITES,
  ],
  'member alias': [
    'const { deleteScenario: forget } = api // member alias\n' +
      'export const viaMember = (id: string) => forget(id)\n',
    'takes { deleteScenario: forget } = api [api.deleteScenario]',
    NEVER_WRITES,
  ],
  'by key': [
    "export const byKey = (id: string) => api['deleteScenario'](id) // by key\n",
    "calls api['deleteScenario'] [api.deleteScenario]",
    NEVER_WRITES,
  ],
  'another post': [
    'export const otherPost = (id: string) => api.postWhatIf(id, {}) // another post\n',
    'calls api.postWhatIf',
    ONE_POST,
  ],
  timeline: [
    "import { useTimelineStore } from '@/stores/timelineStore'\n" +
      'export const useRewind = () => useTimelineStore((s) => s.restart) // timeline\n',
    'takes s.restart [useTimelineStore.getState().restart]',
    NEVER_MOVES,
  ],
  cache: [
    'export function useCacheWrite() {\n' +
      '  const { setQueryData } = useQueryClient() // cache\n' +
      '  return setQueryData\n}\n',
    'takes { setQueryData } = useQueryClient() [setQueryData]',
    NEVER_CACHED,
  ],
  storage: [
    "export const persist = () => window.localStorage.setItem('c', '1') // storage\n",
    'uses window.localStorage [localStorage]',
    NEVER_PERSISTED,
  ],
  'storage by key': [
    "export const stash = () => window['sessionStorage'].setItem('c', '1') // storage by key\n",
    "uses window['sessionStorage'] [sessionStorage]",
    NEVER_PERSISTED,
  ],
  'function selector': [
    'function pickAction(s: { setScene: unknown }) {\n' +
      '  return s.setScene // function selector\n}\n' +
      'export const useNamed = () => useScenarioStore(pickAction as never)\n',
    'takes s.setScene [useScenarioStore.getState().setScene]',
    NEVER_REPLACES,
  ],
  'destructured selector': [
    'export const useParameter = () =>\n' +
      '  useScenarioStore(({ setJob }) => setJob) // destructured selector\n',
    'takes { setJob } [useScenarioStore.getState().setJob]',
    NEVER_REPLACES,
  ],
  subscriber: [
    'export const watch = () =>\n' +
      '  useScenarioStore.subscribe((s) => s.setScene(null, 0)) // subscriber\n',
    'calls s.setScene [useScenarioStore.getState().setScene]',
    NEVER_REPLACES,
  ],
  'loaded later': [
    'export const lazily = async (id: string) => {\n' +
      "  const { api: late } = await import('@/api/client')\n" +
      '  return late.deleteScenario(id) // loaded later\n}\n',
    'calls late.deleteScenario [api.deleteScenario]',
    NEVER_WRITES,
  ],
  'whole client': [
    'export const everything = () => Object.values(api) // whole client\n',
    'hands on api [the whole api, not followed]',
    NEVER_WRITES,
  ],
  'computed key': [
    'export const anyOf = (key: string) =>\n' +
      '  (api as unknown as Record<string, () => void>)[key]?.() // computed key\n',
    'calls (api as unknown as Record<string, () => void>)[key] [a computed member of api]',
    NEVER_WRITES,
  ],
  'around the client': [
    "export const raw = (id: string) => fetch(`/api/v1/scenarios/${id}`, { method: 'DELETE' }) // around the client\n",
    'uses fetch',
    CLIENT_ONLY,
  ],
}

/** what a comparison module may go on doing */
const R3_ALLOWED =
  // the review's (d): the words of a forbidden call are not a call
  'export const NOTE = "useScenarioStore.setState({ scene: null })"\n' +
  'export const HINT = `api.putEconomicsConfig(id) and localStorage are not used here`\n' +
  '// useScenarioStore.getState().setScene(null, 0); api.deleteScenario(id)\n' +
  '/* window.localStorage.setItem("c", "1") */\n' +
  // reading the baseline, every way
  'export function useReads() {\n' +
  '  const scene = useScenarioStore((s) => s.scene)\n' +
  '  const { scenario, epoch } = useScenarioStore.getState()\n' +
  '  const picked = useScenarioStore((s) => ({ scene: s.scene, jobs: s.jobs }))\n' +
  '  const state = useScenarioStore.getState()\n' +
  '  return [scene, scenario, epoch, picked.scene, state.sceneRevision, state.scene?.status]\n}\n' +
  // the read-only requests, also through a local name
  'const reader = api\n' +
  'export const reads = (id: string) =>\n' +
  '  [reader.getEconomicsConfig(id), api.getCapacityBaseline(id), api.postCapacity] as const\n' +
  // something of its own that only shares a name
  'const local = { putEconomicsConfig: (id: string) => id, setState: (v: number) => v }\n' +
  'export const own = () => [local.putEconomicsConfig("a"), local.setState(1)]\n' +
  'export const labels = { localStorage: "a label", setQueryData: "another" }\n'

describe('R3 (PR #68 review) — what a comparison may not do, however it is written', () => {
  const of = (key: string): [string, string, string] => R3_PLANTED[key] ?? ['', '', '']
  const planted = (keys: string[]): string => keys.map((key) => of(key)[0]).join('')
  const expected = (root: string, file: string, keys: string[]): string[] =>
    keys
      .map((key) => ({ key, line: lineOf(root, file, `// ${key}`) }))
      .sort((a, b) => a.line - b.line)
      .map(({ key, line }) => `FE-02: ${file}:${line} ${of(key)[1]} — ${of(key)[2]}`)

  const PANEL = 'components/panels/CapacityPanel.tsx'

  it('in the comparison panel of the real tree: every way of writing it is reported', () => {
    const keys = Object.keys(R3_PLANTED)
    const root = copyOfSrc()
    expect(check(root, POLICY).problems).toEqual([])
    append(root, PANEL, planted(keys))
    expect(check(root, POLICY).problems).toEqual(expected(root, PANEL, keys))
  })

  // each of the review's three alone is reported too (not only in the company
  // of the others). A test of its own each: one test reads the whole tree
  // once or twice — five readings in one test passed here and ran past the
  // 5 s limit on the CI runner (PR #68, `1cb5724`)
  it.each(['destructured', 'selector', 'alias'])(
    'in the comparison panel of the real tree: "%s" alone is reported too',
    (key) => {
      const alone = copyOfSrc()
      append(alone, PANEL, of(key)[0])
      expect(check(alone, POLICY).problems).toEqual(expected(alone, PANEL, [key]))
    },
  )

  it('in an experiment module (reserved): the same', () => {
    const file = 'experiments/whatIfRun.ts'
    const header =
      "import { useQueryClient } from '@tanstack/react-query'\n" +
      "import { api } from '@/api/client'\n" +
      "import { useScenarioStore } from '@/stores/scenarioStore'\n"
    const keys = Object.keys(R3_PLANTED)
    const root = copyOfSrc()
    mkdirSync(join(root, 'experiments'), { recursive: true })
    writeFileSync(join(root, file), `${header}${R3_ALLOWED}`)
    expect(check(root, POLICY).problems).toEqual([])
    writeFileSync(join(root, file), `${header}${R3_ALLOWED}${planted(keys)}`)
    expect(check(root, POLICY).problems).toEqual(expected(root, file, keys))
  })

  it("Phase 24D: the experiment workspace makes the experiment store's requests and no other write", () => {
    const file = 'experiments/requests.ts'
    const own =
      "import { api } from '@/api/client'\n" +
      'export const keep = (id: string, key: string) => api.postExperiment(id, {} as never, key)\n' +
      'export const start = (id: string, key: string) => api.postExperimentRun(id, {}, key)\n' +
      'export const stop = (id: string, run: string) => api.postExperimentRunCancel(id, run)\n' +
      'export const read = (id: string) => [api.getExperiment(id), api.listExperiments({})]\n'
    const root = copyOfSrc()
    writeFileSync(join(root, file), own)
    expect(check(root, POLICY).problems).toEqual([])
    writeFileSync(
      join(root, file),
      `${own}export const other = (id: string) => api.postWhatIf(id, {} as never)\n` +
        'export const gone = (id: string) => api.deleteScenario(id)\n',
    )
    expect(check(root, POLICY).problems).toEqual([
      expect.stringMatching(
        /^FE-02: experiments\/requests\.ts:\d+ calls api\.postWhatIf — a comparison POSTs only /,
      ),
      expect.stringMatching(
        /^FE-02: experiments\/requests\.ts:\d+ calls api\.deleteScenario — a comparison never writes through the API$/,
      ),
    ])
  })

  it('Phase 24D: the experiment workspace is mounted in ONE place', () => {
    expect(POLICY.comparison.mountedBy).toContain('components/panels/ExperimentsMount.tsx')
    const root = copyOfSrc()
    const importers = check(root, POLICY)
      .graph.edges.filter(
        (e) => e.to.startsWith('experiments/') && !e.from.startsWith('experiments/'),
      )
      .filter((e) => !isOutside(e.from))
      .map((e) => `${e.from} → ${e.to} (${e.kind})`)
    expect(importers).toEqual([
      'components/panels/ExperimentsMount.tsx → experiments/ExperimentsWorkspace.tsx (dynamic)',
    ])
    // a second importer — the 4D, say — is a violation
    append(
      root,
      'components/timeline/FourDResults.tsx',
      "export { rowsOf } from '@/experiments/model'\n",
    )
    expect(
      check(root, POLICY)
        .violations.filter((v) => v.rule === 'FE-02')
        .map((v) => `${v.from} → ${v.to}`),
    ).toEqual(['components/timeline/FourDResults.tsx → experiments/model.ts'])
  })

  it('what a comparison goes on doing stays allowed, and so does the editing screen', () => {
    const root = copyOfSrc()
    append(root, 'components/panels/CapacityPanel.tsx', R3_ALLOWED)
    expect(check(root, POLICY).problems).toEqual([])
    // the explicit economics editor is no comparison: it keeps its PUT, and
    // may replace the scene
    append(
      root,
      'components/panels/AnalysisPanel.tsx',
      'export const editorMayWrite = () => useScenarioStore.getState().setScene(null, 0)\n',
    )
    expect(check(root, POLICY).problems).toEqual([])
    expect(readFileSync(join(SRC, 'components/panels/AnalysisPanel.tsx'), 'utf8')).toContain(
      'api.putEconomicsConfig',
    )
  })

  it('without the module of the store, a member of the state is judged by its use', () => {
    // a virtual tree: nothing says which members of the state are actions
    const declared =
      "import { api } from '@/api/client'\n" +
      'declare const useScenarioStore: {\n' +
      '  <T>(selector: (s: Record<string, never>) => T): T\n' +
      '  getState(): Record<string, (...a: unknown[]) => void>\n' +
      '  setState(p: object): void\n}\n'
    const file = 'components/Compare.tsx'
    const root = tree({
      ...BASE,
      'api/client.ts': 'export const api = { get: () => null, putThing: (a: string) => a }\n',
      [file]:
        `${declared}export const Compare = () => {\n` +
        '  const scene = useScenarioStore((s) => s.scene)\n' +
        '  const { setScene, epoch } = useScenarioStore.getState()\n' +
        '  const reset = useScenarioStore((s) => s.reset)\n' +
        '  const client = api\n' +
        '  return [\n' +
        '    scene,\n' +
        '    epoch,\n' +
        '    () => setScene(null, epoch), // called: destructured\n' +
        '    () => reset(), // called: selector\n' +
        '    () => client.putThing("a"), // called: alias\n' +
        '    "useScenarioStore.setState({ scene: null })",\n' +
        '  ]\n}\n',
    })
    expect(problems(root)).toEqual([
      `FE-02: ${file}:${lineOf(root, file, '// called: destructured')} calls setScene [useScenarioStore.getState().setScene] — ${NEVER_REPLACES}`,
      `FE-02: ${file}:${lineOf(root, file, '// called: selector')} calls reset [useScenarioStore.getState().reset] — ${NEVER_REPLACES}`,
      `FE-02: ${file}:${lineOf(root, file, '// called: alias')} calls client.putThing [api.putThing] — ${NEVER_WRITES}`,
    ])
  })

  it('what the syntax tree of ONE module does not tell is said, not hidden', () => {
    // a function of ANOTHER module (no comparison itself) is not followed
    // into what it does: the browser test of the capacity comparison
    // (`backend/tests/test_shell_e2e.py`) and the read-only request tests
    // hold the baseline at run time
    const root = copyOfSrc()
    writeFileSync(
      join(root, 'components/panels/outsideHelper.ts'),
      "import { useScenarioStore } from '@/stores/scenarioStore'\n" +
        'export const wipe = () => useScenarioStore.getState().setScene(null, 0)\n',
    )
    append(
      root,
      'components/panels/CapacityPanel.tsx',
      "import { wipe } from './outsideHelper'\nexport const indirect = () => wipe()\n",
    )
    expect(check(root, POLICY).problems).toEqual([])
  })

  it('the policy names the store module, and it must be one the checker can read', () => {
    const stores = POLICY.forbiddenCalls.filter((entry) => 'module' in entry)
    expect(stores.map((entry) => (entry as { module: string }).module)).toEqual([
      'stores/scenarioStore.ts',
      'stores/timelineStore.ts',
    ])
    const gone = copyOfSrc()
    rmSync(join(gone, 'stores/timelineStore.ts'))
    expect(check(gone, POLICY).problems).toContain(
      'POLICY: the store module stores/timelineStore.ts of useTimelineStore does not exist',
    )
    const opaque = copyOfSrc()
    writeFileSync(
      join(opaque, 'stores/timelineStore.ts'),
      'export const useTimelineStore = Object.freeze({})\n',
    )
    expect(check(opaque, POLICY).problems).toContain(
      'POLICY: the store module stores/timelineStore.ts declares no state of useTimelineStore the checker can read',
    )
  })
})

describe('A1-06 (frontend) — exceptions are exact, and the checker is no product code', () => {
  const excepted = (over: Partial<Exception> = {}): Exception => ({
    rule: 'FE-01',
    from: 'types/old.ts',
    to: 'components/Screen.tsx',
    kind: 'static',
    reason: 'test',
    since: 'test',
    resolveWhen: 'test',
    ...over,
  })
  const imports = "import { Screen } from '@/components/Screen'\nexport const use = Screen\n"

  it('the same number of violations somewhere else fails; a stale exception is named', () => {
    const policy: Policy = { ...VIRTUAL, exceptions: [excepted()] }
    expect(problems(tree({ ...BASE, 'types/old.ts': imports }), policy)).toEqual([])
    const moved = tree({ ...BASE, 'types/old.ts': 'export const x = 1\n', 'types/new.ts': imports })
    expect(problems(moved, policy)).toEqual([
      'FE-01: types/new.ts:1 → components/Screen.tsx (Screen) [static] — types (shared) → components (screen)',
      'EXCEPTION-STALE: FE-01 types/old.ts components/Screen.tsx static matches no import any more — remove it',
    ])
  })

  it('an exception is one edge, one kind and the named symbols; duplicates and typos are named', () => {
    const root = tree({ ...BASE, 'types/old.ts': imports })
    const narrowed: Policy = { ...VIRTUAL, exceptions: [excepted({ symbols: ['Other'] })] }
    expect(problems(root, narrowed)[0]).toContain('— the exception covers ["Other"] only')
    const lazy = tree({
      ...BASE,
      'types/old.ts': "export const l = () => import('@/components/Screen')\n",
    })
    expect(problems(lazy, { ...VIRTUAL, exceptions: [excepted()] })).toEqual([
      'FE-01: types/old.ts:1 → components/Screen.tsx (*) [dynamic] — types (shared) → components (screen)',
      'EXCEPTION-STALE: FE-01 types/old.ts components/Screen.tsx static matches no import any more — remove it',
    ])
    expect(problems(root, { ...VIRTUAL, exceptions: [excepted(), excepted()] })).toEqual([
      'EXCEPTION-DUPLICATE: FE-01 types/old.ts components/Screen.tsx static',
    ])
    expect(
      problems(root, { ...VIRTUAL, exceptions: [excepted({ from: 'types/odl.ts' })] }),
    ).toContain(
      'EXCEPTION-NO-SUCH-FILE: FE-01 types/odl.ts components/Screen.tsx static (types/odl.ts)',
    )
    expect(problems(root, { ...VIRTUAL, exceptions: [excepted({ reason: ' ' })] })).toEqual([
      'EXCEPTION-INCOMPLETE: FE-01 types/old.ts components/Screen.tsx static has no reason',
    ])
  })

  it('a product module that imports a test, a fixture or a checker helper fails', () => {
    const root = tree({
      ...BASE,
      'utils/format.test.ts': 'export const t = 1\n',
      'utils/data.fixture.ts': 'export const d = 1\n',
      'utils/check.support.ts': 'export const c = 1\n',
      'utils/uses.ts':
        "import { t } from './format.test'\nimport { d } from './data.fixture'\nimport { c } from './check.support'\nexport const all = [t, d, c]\n",
    })
    expect(problems(root)).toEqual([
      'FE-00: utils/uses.ts:3 → utils/check.support.ts (c) [static] — the product imports a test, fixture or checker file',
      'FE-00: utils/uses.ts:2 → utils/data.fixture.ts (d) [static] — the product imports a test, fixture or checker file',
      'FE-00: utils/uses.ts:1 → utils/format.test.ts (t) [static] — the product imports a test, fixture or checker file',
    ])
  })

  it('the checker and its policy are not reachable from the entry', () => {
    const reach = staticReach(scan(SRC), POLICY.entry)
    for (const file of reach.modules.keys()) expect(isOutside(file), file).toBe(false)
    expect(reach.packages.has('typescript')).toBe(false)
  })
})
