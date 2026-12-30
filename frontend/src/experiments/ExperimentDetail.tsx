/**
 * Phase 24D — one kept experiment: what it is, what a reader has to know
 * before trusting it (the state of its records, of its kept inputs and of
 * the mine they were taken from), its runs, and the comparison of the run
 * that is open.
 *
 * Pure presentation. What may be done is the backend's answer (`newRuns`,
 * a run's status): a button that is not offered here is a request the
 * server would refuse, and one that is offered may still be refused — the
 * refusal is then shown in the server's words. Nothing is estimated: the
 * progress is cases done of cases in all, and a stage or a position in the
 * queue is shown only when the server says one.
 */
import { tr } from '@/i18n/t'
import type { ExperimentView, RunSummary, RunView } from '@/types/experiments'
import { CompareView } from './CompareView'
import type { CompareState } from './compareState'
import { doneCount, isTerminal, KIND_LABEL, refusalText, rowsOf, type Layout } from './model'
import { ObjectivesBody, type ObjectivesProps } from './ObjectivesView'
import { Button, Field, Identifier, Notice, RunStatusBadge, Tag } from './parts'
import { bytesText, fmt0, timeText } from './readouts'

export interface ActionProblem {
  code: string
  message: string
  /** what was being asked when it was refused */
  action: 'RUN' | 'CANCEL' | 'EXPORT' | 'LOAD'
}

export interface DetailProps {
  experiment: ExperimentView
  /** the run that is open (null: none chosen, or it is on its way) */
  run: RunView | null
  runId: string | null
  runPending: boolean
  onSelectRun: (runId: string) => void
  onStartRun: () => void
  onCancelRun: () => void
  onExport: (format: 'csv' | 'json') => void
  starting: boolean
  cancelling: boolean
  exporting: boolean
  problem: ActionProblem | null
  /** the experiment was asked for again and the server refused: what is shown is the last answer */
  rereadProblem: string | null
  compare: CompareState
  onCompare: (patch: Partial<CompareState>) => void
  /** the objectives of the open run (Phase 24E): asked for only while the
   * person has that view open — `null` while it is not */
  objectives: ObjectivesProps | null
  onObjectivesOpen: (open: boolean) => void
  layout: Layout
}

/** the runs are listed oldest first, so a run's number never changes */
function runNumber(runs: readonly RunSummary[], runId: string | null): number | null {
  const at = runs.findIndex((r) => r.runId === runId)
  return at < 0 ? null : at + 1
}

/** what has to be said before the numbers: every state that limits them */
export function StateNotices({
  experiment,
  run,
}: {
  experiment: ExperimentView
  run: RunView | null
}) {
  const { integrity, source, inputs, newRuns } = experiment
  return (
    <div className="flex flex-col gap-1.5" data-testid="experiment-notices">
      {integrity.state === 'DAMAGED' ? (
        <Notice tone="danger" testId="experiment-notice-integrity">
          {tr(
            'The links between the records of this experiment cannot be verified. What cannot be verified is not shown as a result, and it is not run again.',
          )}{' '}
          {integrity.problems.join(' · ')}
        </Notice>
      ) : null}
      {inputs.state === 'DAMAGED' ? (
        <Notice tone="danger" testId="experiment-notice-inputs">
          {tr(
            'The kept inputs of this experiment are damaged. Its results stay readable; it cannot be run again.',
          )}{' '}
          {inputs.problems.join(' · ')}
        </Notice>
      ) : inputs.state === 'UNKNOWN' ? (
        <Notice tone="info" testId="experiment-notice-inputs">
          {tr('The kept inputs could not be checked.')} {inputs.problems.join(' · ')}
        </Notice>
      ) : null}
      {source.relation === 'CHANGED' ? (
        <Notice tone="warn" testId="experiment-notice-source">
          {tr(
            'The mine has changed since these inputs were kept. The results are of the kept inputs — not of the mine as it is now.',
          )}{' '}
          {source.differences.map((d) => d.file).join(' · ')}
        </Notice>
      ) : source.relation === 'DELETED' ? (
        <Notice tone="warn" testId="experiment-notice-source">
          {tr(
            'The mine these inputs were taken from no longer exists. The kept inputs and the results remain.',
          )}
        </Notice>
      ) : source.relation === 'UNKNOWN' ? (
        <Notice tone="info" testId="experiment-notice-source">
          {tr('Whether the mine still matches the kept inputs could not be determined.')}{' '}
          {source.reason ?? ''}
        </Notice>
      ) : null}
      {!newRuns.allowed ? (
        <Notice tone="warn" testId="experiment-notice-newruns">
          {tr('A new run of this experiment is not possible.')}{' '}
          {newRuns.code !== null ? tr(refusalText(newRuns.code) ?? newRuns.code) : ''}{' '}
          <span className="readout break-words">
            {[newRuns.code, ...newRuns.reasons].filter((text) => text !== null).join(' · ')}
          </span>
        </Notice>
      ) : null}
      {run !== null && run.cancelRequested && !isTerminal(run.status) ? (
        <Notice tone="info" testId="experiment-notice-cancel">
          {tr(
            'The request to stop was accepted. The run stops when the step it is on has ended — it is not cancelled yet.',
          )}
        </Notice>
      ) : null}
      {run !== null && isTerminal(run.status) && run.status !== 'SUCCEEDED' ? (
        <Notice tone={run.status === 'FAILED' ? 'danger' : 'warn'} testId="experiment-notice-run">
          {tr(
            run.status === 'PARTIAL'
              ? 'Some cases of this run have no result. The cases that have one are shown; the others say why.'
              : run.status === 'CANCELLED'
                ? 'This run was cancelled. The cases evaluated before it stopped are kept; the others were not run.'
                : 'This run failed.',
          )}{' '}
          {[run.reasonCode, run.reason].filter((text) => text !== null && text !== '').join(' — ')}
        </Notice>
      ) : null}
      {(run?.warnings ?? []).map((warning) => (
        <Notice key={warning} tone="warn" testId="experiment-notice-warning">
          {warning}
        </Notice>
      ))}
    </div>
  )
}

function Progress({ run }: { run: RunView }) {
  const done = doneCount(run)
  const total = run.counts.total
  const current = run.kind === 'LAYOUT_CANDIDATE' ? run.current : null
  return (
    <div className="flex min-w-[180px] flex-1 flex-col gap-1" data-testid="experiment-progress">
      <progress
        className="h-1.5 w-full accent-lamp"
        max={total}
        value={done}
        aria-label={tr('Cases done')}
      />
      <p className="text-[11px] text-chalk-dim">
        <span data-testid="experiment-progress-text">
          {tr('{done} of {total} cases done', { done, total })}
        </span>
        {current !== null ? (
          <span data-testid="experiment-progress-stage">
            {' · '}
            {tr('candidate {n}', { n: current.ordinal })}
            {current.stage !== null ? ` · ${current.stage}` : ''}
          </span>
        ) : null}
      </p>
    </div>
  )
}

function RunBar(p: DetailProps) {
  const { experiment, run } = p
  const active = run !== null && !isTerminal(run.status)
  // the open run is asked for more often than the experiment: it says first that a run is going
  const anyActive = active || experiment.runs.some((r) => !isTerminal(r.status))
  const canStart = experiment.newRuns.allowed && !anyActive && !p.starting
  const ended = run !== null && isTerminal(run.status)
  const number = runNumber(experiment.runs, p.runId)
  const parent = run === null ? null : runNumber(experiment.runs, run.parentRunId)
  // a run that ended without every case is run again as a RETRY of it (the
  // same kept inputs and definition; the new run names its parent)
  const retry = ended && run.status !== 'SUCCEEDED'
  return (
    <section
      className="flex flex-col gap-2 rounded-md border border-rock-700 bg-rock-900/40 p-3"
      data-testid="experiment-runbar"
    >
      <div className="flex flex-wrap items-center gap-2">
        {experiment.runs.length > 0 ? (
          <label className="flex items-center gap-1.5 text-[11px] text-chalk-dim">
            {tr('Runs')}
            <select
              className="max-w-[230px] rounded border border-rock-600 bg-rock-900 px-1.5 py-1 text-[11.5px] text-chalk focus:border-lamp focus:outline-none"
              value={p.runId ?? ''}
              onChange={(e) => p.onSelectRun(e.target.value)}
              data-testid="experiment-run-select"
            >
              {experiment.runs.map((r, index) => (
                <option key={r.runId} value={r.runId}>
                  {`${tr('Run {n}', { n: index + 1 })} · ${timeText(r.createdAt)}`}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        {run !== null ? <RunStatusBadge status={run.status} /> : null}
        {active ? <Progress run={run} /> : null}
        <span className="flex-1" />
        {active ? (
          <Button
            kind="danger"
            onClick={p.onCancelRun}
            disabled={p.cancelling || run.cancelRequested}
            testId="experiment-cancel-run"
          >
            {tr(run.cancelRequested ? 'Stop requested' : 'Stop the run')}
          </Button>
        ) : null}
        {run !== null ? (
          <>
            <Button
              onClick={() => p.onExport('csv')}
              disabled={!ended || p.exporting}
              title={ended ? undefined : tr('A file is made only from a run that has ended')}
              testId="experiment-export-csv"
            >
              {tr('Save as CSV')}
            </Button>
            <Button
              onClick={() => p.onExport('json')}
              disabled={!ended || p.exporting}
              title={ended ? undefined : tr('A file is made only from a run that has ended')}
              testId="experiment-export-json"
            >
              {tr('Save as JSON')}
            </Button>
          </>
        ) : null}
        <Button
          kind={experiment.runs.length === 0 ? 'emphasis' : 'plain'}
          onClick={p.onStartRun}
          disabled={!canStart}
          title={
            experiment.newRuns.allowed
              ? anyActive
                ? tr('A run of this experiment has not ended')
                : undefined
              : tr('A new run of this experiment is not possible.')
          }
          testId="experiment-start-run"
        >
          {tr(
            p.starting
              ? 'Registering…'
              : experiment.runs.length === 0
                ? 'Start the run'
                : retry
                  ? 'Retry this run'
                  : 'Run again',
          )}
        </Button>
      </div>
      {run !== null ? (
        <>
          <p className="text-[10.5px] text-mute" data-testid="experiment-run-counts">
            {tr(
              '{available} with numbers · {notAvailable} not available · {failed} evaluation failed · {errors} execution errors · {notRun} not run',
              {
                available: run.counts.available,
                notAvailable: run.counts.notAvailable,
                failed: run.counts.evaluationFailed,
                errors: run.counts.executionErrors,
                notRun: run.counts.notRun,
              },
            )}
            {run.finishedAt !== null ? ` · ${tr('ended')} ${timeText(run.finishedAt)}` : ''}
          </p>
          <dl
            className="grid grid-cols-1 gap-x-4 gap-y-1.5 sm:grid-cols-3"
            data-testid="experiment-run-facts"
          >
            <Field label="Run ID">
              <Identifier value={run.runId} label="Run ID" />
            </Field>
            <Field label="Evaluation work">
              {tr('{used} of {limit} ({unit})', {
                used: fmt0(run.workUnits),
                limit: fmt0(run.budget.perRun),
                unit: run.budget.unit,
              })}
            </Field>
            {run.parentRunId !== null ? (
              <Field label="A retry of">
                <span data-testid="experiment-run-parent">
                  {parent === null ? '' : `${tr('Run {n}', { n: parent })} · `}
                  <span className="readout break-all">{run.parentRunId}</span>
                </span>
              </Field>
            ) : number !== null ? (
              <Field label="Runs">{tr('Run {n}', { n: number })}</Field>
            ) : null}
          </dl>
        </>
      ) : null}
      {p.problem !== null ? (
        <Notice tone="danger" testId="experiment-action-problem">
          {tr(refusalText(p.problem.code) ?? 'The server refused the request.')}{' '}
          <span className="readout break-all">
            {p.problem.code}: {p.problem.message}
          </span>
        </Notice>
      ) : null}
    </section>
  )
}

function Record({ experiment }: { experiment: ExperimentView }) {
  const { snapshot, definition, contracts, limits, inputs, newRuns } = experiment
  return (
    <details
      className="rounded-md border border-rock-700 bg-rock-900/40 px-3 py-2"
      data-testid="experiment-record"
      open={experiment.runs.length === 0}
    >
      <summary className="plate cursor-pointer text-[11px] text-chalk-dim">
        {tr('Kept inputs, limits and record')}
      </summary>
      <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-2">
        <Field label="Mine">
          {snapshot.scenario.name ?? '—'}{' '}
          <span className="readout text-mute">{snapshot.scenarioId}</span>
        </Field>
        <Field label="Mining method">{snapshot.scenario.miningMethod ?? '—'}</Field>
        <Field label="Inputs kept at">{timeText(snapshot.capturedAt)}</Field>
        <Field label="Kept input size">{bytesText(snapshot.totalBytes)}</Field>
        <Field label="Kept inputs check">
          <span data-testid="experiment-inputs-check">
            {tr(
              inputs.state === 'OK'
                ? 'Present, with the recorded sizes (not a check of every byte)'
                : inputs.state === 'DAMAGED'
                  ? 'Damaged'
                  : 'Could not be checked',
            )}
          </span>
        </Field>
        <Field label="Cases">
          {tr('{n} of at most {max}', { n: limits.caseCount, max: limits.maxCases })}
        </Field>
        <Field label="Evaluation budget">
          {tr('{perCase} per case · {perRun} per run (cash-flow buckets)', {
            perCase: fmt0(newRuns.budget.perCase),
            perRun: fmt0(newRuns.budget.perRun),
          })}
        </Field>
        <Field label="Estimated size of one run">{bytesText(limits.estimatedRunBytes)}</Field>
        <Field label="Currency">{experiment.units.currency ?? '—'}</Field>
        <Field label="Experiment ID">
          <Identifier value={experiment.experimentId} label="Experiment ID" />
        </Field>
        <Field label="Kept inputs ID">
          <Identifier value={snapshot.contentId} label="Kept inputs ID" />
        </Field>
        {definition.kind === 'LAYOUT_CANDIDATE' ? (
          <>
            <Field label="Design inputs ID">
              <Identifier value={definition.designInputsId} label="Design inputs ID" />
            </Field>
            <Field label="Design procedure">{definition.procedure}</Field>
          </>
        ) : null}
        <Field label="Evaluation contract">{contracts.evaluationContract}</Field>
        <Field label="Engine">{contracts.engineSha ?? '—'}</Field>
      </dl>
      <ul className="mt-2 flex flex-col gap-0.5">
        {snapshot.files.map((file) => (
          <li key={file.name} className="flex justify-between gap-2 text-[10.5px] text-mute">
            <span className="break-all">{file.name}</span>
            <span className="readout">{file.present ? (file.revision ?? '—') : tr('absent')}</span>
          </li>
        ))}
      </ul>
    </details>
  )
}

/** The two views of a run: its results against the baseline, and — opened
 * by the person, for a run that has ENDED — two of its objectives against
 * each other. Nothing of the second is asked for until it is opened. */
function ViewSwitch(p: { ended: boolean; objectives: boolean; onOpen: (open: boolean) => void }) {
  const shown = p.objectives && p.ended
  return (
    <div
      className="flex flex-wrap items-center gap-2"
      role="group"
      aria-label={tr('View of the run')}
      data-testid="experiment-view-switch"
      data-view={shown ? 'OBJECTIVES' : 'RESULTS'}
    >
      <Button onClick={() => p.onOpen(false)} pressed={!shown} testId="experiment-view-results">
        {tr('Results against the baseline')}
      </Button>
      <Button
        onClick={() => p.onOpen(true)}
        pressed={shown}
        disabled={!p.ended}
        title={p.ended ? undefined : tr('The objectives of a run are compared once it has ended')}
        testId="experiment-view-objectives"
      >
        {tr('Objective comparison')}
      </Button>
    </div>
  )
}

export function ExperimentDetailBody(p: DetailProps) {
  const { experiment, run } = p
  const definition = experiment.definition
  const rows = run === null ? [] : rowsOf(run)
  const baseline = definition.cases.find((c) => c.caseId === definition.baselineCaseId)
  return (
    <div
      className="flex min-w-0 flex-col gap-3"
      data-testid="experiment-detail"
      data-experiment={experiment.experimentId}
      data-kind={definition.kind}
    >
      <header className="flex flex-col gap-1">
        <p className="text-[10.5px] text-mute">
          {tr('Experiments')} / {experiment.snapshot.scenario.name ?? experiment.scenarioId} /{' '}
          {tr(KIND_LABEL[definition.kind])}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="break-words text-[15px] text-chalk" data-testid="experiment-title">
            {definition.name ?? tr(KIND_LABEL[definition.kind])}
          </h3>
          <Tag>{tr(KIND_LABEL[definition.kind])}</Tag>
        </div>
        <p className="text-[11px] text-chalk-dim" data-testid="experiment-context">
          {tr('{n} cases on one kept input set of {mine}. The baseline is fixed: {baseline}.', {
            n: definition.cases.length,
            mine: experiment.snapshot.scenario.name ?? experiment.scenarioId,
            baseline:
              baseline === undefined
                ? '—'
                : 'candidateId' in baseline
                  ? baseline.candidateId
                  : `#${String(baseline.ordinal)} ${baseline.label ?? tr('every factor at 1')}`,
          })}
        </p>
      </header>
      {p.rereadProblem !== null ? (
        <Notice tone="danger" testId="experiment-reread-problem">
          {tr(
            'This experiment could not be read again. What is shown is the last answer — it may no longer be what the server holds.',
          )}{' '}
          <span className="readout break-words">{p.rereadProblem}</span>
        </Notice>
      ) : null}
      <StateNotices experiment={experiment} run={run} />
      <RunBar {...p} />
      {experiment.runs.length === 0 ? (
        <p
          className="rounded-md border border-rock-700 px-3 py-4 text-[12px] text-chalk-dim"
          data-testid="experiment-no-run"
        >
          {tr(
            'The inputs are kept; nothing has been evaluated yet. Start the run to evaluate every case on them — now or later.',
          )}
        </p>
      ) : run === null ? (
        <p className="px-1 py-3 text-[11.5px] text-mute" data-testid="experiment-run-pending">
          {tr(p.runPending ? 'Loading…' : 'Choose a run.')}
        </p>
      ) : (
        <>
          <ViewSwitch
            ended={isTerminal(run.status)}
            objectives={p.objectives !== null}
            onOpen={p.onObjectivesOpen}
          />
          {p.objectives !== null && isTerminal(run.status) ? (
            <ObjectivesBody {...p.objectives} />
          ) : (
            <CompareView
              definition={definition}
              rows={rows}
              currency={experiment.units.currency}
              budgetUnit={run.budget.unit}
              state={p.compare}
              onChange={p.onCompare}
              layout={p.layout}
            />
          )}
        </>
      )}
      <Record experiment={experiment} />
    </div>
  )
}
