/**
 * Phase 24D — what a person has chosen while LOOKING at a comparison: the
 * selected case, the order and the filter of the list, the plot. Display
 * choices only — none of them changes a run, its baseline or a number.
 */
import type { Layout, Metric, SortKey, StatusFilter } from './model'

export type PlotKind = 'GRID' | 'SCATTER'

export interface CompareState {
  selectedCaseId: string | null
  sort: SortKey
  status: StatusFilter
  search: string
  metric: Metric
  plot: PlotKind
  /** the selected case's detail: AUTO is a column where there is room for one
   * and a closed drawer where there is not */
  detail: 'AUTO' | 'OPEN' | 'CLOSED'
  /** a grid of three or more axes: the index each further axis is held at */
  fixed: number[]
}

export const INITIAL_COMPARE: CompareState = {
  selectedCaseId: null,
  sort: 'ORDER',
  status: 'ALL',
  search: '',
  metric: 'planningNpv',
  plot: 'GRID',
  detail: 'AUTO',
  fixed: [],
}

/** is the selected case's detail shown, for this width */
export function detailShown(state: CompareState, layout: Layout): boolean {
  return state.detail === 'AUTO' ? layout !== 'NARROW' : state.detail === 'OPEN'
}
