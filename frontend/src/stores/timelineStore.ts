import { create } from 'zustand'
import type { PlaybackSpeed } from '@/timeline/playback'

/**
 * 4D timeline state (Phase 10 makes this functional).
 * `currentDay` is continuous; object states are evaluated by the backend
 * timeline, never interpolated here from year labels. Hardening PR-2 H3 §7:
 * `loop` restarts playback at the start day when the terminal day is
 * reached; `restart` jumps to the start day. Both are viewing state — no
 * clock ever modifies the MineTimeline artifact.
 *
 * Acceptance A2 — the day cursor belongs to ONE timeline artifact, not to the
 * control that shows it. `hydrate` takes the range of an artifact together
 * with its identity: the same artifact again (the timeline control mounted
 * again on the way back from Walk or from the 3D view) keeps the day, a new
 * artifact starts at its first day. Before, every mount of the control reset
 * the day, so a Walk entered at day D returned to a 4D view of day 0 — the
 * geometry and the figures of another day than the one that was walked.
 */
export interface TimelineState {
  currentDay: number
  startDay: number
  endDay: number
  playing: boolean
  speed: PlaybackSpeed
  loop: boolean

  /** identity of the timeline artifact the range was read from; null when
   * the range was set without one */
  rangeKey: string | null

  setCurrentDay: (day: number) => void
  /** a range without an artifact identity: the day starts at `startDay` */
  setRange: (startDay: number, endDay: number) => void
  /** the range of the timeline artifact `key`: the day is kept when it is the
   * artifact the range already belongs to, and starts at `startDay` otherwise */
  hydrate: (key: string, startDay: number, endDay: number) => void
  play: () => void
  pause: () => void
  restart: () => void
  setLoop: (loop: boolean) => void
  setSpeed: (speed: PlaybackSpeed) => void
  /** Phase 17.1 §1: the day cursor and its range belong to one scenario's
   * timeline artifact and never survive a scenario change. */
  reset: () => void
}

export const useTimelineStore = create<TimelineState>()((set) => ({
  currentDay: 0,
  startDay: 0,
  endDay: 0,
  playing: false,
  speed: 1,
  loop: false,
  rangeKey: null,

  setCurrentDay: (currentDay) =>
    set((s) => ({ currentDay: Math.min(Math.max(currentDay, s.startDay), s.endDay) })),
  setRange: (startDay, endDay) => set({ startDay, endDay, currentDay: startDay, rangeKey: null }),
  hydrate: (key, startDay, endDay) =>
    set((s) =>
      s.rangeKey === key && s.startDay === startDay && s.endDay === endDay
        ? s
        : { startDay, endDay, currentDay: startDay, rangeKey: key },
    ),
  play: () => set({ playing: true }),
  pause: () => set({ playing: false }),
  restart: () => set((s) => ({ currentDay: s.startDay })),
  setLoop: (loop) => set({ loop }),
  setSpeed: (speed) => set({ speed }),
  // `speed` and `loop` are viewing preferences, not scenario-derived state
  reset: () => set({ currentDay: 0, startDay: 0, endDay: 0, playing: false, rangeKey: null }),
}))
