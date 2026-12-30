import { useState } from 'react'
import { LazySection, type LazyLoader } from '@/components/ui/LazySection'

/** Phase 24D: the experiment workspace is its own chunk — nothing of it (and
 * none of its plots) is in the entry or in the Analysis chunk. */
const loadExperiments: LazyLoader = () =>
  import('@/experiments/ExperimentsWorkspace').then((m) => ({ default: m.ExperimentsWorkspace }))

/**
 * Phase 24D (rule 238) — the ONE place the experiment workspace is mounted
 * (FE-02: `experiments/**` is imported here and nowhere else).
 *
 * The chunk is asked for when the Experiments tab is FIRST opened, never
 * before: a person who does not open it downloads nothing. Once opened the
 * workspace stays mounted for the other Analysis tabs — it hides itself, so
 * a run that is being followed keeps being followed and coming back to the
 * tab is not a new start. The latch is set while rendering (a state update
 * derived from a prop), so the first paint of the tab already carries the
 * section. A refused download stays in the section (`LazySection`): the
 * other Analysis tabs keep working.
 */
export function ExperimentsMount({ active }: { active: boolean }) {
  const [opened, setOpened] = useState(active)
  if (active && !opened) setOpened(true)
  if (!opened) return null
  return (
    <div hidden={!active} data-testid="experiments-mount" data-active={active}>
      <LazySection
        area="experiments"
        title="The Experiments workspace could not be loaded"
        load={loadExperiments}
      />
    </div>
  )
}
