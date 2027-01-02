import { Metrics } from '@/components/ui/MetricRow'
import type {
  CriticalPath,
  FillCycleFacts,
  ScheduleFactsPayload,
  ScheduleMilestones,
} from '@/types/analysis'
import { fmt0, fmt1 } from './analysisFormat'
import { FILL_CYCLE_LABEL } from './miningDraft'
import {
  chainRows,
  durationGroupsText,
  milestoneRows,
  overlapSentence,
  taskTypeLabel,
} from './scheduleFactsText'
import { tr } from '@/i18n/t'

/**
 * Acceptance B1 — what the stored baseline schedule says about itself, as the
 * backend read it back from its own tasks (`GET …/analysis/schedule-facts`).
 * Presentation only: every day, count and sum is a backend value; nothing is
 * derived, re-summed or rescheduled here.
 *
 * The figures that were missing: WHEN DEVELOPMENT ENDS (not the same as when
 * production starts — the two overlap), when the last cut is stoped, mucked,
 * filled and cured, which chain of tasks the end day is the sum of, and how
 * many fill cycles a Cut & Fill schedule has with the preparation and cure
 * time each carries.
 */

export function MilestonesBlock({ milestones }: { milestones: ScheduleMilestones }) {
  const overlap = overlapSentence(milestones)
  return (
    <div data-testid="schedule-milestones">
      <Metrics rows={milestoneRows(milestones)} />
      {overlap ? (
        <p className="mt-1 text-[10px] leading-relaxed text-mute" data-testid="schedule-overlap">
          {overlap}
        </p>
      ) : null}
    </div>
  )
}

export function CriticalPathBlock({ path, wholeDays }: { path: CriticalPath; wholeDays: number }) {
  const { on, off } = chainRows(path)
  if (path.targetTaskId === null) {
    return <p className="text-[11px] text-mute">{tr('The schedule has no task.')}</p>
  }
  return (
    <div data-testid="schedule-critical-path" data-ties={path.tiedChoices}>
      <p className="mb-1 text-[11px] leading-relaxed text-chalk-dim">
        {tr(
          'The end day is the sum of one chain of {count} tasks, each starting when the one before it ends: {taskDays} d of tasks + {gapDays} d of waiting = {whole} d.',
          {
            count: fmt0(path.taskCount),
            taskDays: fmt1(path.taskDays),
            gapDays: fmt1(path.gapDays),
            whole: fmt1(wholeDays),
          },
        )}
      </p>
      <table className="readout w-full border-collapse text-[10px]">
        <thead>
          <tr className="text-mute">
            <th className="text-left font-normal">{tr('Task type on the chain')}</th>
            <th className="text-right font-normal">{tr('Days')}</th>
          </tr>
        </thead>
        <tbody>
          {on.map(([kind, value]) => (
            <tr key={kind} className="border-t border-rock-800 text-chalk-dim" data-type={kind}>
              <td className="py-0.5">{taskTypeLabel(kind)}</td>
              <td className="text-right">{fmt1(value)}</td>
            </tr>
          ))}
          {path.gapDays > 0 ? (
            <tr className="border-t border-rock-800 text-chalk-dim" data-type="WAITING">
              <td className="py-0.5">{tr('Waiting after a predecessor ended')}</td>
              <td className="text-right">{fmt1(path.gapDays)}</td>
            </tr>
          ) : null}
        </tbody>
      </table>
      {off.length > 0 ? (
        <p className="mt-1 text-[10px] text-mute">
          {tr('Not on this chain: {types}.', { types: off.map(taskTypeLabel).join(', ') })}
        </p>
      ) : null}
      <p className="mt-1 text-[10px] leading-relaxed text-mute" data-testid="schedule-chain-ties">
        {path.tiedChoices > 0
          ? tr(
              'At {count} steps another task ended on the same day: other chains of the same length exist, so this chain is not the only one that ends the schedule.',
              { count: fmt0(path.tiedChoices) },
            )
          : tr('No other task ended on the same day at any step: this is the one longest chain.')}
      </p>
      {!path.reconciles ? (
        <p role="alert" className="mt-1 text-[10px] text-danger">
          {tr('The chain does not add up to the length of the schedule.')}
        </p>
      ) : null}
      <p className="mt-1 text-[10px] leading-relaxed text-mute">
        {tr(
          'Tasks that run at the same time are not added to one another: the sum of all task durations is not a mine life.',
        )}
      </p>
    </div>
  )
}

export function FillCyclesBlock({ cycles }: { cycles: FillCycleFacts }) {
  const c = cycles.concurrency
  const ordinary = cycles.cure.filter((g) => g.cemented !== true)
  const cemented = cycles.cure.filter((g) => g.cemented === true)
  return (
    <div data-testid="schedule-fill-cycles" data-mode={cycles.mode}>
      <Metrics
        rows={[
          { label: 'Fill cycle', value: FILL_CYCLE_LABEL[cycles.mode] },
          { label: 'Blocks', value: fmt0(cycles.blockCount) },
          { label: 'Panels', value: fmt0(cycles.panelCount) },
          { label: 'Lifts', value: fmt0(cycles.liftCount) },
          { label: 'Cuts', value: fmt0(cycles.cutCount) },
          {
            label: 'Fill cycles (one preparation and one cure each)',
            value: fmt0(cycles.fillCycleCount),
          },
          { label: 'of which cemented sill mats', value: fmt0(cycles.cementedFillCycleCount) },
          { label: 'Preparation per cycle', value: durationGroupsText(cycles.preparation) },
          { label: 'Cure per cycle', value: durationGroupsText(ordinary) },
          { label: 'Cure of a cemented sill mat', value: durationGroupsText(cemented) },
          cycles.maxCycleStrikeM !== null
            ? {
                label: 'Cycle strike length limit (declared)',
                value: `${fmt1(cycles.maxCycleStrikeM)} m`,
              }
            : null,
          cycles.maxCycleStrikeLength !== null
            ? {
                label: 'Longest cycle strike length',
                value: `${fmt1(cycles.maxCycleStrikeLength)} m`,
              }
            : null,
        ]}
      />
      <h4 className="plate mt-2 mb-1 text-[11px] text-chalk-dim">
        {tr('Panels at the same time')}
      </h4>
      <div data-testid="schedule-panel-concurrency">
        <Metrics
          rows={[
            { label: 'Concurrent panels allowed (declared)', value: fmt0(c.declaredLimit) },
            {
              label: 'Most panels occupied at once',
              value:
                c.peakOccupiedDay === null
                  ? fmt0(c.peakOccupiedPanels)
                  : tr('{count} (first on day {day})', {
                      count: fmt0(c.peakOccupiedPanels),
                      day: fmt1(c.peakOccupiedDay),
                    }),
            },
            {
              label: 'Most panels being stoped at once',
              value:
                c.peakStopingDay === null
                  ? fmt0(c.peakStopingPanels)
                  : tr('{count} (first on day {day})', {
                      count: fmt0(c.peakStopingPanels),
                      day: fmt1(c.peakStopingDay),
                    }),
            },
            { label: 'Panel-days occupied', value: fmt1(c.occupiedPanelDays) },
            { label: 'Panel-days being stoped', value: fmt1(c.stopingPanelDays) },
          ]}
        />
        <p className="mt-1 text-[10px] leading-relaxed text-mute">
          {tr(
            'A panel is OCCUPIED while any of its production tasks runs ({occupied}); it is BEING STOPED only while a cut of it is stoped ({stoping}). A task that ends on the day another starts does not overlap it, and a panel with several tasks running counts once.',
            {
              occupied: c.occupiedCounts.map(taskTypeLabel).join(', '),
              stoping: c.stopingCounts.map(taskTypeLabel).join(', '),
            },
          )}
        </p>
        <p className="mt-1 text-[10px] leading-relaxed text-mute">
          {tr(
            'The allowed number is a sequencing rule of the method (a later panel waits for an earlier one to be cured), not a count of crews or equipment: those are the production capacity comparison below.',
          )}
        </p>
      </div>
    </div>
  )
}

export interface ScheduleFactsViewProps {
  payload: ScheduleFactsPayload | null
  error: string | null
  loading: boolean
}

/** the Schedule tab: milestones, the chain that ends the schedule, fill cycles */
export function ScheduleFactsView({ payload, error, loading }: ScheduleFactsViewProps) {
  const facts = payload?.facts ?? null
  return (
    <section className="border-b border-rock-700 px-4 py-3" data-testid="schedule-facts">
      <h3 className="plate mb-1.5 text-[12px] text-chalk">
        {tr('Development, production and the end of the schedule')}
      </h3>
      {error ? (
        <p role="alert" className="break-words text-[11px] text-danger">
          {error}
        </p>
      ) : !payload ? (
        <p className="text-[11px] text-mute">{loading ? tr('Reading the schedule…') : ''}</p>
      ) : facts === null ? (
        <p className="text-[11px] text-mute" data-testid="schedule-facts-unavailable">
          {payload.reason}
        </p>
      ) : (
        <div className="flex flex-col gap-3">
          <MilestonesBlock milestones={facts.milestones} />
          <div>
            <h4 className="plate mb-1 text-[11px] text-chalk-dim">
              {tr('What the end day is made of')}
            </h4>
            <CriticalPathBlock
              path={facts.criticalPath}
              wholeDays={facts.milestones.durationDays}
            />
          </div>
          {facts.fillCycles ? (
            <div>
              <h4 className="plate mb-1 text-[11px] text-chalk-dim">
                {tr('Fill cycles of the schedule')}
              </h4>
              <FillCyclesBlock cycles={facts.fillCycles} />
            </div>
          ) : null}
        </div>
      )}
    </section>
  )
}

/** the Overview: the milestones alone, in the schedule card's own words */
export function ScheduleMilestonesView({ payload, error, loading }: ScheduleFactsViewProps) {
  const facts = payload?.facts ?? null
  if (error) {
    return (
      <p role="alert" className="break-words text-[11px] text-danger">
        {error}
      </p>
    )
  }
  if (!payload) {
    return <p className="text-[11px] text-mute">{loading ? tr('Reading the schedule…') : ''}</p>
  }
  if (facts === null) return <p className="text-[11px] text-mute">{payload.reason}</p>
  return (
    <div className="flex flex-col gap-1.5" data-testid="overview-milestones">
      <MilestonesBlock milestones={facts.milestones} />
      {facts.fillCycles ? (
        <p className="text-[10px] leading-relaxed text-mute" data-testid="overview-fill-cycles">
          {tr(
            '{mode}: {cycles} fill cycles over {cuts} cuts. The chain that ends the schedule carries {preparation} d of preparation and {cure} d of cure.',
            {
              mode: tr(FILL_CYCLE_LABEL[facts.fillCycles.mode]),
              cycles: fmt0(facts.fillCycles.fillCycleCount),
              cuts: fmt0(facts.fillCycles.cutCount),
              preparation: fmt1(facts.criticalPath.daysByTaskType['STOPE_PREPARATION'] ?? 0),
              cure: fmt1(facts.criticalPath.daysByTaskType['CURE_BACKFILL'] ?? 0),
            },
          )}
        </p>
      ) : null}
    </div>
  )
}
