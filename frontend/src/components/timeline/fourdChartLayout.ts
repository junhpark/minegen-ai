/**
 * Acceptance C2 — the fixed layout of a 4D chart: the box the chart library
 * is given and, from the same numbers, the plot area the day cursor is drawn
 * over. One statement of both, so they cannot disagree.
 */
import { plotGeometry } from '@/timeline/dayAxis'

export const CHART_WIDTH = 300
export const CHART_HEIGHT = 110
/** the value axis on the left and the day axis at the bottom */
export const AXIS_WIDTH = 44
export const AXIS_HEIGHT = 22
/** the right margin leaves room for the label of the last day, which is
 * centred on the right edge of the plot */
export const CHART_MARGIN = { top: 4, right: 22, bottom: 0, left: 0 }

/** where the plot area is inside the chart box — the overlay's frame */
export const FOURD_PLOT = plotGeometry({
  width: CHART_WIDTH,
  height: CHART_HEIGHT,
  axisWidth: AXIS_WIDTH,
  axisHeight: AXIS_HEIGHT,
  margin: CHART_MARGIN,
})
