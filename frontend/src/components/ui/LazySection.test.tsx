/**
 * R0 review B1 / B2 — the lazy boundaries of the shell.
 *
 * What a section shows while it loads and when it cannot be loaded is
 * asserted on the rendered markup. Where the wiring lives in effects and in
 * an error boundary (which need a DOM and a real chunk request) it is
 * asserted on the source text here and OBSERVED in the browser: the
 * failure-injection tests of `backend/tests/test_shell_e2e.py` hold and
 * refuse the real chunks of a production build.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import { useLocaleStore } from '@/i18n/locale'
import { WalkRuntimeNoticeBody } from '@/walkthrough/WalkRuntimeNotice'
import { ChunkLoadError } from './chunkFailure'
import { LazyFailure, LazySection } from './LazySection'

const SRC = join(__dirname, '..', '..')
const read = (file: string) => readFileSync(join(SRC, file), 'utf8')

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path)
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

afterEach(() => useLocaleStore.getState().setLocale('en'))

describe('a lazy section that is loading or could not be loaded (R0 review B2)', () => {
  it('shows a loading line — and nothing of the section — while its chunk is on its way', () => {
    const html = renderToStaticMarkup(
      <LazySection area="analysis" title="x" load={() => new Promise(() => undefined)} />,
    )
    expect(html).toContain('data-testid="lazy-pending"')
    expect(html).toContain('data-area="analysis"')
    expect(html).not.toContain('lazy-error')
  })

  it('the failure names the section, shows the browser reason and offers Retry and a manual reload', () => {
    const html = renderToStaticMarkup(
      <LazyFailure
        area="fourd-results"
        title="The 4D results card could not be loaded"
        error={
          new ChunkLoadError(
            new TypeError('Failed to fetch dynamically imported module: /assets/F.js'),
          )
        }
        attempt={0}
        onRetry={() => undefined}
      />,
    )
    expect(html).toContain('role="alert"')
    expect(html).toContain('data-testid="lazy-error"')
    expect(html).toContain('data-area="fourd-results"')
    expect(html).toContain('data-attempt="0"')
    expect(html).toContain('data-cause="download"')
    expect(html).toContain('could not be downloaded')
    expect(html).toContain('The 4D results card could not be loaded')
    expect(html).toContain('Failed to fetch dynamically imported module: /assets/F.js')
    expect(html).toContain('data-action="retry"')
    expect(html).toContain('data-action="reload"')
    expect(html).toContain('Everything else keeps working')
    expect(html).toContain('unsaved form edits are lost')
    expect(html).not.toContain('Retry failed again')
    // a recovery is never the workflow's primary action (at most ONE primary, rule 191)
    expect(html).not.toContain('data-variant="primary"')
  })

  it('an exception while the section renders is kept in the section and is not called a download', () => {
    const html = renderToStaticMarkup(
      <LazyFailure
        area="analysis"
        title="The Analysis workspace could not be loaded"
        error={new RangeError('Invalid array length')}
        attempt={0}
        onRetry={() => undefined}
      />,
    )
    expect(html).toContain('data-cause="render"')
    expect(html).toContain('stopped with an error while it was being shown')
    expect(html).not.toContain('could not be downloaded')
    expect(html).toContain('Invalid array length')
    expect(html).toContain('data-action="retry"')
    expect(html).toContain('data-action="reload"')
  })

  it('a retry that failed again says so', () => {
    const html = renderToStaticMarkup(
      <LazyFailure area="analysis" title="x" error={null} attempt={1} onRetry={() => undefined} />,
    )
    expect(html).toContain('data-attempt="1"')
    expect(html).toContain('Retry failed again.')
  })

  it('the Walk notice offers the same entry again, a manual reload and a dismissal', () => {
    const body = (canRetry: boolean, attempts: number) =>
      renderToStaticMarkup(
        <WalkRuntimeNoticeBody
          failure={{ attempts, detail: 'Failed to fetch dynamically imported module' }}
          canRetry={canRetry}
          retryHint="No completed decline segment is available at this day."
          onRetry={() => undefined}
          onDismiss={() => undefined}
        />,
      )
    const html = body(true, 1)
    expect(html).toContain('data-testid="walk-unavailable"')
    expect(html).toContain('data-attempts="1"')
    expect(html).toContain('Walk could not be loaded')
    expect(html).toContain('Failed to fetch dynamically imported module')
    for (const action of ['retry', 'reload', 'dismiss']) {
      expect(html).toContain(`data-action="${action}"`)
    }
    expect(html).not.toContain('disabled=""')
    expect(html).not.toContain('Retry failed again')
    expect(html).not.toContain('data-variant="primary"')
    expect(html).not.toContain('No completed decline segment')
    // the entry keeps its readiness gate: no retry from a view Walk cannot be entered from,
    // and the button says why (the Walk button's own readiness message)
    const gated = body(false, 2)
    expect(gated).toMatch(
      /<button[^>]*disabled=""[^>]*title="No completed decline segment is available at this day\."[^>]*data-action="retry"/,
    )
    expect(gated).toContain('Retry failed again.')
  })

  it('both are Korean in the Korean UI (the data-* contract untouched)', () => {
    useLocaleStore.getState().setLocale('ko')
    const card = renderToStaticMarkup(
      <LazyFailure
        area="analysis"
        title="The Analysis workspace could not be loaded"
        error={null}
        attempt={1}
        onRetry={() => undefined}
      />,
    )
    expect(card).toContain('분석 워크스페이스를 불러오지 못했습니다')
    expect(card).toContain('다시 시도')
    expect(card).toContain('페이지 새로고침')
    expect(card).toContain('다시 시도했지만 또 실패했습니다.')
    expect(card).toContain('data-action="retry"')
    const notice = renderToStaticMarkup(
      <WalkRuntimeNoticeBody
        failure={{ attempts: 1, detail: null }}
        canRetry
        onRetry={() => undefined}
        onDismiss={() => undefined}
      />,
    )
    expect(notice).toContain('워크스루를 불러오지 못했습니다')
    expect(notice).toContain('워크스루 다시 시도')
    expect(notice).toContain('닫기')
  })
})

describe('where the lazy boundaries and the Analysis completion live (R0 review B1 / B2)', () => {
  const left = read('components/layout/LeftPanel.tsx')
  const right = read('components/layout/RightPanel.tsx')
  const workspace = read('components/layout/AnalysisWorkspace.tsx')
  const runtime = read('walkthrough/lazyRuntime.ts')

  it('the Analysis stage is completed by the workspace itself, never by the frame that loads it', () => {
    // the frame is mounted while the chunk is on its way and when it failed
    expect(left).not.toContain('markViewerStageComplete')
    expect(left).not.toContain('useEffect')
    // the loaded workspace records it: in the Analysis mode, over a scene, for the revision on screen
    expect(workspace).toContain(
      "if (shownInAnalysis && hasScene) markViewerStageComplete('ANALYSIS', sceneRevision)",
    )
    expect(workspace).toContain("useViewerStore((s) => s.mode) === 'ANALYSIS'")
    const completers = sources(SRC)
      .filter((file) => readFileSync(file, 'utf8').includes("markViewerStageComplete('ANALYSIS'"))
      .map((file) => relative(SRC, file))
    expect(completers).toEqual(['components/layout/AnalysisWorkspace.tsx'])
  })

  it('both lazy panels are mounted through the isolating boundary, not a bare Suspense', () => {
    for (const [src, area] of [
      [left, 'analysis'],
      [right, 'fourd-results'],
    ] as const) {
      expect(src).toContain('<LazySection')
      expect(src).toContain(`area="${area}"`)
      expect(src).not.toContain('<Suspense')
      expect(src).not.toMatch(/\blazy\(/)
    }
  })

  it('React.lazy is called in the two guarded places only', () => {
    const callers = sources(SRC)
      .filter((file) => /\blazy(<[^>]*>)?\(/.test(readFileSync(file, 'utf8')))
      .map((file) => relative(SRC, file))
      .sort()
    expect(callers).toEqual(['components/ui/LazySection.tsx', 'walkthrough/lazyRuntime.ts'])
  })

  it('the Walk runtime has ONE lazy component per entry — none at module level, none built per render', () => {
    const canvas = read('scene/MineCanvas.tsx')
    // no module-level lazy that would keep the first failure for the life of the page
    expect(runtime).not.toMatch(/^const \w+ = lazy/m)
    // the boundary is keyed by the entry: every render of one entry shares it, the next entry gets a new one
    expect(runtime).toContain('if (boundary?.entry !== entry) {')
    expect(runtime.match(/\blazy<Runtime>\(/g)).toHaveLength(1)
    expect(runtime).toContain('useState<Runtime>(() => loader.loaded() ?? entryBoundary(entry))')
    // the entry id is committed state of the canvas, one per mount of the runtime
    expect(canvas).toContain(
      'const [walkEntry, setWalkEntry] = useState({ id: 0, mounted: false })',
    )
    expect(canvas).toContain('entry={walkEntry.id}')
    // the failed entry leaves Walk through the geometry-failure exit
    expect(runtime).toContain('onGeometryError()')
  })
})
