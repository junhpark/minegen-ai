/**
 * Hardening M2 — the stand-in label's drawing.
 *
 * The defect this pins was found in a real browser, in a page that mounts
 * nothing but labels: the stand-in re-sized the canvas of a texture that had
 * already been uploaded (the text is drawn again when the UI face arrives),
 * the GPU refused the upload (`GL_INVALID_VALUE`) and every label was an empty
 * plane — still counted as a stand-in. A count cannot see that, and the
 * application's own flows drew correctly with either version, so no browser
 * test of the application tells them apart. The rule is pinned here, where it
 * is decided: a canvas is sized once, a second drawing is a second canvas,
 * and each drawing has a texture of its own.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import { RASTER_BLOCK_EM, RASTER_EM_PX, RASTER_FONT, rasterizeLabel } from './labelRaster'

/** a canvas that records what is done to it; `advance` is the width of one character */
function fakeCanvas(advance: number, context = true) {
  const log: string[] = []
  let width = 300
  let height = 150
  const ctx = {
    font: '',
    textBaseline: '',
    fillStyle: '',
    measureText: (text: string) => ({ width: text.length * advance }),
    fillText: (text: string, x: number, y: number) =>
      log.push(`fillText ${text} @${x},${y} ${ctx.fillStyle} ${ctx.font}`),
  }
  const canvas = {
    get width() {
      return width
    },
    set width(value: number) {
      log.push(`width=${value}`)
      width = value
    },
    get height() {
      return height
    },
    set height(value: number) {
      log.push(`height=${value}`)
      height = value
    },
    getContext: () => (context ? ctx : null),
  }
  return { canvas: canvas as unknown as HTMLCanvasElement, log }
}

describe('the stand-in label is drawn into a canvas that is sized once (M2)', () => {
  it('sizes the canvas to the text, once, and then draws the text in its colour', () => {
    const made = fakeCanvas(30)
    const canvas = rasterizeLabel('L03 entry', '#f0b84a', () => made.canvas)
    expect(canvas).toBe(made.canvas)
    expect(made.log).toEqual([
      `width=${9 * 30 + 12}`,
      `height=${Math.ceil(RASTER_EM_PX * RASTER_BLOCK_EM)}`,
      `fillText L03 entry @6,${Math.round(RASTER_EM_PX * 0.98)} #f0b84a ${RASTER_FONT}`,
    ])
  })

  it('a second drawing is a second canvas — the first is never touched again', () => {
    // the same text before and after the UI face arrived: other metrics
    const first = fakeCanvas(30)
    const second = fakeCanvas(34)
    const queue = [first, second]
    const next = () => (queue.shift() ?? fakeCanvas(1)).canvas
    const a = rasterizeLabel('수갱 1', '#e4dfd3', next)
    const sizedOnce = [...first.log]
    const b = rasterizeLabel('수갱 1', '#e4dfd3', next)
    expect(b).not.toBe(a)
    expect(b.width).not.toBe(a.width)
    expect(first.log).toEqual(sizedOnce)
    for (const made of [first, second]) {
      expect(made.log.filter((line) => line.startsWith('width='))).toHaveLength(1)
      expect(made.log.filter((line) => line.startsWith('height='))).toHaveLength(1)
    }
  })

  it('without a 2D context there is still a canvas, and nothing throws', () => {
    const made = fakeCanvas(30, false)
    expect(rasterizeLabel('E', '#fff', () => made.canvas)).toBe(made.canvas)
    expect(made.log).toEqual([])
  })

  it('asks for the self-hosted UI families and the system — no other host', () => {
    expect(RASTER_FONT).toContain('"IBM Plex Sans", "IBM Plex Sans KR", system-ui')
    expect(RASTER_FONT).not.toMatch(/url\(|https?:/)
  })

  it('every drawing gets a texture of its own, and a replaced texture is disposed', () => {
    const label = readFileSync(join(__dirname, 'TextureLabel.tsx'), 'utf8')
    // one new texture per drawing, created FROM the new canvas
    expect(label).toContain('new CanvasTexture(rasterizeLabel(children, color))')
    expect(label.match(/new CanvasTexture\(/g)).toHaveLength(1)
    // no texture is kept across drawings and marked for another upload
    expect(label).not.toContain('needsUpdate')
    expect(label).not.toContain('useMemo')
    expect(label).not.toMatch(/\.width\s*=|\.height\s*=/)
    expect(label).toContain('useEffect(() => () => texture?.dispose(), [texture])')
  })
})
