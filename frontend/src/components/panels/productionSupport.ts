/**
 * Acceptance A3 — the production-support verdict as words (pure).
 *
 * Whether a mining method generates production geometry for an orebody type is
 * the backend registry's decision (`mining/methods/support.py`); it reaches
 * the frontend in the scene (`miningMethod.productionSupport`, per method in
 * `availableMethods[]`) and in `GET /mining/production-support` (every
 * combination, plus the orebody type of each preset). Nothing here decides:
 * these functions turn a verdict into the sentences the controls show — what
 * stays available, what is closed and why, and what the user can choose.
 * English source strings with `{placeholders}` (i18n keys); `wordedText`
 * translates a sentence together with its values.
 */
import type { ProductionSupport, ProductionSupportTable } from '@/types/scene'

/** a sentence and the values it is completed with: every value is a list of
 * words that are translated one by one and then joined */
export interface Worded {
  text: string
  vars: Record<string, string[]>
}

/** the sentence in the reader's language (`translate` is `tr`) */
export function wordedText(
  worded: Worded,
  translate: (text: string, vars?: Record<string, string>) => string,
): string {
  const vars: Record<string, string> = {}
  for (const [key, words] of Object.entries(worded.vars)) {
    vars[key] = words.map((w) => translate(w)).join(', ')
  }
  return translate(worded.text, vars)
}

/** an orebody type is named by its own code (`TABULAR`, `WARPED_VEIN`), as
 * everywhere else in the controls — the dictionary has the Korean word */
const noun = (kind: string): string => kind

/** Why production is closed for this method on this orebody, with what stays
 * open; null when it is supported (or when there is no verdict to read). */
export function productionSupportNotice(
  support: ProductionSupport | null | undefined,
): Worded | null {
  if (!support || support.supported) return null
  if (support.code === 'UNSUPPORTED_METHOD') {
    return {
      text: '{method} production is not implemented in this version: no production geometry is generated and nothing is substituted from another method.',
      vars: { method: [support.methodName] },
    }
  }
  return {
    text: 'This orebody ({orebody}) supports the layout and the level design. {method} production geometry can be generated for {supported} orebodies only.',
    vars: {
      orebody: [noun(support.orebodyType)],
      method: [support.methodName],
      supported: support.supportedOrebodyTypes.map(noun),
    },
  }
}

/** The same verdict for the stage that consumes the production (Schedule):
 * null unless the verdict closes that stage. */
export function dependentStageNotice(
  support: ProductionSupport | null | undefined,
  stage: string,
): Worded | null {
  if (!support || support.supported || !support.blockedStages.includes(stage)) return null
  return {
    text: 'The schedule is built from the production plan, and {method} has none for this orebody ({orebody}).',
    vars: { method: [support.methodName], orebody: [noun(support.orebodyType)] },
  }
}

/** What the user can choose instead: the presets whose orebody this method
 * does generate production for. Null when the table is not there yet or the
 * verdict needs no choice. */
export function productionSupportChoice(
  support: ProductionSupport | null | undefined,
  table: ProductionSupportTable | null | undefined,
  presetName: (preset: string) => string,
): Worded | null {
  if (!support || support.supported || support.code !== 'PRODUCTION_UNSUPPORTED_FOR_OREBODY') {
    return null
  }
  if (!table) return null
  const presets = Object.entries(table.presetOrebodyTypes)
    .filter(([, kind]) => support.supportedOrebodyTypes.includes(kind))
    .map(([preset]) => presetName(preset))
  if (presets.length === 0) return null
  return {
    text: 'To plan production, create a mine from a preset with such an orebody: {presets}.',
    vars: { presets },
  }
}

/**
 * What a mine of this ORE BODY TYPE will be able to do, said when a preset is
 * chosen — before a mine or a method exists. Null when every implemented
 * method generates production for it, or while the table is loading.
 */
export function orebodyScopeNotice(
  table: ProductionSupportTable | null | undefined,
  orebodyType: string | null | undefined,
): Worded | null {
  if (!table || !orebodyType) return null
  const rows = table.rows.filter(
    (r) => r.orebodyType === orebodyType && r.code !== 'UNSUPPORTED_METHOD',
  )
  if (rows.length === 0) return null
  const open = rows.filter((r) => r.supported).map((r) => r.methodName)
  if (open.length === rows.length) return null
  if (open.length === 0) {
    const needed = [...new Set(rows.flatMap((r) => r.supportedOrebodyTypes))].map(noun)
    return {
      text: 'An orebody of this type ({orebody}) supports the layout, the level design, the network and the excavation. Production and the schedule are not available for it: every mining method of this version generates production geometry for {supported} orebodies only.',
      vars: { orebody: [noun(orebodyType)], supported: needed },
    }
  }
  return {
    text: 'An orebody of this type ({orebody}) supports the layout, the level design, the network and the excavation. Production and the schedule are available with these mining methods only: {methods}.',
    vars: { orebody: [noun(orebodyType)], methods: open },
  }
}
