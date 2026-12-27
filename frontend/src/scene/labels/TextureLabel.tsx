import { useEffect, useState } from 'react'
import { CanvasTexture, LinearFilter, SRGBColorSpace } from 'three'
import { RASTER_BLOCK_EM, RASTER_FONT, rasterizeLabel } from './labelRaster'

export type LabelAnchorX = 'left' | 'center' | 'right'
export type LabelAnchorY = 'top' | 'middle' | 'bottom'

/**
 * Hardening M2 — a label drawn LOCALLY: the text rasterized by the browser
 * into a texture on a plane at the label's place. It stands in while the
 * label font is on its way or cannot be loaded, and it draws every string the
 * label font does not cover (Hangul and anything else the system can draw).
 *
 * It is the same kind of object as the typeset label it stands in for: a
 * plane IN the scene at the same position, with the same anchor, world size
 * (`fontSize` is the em) and colour, depth-tested like any other mesh — never
 * a screen overlay. Nothing here leaves the application: the 2D canvas uses
 * fonts the page already has, and asking for the self-hosted UI face is a
 * same-origin request that may fail without consequence.
 *
 * ONE TEXTURE PER DRAWING. The text is drawn twice when the self-hosted UI
 * face arrives after the label does, and the second drawing has other
 * metrics. A texture cannot follow a canvas that changed its size
 * (`labelRaster.ts`), so every drawing is a new canvas with a new texture, and
 * the replaced texture gives its memory back.
 */
export function TextureLabel({
  children,
  fontSize,
  color,
  anchorX,
  anchorY,
}: {
  children: string
  fontSize: number
  color: string
  anchorX: LabelAnchorX
  anchorY: LabelAnchorY
}) {
  const [texture, setTexture] = useState<CanvasTexture | null>(null)
  useEffect(() => {
    let alive = true
    const paint = () => {
      const drawn = new CanvasTexture(rasterizeLabel(children, color))
      drawn.colorSpace = SRGBColorSpace
      drawn.minFilter = LinearFilter
      drawn.generateMipmaps = false
      setTexture(drawn)
    }
    paint()
    // the self-hosted UI face may not be loaded yet: draw again once it is
    // (same origin; a failure leaves the system face that is already drawn)
    void document.fonts?.load(RASTER_FONT, children).then(
      () => {
        if (alive) paint()
      },
      () => undefined,
    )
    return () => {
      alive = false
    }
  }, [children, color])
  // a replaced texture, and the last one when the label leaves, free their memory
  useEffect(() => () => texture?.dispose(), [texture])
  if (texture === null) return null
  const drawn = texture.image as HTMLCanvasElement
  const height = fontSize * RASTER_BLOCK_EM
  const width = height * (drawn.width / drawn.height)
  const x = anchorX === 'left' ? width / 2 : anchorX === 'right' ? -width / 2 : 0
  const y = anchorY === 'bottom' ? height / 2 : anchorY === 'top' ? -height / 2 : 0
  return (
    <mesh position={[x, y, 0]} userData={{ mineLabel: 'texture' }}>
      <planeGeometry args={[width, height]} />
      <meshBasicMaterial map={texture} transparent depthWrite={false} toneMapped={false} />
    </mesh>
  )
}
