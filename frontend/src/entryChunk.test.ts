import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

/**
 * Hardening PR-10 — what the ENTRY chunk may contain.
 *
 * Measured before the change: the app chunk was 3,159,454 bytes, of which
 * 2,261,100 were the physics engine (Walk only) and 412,033 the charting
 * library (Analysis and the 4D results card only). Both now sit behind a
 * dynamic `import()`. A dynamic import is a chunk boundary only while NOTHING
 * reaches the same module statically, and one convenient `import` in a file
 * the shell already loads silently puts megabytes back. This test walks the
 * static import graph from `main.tsx` the way the bundler does and names the
 * path if that happens.
 */
const SRC = dirname(fileURLToPath(import.meta.url))

/** packages that must stay out of the entry chunk */
const DEFERRED = ['@react-three/rapier', '@dimforge/rapier3d-compat', 'recharts']

/** `import … from 'x'`, `import 'x'`, `export … from 'x'`. `import type` /
 * `export type` are erased by the compiler and `import('x')` is a chunk
 * boundary, so neither is an edge of the static graph. */
const STATIC_IMPORT =
  /^[ \t]*(?:import|export)\s+(type\s+)?(?:[\w$*\s{},]+?\s+from\s+)?['"]([^'"]+)['"]/gm

function staticImports(code: string): string[] {
  const out: string[] = []
  for (const m of code.matchAll(STATIC_IMPORT)) {
    const specifier = m[2]
    if (m[1] === undefined && specifier !== undefined) out.push(specifier)
  }
  return out
}

function packageOf(specifier: string): string {
  const [scope = '', name = ''] = specifier.split('/')
  return specifier.startsWith('@') ? `${scope}/${name}` : scope
}

function resolveModule(from: string, specifier: string): string | null {
  const base = specifier.startsWith('@/')
    ? join(SRC, specifier.slice(2))
    : specifier.startsWith('.')
      ? resolve(dirname(from), specifier)
      : null
  if (base === null) return null
  for (const candidate of [
    base,
    `${base}.ts`,
    `${base}.tsx`,
    join(base, 'index.ts'),
    join(base, 'index.tsx'),
  ]) {
    if (existsSync(candidate) && statSync(candidate).isFile()) return candidate
  }
  throw new Error(`unresolved import '${specifier}' in ${relative(SRC, from)}`)
}

interface Graph {
  /** module → the module that first reached it (the entry maps to null) */
  reachedFrom: Map<string, string | null>
  /** package → the module that first imported it */
  packages: Map<string, string>
}

function staticGraph(entry: string): Graph {
  const reachedFrom = new Map<string, string | null>([[entry, null]])
  const packages = new Map<string, string>()
  const queue = [entry]
  while (queue.length > 0) {
    const file = queue.shift()!
    if (!/\.tsx?$/.test(file)) continue // a stylesheet or an asset: no imports to follow
    for (const specifier of staticImports(readFileSync(file, 'utf8'))) {
      const target = resolveModule(file, specifier)
      if (target === null) {
        const pkg = packageOf(specifier)
        if (!packages.has(pkg)) packages.set(pkg, file)
      } else if (!reachedFrom.has(target)) {
        reachedFrom.set(target, file)
        queue.push(target)
      }
    }
  }
  return { reachedFrom, packages }
}

function pathTo(graph: Graph, file: string): string {
  const chain: string[] = []
  for (let at: string | null = file; at !== null; at = graph.reachedFrom.get(at) ?? null) {
    chain.unshift(relative(SRC, at))
  }
  return chain.join(' → ')
}

function sourceFiles(dir: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory()
      ? sourceFiles(join(dir, e.name))
      : /\.tsx?$/.test(e.name) && !/\.test\.tsx?$/.test(e.name)
        ? [join(dir, e.name)]
        : [],
  )
}

describe('the entry chunk (hardening PR-10)', () => {
  const graph = staticGraph(join(SRC, 'main.tsx'))

  it('the walker follows the real graph: the shell, the canvas and their libraries', () => {
    for (const file of ['App.tsx', 'scene/MineCanvas.tsx', 'components/layout/RightPanel.tsx']) {
      expect(graph.reachedFrom.has(join(SRC, file)), file).toBe(true)
    }
    for (const pkg of ['react', 'three', '@react-three/fiber', 'zustand']) {
      expect(graph.packages.has(pkg), pkg).toBe(true)
    }
    // type-only and dynamic imports are not edges
    expect(staticImports("import type { A } from 'a'\nconst b = () => import('b')\n")).toEqual([])
    expect(
      staticImports("import {\n  type A,\n  c,\n} from 'c'\nexport * from './d'\nimport 'e'\n"),
    ).toEqual(['c', './d', 'e'])
  })

  it('reaches neither the physics engine nor the charting library statically', () => {
    for (const pkg of DEFERRED) {
      const importer = graph.packages.get(pkg)
      expect(
        importer === undefined ? null : `${pkg} via ${pathTo(graph, importer)}`,
        `${pkg} must load with the view that needs it`,
      ).toBeNull()
    }
  })

  it('every module that imports a deferred package is itself outside the entry chunk', () => {
    const importers = sourceFiles(SRC).filter((file) =>
      staticImports(readFileSync(file, 'utf8')).some((s) => DEFERRED.includes(packageOf(s))),
    )
    // the collider / barrier sets, the player, the runtime; the chart panels
    expect(importers.length).toBeGreaterThanOrEqual(8)
    for (const file of importers) {
      expect(
        graph.reachedFrom.has(file) ? pathTo(graph, file) : null,
        relative(SRC, file),
      ).toBeNull()
    }
  })

  it('the three boundaries are dynamic imports of exactly these modules', () => {
    const read = (file: string) => readFileSync(join(SRC, file), 'utf8')
    expect(read('walkthrough/lazyRuntime.ts')).toContain("import('./WalkthroughRuntime')")
    expect(read('components/layout/LeftPanel.tsx')).toContain(
      "import('@/components/layout/AnalysisWorkspace')",
    )
    expect(read('components/layout/RightPanel.tsx')).toContain(
      "import('@/components/timeline/FourDResults')",
    )
    // the canvas mounts the runtime through the boundary, never directly
    expect(read('scene/MineCanvas.tsx')).toContain("from '@/walkthrough/lazyRuntime'")
    expect(read('scene/MineCanvas.tsx')).not.toContain("from '@/walkthrough/WalkthroughRuntime'")
  })
})
