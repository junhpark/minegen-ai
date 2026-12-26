/** canvas pixels per em of the drawn text */
export const RASTER_EM_PX = 64
/** the text block is taller than the em: ascender + descender of a sans face */
export const RASTER_BLOCK_EM = 1.3
const PAD_PX = 6

/** the application's own UI families (self-hosted, same origin) and then the
 * system's — never a network font from another host */
export const RASTER_FONT = `500 ${RASTER_EM_PX}px "IBM Plex Sans", "IBM Plex Sans KR", system-ui, sans-serif`

/**
 * Hardening M2 — the text of a stand-in label, drawn by the browser into a
 * NEW canvas of exactly its size.
 *
 * A canvas is created, sized ONCE and drawn; it is never sized again. The 3D
 * renderer allocates a texture's storage at its first upload and cannot
 * change it afterwards: re-sizing a canvas whose texture was already drawn is
 * refused by the GPU (`GL_INVALID_VALUE`) and the plane stays empty — a label
 * that is counted and shows nothing. That happens exactly when the text is
 * drawn again with other metrics, i.e. when the UI face arrives after the
 * first drawing (found in the browser before this was committed). So a second
 * drawing is a second canvas, and the caller gives it a texture of its own.
 */
export function rasterizeLabel(
  text: string,
  color: string,
  createCanvas: () => HTMLCanvasElement = () => document.createElement('canvas'),
): HTMLCanvasElement {
  const canvas = createCanvas()
  const ctx = canvas.getContext('2d')
  if (!ctx) return canvas
  ctx.font = RASTER_FONT
  canvas.width = Math.max(2, Math.ceil(ctx.measureText(text).width) + 2 * PAD_PX)
  canvas.height = Math.ceil(RASTER_EM_PX * RASTER_BLOCK_EM)
  // sizing a canvas resets its state
  ctx.font = RASTER_FONT
  ctx.textBaseline = 'alphabetic'
  ctx.fillStyle = color
  ctx.fillText(text, PAD_PX, Math.round(RASTER_EM_PX * 0.98))
  return canvas
}
