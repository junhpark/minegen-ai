import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it } from 'vitest'
import { KO } from '@/i18n/ko'
import { useLocaleStore } from '@/i18n/locale'
import type { LayerId } from '@/types/enums'
import { STAGE_IDS, type StageId, type ViewMode } from '@/types/workflow'
import {
  READINESS_MESSAGES,
  TEMPORAL_READINESS_MESSAGES,
  temporalReadinessMessage,
  type TemporalReadiness,
} from '@/walkthrough/readiness'
import { RibbonBandBody } from './Ribbon'
import { quickAccess, ribbonBand, type RibbonContext } from './ribbonModel'
import { ViewSwitcher, ViewSwitcherBody } from './ViewSwitcher'
import type { StageGlyph } from './workflow'

type Blocked = Exclude<TemporalReadiness, 'READY'>

/** every reason Walk can be refused for: the keys of the two readiness tables
 * (each table is a `Record` over its reasons, so a new reason is a new key) */
const BLOCKED = [
  ...Object.keys(READINESS_MESSAGES),
  ...Object.keys(TEMPORAL_READINESS_MESSAGES),
] as Blocked[]

const sentence = (reason: Blocked): string => {
  const text = temporalReadinessMessage(reason)
  expect(text, reason).toBeDefined()
  return text ?? ''
}

const switcher = (readiness: TemporalReadiness, view: ViewMode = '4D') =>
  renderToStaticMarkup(
    <ViewSwitcherBody view={view} readiness={readiness} onSelect={() => undefined} />,
  )

/** the opening tag of one view button */
const button = (html: string, view: ViewMode): string => {
  const tag = html.match(/<button[^>]*>/g)?.find((t) => t.includes(`data-view="${view}"`))
  expect(tag, view).toBeDefined()
  return tag ?? ''
}

afterEach(() => useLocaleStore.getState().setLocale('en'))

describe('the reasons of a disabled Walk button', () => {
  it('are the nine reasons of the two readiness tables', () => {
    expect(BLOCKED).toEqual([
      'NO_SCENE',
      'TUNNEL_NOT_GENERATED',
      'TUNNEL_FAILED',
      'SMOOTHED_NOT_AVAILABLE',
      'INVALID_SPAWN_GEOMETRY',
      'TIMELINE_NOT_AVAILABLE',
      'SCENARIO_RAMP_UNAVAILABLE',
      'TEMPORAL_MAPPING_INVALID',
      'NO_COMPLETED_SEGMENT',
    ])
    expect(temporalReadinessMessage('READY')).toBeUndefined()
  })

  it('every reason has a Korean entry — a reason added without one fails here', () => {
    const missing = BLOCKED.filter((reason) => KO[sentence(reason)] === undefined)
    expect(missing).toEqual([])
    for (const reason of BLOCKED) {
      const ko = KO[sentence(reason)] ?? ''
      expect(/[가-힣]/.test(ko), reason).toBe(true)
      expect(ko, reason).not.toBe(sentence(reason))
    }
  })

  it("the Korean entries use the glossary's words: 워크스루 for Walk, 램프 for the decline", () => {
    for (const reason of BLOCKED) {
      const en = sentence(reason)
      const ko = KO[en] ?? ''
      if (/walk/i.test(en)) expect(ko, reason).toContain('워크스루')
      if (/decline|ramp/i.test(en)) expect(ko, reason).toContain('램프')
      expect(ko, reason).not.toContain('사갱')
    }
  })
})

describe('ViewSwitcherBody', () => {
  it('in Korean, the disabled Walk button gives its reason in Korean — for every reason', () => {
    useLocaleStore.getState().setLocale('ko')
    for (const reason of BLOCKED) {
      const walk = button(switcher(reason), 'WALK')
      expect(walk, reason).toContain('disabled=""')
      expect(walk, reason).toContain(`title="${KO[sentence(reason)]}"`)
      expect(walk, reason).not.toContain(sentence(reason))
    }
    // the observed case: 4D at day 0, no ramp segment completed yet
    const html = switcher('NO_COMPLETED_SEGMENT')
    expect(button(html, 'WALK')).toContain('title="현재 일에는 완료된 램프 구간이 없습니다."')
    expect(html).toContain('>워크스루</button>')
    expect(html).toContain('aria-label="보기 모드"')
    // the contract the shell and the browser e2e read is not translated
    expect(html).toContain('data-testid="view-switcher"')
    for (const view of ['3D', '4D', 'WALK']) expect(html).toContain(`data-view="${view}"`)
  })

  it('in English, the reason is the source sentence as it was', () => {
    for (const reason of BLOCKED) {
      const walk = button(switcher(reason), 'WALK')
      expect(walk, reason).toContain('disabled=""')
      expect(walk, reason).toContain(`title="${sentence(reason)}"`)
    }
    const html = switcher('NO_COMPLETED_SEGMENT')
    expect(button(html, 'WALK')).toContain(
      'title="No completed decline segment is available at this day."',
    )
    expect(html).toContain('>Walk</button>')
  })

  it('keeps the gate as it was: only Walk is gated, a ready Walk has no reason, the view shown is never disabled', () => {
    for (const locale of ['en', 'ko'] as const) {
      useLocaleStore.getState().setLocale(locale)
      const ready = switcher('READY')
      for (const view of ['3D', '4D', 'WALK'] as const) {
        expect(button(ready, view)).not.toContain('disabled=""')
        expect(button(ready, view)).not.toContain('title=')
      }
      expect(button(ready, '4D')).toContain('aria-pressed="true"')
      const blocked = switcher('NO_COMPLETED_SEGMENT')
      for (const view of ['3D', '4D'] as const) {
        expect(button(blocked, view)).not.toContain('disabled=""')
        expect(button(blocked, view)).not.toContain('title=')
      }
      // Walk is the view shown: the way out is never disabled, the reason stays readable
      const inWalk = button(switcher('NO_COMPLETED_SEGMENT', 'WALK'), 'WALK')
      expect(inWalk).not.toContain('disabled=""')
      expect(inWalk).toContain('aria-pressed="true"')
      expect(inWalk).toContain('title=')
    }
  })
})

describe('ViewSwitcher', () => {
  it('with no mine open, Walk is disabled and says so in the UI language', () => {
    expect(button(renderToStaticMarkup(<ViewSwitcher />), 'WALK')).toContain(
      'disabled="" title="Load a scenario first"',
    )
    useLocaleStore.getState().setLocale('ko')
    expect(button(renderToStaticMarkup(<ViewSwitcher />), 'WALK')).toContain(
      'disabled="" title="먼저 시나리오를 여세요"',
    )
  })
})

describe('the View tab of the ribbon', () => {
  const WAITING = Object.fromEntries(STAGE_IDS.map((s) => [s, 'WAITING'])) as Record<
    StageId,
    StageGlyph
  >
  const band = (walkBlocked: string | null) => {
    const ctx: RibbonContext = {
      stage: 'SCHEDULE',
      glyphs: WAITING,
      view: '4D',
      walkBlocked,
      hasScenario: true,
      hasScene: true,
      demo: false,
      jobRunning: false,
      flowDock: true,
      panes: { controls: true, results: true },
      layers: new Set<LayerId>(['terrain']),
      analysisTab: 'OVERVIEW',
      analysisShow3d: false,
    }
    const html = renderToStaticMarkup(
      <RibbonBandBody
        tab="VIEW"
        groups={ribbonBand('VIEW', ctx)}
        quick={quickAccess(ctx)}
        onStage={() => undefined}
        onCommand={() => undefined}
      />,
    )
    const tag = html.match(/<button[^>]*>/g)?.find((t) => t.includes('data-tool="view-WALK"'))
    expect(tag).toBeDefined()
    return tag ?? ''
  }

  it('gives the same reason in the same language on its own Walk tool', () => {
    for (const reason of BLOCKED) {
      expect(band(sentence(reason)), reason).toContain(`title="${sentence(reason)}"`)
    }
    useLocaleStore.getState().setLocale('ko')
    for (const reason of BLOCKED) {
      const walk = band(sentence(reason))
      expect(walk, reason).toContain('disabled=""')
      expect(walk, reason).toContain(`title="${KO[sentence(reason)]}"`)
      expect(walk, reason).not.toContain(sentence(reason))
    }
  })
})
