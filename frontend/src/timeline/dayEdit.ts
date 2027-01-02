/**
 * PR #73 review R1 — ONE edit of the 4D day field, decided by what was DONE
 * in it (pure).
 *
 * The field shows the day with one decimal. Two things went wrong while an
 * edit was kept as a text only:
 *
 *  - entering the field and leaving it WITHOUT typing wrote the shown text
 *    back as the day: the schedule's last day 1095.0377… became day 1095.0,
 *    a day just before the end, and the cumulative amounts moved with it;
 *  - Escape and the blur it causes are one key press: the blur still saw the
 *    text of the edit that Escape had just dropped, and confirmed it.
 *
 * So an edit carries whether anything was TYPED, and the event that ends it
 * reads it where it is (a ref), not from a state update it cannot see yet.
 * A day is written only when one was typed and confirmed — by Enter or by
 * leaving the field — and the edit is over with the first event that ends
 * it: the blur that follows Enter or Escape finds none.
 */
import { parseDayText } from './dayAxis'

export interface DayEdit {
  /** the text in the field */
  text: string
  /** something was typed since the field was entered */
  edited: boolean
}

/** entering the field: the day as it is shown, nothing typed */
export const beginDayEdit = (shown: string): DayEdit => ({ text: shown, edited: false })

/** typing (or pasting, or clearing) */
export const typeDayEdit = (text: string): DayEdit => ({ text, edited: true })

/**
 * The day the end of an edit writes — `null`: NOTHING is written. That is
 * every end but a confirmed one of an edit in which a day was typed: no edit
 * (it already ended), an unedited visit, Escape, and a text that is no day.
 */
export function dayOfEdit(edit: DayEdit | null, how: 'CONFIRM' | 'CANCEL'): number | null {
  if (edit === null || how === 'CANCEL' || !edit.edited) return null
  return parseDayText(edit.text)
}
