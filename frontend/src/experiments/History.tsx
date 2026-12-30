/**
 * Phase 24D — the kept experiments: of the open mine, or of every mine. An
 * experiment outlives the mine it was defined on, so the list works with no
 * mine open at all. Pure presentation of the backend's list, in its order
 * (newest first); the list is never filtered or re-ordered here beyond the
 * scope the server was asked for.
 */
import { tr } from '@/i18n/t'
import type { ExperimentSummary } from '@/types/experiments'
import { KIND_LABEL } from './model'
import { Button, Notice, RunStatusBadge, Tag } from './parts'
import { timeText } from './readouts'
import type { Scope } from './session'

export interface HistoryProps {
  items: readonly ExperimentSummary[]
  /** the open mine, when there is one */
  mine: { id: string; name: string } | null
  scope: Scope
  onScope: (scope: Scope) => void
  selectedId: string | null
  onOpen: (experimentId: string) => void
  onNew: () => void
  /** why a new experiment cannot be defined now (null: it can) */
  newBlocked: string | null
  hasMore: boolean
  onMore: () => void
  pending: boolean
  loadingMore: boolean
  problem: string | null
  /** the new-experiment action is the emphasised one (nothing is open) */
  emphasiseNew: boolean
  /** narrows the experiments already listed, by name or identifier — display only */
  search: string
  onSearch: (text: string) => void
}

export function HistoryBody(p: HistoryProps) {
  const scope: Scope = p.mine === null ? 'ALL' : p.scope
  const needle = p.search.trim().toLowerCase()
  const shown =
    needle === ''
      ? p.items
      : p.items.filter((item) =>
          [item.name ?? '', item.experimentId, item.scenarioId, item.kind]
            .join(' ')
            .toLowerCase()
            .includes(needle),
        )
  return (
    <nav
      className="flex min-w-0 flex-col gap-2"
      aria-label={tr('Experiment history')}
      data-testid="experiments-history"
    >
      <div className="flex items-center justify-between gap-2">
        <h3 className="plate text-[11.5px] text-chalk">{tr('Experiments')}</h3>
        <Button
          kind={p.emphasiseNew ? 'emphasis' : 'plain'}
          onClick={p.onNew}
          disabled={p.newBlocked !== null}
          title={p.newBlocked === null ? undefined : tr(p.newBlocked)}
          testId="experiment-new"
        >
          {tr('New experiment')}
        </Button>
      </div>
      {p.newBlocked !== null ? (
        <p className="text-[10.5px] leading-snug text-mute" data-testid="experiment-new-blocked">
          {tr(p.newBlocked)}
        </p>
      ) : null}
      {p.mine !== null ? (
        <div className="flex gap-1" role="group" aria-label={tr('Which experiments are listed')}>
          <Button
            onClick={() => p.onScope('MINE')}
            pressed={scope === 'MINE'}
            testId="experiments-scope-mine"
          >
            {tr('This mine')}
          </Button>
          <Button
            onClick={() => p.onScope('ALL')}
            pressed={scope === 'ALL'}
            testId="experiments-scope-all"
          >
            {tr('All mines')}
          </Button>
        </div>
      ) : (
        <p className="text-[10.5px] leading-snug text-mute" data-testid="experiments-no-mine">
          {tr('No mine is open: the kept experiments of every mine are listed and can be read.')}
        </p>
      )}
      <input
        type="search"
        value={p.search}
        onChange={(e) => p.onSearch(e.target.value)}
        placeholder={tr('Find an experiment')}
        aria-label={tr('Find an experiment')}
        className="rounded border border-rock-600 bg-rock-900 px-2 py-1 text-[11.5px] text-chalk focus:border-lamp focus:outline-none"
        data-testid="experiments-search"
      />
      {needle !== '' ? (
        <p className="text-[10.5px] text-mute" data-testid="experiments-search-count">
          {tr('{shown} of {all} listed', { shown: shown.length, all: p.items.length })}
        </p>
      ) : null}
      {p.problem !== null ? (
        <Notice tone="danger" testId="experiments-history-problem">
          {p.problem}
        </Notice>
      ) : null}
      {p.pending ? (
        <p className="text-[11px] text-mute">{tr('Loading…')}</p>
      ) : p.items.length === 0 && p.problem === null ? (
        <p className="text-[11.5px] leading-snug text-chalk-dim" data-testid="experiments-empty">
          {tr(
            scope === 'MINE'
              ? 'No experiment is kept for this mine yet.'
              : 'No experiment is kept yet.',
          )}
        </p>
      ) : (
        <ul className="flex flex-col gap-1">
          {shown.map((item) => {
            const selected = item.experimentId === p.selectedId
            return (
              <li key={item.experimentId}>
                <button
                  type="button"
                  onClick={() => p.onOpen(item.experimentId)}
                  aria-current={selected ? 'true' : undefined}
                  data-testid="experiment-history-item"
                  data-experiment={item.experimentId}
                  data-kind={item.kind}
                  className={`flex w-full flex-col gap-1 rounded-md border px-2 py-1.5 text-left transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-lamp ${
                    selected
                      ? 'border-lamp/70 bg-rock-700/60'
                      : 'border-rock-700 bg-rock-900/40 hover:border-rock-600'
                  }`}
                >
                  <span className="break-words text-[12px] text-chalk">
                    {item.name ?? tr(KIND_LABEL[item.kind])}
                  </span>
                  <span className="flex flex-wrap items-center gap-1">
                    <Tag>{tr(KIND_LABEL[item.kind])}</Tag>
                    {item.latestRun !== null ? (
                      <RunStatusBadge status={item.latestRun.status} />
                    ) : (
                      <Tag>{tr('Not run yet')}</Tag>
                    )}
                    {item.integrity === 'DAMAGED' ? <Tag tone="warn">{tr('Damaged')}</Tag> : null}
                  </span>
                  <span className="text-[10.5px] text-mute">
                    {tr('{n} cases', { n: item.caseCount })} · {timeText(item.createdAt)}
                    {scope === 'ALL' ? ` · ${item.scenarioId}` : ''}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
      {p.hasMore ? (
        <Button onClick={p.onMore} disabled={p.loadingMore} testId="experiments-more">
          {tr(p.loadingMore ? 'Loading…' : 'Show older experiments')}
        </Button>
      ) : null}
    </nav>
  )
}
