import type { ReactNode } from 'react'
import { ActionButton } from '@/components/ui/ActionButton'
import type { FillCycleMode } from '@/types/api'
import type {
  FillCycleChoice,
  FillCycleComparisonPayload,
  FillCycleSide,
  SameMineCheck,
} from '@/types/analysis'
import { cubic, days, duration, fmt0, money, tonnes } from './analysisFormat'
import {
  HANDOFF_BLOCK_TEXT,
  NUMBER_PROBLEM_TEXT,
  type FillCycleCompareDraft,
  type HandoffBlock,
  type ParsedCompareDraft,
} from '@/stores/fillCycleCompare'
import { fillCycleSentence } from './fillCycleText'
import { FILL_CYCLE_LABEL } from './miningDraft'
import { tr } from '@/i18n/t'

/**
 * Acceptance B2 — the fill-cycle comparison of the Schedule tab. Presentation
 * only: both sides, every difference and the same-mine checks are backend
 * values (`POST …/analysis/fill-cycle-comparison`); this component adds,
 * subtracts and decides nothing.
 */
export interface FillCycleComparisonBodyProps {
  /** the fill cycle the mine is stored with */
  stored: FillCycleChoice
  draft: FillCycleCompareDraft
  parsed: ParsedCompareDraft
  pending: boolean
  /** an answer computed for the schedule on screen, else `null` */
  result: FillCycleComparisonPayload | null
  /** the alternative the answer on screen was computed with */
  resultChoice: FillCycleChoice | null
  freshness: 'NONE' | 'CURRENT' | 'STALE'
  error: string | null
  /** why the alternative cannot be handed to the method card; `null`: it can */
  handoffBlock: HandoffBlock | null
  /** the schedule on screen has been read (a comparison needs it) */
  ready: boolean
  onMode: (mode: FillCycleMode) => void
  onNumber: (key: 'preparationDaysPerCycle' | 'maxCycleStrikeM', text: string) => void
  onRun: () => void
  onCancel: () => void
  onHandoff: () => void
}

const FIELD =
  'w-full rounded-sm border border-rock-700 bg-rock-900 px-1.5 py-0.5 text-[11px] text-chalk focus:border-lamp focus:outline-none'

const signed = (v: number | null | undefined, format: (x: number) => string): string =>
  v === null || v === undefined ? '—' : `${v > 0 ? '+' : v < 0 ? '−' : ''}${format(Math.abs(v))}`

const SAME_MINE_ROWS: [keyof Omit<SameMineCheck, 'equivalent' | 'differences'>, string][] = [
  ['cutIds', 'The cuts and their order'],
  ['cutGeometry', 'The position and shape of every cut'],
  ['cutTonnes', 'The tonnes and volume of every cut'],
  ['backfillVolumes', 'The backfill volume of every cut'],
  ['backfillCemented', 'Which backfills are cemented'],
  ['panelsAndLifts', 'Blocks, panels, lifts, rib pillars and the sequencing rule'],
  ['developmentTasks', 'The start and end of every development task'],
]

export function FillCycleComparisonBody(p: FillCycleComparisonBodyProps) {
  const v2 = p.draft.mode === 'PANEL_LIFT_V2'
  const canRun = p.ready && !p.pending && p.parsed.choice !== null
  const number = (
    label: string,
    key: 'preparationDaysPerCycle' | 'maxCycleStrikeM',
    text: string,
  ): ReactNode => {
    const problem = p.parsed.problems[key]
    const shown = problem !== null && problem !== 'EMPTY'
    return (
      <label className="block" key={key}>
        <span className="mb-0.5 block text-[10px] text-mute">{tr(label)}</span>
        <input
          type="text"
          inputMode="decimal"
          autoComplete="off"
          data-testid={`fill-compare-${key}`}
          aria-invalid={shown}
          className={FIELD}
          value={text}
          disabled={p.pending}
          onChange={(e) => p.onNumber(key, e.target.value)}
        />
        {shown ? (
          <span role="alert" className="mt-0.5 block text-[10px] text-danger">
            {tr(NUMBER_PROBLEM_TEXT[problem])}
          </span>
        ) : null}
      </label>
    )
  }
  return (
    <section className="border-b border-rock-700 px-4 py-3" data-testid="fill-compare">
      <h3 className="plate mb-1.5 text-[12px] text-chalk">{tr('Fill-cycle comparison')}</h3>
      <p
        className="mb-2 text-[11px] leading-relaxed text-chalk-dim"
        data-testid="fill-compare-notice"
      >
        {tr(
          'Compare the stored schedule with the schedule this same mine would have under another fill cycle. The other side is generated in memory from the stored world, levels and ramp and is then dropped: nothing is saved, and the stored schedule stays the baseline of the 4D view, the capacity comparison, experiments and exports.',
        )}
      </p>
      <p className="mb-2 text-[11px] text-chalk-dim" data-testid="fill-compare-stored">
        {tr('Stored fill cycle: {cycle}', { cycle: fillCycleSentence(p.stored) })}
      </p>
      <div className="grid grid-cols-2 gap-1.5">
        <label className="col-span-2 block">
          <span className="mb-0.5 block text-[10px] text-mute">{tr('Alternative fill cycle')}</span>
          <select
            data-testid="fill-compare-mode"
            className={FIELD}
            value={p.draft.mode}
            disabled={p.pending}
            onChange={(e) => p.onMode(e.target.value as FillCycleMode)}
          >
            {p.stored.mode === 'PANEL_LIFT_V2' ? (
              <option value="PER_CUT_V1">{tr(FILL_CYCLE_LABEL.PER_CUT_V1)}</option>
            ) : null}
            <option value="PANEL_LIFT_V2">
              {p.stored.mode === 'PANEL_LIFT_V2'
                ? tr('{mode} with other numbers', { mode: tr(FILL_CYCLE_LABEL.PANEL_LIFT_V2) })
                : tr(FILL_CYCLE_LABEL.PANEL_LIFT_V2)}
            </option>
          </select>
        </label>
        {v2
          ? [
              number(
                'Preparation per cycle (days)',
                'preparationDaysPerCycle',
                p.draft.preparationDaysPerCycle,
              ),
              number('Cycle strike length limit (m)', 'maxCycleStrikeM', p.draft.maxCycleStrikeM),
            ]
          : null}
      </div>
      <p
        className="mt-1 text-[10px] leading-relaxed text-mute"
        data-testid="fill-compare-input-note"
      >
        {p.parsed.sameAsStored
          ? tr('This is the fill cycle the mine is stored with: state another one to compare.')
          : v2
            ? tr(
                'Both numbers are yours to state: no value is assumed or pre-filled, and a strike limit is a declared planning assumption, not a stability criterion.',
              )
            : tr('The per-cut cycle has no number of its own.')}
      </p>
      <div className="mt-2 flex gap-2">
        <ActionButton variant="primary" disabled={!canRun} onClick={p.onRun}>
          {p.pending ? tr('Comparing…') : tr('Compare fill cycles')}
        </ActionButton>
        {p.pending ? (
          <ActionButton variant="secondary" onClick={p.onCancel}>
            {tr('Cancel')}
          </ActionButton>
        ) : null}
      </div>
      {p.pending ? (
        <p className="mt-2 text-[11px] text-mute" data-testid="fill-compare-pending">
          {tr(
            'Generating the production plan and the schedule of the alternative in memory. The stored mine is not touched.',
          )}
        </p>
      ) : null}
      {p.error ? (
        <p
          role="alert"
          className="mt-2 break-words text-[11px] text-danger"
          data-testid="fill-compare-error"
        >
          {tr(p.error)}
        </p>
      ) : null}
      {p.result ? (
        <FillCycleResult
          payload={p.result}
          choice={p.resultChoice}
          stale={p.freshness === 'STALE'}
          handoffBlock={p.handoffBlock}
          onHandoff={p.onHandoff}
        />
      ) : !p.pending ? (
        <p className="mt-2 text-[11px] text-mute" data-testid="fill-compare-not-run">
          {tr('No comparison has been run.')}
        </p>
      ) : null}
      <p className="mt-2 text-[10px] leading-relaxed text-mute">
        {tr(
          'Limits on crews and equipment are a different question with its own units: the production capacity comparison below. The two are not combined.',
        )}
      </p>
    </section>
  )
}

function FillCycleResult({
  payload,
  choice,
  stale,
  handoffBlock,
  onHandoff,
}: {
  payload: FillCycleComparisonPayload
  choice: FillCycleChoice | null
  stale: boolean
  handoffBlock: HandoffBlock | null
  onHandoff: () => void
}) {
  const { baseline, alternative, sameMine, differences } = payload
  const staleLine =
    stale && choice ? (
      <p className="mb-1 text-[11px] text-warn" data-testid="fill-compare-stale">
        {tr('The inputs were edited after this comparison. It shows what was compared: {cycle}.', {
          cycle: fillCycleSentence(choice),
        })}
      </p>
    ) : null
  if (payload.availability !== 'AVAILABLE' || baseline === null) {
    return (
      <div className="mt-2" data-testid="fill-compare-result" data-outcome="NOT_AVAILABLE">
        {staleLine}
        <p className="text-[11px] text-warn" data-testid="fill-compare-unavailable">
          {payload.reason}
        </p>
      </div>
    )
  }
  if (sameMine !== null && !sameMine.equivalent) {
    return (
      <div className="mt-2" data-testid="fill-compare-result" data-outcome="NOT_THE_SAME_MINE">
        {staleLine}
        <p className="text-[11px] text-warn" data-testid="fill-compare-withheld">
          {tr(
            'Comparison withheld: the alternative is not the same mine item by item, so the two schedules are not compared. What differs: {what}.',
            { what: sameMine.differences.join('; ') },
          )}
        </p>
        <SameMineList check={sameMine} />
      </div>
    )
  }
  if (alternative === null || alternative.status !== 'SUCCESS') {
    return (
      <div className="mt-2" data-testid="fill-compare-result" data-outcome="ALTERNATIVE_FAILED">
        {staleLine}
        <p
          className="max-h-28 overflow-y-auto break-words text-[11px] text-warn"
          data-testid="fill-compare-failed"
        >
          {tr('The alternative could not be generated, and nothing was substituted: {reason}', {
            reason: alternative?.failureReason ?? '—',
          })}
        </p>
        <p className="mt-1 text-[11px] text-mute">
          {tr('The stored schedule is unchanged and stays the one shown everywhere.')}
        </p>
      </div>
    )
  }
  const a = baseline.facts
  const b = alternative.facts
  if (a === null || b === null || differences === null) return null
  const code = baseline.economics?.currencyCode ?? alternative.economics?.currencyCode ?? null
  const priced =
    baseline.economics?.availability === 'AVAILABLE' &&
    alternative.economics?.availability === 'AVAILABLE'
  const chain = (side: FillCycleSide, key: string): number | null =>
    side.facts?.criticalPath.daysByTaskType[key] ?? null
  const rows: { key: string; label: string; stored: string; other: string; delta: string }[] = [
    {
      key: 'fill-cycles',
      label: 'Fill cycles',
      stored: fmt0(a.fillCycles?.fillCycleCount),
      other: fmt0(b.fillCycles?.fillCycleCount),
      delta: signed(differences.fillCycleCount, fmt0),
    },
    {
      key: 'first-production',
      label: 'First production day',
      stored: days(a.milestones.firstProductionDay),
      other: days(b.milestones.firstProductionDay),
      delta: signed(differences.firstProductionDay, days),
    },
    {
      key: 'last-development',
      label: 'Last development day',
      stored: days(a.milestones.lastDevelopmentDay),
      other: days(b.milestones.lastDevelopmentDay),
      delta: signed(differences.lastDevelopmentDay, days),
    },
    {
      key: 'end',
      label: 'Schedule end day',
      stored: days(a.milestones.endDay),
      other: days(b.milestones.endDay),
      delta: signed(differences.endDay, days),
    },
    {
      key: 'duration',
      label: 'Schedule length',
      stored: duration(a.milestones.durationDays),
      other: duration(b.milestones.durationDays),
      delta: signed(differences.endDay, duration),
    },
    {
      key: 'preparation',
      label: 'Preparation days on the chain that ends the schedule',
      stored: days(chain(baseline, 'STOPE_PREPARATION')),
      other: days(chain(alternative, 'STOPE_PREPARATION')),
      delta: signed(differences.preparationDays, days),
    },
    {
      key: 'cure',
      label: 'Cure days on the chain that ends the schedule',
      stored: days(chain(baseline, 'CURE_BACKFILL')),
      other: days(chain(alternative, 'CURE_BACKFILL')),
      delta: signed(differences.cureDays, days),
    },
    {
      key: 'tonnes',
      label: 'Planned mined tonnes',
      stored: tonnes(baseline.productionTonnes),
      other: tonnes(alternative.productionTonnes),
      delta: tr('same cuts'),
    },
    {
      key: 'backfill',
      label: 'Backfill placed',
      stored: cubic(baseline.backfillM3),
      other: cubic(alternative.backfillM3),
      delta: tr('same cuts'),
    },
    {
      key: 'cemented',
      label: 'of which cemented',
      stored: cubic(baseline.cementedBackfillM3),
      other: cubic(alternative.cementedBackfillM3),
      delta: tr('same cuts'),
    },
    ...(priced
      ? [
          {
            key: 'npv',
            label: 'Planning NPV',
            stored: money(baseline.economics?.planningNpv, code),
            other: money(alternative.economics?.planningNpv, code),
            delta: signed(differences.planningNpv, (x) => money(x, code)),
          },
          {
            key: 'net',
            label: 'Undiscounted net cashflow',
            stored: money(baseline.economics?.undiscountedNetCashflow, code),
            other: money(alternative.economics?.undiscountedNetCashflow, code),
            delta: signed(differences.undiscountedNetCashflow, (x) => money(x, code)),
          },
          {
            key: 'fixed',
            label: 'Fixed operating cost',
            stored: money(baseline.economics?.fixedOperatingCost, code),
            other: money(alternative.economics?.fixedOperatingCost, code),
            delta: signed(differences.fixedOperatingCost, (x) => money(x, code)),
          },
        ]
      : []),
  ]
  return (
    <div className="mt-2" data-testid="fill-compare-result" data-outcome="COMPARED">
      {staleLine}
      <table
        className="readout w-full border-collapse text-[10px]"
        data-testid="fill-compare-table"
      >
        <thead>
          <tr className="text-mute">
            <th className="text-left font-normal" />
            <th className="pl-3 text-right font-normal">
              {tr('Stored')} · {tr(FILL_CYCLE_LABEL[baseline.fillCycle.mode])}
            </th>
            <th className="pl-3 text-right font-normal">
              {tr('Alternative')} · {tr(FILL_CYCLE_LABEL[alternative.fillCycle.mode])}
            </th>
            <th className="pl-3 text-right font-normal">{tr('Alternative − stored')}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr
              key={row.key}
              className="border-t border-rock-800 text-chalk-dim"
              data-row={row.key}
            >
              <td className="py-0.5">{tr(row.label)}</td>
              <td className="pl-3 text-right">{row.stored}</td>
              <td className="pl-3 text-right">{row.other}</td>
              <td className="pl-3 text-right">{row.delta}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-1 text-[10px] text-mute" data-testid="fill-compare-alternative">
        {tr('Alternative compared: {cycle}', { cycle: fillCycleSentence(alternative.fillCycle) })}
      </p>
      {priced ? (
        <div
          className="mt-1 text-[10px] leading-relaxed text-mute"
          data-testid="fill-compare-npv-parts"
        >
          <p>
            {tr(
              'The Planning NPV difference in its two parts: {fixed} from the fixed operating cost of a schedule of another length, and {timing} from WHEN the same revenue and the other costs fall.',
              {
                fixed: signed(differences.planningNpvFromFixedCost, (x) => money(x, code)),
                timing: signed(differences.planningNpvFromTiming, (x) => money(x, code)),
              },
            )}
          </p>
          <p>
            {tr(
              'Undiscounted, the two sides differ by the fixed operating cost alone: the tonnes, the fill and every rate are the same. A negative NPV is a result of these planning assumptions, not a failed calculation.',
            )}
          </p>
        </div>
      ) : (
        <p className="mt-1 text-[10px] text-mute" data-testid="fill-compare-no-economics">
          {tr('No money is shown: {reason}', {
            reason:
              baseline.economics?.reason ??
              alternative.economics?.reason ??
              tr('planning economics is not available'),
          })}
        </p>
      )}
      {sameMine ? <SameMineList check={sameMine} /> : null}
      <div className="mt-2 flex flex-col gap-1">
        <ActionButton variant="secondary" disabled={handoffBlock !== null} onClick={onHandoff}>
          {tr('Take the alternative to the method card')}
        </ActionButton>
        <p
          className="text-[10px] leading-relaxed text-mute"
          data-testid="fill-compare-handoff-note"
        >
          {handoffBlock !== null
            ? tr(HANDOFF_BLOCK_TEXT[handoffBlock])
            : tr(
                'Comparing changed nothing. This opens the method card with the alternative as an unapplied draft; applying it there shows what will be reset, rewrites the scenario and regenerates the mine.',
              )}
        </p>
      </div>
    </div>
  )
}

function SameMineList({ check }: { check: SameMineCheck }) {
  return (
    <div className="mt-2" data-testid="fill-compare-same-mine" data-equivalent={check.equivalent}>
      <p className="text-[10px] text-mute">
        {tr('Checked item by item on both sides, never as totals:')}
      </p>
      <ul className="readout text-[10px] text-chalk-dim">
        {SAME_MINE_ROWS.map(([key, label]) => (
          <li key={key} data-check={key} data-same={check[key]}>
            <span className={check[key] ? 'text-ore' : 'text-danger'}>
              {check[key] ? '✓' : '✗'}
            </span>{' '}
            {tr(label)}
            {check[key] ? '' : ` — ${tr('differs')}`}
          </li>
        ))}
      </ul>
    </div>
  )
}
