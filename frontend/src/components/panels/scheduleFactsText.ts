/**
 * Acceptance B1 — the words and rows of the schedule facts (pure: no React,
 * no request). Every day, count and sum is a backend value; this file only
 * chooses the label and the order they are read in.
 */
import type { CriticalPath, DurationGroup, ScheduleMilestones } from '@/types/analysis'
import { days, duration, fmt0, fmt1 } from './analysisFormat'
import { tr } from '@/i18n/t'

/** a milestone the schedule does not have is "Not applicable", never day 0 */
const milestone = (day: number | null): string => (day === null ? tr('Not applicable') : days(day))

export function milestoneRows(m: ScheduleMilestones): { label: string; value: string }[] {
  return [
    { label: 'First production (first stoping starts)', value: milestone(m.firstProductionDay) },
    {
      label: 'Last development task complete',
      value: milestone(m.lastDevelopmentDay),
    },
    { label: 'Last stoping complete', value: milestone(m.lastStopingDay) },
    { label: 'Last mucking complete', value: milestone(m.lastMuckingDay) },
    { label: 'Last backfill placed', value: milestone(m.lastBackfillDay) },
    { label: 'Last backfill cured', value: milestone(m.lastCureDay) },
    { label: 'Schedule end', value: `${days(m.endDay)} · ${duration(m.durationDays)}` },
  ]
}

/** the sentence that keeps "development" and "mine life" apart */
export function overlapSentence(m: ScheduleMilestones): string | null {
  if (m.firstProductionDay === null || m.lastDevelopmentDay === null) return null
  if (m.firstProductionDay < m.lastDevelopmentDay) {
    return tr(
      'Development and production overlap: production starts on day {first} while development continues until day {last}. Neither is the length of the schedule.',
      { first: fmt1(m.firstProductionDay), last: fmt1(m.lastDevelopmentDay) },
    )
  }
  return tr(
    'Development is complete on day {last}, before production starts on day {first}. Neither is the length of the schedule.',
    { first: fmt1(m.firstProductionDay), last: fmt1(m.lastDevelopmentDay) },
  )
}

/** the task types of the chain, longest first; a type it does not pass is listed apart */
export function chainRows(path: CriticalPath): { on: [string, number][]; off: string[] } {
  const entries = Object.entries(path.daysByTaskType)
  const on = entries
    .filter(([, value]) => value > 0)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  const off = entries
    .filter(([, value]) => !(value > 0))
    .map(([key]) => key)
    .sort()
  return { on, off }
}

const groupText = (group: DurationGroup): string =>
  tr('{count} × {days} d', { count: fmt0(group.count), days: fmt1(group.days) })

export function durationGroupsText(groups: DurationGroup[]): string {
  return groups.length === 0 ? tr('Not applicable') : groups.map(groupText).join(' · ')
}

/** a task type in the words the panels already use (the backend code for a
 * type this version does not name) */
const TASK_TYPE_LABEL: Record<string, string> = {
  DEVELOP_RAMP: 'Ramp',
  DEVELOP_LEVEL_ACCESS: 'Level access',
  DEVELOP_LEVEL: 'Drift',
  DEVELOP_CROSSCUT: 'Crosscut',
  DEVELOP_RAISE: 'Raise',
  DEVELOP_SHAFT: 'Shaft',
  DEVELOP_SHAFT_STATION_ACCESS: 'Shaft station access',
  STOPE_PREPARATION: 'Preparation',
  STOPING: 'Stoping',
  MUCKING: 'Mucking',
  BACKFILL: 'Backfill',
  CURE_BACKFILL: 'Cure',
}

export const taskTypeLabel = (kind: string): string => tr(TASK_TYPE_LABEL[kind] ?? kind)
