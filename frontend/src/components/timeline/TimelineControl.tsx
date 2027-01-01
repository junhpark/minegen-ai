import { useEffect, useRef, useState } from 'react'
import { useScenarioStore } from '@/stores/scenarioStore'
import { useTimelineStore } from '@/stores/timelineStore'
import { beginDayEdit, dayOfEdit, typeDayEdit, type DayEdit } from '@/timeline/dayEdit'
import { advancePlayback, PLAYBACK_SPEEDS } from '@/timeline/playback'
import { tr } from '@/i18n/t'

/**
 * Phase 10 timeline control (§20): playback advances `currentDay` at
 * `speed` schedule days per real second via requestAnimationFrame; at
 * endDay it clamps and auto-pauses — or, with Loop on (hardening PR-2 H3
 * §7), restarts at the start day and continues. Restart jumps to the start
 * day. The timelineStore stays the UI state source; the range comes from the
 * backend timeline artifact and the clock never modifies it.
 */
export function TimelineControl() {
  const timeline = useScenarioStore((s) => s.scene?.timeline ?? null)
  const { currentDay, startDay, endDay, playing, speed } = useTimelineStore()
  const setCurrentDay = useTimelineStore((s) => s.setCurrentDay)
  const setRange = useTimelineStore((s) => s.setRange)
  const hydrate = useTimelineStore((s) => s.hydrate)
  const play = useTimelineStore((s) => s.play)
  const pause = useTimelineStore((s) => s.pause)
  const restart = useTimelineStore((s) => s.restart)
  const loop = useTimelineStore((s) => s.loop)
  const setLoop = useTimelineStore((s) => s.setLoop)
  const setSpeed = useTimelineStore((s) => s.setSpeed)

  // hydrate/reset the range from the backend timeline (§20/§25). Acceptance
  // A2: the day belongs to the timeline ARTIFACT — this control mounting
  // again for the same artifact (back from Walk, back from 3D) keeps the day
  const active = timeline?.status === 'SUCCESS'
  useEffect(() => {
    if (active && timeline) {
      hydrate(timeline.sourceRevision, timeline.startDay, timeline.endDay)
    } else {
      pause()
      setRange(0, 0)
    }
  }, [active, timeline, setRange, hydrate, pause])

  const frame = useRef<number | null>(null)
  const last = useRef<number | null>(null)
  useEffect(() => {
    if (!playing) {
      last.current = null
      return
    }
    const tick = (t: number) => {
      const store = useTimelineStore.getState()
      if (last.current !== null) {
        const step = advancePlayback(
          store.currentDay,
          (t - last.current) / 1000,
          store.speed,
          store.startDay,
          store.endDay,
          store.loop,
        )
        store.setCurrentDay(step.currentDay)
        if (!step.playing) {
          store.pause() // clamped at endDay without loop
          last.current = null
          return
        }
      }
      last.current = t
      frame.current = requestAnimationFrame(tick)
    }
    frame.current = requestAnimationFrame(tick)
    return () => {
      if (frame.current !== null) cancelAnimationFrame(frame.current)
      last.current = null
    }
  }, [playing])

  if (!active) {
    return (
      <div className="flex h-full items-center px-3 text-[11px] text-mute">
        {tr('Timeline — schedule the mine development to enable 4D playback')}
      </div>
    )
  }

  return (
    <div className="flex h-full items-center gap-2 px-3 text-[11px]">
      <button
        type="button"
        className="plate rounded-sm border border-edge px-2 py-0.5 hover:border-lamp"
        onClick={restart}
        title={tr('Restart at the first day')}
        data-testid="timeline-restart"
      >
        {tr('Restart')}
      </button>
      <button
        type="button"
        className="plate rounded-sm border border-edge px-2 py-0.5 hover:border-lamp"
        onClick={() => (playing ? pause() : play())}
        data-testid="timeline-play"
      >
        {playing ? tr('Pause') : tr('Play')}
      </button>
      <button
        type="button"
        className={`plate rounded-sm border px-2 py-0.5 ${
          loop ? 'border-lamp text-lamp' : 'border-edge text-mute hover:border-lamp'
        }`}
        onClick={() => setLoop(!loop)}
        title={tr('Restart at the start day when the schedule end is reached')}
        aria-pressed={loop}
        data-testid="timeline-loop"
      >
        {tr('Loop')}
      </button>
      {PLAYBACK_SPEEDS.map((sp) => (
        <button
          key={sp}
          type="button"
          className={`plate rounded-sm border px-1.5 py-0.5 ${
            speed === sp ? 'border-lamp text-lamp' : 'border-edge text-mute hover:border-lamp'
          }`}
          onClick={() => setSpeed(sp)}
          data-testid={`timeline-speed-${String(sp)}`}
        >
          {sp}×
        </button>
      ))}
      <input
        type="range"
        data-testid="timeline-day"
        min={startDay}
        max={endDay}
        step={(endDay - startDay) / 2000 || 1}
        value={currentDay}
        onChange={(e) => setCurrentDay(Number(e.target.value))}
        className="min-w-0 flex-1 accent-[#f2c14e]"
      />
      <span className="flex w-36 items-center justify-end gap-1 tabular-nums text-chalk-dim">
        {tr('day')}
        <DayField day={currentDay} onCommit={setCurrentDay} />/ {endDay.toFixed(0)}
      </span>
    </div>
  )
}

/**
 * Acceptance C2 — the day, typed. The slider moves in steps of a two-
 * thousandth of the schedule (16 days on a 90-year schedule), so a day
 * between two of its positions — day 29.9, the day before first production —
 * could only be reached by playing up to it. The field shows the current day
 * while it is not being edited; Enter or leaving it goes to the typed day
 * (the store keeps it inside the schedule), Escape drops the edit, and text
 * that is not a day changes nothing.
 *
 * PR #73 review R1: a day is written only when one was TYPED. The field shows
 * one decimal, so writing its text back — on a visit without typing — moved
 * the day (the last day became a day before the end); and the blur that
 * Escape causes confirmed the text Escape had just dropped. The edit is kept
 * in a ref, where the event that ends it reads it synchronously, and is over
 * with the first such event (`timeline/dayEdit.ts`).
 */
function DayField({ day, onCommit }: { day: number; onCommit: (day: number) => void }) {
  // what is drawn while the field is edited …
  const [draft, setDraft] = useState<string | null>(null)
  // … and the edit itself, for the event that ends it
  const edit = useRef<DayEdit | null>(null)
  const shown = day.toFixed(1)
  const end = (how: 'CONFIRM' | 'CANCEL') => {
    const typed = dayOfEdit(edit.current, how)
    edit.current = null
    setDraft(null)
    if (typed !== null) onCommit(typed)
  }
  return (
    <input
      type="text"
      inputMode="decimal"
      autoComplete="off"
      aria-label={tr('Go to a day of the schedule')}
      title={tr('Type a day and press Enter')}
      data-testid="timeline-day-input"
      className="w-16 rounded-sm border border-rock-700 bg-rock-900 px-1 py-px text-right text-[11px] text-chalk focus:border-lamp focus:outline-none"
      value={draft ?? shown}
      onFocus={(e) => {
        edit.current = beginDayEdit(shown)
        setDraft(shown)
        e.currentTarget.select()
      }}
      onChange={(e) => {
        edit.current = typeDayEdit(e.target.value)
        setDraft(e.target.value)
      }}
      onBlur={() => end('CONFIRM')}
      onKeyDown={(e) => {
        if (e.key === 'Enter') {
          end('CONFIRM')
          e.currentTarget.blur()
        } else if (e.key === 'Escape') {
          end('CANCEL')
          e.currentTarget.blur()
        }
      }}
    />
  )
}
