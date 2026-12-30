/**
 * Phase 24D — how the experiment workspace gets onto the page: ONE entry in
 * the Analysis tabs, its own chunk asked for when the tab is first opened,
 * and a container whose requests and cache keys are its own.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { ANALYSIS_TABS, analysisTabNeedsMine } from './workflowTabs'
import { ExperimentsMount } from './ExperimentsMount'

const SRC = join(__dirname, '..', '..')
const read = (path: string): string => readFileSync(join(SRC, path), 'utf8')

describe('the Experiments tab', () => {
  it('is one entry of the Analysis tabs — the only one that needs no mine', () => {
    expect(ANALYSIS_TABS.filter((t) => t.label === 'Experiments').map((t) => t.id)).toEqual([
      'EXPERIMENTS',
    ])
    expect(ANALYSIS_TABS.filter((t) => !analysisTabNeedsMine(t.id)).map((t) => t.id)).toEqual([
      'EXPERIMENTS',
    ])
  })

  it('asks for nothing until it is opened, then shows its own loading line', () => {
    expect(renderToStaticMarkup(<ExperimentsMount active={false} />)).toBe('')
    const opened = renderToStaticMarkup(<ExperimentsMount active />)
    expect(opened).toContain('data-testid="experiments-mount"')
    expect(opened).toContain('data-testid="lazy-pending"')
    expect(opened).toContain('data-area="experiments"')
  })

  it('is mounted beside the other tabs with an active flag, through the one lazy boundary', () => {
    const workspace = read('components/layout/AnalysisWorkspace.tsx')
    expect(workspace).toContain("<ExperimentsMount active={tab === 'EXPERIMENTS'} />")
    const mount = read('components/panels/ExperimentsMount.tsx')
    expect(mount).toContain("import('@/experiments/ExperimentsWorkspace')")
    expect(mount).toContain('<LazySection')
    expect(mount).not.toMatch(/\blazy\(/)
    // nothing else of the application reaches into experiments/ (FE-02 proves the graph)
    expect(mount.match(/@\/experiments\//g)).toHaveLength(1)
  })
})

describe('the workspace container', () => {
  const container = read('experiments/ExperimentsWorkspace.tsx')

  it('reads and invalidates only its own cache keys', () => {
    const keys = [...container.matchAll(/queryKey: \[([^\]]+)\]/g)].map((m) => m[1] ?? '')
    expect(keys.length).toBeGreaterThanOrEqual(10)
    for (const key of keys) expect(key.startsWith("'experiments'"), key).toBe(true)
    expect(container).not.toContain('setQueryData')
    expect(container).not.toMatch(/localStorage|sessionStorage|indexedDB/)
  })

  it('reads the open mine and changes nothing of the application', () => {
    const scenario = [...container.matchAll(/useScenarioStore\(\(s\) => ([^)]+)\)/g)].map(
      (m) => m[1],
    )
    expect(scenario).toEqual([
      's.scenario?.id ?? null',
      's.scenario?.name ?? null',
      's.demo !== null',
      's.scenario?.mining.method ?? null',
    ])
    expect(container).not.toContain('useScenarioStore.getState')
    expect(container).not.toContain('useTimelineStore')
    // the viewer is read for whether the tab is shown; it is never moved from here
    expect(container.match(/useViewerStore\(/g)).toHaveLength(1)
    expect(container).not.toMatch(/setStage|setMode|setAnalysisTab/)
  })

  it('makes the three requests of the experiment store, each making request with a key', () => {
    const posts = [...container.matchAll(/api\.(post\w+)\(/g)].map((m) => m[1])
    expect(posts.sort()).toEqual(['postExperiment', 'postExperimentRun', 'postExperimentRunCancel'])
    expect(container).toMatch(/api\.postExperiment\([^)]*createKeys\.keyFor\(v\)\)/)
    expect(container).toMatch(/api\.postExperimentRun\([^)]*runKeys\.keyFor\(v\)\)/)
    expect(container).not.toMatch(/api\.(put|delete|patch)\w*\(/)
  })

  it('follows a run that has not ended and stops when it has', () => {
    expect(container).toContain('refetchInterval: (query) =>')
    expect(container).toContain('pollDelayMs(')
    expect(container).toContain('refetchIntervalInBackground: true')
    // an answer is shown only for what is open now
    expect(container).toContain('openRef.current !== v.experimentId')
    expect(container).toContain('mineRef.current !== v.scenarioId')
  })
})
