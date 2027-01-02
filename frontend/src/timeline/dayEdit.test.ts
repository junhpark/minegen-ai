import { describe, expect, it } from 'vitest'
import { beginDayEdit, dayOfEdit, typeDayEdit, type DayEdit } from './dayEdit'

/** the field as `TimelineControl` drives it: one edit, ended by the first event */
function field(day: number) {
  let edit: DayEdit | null = null
  const written: number[] = []
  const end = (how: 'CONFIRM' | 'CANCEL') => {
    const typed = dayOfEdit(edit, how)
    edit = null
    if (typed !== null) written.push(typed)
  }
  return {
    written,
    focus: () => {
      edit = beginDayEdit(day.toFixed(1))
    },
    type: (text: string) => {
      edit = typeDayEdit(text)
    },
    blur: () => end('CONFIRM'),
    enter: () => {
      end('CONFIRM')
      end('CONFIRM') // the blur the key press causes
    },
    escape: () => {
      end('CANCEL')
      end('CONFIRM') // the blur the key press causes
    },
  }
}

describe('dayOfEdit (PR #73 review R1)', () => {
  it('an unedited visit writes nothing — the last day stays the last day', () => {
    // shown as "1095.0"; writing that text back made it a day before the end
    const end = field(1095.037728049466)
    end.focus()
    end.blur()
    expect(end.written).toEqual([])
    expect(dayOfEdit(beginDayEdit('1095.0'), 'CONFIRM')).toBeNull()
    expect(dayOfEdit(beginDayEdit('450.3'), 'CANCEL')).toBeNull()
  })

  it('Escape drops what was typed, and the blur it causes confirms nothing', () => {
    const f = field(450)
    f.focus()
    f.type('650')
    f.escape()
    expect(f.written).toEqual([])
  })

  it('Enter writes the typed day once — the blur it causes adds nothing', () => {
    const f = field(450)
    f.focus()
    f.type('650.75')
    f.enter()
    expect(f.written).toEqual([650.75])
  })

  it('leaving the field writes a typed day, with every decimal that was typed', () => {
    const f = field(0)
    f.focus()
    f.type('450.26')
    f.blur()
    expect(f.written).toEqual([450.26])
    // typed to the very text that was shown: it was typed, so it is written
    const same = field(1095.037728049466)
    same.focus()
    same.type('1095.0')
    same.blur()
    expect(same.written).toEqual([1095])
  })

  it('text that is no day writes nothing, and an edit that is over is over', () => {
    for (const text of ['', 'soon', '-3', '1e3', '12,5.x']) {
      expect(dayOfEdit(typeDayEdit(text), 'CONFIRM')).toBeNull()
    }
    expect(dayOfEdit(null, 'CONFIRM')).toBeNull()
    expect(dayOfEdit(null, 'CANCEL')).toBeNull()
    expect(dayOfEdit(typeDayEdit('29.9'), 'CONFIRM')).toBe(29.9)
    expect(dayOfEdit(typeDayEdit('1,095.5'), 'CONFIRM')).toBe(1095.5)
  })
})
