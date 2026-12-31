/**
 * Phase 24D — the small pieces the experiment workspace is made of, in the
 * existing rock / chalk / lamp system: one button hierarchy, a state badge
 * that says its state in TEXT (never by colour alone), a long identifier
 * that can be copied. (The readouts of backend numbers are `readouts.ts`.)
 */
import { useLayoutEffect, useRef, type ReactNode } from 'react'
import type { RunStatus } from '@/types/experiments'
import { tr } from '@/i18n/t'
import { RUN_STATUS_LABEL } from './model'

type ButtonKind = 'emphasis' | 'plain' | 'danger'

const BUTTON: Record<ButtonKind, string> = {
  // the ONE action that matters most right now
  emphasis:
    'bg-gradient-to-b from-lamp to-lamp-deep/90 text-rock-950 hover:from-chalk hover:to-lamp',
  plain: 'border border-rock-600 text-chalk hover:border-lamp hover:text-lamp',
  danger: 'border border-danger/70 text-danger hover:bg-danger hover:text-rock-950',
}

/** A side drawer. The keyboard is put INTO it when it opens — Escape and Tab
 * work at once, without first walking through the page under it — and Escape
 * closes it. When it goes, the keyboard goes back to what had it when the
 * drawer opened, if that is still on the page (a caller whose opener is gone
 * by then sends it somewhere itself).
 *
 * Both happen WITH the change of the page (a layout effect and its cleanup),
 * never "a moment later": a focus that is returned by a timer arrives after
 * whatever the person did next — and took the keyboard out of a drawer that
 * was opened again at once. */
export function Drawer(p: {
  label: string
  side: 'left' | 'right'
  onClose: () => void
  testId: string
  children: ReactNode
}) {
  const box = useRef<HTMLDivElement | null>(null)
  useLayoutEffect(() => {
    const before = document.activeElement instanceof HTMLElement ? document.activeElement : null
    box.current?.focus()
    return () => {
      if (before !== null && before.isConnected) before.focus()
    }
  }, [])
  return (
    <div
      ref={box}
      role="dialog"
      aria-label={p.label}
      tabIndex={-1}
      className={`fixed inset-y-0 z-30 overflow-y-auto bg-rock-800 p-3 shadow-2xl focus:outline-none ${
        p.side === 'left'
          ? 'left-0 w-[min(300px,92vw)] border-r border-rock-600'
          : 'right-0 w-[min(320px,92vw)] border-l border-rock-600'
      }`}
      data-testid={p.testId}
      onKeyDown={(event) => {
        if (event.key === 'Escape') p.onClose()
      }}
    >
      {p.children}
    </div>
  )
}

export function Button(p: {
  kind?: ButtonKind
  onClick: () => void
  disabled?: boolean
  title?: string | undefined
  testId?: string
  pressed?: boolean
  children: ReactNode
}) {
  const kind = p.kind ?? 'plain'
  return (
    <button
      type="button"
      onClick={p.onClick}
      disabled={p.disabled ?? false}
      title={p.title}
      data-testid={p.testId}
      data-emphasis={kind}
      aria-pressed={p.pressed}
      // a pressed toggle is drawn AS pressed: its own border and text, never the
      // plain ones beside them (two colours for one property leave it to the
      // order of the stylesheet which of them is seen)
      className={`plate rounded-md px-2.5 py-1 text-[12px] transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${
        p.pressed === true && kind === 'plain' ? 'border border-lamp text-lamp' : BUTTON[kind]
      }`}
    >
      {p.children}
    </button>
  )
}

const STATUS_TONE: Record<RunStatus, string> = {
  QUEUED: 'text-chalk-dim border-rock-600',
  RUNNING: 'text-chalk border-chalk-dim',
  SUCCEEDED: 'text-lamp border-lamp/60',
  PARTIAL: 'text-warn border-warn/60',
  FAILED: 'text-danger border-danger/60',
  CANCELLED: 'text-mute border-rock-600',
}

/** a run's state, in words */
export function RunStatusBadge({ status }: { status: RunStatus }) {
  return (
    <span
      className={`plate inline-flex items-center rounded border px-1.5 py-0.5 text-[10.5px] ${STATUS_TONE[status]}`}
      data-testid="experiment-run-status"
      data-status={status}
    >
      {tr(RUN_STATUS_LABEL[status])}
    </span>
  )
}

export function Tag({
  children,
  tone = 'plain',
}: {
  children: ReactNode
  tone?: 'plain' | 'lamp' | 'warn'
}) {
  const colour =
    tone === 'lamp'
      ? 'border-lamp/70 text-lamp'
      : tone === 'warn'
        ? 'border-warn/70 text-warn'
        : 'border-rock-600 text-chalk-dim'
  return (
    <span className={`plate inline-flex rounded border px-1.5 py-0.5 text-[10px] ${colour}`}>
      {children}
    </span>
  )
}

/** what a reader has to know before trusting the numbers beside it */
export function Notice({
  tone,
  children,
  testId,
}: {
  tone: 'info' | 'warn' | 'danger'
  children: ReactNode
  testId?: string
}) {
  const colour =
    tone === 'danger'
      ? 'border-danger/70 text-danger'
      : tone === 'warn'
        ? 'border-warn/70 text-warn'
        : 'border-ore/70 text-chalk-dim'
  return (
    <p
      role={tone === 'info' ? 'note' : 'alert'}
      data-testid={testId}
      className={`border-l-2 bg-rock-900/60 px-3 py-2 text-[11.5px] leading-snug ${colour}`}
    >
      {children}
    </p>
  )
}

/** a long identifier: shown whole (it wraps), and copied whole */
export function Identifier({ value, label }: { value: string; label: string }) {
  return (
    <span className="inline-flex max-w-full items-start gap-1.5">
      <code
        className="readout break-all text-[11px] text-chalk"
        data-testid="experiment-identifier"
      >
        {value}
      </code>
      <button
        type="button"
        className="plate shrink-0 rounded border border-rock-600 px-1 text-[10px] text-chalk-dim hover:border-lamp hover:text-lamp"
        aria-label={`${tr('Copy')} ${tr(label)}`}
        onClick={() => {
          void navigator.clipboard.writeText(value)
        }}
      >
        {tr('Copy')}
      </button>
    </span>
  )
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="plate text-[10px] text-mute">{tr(label)}</dt>
      <dd className="mt-0.5 min-w-0 text-[12px] text-chalk [overflow-wrap:anywhere]">{children}</dd>
    </div>
  )
}
