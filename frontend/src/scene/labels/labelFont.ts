import { create } from 'zustand'
import labelFontUrl from 'dejavu-fonts-ttf/ttf/DejaVuSans.ttf?url'

/**
 * Hardening M2 — the ONE font of the 3D labels, served by the application.
 *
 * DejaVu Sans 2.37 (`dejavu-fonts-ttf`, the unmodified upstream TTF; Bitstream
 * Vera / DejaVu licence — redistribution permitted, notice shipped in
 * `licenses/fonts-NOTICE.txt`). Vite emits the file as a hashed asset of the
 * build and this module holds its same-origin URL: the label text is typeset
 * from it with no request to any other host.
 *
 * Why a font has to be NAMED. Without one, the text renderer (troika, behind
 * drei's `Text`) asks a public CDN which fonts cover the string — before it
 * renders anything, and again for every character a named font lacks. In a
 * closed network that request never answers, the canvas suspends on it, and
 * a suspended canvas suspends the DOM tree above it: the whole application
 * stopped responding (measured, `docs/hardening-plan.md` §21).
 */
export const LABEL_FONT_URL: string = labelFontUrl

/**
 * Where a text is allowed to look for a fallback font: nowhere outside the
 * application. `MineLabel3D` never hands the text renderer a character the
 * label font lacks (`labelFontCovers`), so this is not requested; it is the
 * second lock — a same-origin dead end instead of the renderer's default CDN.
 */
export const NO_EXTERNAL_FONT_RESOLVER = '/__no-external-font-resolver__/'

/**
 * The code points the label font is RELIED on for, as inclusive ranges. Every
 * one of them has a glyph in the bundled file — `labelFont.test.ts` reads the
 * file's character map and checks each code point — so a string inside these
 * ranges is typeset completely by the label font. Anything else (Hangul, CJK,
 * emoji, a control character) is drawn by the local texture path instead.
 */
export const LABEL_FONT_RANGES: readonly (readonly [number, number])[] = [
  [0x0020, 0x007e], // Basic Latin: letters, digits, the hyphen-minus of a negative elevation
  [0x00a0, 0x00ff], // Latin-1 Supplement: · ° ± × µ ² ³
  [0x0100, 0x017f], // Latin Extended-A
  [0x2010, 0x2027], // dashes, quotation marks, bullet, ellipsis
  [0x2190, 0x21ff], // arrows
  [0x2200, 0x22ff], // mathematical operators: ⊢ (ramp junction), − ≈ ≤ ≥
  [0x2300, 0x2311], // miscellaneous technical: ⌀ (shaft diameter)
  [0x25a0, 0x25ff], // geometric shapes: □ ● ○
]

/** true when the label font alone typesets every character of `text` */
export function labelFontCovers(text: string): boolean {
  for (const ch of text) {
    const code = ch.codePointAt(0) ?? 0
    if (!LABEL_FONT_RANGES.some(([lo, hi]) => lo <= code && code <= hi)) return false
  }
  return true
}

/** set by the first label the label font actually typeset: from then on the
 * font is parsed and cached, and a new label needs no stand-in while it syncs */
let proven = false

export function labelFontProven(): boolean {
  return proven
}

export function markLabelFontProven(): void {
  proven = true
}

/** how a mounted label is drawn right now */
export type LabelForm = 'typeset' | 'standIn'

/**
 * How many labels of the scene are drawn in each form — the observable state
 * of the label font. `MineCanvas` writes it on the viewport element
 * (`data-labels-typeset` / `data-labels-standin`), so that "the font file was
 * refused and the labels are still there" is a fact a browser test can read
 * instead of a judgement on pixels. Presentation state only.
 */
export const useLabelForms = create<Record<LabelForm, number>>(() => ({ typeset: 0, standIn: 0 }))

/** a label entered (+1) or left (-1) a form */
export function countLabelForm(form: LabelForm, delta: 1 | -1): void {
  useLabelForms.setState((s) => ({ ...s, [form]: s[form] + delta }))
}
