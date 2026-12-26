/**
 * Hardening M2 — the 3D label font and the boundary around it.
 *
 * The coverage the labels rely on is checked against the FILE that ships:
 * the test reads the TrueType character map of the bundled DejaVuSans.ttf.
 * What a real browser requests, and what happens when the file is held,
 * refused or corrupt, is observed in the browser e2e (`test_shell_e2e.py`).
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it, vi } from 'vitest'
import { LABEL_FONT_RANGES, labelFontCovers, NO_EXTERNAL_FONT_RESOLVER } from './labelFont'

const FRONTEND = join(__dirname, '..', '..', '..')
const SRC = join(FRONTEND, 'src')
const FONT = join(FRONTEND, 'node_modules', 'dejavu-fonts-ttf', 'ttf', 'DejaVuSans.ttf')
/** the scene files that write 3D text — all of it through `MineLabel3D` */
const LABELLED_LAYERS = [
  'MineScene',
  'AccessTargetsLayer',
  'RawDeclineLayer',
  'SmoothedDeclineLayer',
  'LevelAccessLayer',
  'LayoutSelectedLayer',
  'ShaftLayer',
]

/** the code points with a glyph, from the font's `cmap` table (formats 4 and 12) */
function characterMap(file: Buffer): Set<number> {
  const tables = new Map<string, number>()
  const count = file.readUInt16BE(4)
  for (let i = 0; i < count; i++) {
    const at = 12 + i * 16
    tables.set(file.toString('latin1', at, at + 4), file.readUInt32BE(at + 8))
  }
  const cmap = tables.get('cmap')
  if (cmap === undefined) throw new Error('no cmap table')
  const covered = new Set<number>()
  const subtables = file.readUInt16BE(cmap + 2)
  for (let i = 0; i < subtables; i++) {
    const sub = cmap + file.readUInt32BE(cmap + 4 + i * 8 + 4)
    const format = file.readUInt16BE(sub)
    if (format === 4) {
      const segments = file.readUInt16BE(sub + 6) / 2
      const ends = sub + 14
      const starts = ends + segments * 2 + 2
      const deltas = starts + segments * 2
      const offsets = deltas + segments * 2
      for (let s = 0; s < segments; s++) {
        const end = file.readUInt16BE(ends + s * 2)
        const start = file.readUInt16BE(starts + s * 2)
        const delta = file.readInt16BE(deltas + s * 2)
        const offset = file.readUInt16BE(offsets + s * 2)
        for (let code = start; code <= end && code !== 0xffff; code++) {
          const glyph =
            offset === 0
              ? (code + delta) & 0xffff
              : file.readUInt16BE(offsets + s * 2 + offset + (code - start) * 2)
          if (glyph !== 0) covered.add(code)
        }
      }
    } else if (format === 12) {
      const groups = file.readUInt32BE(sub + 12)
      for (let g = 0; g < groups; g++) {
        const at = sub + 16 + g * 12
        for (let code = file.readUInt32BE(at); code <= file.readUInt32BE(at + 4); code++) {
          covered.add(code)
        }
      }
    }
  }
  return covered
}

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return sources(path)
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

describe('the 3D label font (M2)', () => {
  const font = readFileSync(FONT)
  const glyphs = characterMap(font)

  it('is the unmodified DejaVu Sans 2.37 TrueType file', () => {
    expect(font.readUInt32BE(0)).toBe(0x00010000) // TrueType outlines
    expect(font.length).toBe(757_076)
  })

  it('has a glyph for EVERY code point the labels rely on it for', () => {
    const missing: string[] = []
    let checked = 0
    for (const [lo, hi] of LABEL_FONT_RANGES) {
      for (let code = lo; code <= hi; code++) {
        checked += 1
        if (!glyphs.has(code)) missing.push(`U+${code.toString(16).toUpperCase().padStart(4, '0')}`)
      }
    }
    expect(missing).toEqual([])
    expect(checked).toBe(95 + 96 + 128 + 24 + 112 + 256 + 18 + 96)
  })

  it('typesets every label the scene writes: one sample per template of the seven layers', () => {
    for (const label of [
      // MineScene — the axis letters
      'E',
      'N',
      'UP',
      // AccessTargetsLayer — `${id}  ${elevation} m`, the portal
      'L03  -120 m',
      'L12  85 m',
      'PORTAL',
      'PORTAL (auto)',
      // RawDeclineLayer — `${levelId} ${candidateId.slice(-3)} ${length} m`
      'L01 c07 412 m',
      // SmoothedDeclineLayer
      '⊢ L03 turnout',
      'ramp end',
      'L03 raw fallback',
      'L03 smoothed',
      // LevelAccessLayer — `${levelId} entry` / the failure reason
      'L03 entry',
      'L03 no access',
      'L03 NO_FEASIBLE_ACCESS',
      // LayoutSelectedLayer — `${key.replace('RAMP_JUNCTION:', '⊢ ')} (selected)`
      '⊢ L03 (selected)',
      // ShaftLayer — `${shaftId} · ${role} · ⌀${diameter} m` / the failure code
      'SH-01 · production · ⌀6.0 m',
      'SH-01 COLLAR_OUTSIDE_WORLD',
      // a candidate id as the layout catalogue writes it
      'SPIRAL-n1-CW-e+0-g0.120',
    ]) {
      expect(labelFontCovers(label), label).toBe(true)
    }
  })

  it('no layer writes a character the label font lacks into its own label text', () => {
    // the samples above are written by hand; this reads the layers. Every
    // non-ASCII character of their CODE (comments removed) must be typeset by
    // the label font — a new symbol in a template that the font lacks would
    // silently turn that label into its stand-in for good
    const code = (file: string) =>
      readFileSync(join(SRC, 'scene', file), 'utf8')
        .replace(/\/\*[\s\S]*?\*\//g, '')
        .replace(/(^|[^:])\/\/.*$/gm, '$1')
    const uncovered: string[] = []
    const seen = new Set<string>()
    for (const layer of LABELLED_LAYERS) {
      for (const ch of code(`${layer}.tsx`)) {
        if ((ch.codePointAt(0) ?? 0) < 0x80) continue
        seen.add(ch)
        if (!labelFontCovers(ch)) uncovered.push(`${layer}: ${ch}`)
      }
    }
    expect(uncovered).toEqual([])
    // the instrument sees the symbols the templates really use
    expect([...seen].sort()).toEqual(['·', '⊢', '⌀'].sort())
  })

  it('routes what it does not cover to the local stand-in — nothing is left for a fallback font', () => {
    expect(glyphs.has('수'.codePointAt(0) ?? 0)).toBe(false)
    for (const label of [
      '수갱 1',
      '레벨 3 · −120 m',
      '坑道',
      'L03 🚧',
      'two\nlines',
      'tab\there',
    ]) {
      expect(labelFontCovers(label), label).toBe(false)
    }
    expect(labelFontCovers('')).toBe(true)
  })

  it('a fallback font may only be looked for inside the application', () => {
    expect(NO_EXTERNAL_FONT_RESOLVER.startsWith('/')).toBe(true)
    expect(NO_EXTERNAL_FONT_RESOLVER).not.toContain('//')
  })
})

describe('one label boundary and no font from another host (M2)', () => {
  const read = (file: string) => readFileSync(join(FRONTEND, file), 'utf8')

  it('MineLabel3D is the only module that uses a 3D text primitive', () => {
    const users = sources(SRC)
      .filter((file) => {
        const src = readFileSync(file, 'utf8')
        return /\bText\b[^'"]*from '@react-three\/drei'/.test(src) || /troika-three-text/.test(src)
      })
      .map((file) => relative(SRC, file))
    expect(users).toEqual(['scene/labels/MineLabel3D.tsx'])
    const label = read('src/scene/labels/MineLabel3D.tsx')
    // the font is named (so no resolver is asked which font to use) and a
    // fallback may only be looked for on the application's own origin
    expect(label).toContain('font={LABEL_FONT_URL}')
    expect(label).toContain('unicodeFontsURL: NO_EXTERNAL_FONT_RESOLVER')
    // a string the font lacks never reaches the text renderer, and the wait
    // for the font is confined to the label: the text primitive suspends
    // inside a boundary of its own, the stand-in is drawn outside it
    expect(label).toMatch(/\{covered \? \(\s+<Suspense fallback=\{null\}>\s+<Text/)
    expect(label.indexOf('</Suspense>')).toBeLessThan(label.indexOf('<TextureLabel'))
    expect(label.match(/<Suspense/g)).toHaveLength(1)
  })

  it('every scene layer writes its text through it', () => {
    for (const layer of LABELLED_LAYERS) {
      const src = read(`src/scene/${layer}.tsx`)
      expect(src, layer).toContain('<MineLabel3D')
      expect(src, layer).not.toMatch(/<Text\b/)
    }
  })

  it('the page and the source name no other host for a font, a style or a script', () => {
    const html = read('index.html')
    expect(html).not.toMatch(/https?:\/\//)
    expect(html).not.toContain('preconnect')
    const external = sources(SRC)
      .filter((file) =>
        /fonts\.googleapis|fonts\.gstatic|jsdelivr|unpkg\.com|cdnjs/.test(
          readFileSync(file, 'utf8'),
        ),
      )
      .map((file) => relative(SRC, file))
    expect(external).toEqual([])
    expect(read('src/index.css')).not.toMatch(/@import\s+url\(|https?:\/\//)
  })

  it('a Draco GLB would be decoded from this origin or not at all', async () => {
    // the library's default decoder path is a public CDN; the canvas module
    // replaces it before any GLB is requested
    const { useGLTF } = await import('@react-three/drei')
    const set = vi.spyOn(useGLTF, 'setDecoderPath')
    const { NO_EXTERNAL_DRACO_DECODER } = await import('@/scene/sameOriginAssets')
    expect(set).toHaveBeenCalledExactlyOnceWith(NO_EXTERNAL_DRACO_DECODER)
    expect(NO_EXTERNAL_DRACO_DECODER).toMatch(/^\/[^/]/)
    expect(read('src/scene/MineCanvas.tsx')).toContain("import './sameOriginAssets'")
    // every GLB is loaded through that one hook (no loader of the application's own)
    const loaders = sources(SRC)
      .filter((file) => !file.endsWith('.test.ts') && !file.endsWith('.test.tsx'))
      .filter((file) => /new (GLTF|DRACO|KTX2)Loader\(/.test(readFileSync(file, 'utf8')))
      .map((file) => relative(SRC, file))
    expect(loaders).toEqual([])
    set.mockRestore()
  })

  it('the UI families are the self-hosted ones, in the weights the page used', () => {
    const main = read('src/main.tsx')
    for (const css of [
      'barlow-condensed/500',
      'barlow-condensed/600',
      'barlow-condensed/700',
      'ibm-plex-mono/400',
      'ibm-plex-mono/500',
      'ibm-plex-sans/400',
      'ibm-plex-sans/500',
      'ibm-plex-sans/600',
      'ibm-plex-sans-kr/400',
      'ibm-plex-sans-kr/500',
      'ibm-plex-sans-kr/600',
    ]) {
      expect(main).toContain(`import '@fontsource/${css}.css'`)
    }
  })

  it('the licence notice ships with the build and names every font', () => {
    const notice = read('public/licenses/fonts-NOTICE.txt')
    for (const name of [
      'DejaVu Sans 2.37',
      'Bitstream Vera Fonts Copyright',
      'IBM Plex Sans',
      'IBM Plex Mono',
      'IBM Plex Sans KR',
      'Barlow Condensed',
      'SIL OPEN FONT LICENSE Version 1.1',
      'Reserved Font Name "Plex"',
    ]) {
      expect(notice, name).toContain(name)
    }
  })
})
