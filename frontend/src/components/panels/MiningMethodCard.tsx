import { useEffect, useState } from 'react'
import { ActionButton } from '@/components/ui/ActionButton'
import { Metrics } from '@/components/ui/MetricRow'
import { WorkflowCard } from '@/components/ui/WorkflowCard'
import type {
  BlockOrder,
  FillCycleMode,
  MethodParameters,
  MiningConfig,
  StopingDirection,
} from '@/types/api'
import type { MiningMethodType } from '@/types/enums'
import type { AvailableMethod, MiningMethodSummary } from '@/types/scene'
import {
  FILL_CYCLE_LABEL,
  IMPLEMENTATION_LABEL,
  type FillCycleStatement,
  type MiningDraftState,
  fillCycleDraftProblem,
  fillCycleIsDraft,
  fillCycleModeOf,
  fillCycleStatementOf,
  miningDraftFor,
  miningDraftIsDirty,
  persistedMining,
  reconcileMiningDraft,
  withFillCycleMode,
  withFillCycleValue,
  withOfferedFillCycle,
} from './miningDraft'
import { fillCycleSentence } from './fillCycleText'
import { productionSupportNotice, wordedText } from '@/components/panels/productionSupport'
import { tr } from '@/i18n/t'

const STOPING_DIRECTION_LABEL: Record<StopingDirection, string> = {
  OVERHAND: 'Overhand',
  UNDERHAND: 'Underhand (not implemented)',
}
const BLOCK_ORDER_LABEL: Record<BlockOrder, string> = {
  SHALLOW_TO_DEEP: 'Shallow to deep',
  DEEP_TO_SHALLOW: 'Deep to shallow',
}

const FIELD =
  'w-full rounded-sm border border-rock-700 bg-rock-900 px-1.5 py-0.5 text-[11px] text-chalk focus:border-lamp focus:outline-none'

interface Props {
  summary: MiningMethodSummary
  /** the scenario REVISION this card edits (`scenarioId:epoch`); a change
   * discards the pending draft (review blocker 3: never leak A's edits into B) */
  identity: string
  pending: boolean
  enabled: boolean
  onApply: (mining: MiningConfig) => void
  /** acceptance B2: an alternative handed over from the fill-cycle comparison
   * for THIS identity (the container filters by identity); taken into the
   * draft once per `serial` */
  fillCycleOffer?: { choice: FillCycleStatement; serial: number } | null
  /** the hand-over was taken into the draft and is spent */
  onFillCycleOfferTaken?: ((serial: number) => void) | undefined
}

/**
 * Phase 21B/C Mining-method card: a selector over the registry's method
 * table (every method listed with its Implemented / Not implemented status),
 * the explicit parameters of the selected method and one "Apply" action that
 * submits the edited MiningConfig. Applying rewrites the scenario document,
 * which clears EVERY derived artifact (rule 40) and regenerates the world.
 * The card computes nothing: statuses, defaults and validation are the
 * backend's.
 */
export function MiningMethodCard({
  summary,
  identity,
  pending,
  enabled,
  onApply,
  fillCycleOffer = null,
  onFillCycleOfferTaken,
}: Props) {
  const persisted = persistedMining(summary)
  // the draft is derived from (identity, stored state): a stored draft of
  // another identity is never shown or submitted — no effect, no remount needed
  const [stored, setStored] = useState<MiningDraftState & { takenOffer: number }>({
    identity,
    draft: persisted,
    takenOffer: 0,
  })
  // acceptance B2: an alternative handed over from the fill-cycle comparison
  // becomes THIS card's draft — once per hand-over and only for the scenario
  // revision it was compared on. It is a draft like any other: nothing is
  // written until "Apply method" (reset plan, confirmation, regeneration).
  const offered = fillCycleOffer
  if (offered !== null && offered.serial !== stored.takenOffer) {
    const current = reconcileMiningDraft(stored, identity, persisted).draft
    setStored({
      identity,
      draft: withOfferedFillCycle(current, offered.choice),
      takenOffer: offered.serial,
    })
  }
  const offeredSerial = offered?.serial ?? null
  useEffect(() => {
    // taken into the draft above: the hand-over is spent
    if (offeredSerial !== null) onFillCycleOfferTaken?.(offeredSerial)
  }, [offeredSerial, onFillCycleOfferTaken])
  const draft = reconcileMiningDraft(stored, identity, persisted).draft
  const fromComparison = stored.identity === identity && stored.takenOffer !== 0
  const setDraft = (update: (d: MiningConfig) => MiningConfig) =>
    setStored((s) => {
      const current = reconcileMiningDraft(s, identity, persisted).draft
      return { identity, draft: update(current), takenOffer: s.takenOffer }
    })
  const selected: AvailableMethod | undefined = summary.availableMethods.find(
    (m) => m.method === draft.method,
  )
  const implemented =
    (selected?.implementationStatus ?? summary.implementationStatus) === 'IMPLEMENTED'
  const activeImplemented = summary.implementationStatus === 'IMPLEMENTED'
  // acceptance A3: the backend's verdict for the method in the selector on
  // this scenario's orebody (an implemented method that generates no
  // production for it); a reserved method has its own line above
  const selectedClosed =
    implemented && selected?.productionSupport?.code === 'PRODUCTION_UNSUPPORTED_FOR_OREBODY'
      ? productionSupportNotice(selected.productionSupport)
      : null
  const dirty = miningDraftIsDirty(draft, persisted)
  const num = (label: string, value: number, set: (v: number) => void, step = 1) => (
    <label key={label} className="block">
      <span className="mb-0.5 block text-[10px] text-mute">{tr(label)}</span>
      <input
        type="number"
        className={FIELD}
        value={value}
        step={step}
        min={0}
        onChange={(e) => {
          const v = Number(e.target.value)
          if (Number.isFinite(v)) set(v)
        }}
      />
    </label>
  )
  const setParams = (patch: Partial<MethodParameters>) =>
    setDraft((d) =>
      d.methodParameters
        ? { ...d, methodParameters: { ...d.methodParameters, ...patch } as MethodParameters }
        : d,
    )
  const mp = draft.methodParameters
  // E1 (rule 232): the two PANEL_LIFT_V2 numbers are user input only — an
  // unset one is an EMPTY field (never 0, never a frontend default) and
  // blocks Apply with the reason shown under the fields
  const fillProblem = fillCycleDraftProblem(draft)
  // acceptance B1: the stored fill cycle (a Cut & Fill mine's only) and
  // whether the draft states another one. A document without `fillCycle` is
  // the per-cut cycle.
  const storedFill =
    persisted.methodParameters?.kind === 'CUT_AND_FILL'
      ? fillCycleStatementOf(persisted.methodParameters)
      : null
  const fillDraft = fillCycleIsDraft(draft, persisted)
  const fillNum = (
    label: string,
    key: 'preparationDaysPerCycle' | 'maxCycleStrikeM',
    value: number,
    step: number,
  ) => (
    <label key={key} className="block">
      <span className="mb-0.5 block text-[10px] text-mute">{tr(label)}</span>
      <input
        type="number"
        data-testid={`fill-cycle-${key}`}
        className={FIELD}
        value={Number.isFinite(value) ? value : ''}
        step={step}
        min={0}
        onChange={(e) => {
          const v = e.target.value.trim() === '' ? Number.NaN : Number(e.target.value)
          setDraft((d) =>
            d.methodParameters?.kind === 'CUT_AND_FILL'
              ? { ...d, methodParameters: withFillCycleValue(d.methodParameters, key, v) }
              : d,
          )
        }}
      />
    </label>
  )
  return (
    <WorkflowCard
      stage="METHOD"
      title={tr('Mining method')}
      tone={activeImplemented ? 'ACTIVE' : 'INACTIVE'}
      statusLabel={IMPLEMENTATION_LABEL[summary.implementationStatus]}
      info={tr(
        'The mining method is a scenario parameter. The backend registry decides which methods this version implements: Longhole Open Stoping, Cut & Fill and Room & Pillar plan production geometry and a schedule; a method that is not implemented still receives level access and the generic footwall drift, and nothing is substituted from another method. Applying a change rewrites the scenario, clears every derived design artifact and regenerates the world from the same seed.',
      )}
      summary={
        <>
          <span data-testid="mining-method-name">{tr(summary.displayName)}</span>
          {storedFill ? (
            // acceptance B1: the fill cycle the stored schedule was built with,
            // readable without opening anything
            <span className="mt-0.5 block text-[10px] text-mute" data-testid="fill-cycle-stored">
              {tr('Stored fill cycle: {cycle}', { cycle: fillCycleSentence(storedFill) })}
            </span>
          ) : null}
        </>
      }
      notice={
        activeImplemented
          ? null
          : tr(
              '{method} production is not implemented in this version. Level access and the generic footwall drift are still designed.',
              { method: tr(summary.displayName) },
            )
      }
      action={
        <div className="flex flex-col gap-1.5">
          <label className="block">
            <span className="mb-0.5 block text-[10px] text-mute">{tr('Method')}</span>
            <select
              data-testid="mining-method-select"
              className={FIELD}
              value={draft.method}
              disabled={!enabled || pending}
              onChange={(e) =>
                setDraft((d) => miningDraftFor(summary, e.target.value as MiningMethodType, d))
              }
            >
              {summary.availableMethods.map((m) => (
                <option key={m.method} value={m.method}>
                  {m.displayName} — {IMPLEMENTATION_LABEL[m.implementationStatus]}
                </option>
              ))}
            </select>
          </label>
          {!implemented && selected ? (
            <p className="text-[10px] text-mute">
              {selected.displayName} is not implemented: applying it designs level access and the
              generic drift only — it has no production parameters.
            </p>
          ) : null}
          {selectedClosed ? (
            // acceptance A3: said when the method is CHOSEN, before it is applied
            <p
              className="text-[10px] leading-relaxed text-warn"
              data-testid="method-production-support"
              data-code={selected?.productionSupport?.code}
            >
              {wordedText(selectedClosed, tr)}
            </p>
          ) : null}
          <div className="grid grid-cols-2 gap-1.5" data-testid="mining-parameters">
            {num('Sublevel interval (m)', draft.sublevelInterval, (v) =>
              setDraft((d) => ({ ...d, sublevelInterval: v })),
            )}
            {/* stope length / minimum pillar are LONGHOLE production parameters
                (rule 159): a method without a production implementation shows
                the shared sublevel interval only */}
            {mp === undefined && implemented
              ? [
                  num('Stope length (m)', draft.stopeLength, (v) =>
                    setDraft((d) => ({ ...d, stopeLength: v })),
                  ),
                  num('Minimum pillar (m)', draft.minimumPillar, (v) =>
                    setDraft((d) => ({ ...d, minimumPillar: v })),
                  ),
                ]
              : null}
            {mp?.kind === 'CUT_AND_FILL'
              ? [
                  num('Lift height (m)', mp.liftHeightM, (v) => setParams({ liftHeightM: v }), 0.5),
                  num('Cut length (m)', mp.cutLengthM, (v) => setParams({ cutLengthM: v })),
                  num('Panel length (m)', mp.panelLengthM, (v) => setParams({ panelLengthM: v })),
                  num('Rib pillar (m)', mp.ribPillarWidthM, (v) =>
                    setParams({ ribPillarWidthM: v }),
                  ),
                  <label key="stoping-direction" className="block">
                    <span className="mb-0.5 block text-[10px] text-mute">
                      {tr('Stoping direction')}
                    </span>
                    <select
                      data-testid="stoping-direction-select"
                      className={FIELD}
                      value={mp.stopingDirection}
                      onChange={(e) =>
                        setParams({ stopingDirection: e.target.value as StopingDirection })
                      }
                    >
                      <option value="OVERHAND">{tr('Overhand (lifts bottom → top)')}</option>
                      <option value="UNDERHAND">{tr('Underhand — not implemented')}</option>
                    </select>
                  </label>,
                  <label key="block-order" className="block">
                    <span className="mb-0.5 block text-[10px] text-mute">{tr('Block order')}</span>
                    <select
                      data-testid="block-order-select"
                      className={FIELD}
                      value={mp.blockOrder}
                      onChange={(e) => setParams({ blockOrder: e.target.value as BlockOrder })}
                    >
                      <option value="SHALLOW_TO_DEEP">
                        {tr('Shallow to deep (cemented sill mats)')}
                      </option>
                      <option value="DEEP_TO_SHALLOW">{tr('Deep to shallow')}</option>
                    </select>
                  </label>,
                  num(
                    'Concurrent panels (max)',
                    mp.maxConcurrentPanels,
                    (v) => setParams({ maxConcurrentPanels: Math.max(1, Math.round(v)) }),
                    1,
                  ),
                  num('Sill mat cure (days)', mp.sillMatCureDays, (v) =>
                    setParams({ sillMatCureDays: v }),
                  ),
                ]
              : null}
            {mp?.kind === 'CUT_AND_FILL' ? (
              <p className="col-span-2 text-[10px] text-mute">
                Planning defaults, never engineering truth: panels and the concurrency bound are
                sequencing assumptions; sill-mat cure is a planning duration.
              </p>
            ) : null}
            {mp?.kind === 'CUT_AND_FILL'
              ? [
                  <label key="fill-cycle" className="col-span-2 block">
                    <span className="mb-0.5 block text-[10px] text-mute">{tr('Fill cycle')}</span>
                    <select
                      data-testid="fill-cycle-select"
                      className={FIELD}
                      value={fillCycleModeOf(mp)}
                      onChange={(e) =>
                        setDraft((d) =>
                          d.methodParameters?.kind === 'CUT_AND_FILL'
                            ? {
                                ...d,
                                methodParameters: withFillCycleMode(
                                  d.methodParameters,
                                  e.target.value as FillCycleMode,
                                ),
                              }
                            : d,
                        )
                      }
                    >
                      <option value="PER_CUT_V1">{tr(FILL_CYCLE_LABEL.PER_CUT_V1)}</option>
                      <option value="PANEL_LIFT_V2">{tr(FILL_CYCLE_LABEL.PANEL_LIFT_V2)}</option>
                    </select>
                  </label>,
                  ...(mp.fillCycle
                    ? [
                        fillNum(
                          'Preparation per cycle (days)',
                          'preparationDaysPerCycle',
                          mp.fillCycle.preparationDaysPerCycle,
                          0.5,
                        ),
                        fillNum(
                          'Cycle strike length limit (m)',
                          'maxCycleStrikeM',
                          mp.fillCycle.maxCycleStrikeM,
                          1,
                        ),
                      ]
                    : []),
                ]
              : null}
            {mp?.kind === 'CUT_AND_FILL' && storedFill ? (
              // acceptance B1: what is STORED and what is only typed here
              <div
                className="col-span-2 flex flex-col gap-0.5 text-[10px]"
                data-testid="fill-cycle-state"
                data-state={fillDraft ? 'DRAFT' : 'STORED'}
              >
                {fillDraft ? (
                  <>
                    <p className="text-warn" data-testid="fill-cycle-draft">
                      {tr('Draft, not applied: {cycle}', {
                        cycle: fillCycleSentence(fillCycleStatementOf(mp)),
                      })}
                    </p>
                    <p className="text-mute">
                      {tr(
                        'The stored production plan and schedule still use the stored fill cycle ({cycle}) until the method is applied.',
                        { cycle: fillCycleSentence(storedFill) },
                      )}
                    </p>
                    {fromComparison ? (
                      <p className="text-mute" data-testid="fill-cycle-from-comparison">
                        {tr(
                          'This draft was taken from the fill-cycle comparison. Applying it rewrites the scenario and regenerates the mine, like any other method change.',
                        )}
                      </p>
                    ) : null}
                  </>
                ) : (
                  <p className="text-mute">
                    {tr('The fill cycle shown is the stored one: {cycle}', {
                      cycle: fillCycleSentence(storedFill),
                    })}
                  </p>
                )}
              </div>
            ) : null}
            {mp?.kind === 'CUT_AND_FILL' && !mp.fillCycle ? (
              <p className="col-span-2 text-[10px] text-mute" data-testid="fill-cycle-note">
                {tr(
                  'Fill per cut: every cut is prepared, filled and cured on its own, so a shorter cut length adds preparation and cure time.',
                )}
              </p>
            ) : null}
            {mp?.kind === 'CUT_AND_FILL' && mp.fillCycle ? (
              <div
                className="col-span-2 flex flex-col gap-1 text-[10px] text-mute"
                data-testid="fill-cycle-caveats"
              >
                {fillProblem ? (
                  <p role="alert" className="text-danger" data-testid="fill-cycle-problem">
                    {tr(fillProblem)}
                  </p>
                ) : null}
                <p>
                  {tr(
                    'Research scenario — one lift of one panel is one fill cycle: prepared once, its cuts stoped and mucked in turn, filled together and cured once. Overhand stoping only; lifts are never merged.',
                  )}
                </p>
                <p>
                  {tr(
                    'The preparation time above is the only preparation of a cycle; the per-cut stope preparation of the schedule is not used in this mode.',
                  )}
                </p>
                <p>
                  {tr(
                    'The strike length limit is your declared assumption — not an unsupported span or a stability criterion. A panel longer than the limit fails production generation; nothing is split or raised.',
                  )}
                </p>
                <p>
                  {tr(
                    'Not modelled: whether crews and equipment can travel the cut order, egress during filling, and shared fill-plant or loader capacity.',
                  )}
                </p>
              </div>
            ) : null}
            {mp?.kind === 'ROOM_AND_PILLAR'
              ? [
                  num('Room width (m)', mp.roomWidthM, (v) => setParams({ roomWidthM: v })),
                  num('Pillar width (m)', mp.pillarWidthM, (v) => setParams({ pillarWidthM: v })),
                  num('Heading height (m)', mp.headingHeightM, (v) =>
                    setParams({ headingHeightM: v }),
                  ),
                  <label key="bench" className="block">
                    <span className="mb-0.5 block text-[10px] text-mute">{tr('Bench mode')}</span>
                    <select
                      data-testid="bench-mode-select"
                      className={FIELD}
                      value={mp.benchCount === 2 ? 'double' : 'single'}
                      onChange={(e) =>
                        setParams({ benchCount: e.target.value === 'double' ? 2 : 1 })
                      }
                    >
                      <option value="single">single</option>
                      <option value="double">double</option>
                    </select>
                  </label>,
                  num('Boundary pillar (m)', mp.boundaryPillarM, (v) =>
                    setParams({ boundaryPillarM: v }),
                  ),
                ]
              : null}
          </div>
          <ActionButton
            variant={dirty ? 'primary' : 'secondary'}
            disabled={!enabled || pending || !dirty || fillProblem !== null}
            onClick={() => onApply(draft)}
            title={tr(
              'Rewrites the scenario: every derived artifact is cleared and the world is regenerated',
            )}
          >
            {pending ? tr('Applying method…') : tr('Apply method')}
          </ActionButton>
        </div>
      }
      details={
        <Metrics
          rows={[
            { label: 'Persisted method', value: summary.displayName },
            { label: 'Export group', value: summary.productionKind ?? 'none (not implemented)' },
            { label: 'Sublevel interval', value: `${summary.sublevelInterval} m` },
            summary.methodParameters === null && activeImplemented
              ? { label: 'Stope length', value: `${summary.stopeLength} m` }
              : null,
            summary.methodParameters === null && activeImplemented
              ? { label: 'Minimum pillar', value: `${summary.minimumPillar} m` }
              : null,
            ...parameterRows(summary.methodParameters),
          ]}
        />
      }
    />
  )
}

function parameterRows(mp: MethodParameters | null): { label: string; value: string }[] {
  if (!mp) return []
  if (mp.kind === 'CUT_AND_FILL') {
    return [
      { label: 'Lift height', value: `${mp.liftHeightM} m` },
      { label: 'Cut length', value: `${mp.cutLengthM} m` },
      { label: 'Panel length', value: `${mp.panelLengthM} m` },
      { label: 'Rib pillar', value: `${mp.ribPillarWidthM} m` },
      { label: 'Stoping direction', value: STOPING_DIRECTION_LABEL[mp.stopingDirection] },
      { label: 'Block order', value: BLOCK_ORDER_LABEL[mp.blockOrder] },
      { label: 'Concurrent panels (max)', value: `${mp.maxConcurrentPanels}` },
      { label: 'Sill mat cure', value: `${mp.sillMatCureDays} days` },
      { label: 'Fill cycle', value: FILL_CYCLE_LABEL[fillCycleModeOf(mp)] },
      ...(mp.fillCycle
        ? [
            {
              label: 'Preparation per cycle',
              value: `${mp.fillCycle.preparationDaysPerCycle} days`,
            },
            {
              label: 'Cycle strike length limit (declared)',
              value: `${mp.fillCycle.maxCycleStrikeM} m`,
            },
          ]
        : []),
    ]
  }
  return [
    { label: 'Room width', value: `${mp.roomWidthM} m` },
    { label: 'Pillar width', value: `${mp.pillarWidthM} m` },
    { label: 'Heading height', value: `${mp.headingHeightM} m` },
    { label: 'Bench mode', value: mp.benchCount === 2 ? 'double' : 'single' },
    { label: 'Boundary pillar', value: `${mp.boundaryPillarM} m` },
  ]
}
