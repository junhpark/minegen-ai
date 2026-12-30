/**
 * Phase 24D — defining a new experiment, one decision at a time: check the
 * mine, choose what to compare, define the cases, review, keep the inputs.
 *
 * Pure presentation. "Keep the inputs" is the ONE request of the flow: the
 * backend captures the mine's files once and answers the definition — the
 * mine itself is read, never written, and nothing of it is activated or
 * selected from here. Running the cases is a separate, later request made
 * from the experiment that was kept. Nothing is estimated here: a size or a
 * limit the server has not said yet is shown as known after the inputs are
 * kept, never as a guess.
 */
import { tr } from '@/i18n/t'
import type { CandidateOption, ExperimentKind } from '@/types/experiments'
import type { ActionProblem } from './ExperimentDetail'
import {
  BASELINE_LABEL,
  MAX_AXES,
  MAX_LISTED,
  prepared,
  PRESET_LABEL,
  PRESETS,
  STEP_LABEL,
  stepProblems,
  WIZARD_STEPS,
  type CandidateCheck,
  type Draft,
  type DraftAction,
  type MineCheck,
  type WizardStep,
} from './draft'
import {
  FACTOR_KEYS,
  FACTOR_LABEL,
  factorText,
  KIND_LABEL,
  refusalText,
  type Problem,
} from './model'
import { Button, Field, Notice, Tag } from './parts'
import { bytesText, fmt0, gradientText } from './readouts'

export interface WizardProps {
  draft: Draft
  dispatch: (action: DraftAction) => void
  mine: MineCheck
  candidates: CandidateCheck
  onFreeze: () => void
  freezing: boolean
  problem: ActionProblem | null
  onClose: () => void
}

const INPUT =
  'rounded border border-rock-600 bg-rock-900 px-2 py-1 text-[12px] text-chalk focus:border-lamp focus:outline-none'

const KIND_TEXT: Record<ExperimentKind, string> = {
  WHAT_IF:
    'Keeps the geometry and the production units of the mine as they are, and multiplies revenue, costs, the discount rate or the schedule rates. Quick: only the planning figures — and, for a schedule rate, the schedule — are evaluated again.',
  LAYOUT_CANDIDATE:
    'Designs two ramp layout candidates again from the same geology — levels, network, production, schedule — and compares the two mines that result. Slower: each candidate is generated whole, in a private work space.',
}

/** a problem in the reader's language: the factor it is about, then what is wrong */
function problemText(problem: Problem): string {
  const text = tr(problem.text, problem.vars)
  return problem.factor === undefined ? text : `${tr(FACTOR_LABEL[problem.factor])}: ${text}`
}

const ALL_ONE = Object.fromEntries(FACTOR_KEYS.map((key) => [key, 1])) as Record<
  (typeof FACTOR_KEYS)[number],
  number
>

function Stepper({ step }: { step: WizardStep }) {
  const at = WIZARD_STEPS.indexOf(step)
  return (
    <ol className="flex flex-wrap gap-1.5" data-testid="experiment-wizard-steps">
      {WIZARD_STEPS.map((id, index) => (
        <li
          key={id}
          aria-current={id === step ? 'step' : undefined}
          data-step={id}
          data-state={index < at ? 'done' : index === at ? 'current' : 'ahead'}
          className={`plate rounded border px-2 py-1 text-[10.5px] ${
            id === step
              ? 'border-lamp/70 text-lamp'
              : index < at
                ? 'border-rock-600 text-chalk-dim'
                : 'border-rock-700 text-mute'
          }`}
        >
          {String(index + 1)} · {tr(STEP_LABEL[id])}
        </li>
      ))}
    </ol>
  )
}

function MineStep({ mine }: { mine: MineCheck }) {
  if (mine.state !== 'READY' || mine.sources === null) {
    return <p className="text-[11.5px] text-chalk-dim">{tr('The mine is being read.')}</p>
  }
  return (
    <div className="flex flex-col gap-2" data-testid="experiment-step-mine">
      <dl className="grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-2">
        <Field label="Mine">
          {mine.name ?? '—'} <span className="readout text-mute">{mine.id}</span>
        </Field>
        <Field label="Mining method">{mine.method ?? '—'}</Field>
        <Field label="Scenario revision">
          <span className="readout">{mine.sources.scenarioRevision}</span>
        </Field>
        <Field label="Schedule">
          {tr(mine.sources.timelineRevision === null ? 'Not generated' : 'Generated')}
        </Field>
        <Field label="Planning economics">
          {tr(
            mine.economics === 'AVAILABLE'
              ? 'Available'
              : mine.economics === 'NOT_CONFIGURED'
                ? 'Not configured'
                : 'Not available',
          )}
        </Field>
        <Field label="Currency">{mine.currency ?? '—'}</Field>
      </dl>
      {mine.economics !== 'AVAILABLE' ? (
        <Notice tone="warn" testId="experiment-mine-economics">
          {tr(
            'The planning economics of this mine are not available now: an experiment can be kept, but its cases would be evaluated as not available.',
          )}
        </Notice>
      ) : null}
      <Notice tone="info" testId="experiment-mine-untouched">
        {tr('This experiment does not change the source mine.')}{' '}
        {tr(
          'It keeps a copy of the mine as it is NOW; later changes to the mine do not change the experiment.',
        )}
      </Notice>
    </div>
  )
}

function KindStep(p: WizardProps) {
  const view = p.candidates.view
  const designBlocked =
    p.candidates.state === 'READY' && view !== null && !view.supported ? view.reasons : null
  const kinds: ExperimentKind[] = ['WHAT_IF', 'LAYOUT_CANDIDATE']
  return (
    <fieldset className="flex flex-col gap-2" data-testid="experiment-step-kind">
      <legend className="sr-only">{tr('Choose what to compare')}</legend>
      {kinds.map((kind) => {
        const blocked = kind === 'LAYOUT_CANDIDATE' ? designBlocked : null
        const picked = p.draft.kind === kind
        return (
          <label
            key={kind}
            className={`flex cursor-pointer gap-2 rounded-md border px-3 py-2 ${
              picked ? 'border-lamp/70 bg-rock-700/50' : 'border-rock-700 bg-rock-900/40'
            } ${blocked !== null ? 'cursor-not-allowed opacity-60' : ''}`}
          >
            <input
              type="radio"
              name="experiment-kind"
              className="mt-0.5"
              checked={picked}
              disabled={blocked !== null}
              onChange={() => p.dispatch({ type: 'KIND', kind })}
              data-testid={`experiment-kind-${kind}`}
            />
            <span className="flex min-w-0 flex-col gap-0.5">
              <span className="text-[12.5px] text-chalk">{tr(KIND_LABEL[kind])}</span>
              <span className="text-[11px] leading-snug text-chalk-dim">{tr(KIND_TEXT[kind])}</span>
              {blocked !== null ? (
                <span
                  className="text-[11px] leading-snug text-warn"
                  data-testid="experiment-kind-blocked"
                >
                  {tr('Not possible on this mine:')}{' '}
                  {blocked.map((reason) => tr(refusalText(reason) ?? reason)).join(' · ')}
                </span>
              ) : null}
              {kind === 'LAYOUT_CANDIDATE' && p.candidates.state === 'PENDING' ? (
                <span className="text-[11px] text-mute">
                  {tr('The layout candidates are being read.')}
                </span>
              ) : null}
              {kind === 'LAYOUT_CANDIDATE' && p.candidates.state === 'FAILED' ? (
                <span className="text-[11px] text-warn">{p.candidates.problem}</span>
              ) : null}
            </span>
          </label>
        )
      })}
    </fieldset>
  )
}

function FactorSelect(p: {
  value: (typeof FACTOR_KEYS)[number]
  onChange: (key: (typeof FACTOR_KEYS)[number]) => void
  testId: string
}) {
  return (
    <select
      className={INPUT}
      value={p.value}
      onChange={(e) => p.onChange(e.target.value as (typeof FACTOR_KEYS)[number])}
      data-testid={p.testId}
    >
      {FACTOR_KEYS.map((key) => (
        <option key={key} value={key}>
          {tr(FACTOR_LABEL[key])}
        </option>
      ))}
    </select>
  )
}

function AxesEditor(p: WizardProps) {
  return (
    <>
      <p className="text-[11px] leading-relaxed text-chalk-dim">
        {tr(
          'Each axis is one factor and the multipliers to try. Every combination is one case, and exactly one of them — every factor at 1 — is the baseline.',
        )}
      </p>
      {p.draft.axes.map((axis, index) => (
        <div
          // by position: choosing another factor must not replace the row
          // (and with it the control the keyboard is in)
          key={String(index)}
          className="flex flex-wrap items-end gap-2"
          data-testid="experiment-axis"
        >
          <label className="flex flex-col gap-0.5 text-[10.5px] text-mute">
            {tr('Factor')}
            <FactorSelect
              value={axis.key}
              onChange={(key) => p.dispatch({ type: 'AXIS_KEY', index, key })}
              testId={`experiment-axis-key-${String(index)}`}
            />
          </label>
          <label className="flex min-w-[160px] flex-1 flex-col gap-0.5 text-[10.5px] text-mute">
            {tr('Multipliers, separated by commas')}
            <input
              type="text"
              inputMode="decimal"
              className={INPUT}
              value={axis.text}
              onChange={(e) => p.dispatch({ type: 'AXIS_TEXT', index, text: e.target.value })}
              data-testid={`experiment-axis-values-${String(index)}`}
            />
          </label>
          <Button
            onClick={() => p.dispatch({ type: 'AXIS_REMOVE', index })}
            disabled={p.draft.axes.length <= 1}
            testId={`experiment-axis-remove-${String(index)}`}
          >
            {tr('Remove')}
          </Button>
        </div>
      ))}
      <div>
        <Button
          onClick={() => p.dispatch({ type: 'AXIS_ADD' })}
          disabled={p.draft.axes.length >= MAX_AXES}
          testId="experiment-axis-add"
        >
          {tr('Add an axis')}
        </Button>
      </div>
    </>
  )
}

function ListEditor(p: WizardProps) {
  return (
    <>
      <p className="text-[11px] leading-relaxed text-chalk-dim">
        {tr(
          'Each case is written out: a label and the factors that are not 1. Case 1 is always the baseline — every factor at 1.',
        )}
      </p>
      <ol className="flex flex-col gap-2" data-testid="experiment-case-list">
        <li className="flex flex-wrap items-center gap-2 rounded-md border border-rock-700 px-2 py-1.5 text-[11.5px] text-chalk">
          <span className="readout text-mute">#1</span>
          <span>{BASELINE_LABEL}</span>
          <Tag tone="lamp">{tr('Baseline')}</Tag>
          <span className="text-chalk-dim">{tr('every factor at 1')}</span>
        </li>
        {p.draft.cases.map((written, index) => (
          <li
            key={String(index)}
            className="flex flex-col gap-1.5 rounded-md border border-rock-700 px-2 py-1.5"
            data-testid="experiment-case"
          >
            <div className="flex flex-wrap items-end gap-2">
              <span className="readout pb-1.5 text-[11.5px] text-mute">#{String(index + 2)}</span>
              <label className="flex min-w-[120px] flex-1 flex-col gap-0.5 text-[10.5px] text-mute">
                {tr('Label (optional)')}
                <input
                  type="text"
                  className={INPUT}
                  value={written.label}
                  maxLength={120}
                  onChange={(e) => p.dispatch({ type: 'CASE_LABEL', index, label: e.target.value })}
                  data-testid={`experiment-case-label-${String(index)}`}
                />
              </label>
              <Button
                onClick={() => p.dispatch({ type: 'CASE_REMOVE', index })}
                disabled={p.draft.cases.length <= 1}
                testId={`experiment-case-remove-${String(index)}`}
              >
                {tr('Remove the case')}
              </Button>
            </div>
            {written.factors.map((factor, at) => (
              <div key={String(at)} className="flex flex-wrap items-end gap-2">
                <label className="flex flex-col gap-0.5 text-[10.5px] text-mute">
                  {tr('Factor')}
                  <FactorSelect
                    value={factor.key}
                    onChange={(key) =>
                      p.dispatch({ type: 'CASE_FACTOR_KEY', index, factor: at, key })
                    }
                    testId={`experiment-case-factor-${String(index)}-${String(at)}`}
                  />
                </label>
                <label className="flex w-[110px] flex-col gap-0.5 text-[10.5px] text-mute">
                  {tr('Multiplier')}
                  <input
                    type="text"
                    inputMode="decimal"
                    className={INPUT}
                    value={factor.text}
                    onChange={(e) =>
                      p.dispatch({
                        type: 'CASE_FACTOR_TEXT',
                        index,
                        factor: at,
                        text: e.target.value,
                      })
                    }
                    data-testid={`experiment-case-value-${String(index)}-${String(at)}`}
                  />
                </label>
                <Button
                  onClick={() => p.dispatch({ type: 'CASE_FACTOR_REMOVE', index, factor: at })}
                  disabled={written.factors.length <= 1}
                >
                  {tr('Remove')}
                </Button>
              </div>
            ))}
            <div>
              <Button
                onClick={() => p.dispatch({ type: 'CASE_FACTOR_ADD', index })}
                disabled={written.factors.length >= FACTOR_KEYS.length}
              >
                {tr('Add a factor')}
              </Button>
            </div>
          </li>
        ))}
      </ol>
      <div>
        <Button
          onClick={() => p.dispatch({ type: 'CASE_ADD' })}
          disabled={p.draft.cases.length + 1 >= MAX_LISTED}
          testId="experiment-case-add"
        >
          {tr('Add a case')}
        </Button>
      </div>
    </>
  )
}

function FactorStep(p: WizardProps) {
  const made = prepared(p.draft, p.mine.sources, p.candidates.view)
  return (
    <div className="flex flex-col gap-2" data-testid="experiment-step-factors">
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="plate text-[10px] text-mute">{tr('Examples')}</span>
        {PRESETS.map((preset) => (
          <Button
            key={preset}
            onClick={() => p.dispatch({ type: 'PRESET', preset })}
            testId={`experiment-preset-${preset}`}
          >
            {tr(PRESET_LABEL[preset])}
          </Button>
        ))}
      </div>
      <div className="flex gap-1" role="group" aria-label={tr('How the cases are written')}>
        <Button
          onClick={() => p.dispatch({ type: 'MODE', mode: 'AXES' })}
          pressed={p.draft.mode === 'AXES'}
          testId="experiment-mode-AXES"
        >
          {tr('Combinations of axes')}
        </Button>
        <Button
          onClick={() => p.dispatch({ type: 'MODE', mode: 'LIST' })}
          pressed={p.draft.mode === 'LIST'}
          testId="experiment-mode-LIST"
        >
          {tr('A list of cases')}
        </Button>
      </div>
      {p.draft.mode === 'AXES' ? <AxesEditor {...p} /> : <ListEditor {...p} />}
      <p className="text-[10.5px] leading-snug text-mute">
        {tr(
          'A multiplier is more than 0 and at most 10; 1 leaves the mine as it is. The discount-rate factor multiplies the rate (1.2 turns 10 % into 12 %) — it is not percentage points.',
        )}
      </p>
      <p className="text-[11px] text-chalk-dim" data-testid="experiment-case-count">
        {tr('{n} cases', { n: made.cases.length })}
      </p>
    </div>
  )
}

function CandidateRow(p: WizardProps & { option: CandidateOption }) {
  const { option } = p
  const picked = p.draft.candidateIds.includes(option.candidateId)
  return (
    <tr
      className={`border-b border-rock-700/60 ${option.eligible ? '' : 'opacity-60'}`}
      data-testid="experiment-candidate-option"
      data-candidate={option.candidateId}
      data-picked={picked}
      data-eligible={option.eligible}
    >
      <td className="px-2 py-1">
        <input
          type="checkbox"
          checked={picked}
          disabled={!option.eligible}
          aria-label={`${tr('Compare')} ${option.candidateId}`}
          onChange={(e) =>
            p.dispatch({
              type: 'CANDIDATE',
              candidateId: option.candidateId,
              picked: e.target.checked,
            })
          }
          data-testid="experiment-candidate-pick"
        />
      </td>
      <td className="px-2 py-1">
        <input
          type="radio"
          name="experiment-baseline"
          checked={p.draft.baselineCandidateId === option.candidateId}
          disabled={!picked}
          aria-label={`${tr('Experiment baseline')} ${option.candidateId}`}
          onChange={() => p.dispatch({ type: 'BASELINE', candidateId: option.candidateId })}
          data-testid="experiment-baseline-pick"
        />
      </td>
      <td className="readout px-2 py-1 text-[11.5px] text-chalk">
        {option.rank === null ? '—' : `#${String(option.rank)}`}
      </td>
      <td className="px-2 py-1 text-[11.5px] text-chalk">{option.family ?? '—'}</td>
      <td className="readout px-2 py-1 text-[11.5px] text-chalk">
        {gradientText(option.targetGradient)}
      </td>
      <td className="px-2 py-1 text-[11px] text-chalk-dim">
        <span className="readout break-all">{option.candidateId}</span>{' '}
        {option.selectedInSource ? <Tag tone="lamp">{tr('Selected in the mine')}</Tag> : null}
        {option.eligible ? null : (
          <span className="block text-warn" data-testid="experiment-candidate-reasons">
            {tr('Cannot be compared:')} {option.status}
            {option.reasons.length > 0 ? ` · ${option.reasons.join(' · ')}` : ''}
          </span>
        )}
      </td>
    </tr>
  )
}

function CandidateTable(p: WizardProps & { options: CandidateOption[]; testId: string }) {
  return (
    <div className="max-h-[280px] overflow-auto rounded-md border border-rock-700">
      <table className="w-full border-collapse" data-testid={p.testId}>
        <thead className="sticky top-0 bg-rock-800">
          <tr className="border-b border-rock-700 text-left">
            {[
              'Compare',
              'Experiment baseline',
              'Rank',
              'Family',
              'Ramp gradient',
              'Candidate ID',
            ].map((label) => (
              <th
                key={label}
                scope="col"
                className="plate px-2 py-1.5 text-[10px] font-normal text-mute"
              >
                {tr(label)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {p.options.map((option) => (
            <CandidateRow key={option.candidateId} {...p} option={option} />
          ))}
        </tbody>
      </table>
    </div>
  )
}

function CandidateStep(p: WizardProps) {
  const view = p.candidates.view
  if (view === null) {
    return (
      <p className="text-[11.5px] text-chalk-dim">{tr('The layout candidates are being read.')}</p>
    )
  }
  const eligible = view.candidates.filter((c) => c.eligible)
  const others = view.candidates.filter((c) => !c.eligible)
  return (
    <div className="flex flex-col gap-2" data-testid="experiment-step-candidates">
      <p className="text-[11px] leading-relaxed text-chalk-dim">
        {tr(
          'Pick the two candidates to design again, and which of the two is the baseline of the experiment. The candidate selected in the mine stays selected there: nothing is activated from here.',
        )}
      </p>
      <CandidateTable {...p} options={eligible} testId="experiment-candidate-table" />
      {others.length > 0 ? (
        <details data-testid="experiment-candidates-ineligible">
          <summary className="cursor-pointer text-[11px] text-chalk-dim">
            {tr('{n} other candidate(s) of the catalogue cannot be compared — show why', {
              n: others.length,
            })}
          </summary>
          <div className="mt-1.5">
            <CandidateTable {...p} options={others} testId="experiment-candidate-others" />
          </div>
        </details>
      ) : null}
      <p className="text-[10.5px] text-mute">
        {tr(
          'Each candidate is designed in a private work space of about {size}, one after the other; the mine is not touched.',
          { size: bytesText(view.workBytesPerCandidate) },
        )}
      </p>
    </div>
  )
}

function ReviewStep(p: WizardProps) {
  const made = prepared(p.draft, p.mine.sources, p.candidates.view)
  const view = p.candidates.view
  const design = p.draft.kind === 'LAYOUT_CANDIDATE'
  const later = tr('Known after the inputs are kept')
  return (
    <div className="flex flex-col gap-2" data-testid="experiment-step-review">
      <label className="flex flex-col gap-0.5 text-[10.5px] text-mute">
        {tr('Name (optional)')}
        <input
          type="text"
          className={INPUT}
          value={p.draft.name}
          maxLength={120}
          onChange={(e) => p.dispatch({ type: 'NAME', name: e.target.value })}
          data-testid="experiment-name"
        />
      </label>
      <dl className="grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-2">
        <Field label="Mine">
          {p.mine.name ?? '—'} <span className="readout text-mute">{p.mine.id}</span>
        </Field>
        <Field label="Compared">{p.draft.kind === null ? '—' : tr(KIND_LABEL[p.draft.kind])}</Field>
        <Field label="Scenario revision">
          <span className="readout">
            {(design ? view?.scenarioRevision : p.mine.sources?.scenarioRevision) ?? '—'}
          </span>
        </Field>
        {design ? (
          <Field label="Layout catalogue revision">
            <span className="readout">{view?.layoutRevision ?? '—'}</span>
          </Field>
        ) : (
          <Field label="Schedule revision">
            <span className="readout">{p.mine.sources?.timelineRevision ?? '—'}</span>
          </Field>
        )}
        <Field label="Cases">
          {String(design ? p.draft.candidateIds.length : made.cases.length)}
        </Field>
        <Field label="Baseline">
          {design ? (
            <span className="readout break-all">{p.draft.baselineCandidateId ?? '—'}</span>
          ) : (
            tr('every factor at 1')
          )}
        </Field>
        <Field label="Kept input size">
          <span data-testid="experiment-review-size">
            {design && view !== null ? bytesText(view.inputBytes) : later}
          </span>
        </Field>
        <Field label="Evaluation budget">
          <span data-testid="experiment-review-budget">
            {design && view !== null
              ? tr('{perCase} per case · {perRun} per run (cash-flow buckets)', {
                  perCase: fmt0(view.budget.perCase),
                  perRun: fmt0(view.budget.perRun),
                })
              : later}
          </span>
        </Field>
      </dl>
      {design ? (
        <ol
          className="rounded-md border border-rock-700"
          data-testid="experiment-review-candidates"
        >
          {p.draft.candidateIds.map((id, index) => {
            const option = view?.candidates.find((c) => c.candidateId === id)
            return (
              <li
                key={id}
                className="flex flex-wrap items-center justify-between gap-2 border-b border-rock-700/60 px-2 py-1 text-[11.5px] text-chalk"
              >
                <span className="readout break-all">
                  #{String(index + 1)} {id}
                </span>
                <span className="flex items-center gap-1.5">
                  <span className="readout text-chalk-dim">
                    {option?.rank == null ? '' : `#${String(option.rank)} · `}
                    {gradientText(option?.targetGradient)}
                  </span>
                  {id === p.draft.baselineCandidateId ? (
                    <Tag tone="lamp">{tr('Baseline')}</Tag>
                  ) : null}
                </span>
              </li>
            )
          })}
        </ol>
      ) : (
        <ol
          className="max-h-[220px] overflow-y-auto rounded-md border border-rock-700"
          data-testid="experiment-review-cases"
        >
          {made.cases.map((c) => (
            <li
              key={c.ordinal}
              className="flex items-center justify-between gap-2 border-b border-rock-700/60 px-2 py-1 text-[11.5px] text-chalk"
              data-baseline={c.baseline}
            >
              <span className="readout">
                #{String(c.ordinal)} {c.label ?? ''}{' '}
                {c.baseline ? '' : factorText({ ...ALL_ONE, ...c.factors })}
              </span>
              {c.baseline ? <Tag tone="lamp">{tr('Baseline')}</Tag> : null}
            </li>
          ))}
        </ol>
      )}
      <p className="text-[11px] leading-relaxed text-chalk-dim">
        {tr(
          'Keeping the inputs copies the files of this mine into the experiment store once. Nothing is evaluated yet, and the mine is not changed. The server then answers the definition and its limits, and the cases are run from the experiment — now or later.',
        )}
      </p>
    </div>
  )
}

export function NewExperimentBody(p: WizardProps) {
  const { draft } = p
  const problems = stepProblems(p)
  const at = WIZARD_STEPS.indexOf(draft.step)
  const previous = at > 0 ? WIZARD_STEPS[at - 1] : undefined
  const next = at < WIZARD_STEPS.length - 1 ? WIZARD_STEPS[at + 1] : undefined
  const blocked = p.mine.state !== 'READY'
  return (
    <section
      className="flex min-w-0 flex-col gap-3"
      data-testid="experiment-wizard"
      data-step={draft.step}
    >
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-[15px] text-chalk">{tr('New experiment')}</h3>
        <Button onClick={p.onClose} testId="experiment-wizard-close">
          {tr('Close')}
        </Button>
      </header>
      <Stepper step={draft.step} />
      <div className="rounded-md border border-rock-700 bg-rock-900/40 p-3">
        {blocked ? (
          <div className="flex flex-col gap-1.5" data-testid="experiment-wizard-blocked">
            <p className="text-[11.5px] text-chalk-dim">
              {problems[0] === undefined ? tr('The mine is being read.') : problemText(problems[0])}
            </p>
            {p.mine.state === 'DEMO' ? (
              <p className="text-[11px] text-mute">
                {tr(
                  'To experiment on it, make an editable copy with "Clone to edit" in the Demo panel and open the copy.',
                )}
              </p>
            ) : null}
          </div>
        ) : draft.step === 'MINE' ? (
          <MineStep mine={p.mine} />
        ) : draft.step === 'KIND' ? (
          <KindStep {...p} />
        ) : draft.step === 'EDIT' ? (
          draft.kind === 'LAYOUT_CANDIDATE' ? (
            <CandidateStep {...p} />
          ) : (
            <FactorStep {...p} />
          )
        ) : (
          <ReviewStep {...p} />
        )}
      </div>
      {!blocked && problems.length > 0 && draft.step !== 'MINE' ? (
        <ul className="flex flex-col gap-0.5" data-testid="experiment-wizard-problems">
          {problems.map((problem) => (
            <li key={problemText(problem)} className="text-[11px] text-warn">
              {problemText(problem)}
            </li>
          ))}
        </ul>
      ) : null}
      {p.problem !== null ? (
        <Notice tone="danger" testId="experiment-wizard-refused">
          {tr(refusalText(p.problem.code) ?? 'The server refused the request.')}{' '}
          <span className="readout break-all">
            {p.problem.code}: {p.problem.message}
          </span>
        </Notice>
      ) : null}
      <footer className="flex flex-wrap justify-end gap-2">
        {previous !== undefined ? (
          <Button
            onClick={() => p.dispatch({ type: 'STEP', step: previous })}
            disabled={p.freezing}
            testId="experiment-wizard-back"
          >
            {tr('Back')}
          </Button>
        ) : null}
        {next !== undefined ? (
          <Button
            kind="emphasis"
            onClick={() => p.dispatch({ type: 'STEP', step: next })}
            disabled={blocked || problems.length > 0}
            testId="experiment-wizard-next"
          >
            {tr('Next')}
          </Button>
        ) : (
          <Button
            kind="emphasis"
            onClick={p.onFreeze}
            disabled={blocked || problems.length > 0 || p.freezing}
            testId="experiment-freeze"
          >
            {tr(p.freezing ? 'Keeping the inputs…' : 'Keep the inputs')}
          </Button>
        )}
      </footer>
    </section>
  )
}
