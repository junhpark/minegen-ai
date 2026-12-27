/**
 * Hardening PR-10 (R0 review B2) — what the shell says and offers when a
 * lazily loaded part of it could not be loaded: the Analysis workspace, the
 * 4D results card, the charting chunk the two share, the Walk runtime.
 *
 * Two recoveries, both explicit user actions:
 *  - RETRY asks the browser for the module again. It works when the request
 *    failed in transit (a dropped connection).
 *  - RELOAD is the manual way out when a retry cannot work: a browser that
 *    remembers the failed module for the life of the page, or a deployment
 *    that replaced the files this page was built against. It is never
 *    automatic — a reload restarts the application, so the choice (and what
 *    it costs: the open mine has to be reopened, unsaved form edits are
 *    gone) stays with the user.
 */
export const PART_FAILED_TEXT =
  'A part of the application could not be downloaded — the connection dropped, or the application was updated while this page was open. Everything else keeps working.'

export const RELOAD_HINT_TEXT =
  'If Retry keeps failing, reload the page. Reloading restarts the application: generated mines stay stored (File › Open…), unsaved form edits are lost.'

/** the boundary of a lazy section also keeps an exception thrown while the
 * section RENDERS in the section — that is not a download, and is not called one */
export const PART_STOPPED_TEXT =
  'This part of the application stopped with an error while it was being shown. Everything else keeps working.'

export const RETRY_FAILED_TEXT = 'Retry failed again.'

/** a dynamic import that was refused (as opposed to a module that loaded and
 * then threw while rendering) */
export class ChunkLoadError extends Error {
  constructor(cause: unknown) {
    super(failureDetail(cause) ?? 'The module could not be loaded', { cause })
    this.name = 'ChunkLoadError'
  }
}

/** the reason as the browser reported it — shown, never hidden */
export function failureDetail(error: unknown): string | null {
  if (error instanceof Error) return error.message || error.name
  if (typeof error === 'string') return error
  return null
}

/** the manual way out: only ever called from a click */
export function reloadPage(): void {
  window.location.reload()
}
