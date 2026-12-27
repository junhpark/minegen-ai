import { Text } from '@react-three/drei'
import { Suspense, useEffect, useState } from 'react'
import {
  countLabelForm,
  LABEL_FONT_URL,
  labelFontCovers,
  labelFontProven,
  markLabelFontProven,
  NO_EXTERNAL_FONT_RESOLVER,
} from './labelFont'
import { TextureLabel, type LabelAnchorX, type LabelAnchorY } from './TextureLabel'

/** did the text renderer produce glyphs for this label? */
function typeset(mesh: unknown): boolean {
  const info = (mesh as { textRenderInfo?: { glyphBounds?: ArrayLike<number> } | null })
    .textRenderInfo
  return (info?.glyphBounds?.length ?? 0) > 0
}

/**
 * Hardening M2 — the ONE 3D text of the scene (axis letters, level and portal
 * labels, ramp, access, selected-candidate and shaft labels). No scene layer
 * imports a text primitive of its own (`labelFont.test.ts`).
 *
 * A label works with nothing but the application and its API:
 *  - it is typeset from the application's own font file (`labelFont.ts`) —
 *    named explicitly, so the text renderer never asks a public CDN which
 *    font to use, and pointed at a same-origin dead end for fallbacks;
 *  - a string with a character that font lacks never reaches the text
 *    renderer: it is drawn by the local texture path (`TextureLabel`), which
 *    is also what shows while the font file is on its way and for as long as
 *    it cannot be loaded or parsed. The label is there at once either way;
 *  - the wait for the font stays INSIDE the label. The text primitive
 *    suspends until its font is loaded and parsed, and never resumes when the
 *    file is refused or unreadable; a suspension that reaches the canvas root
 *    suspends the DOM tree around the canvas too (that is how a blocked font
 *    host froze the whole application). So the typeset form has a `Suspense`
 *    boundary of its own, with the stand-in drawn OUTSIDE it: a font that is
 *    slow, missing or corrupt costs this label its typeset form and nothing
 *    else — not the canvas, and so not the application around it.
 *
 * Position, world size (`fontSize` is the em), anchor, colour, orientation in
 * the layer's frame and depth testing are the ones each layer had.
 */
export function MineLabel3D({
  children,
  position,
  fontSize,
  color,
  anchorX = 'center',
  anchorY = 'middle',
}: {
  children: string
  position: readonly [number, number, number]
  fontSize: number
  color: string
  anchorX?: LabelAnchorX
  anchorY?: LabelAnchorY
}) {
  const covered = labelFontCovers(children)
  // typeset by the label font at least once in THIS label
  const [synced, setSynced] = useState(false)
  const standIn = !covered || (!synced && !labelFontProven())
  // what the viewport reports (`useLabelForms`): typeset once the label font
  // produced this label's glyphs, the stand-in while it is what is on screen
  const form = standIn ? 'standIn' : synced ? 'typeset' : null
  useEffect(() => {
    if (form === null) return undefined
    countLabelForm(form, 1)
    return () => countLabelForm(form, -1)
  }, [form])
  return (
    <group position={[position[0], position[1], position[2]]}>
      {covered ? (
        <Suspense fallback={null}>
          <Text
            font={LABEL_FONT_URL}
            fontSize={fontSize}
            color={color}
            anchorX={anchorX}
            anchorY={anchorY}
            onSync={(mesh: unknown) => {
              if (!typeset(mesh)) return
              markLabelFontProven()
              setSynced(true)
            }}
            {...{ unicodeFontsURL: NO_EXTERNAL_FONT_RESOLVER }}
          >
            {children}
          </Text>
        </Suspense>
      ) : null}
      {standIn ? (
        <TextureLabel fontSize={fontSize} color={color} anchorX={anchorX} anchorY={anchorY}>
          {children}
        </TextureLabel>
      ) : null}
    </group>
  )
}
