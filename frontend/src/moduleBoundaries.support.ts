/**
 * A1 — the import graph of the frontend, read with the TypeScript compiler.
 *
 * Test-only: no product module imports this file (the checker says so itself),
 * and it is not part of any bundle. `scan(root)` reads every `.ts` / `.tsx`
 * under a source root — the real `src`, a temporary copy with one planted
 * import, a virtual tree of three files — and the same `check` judges all of
 * them, so a negative test fails through the checker the real test passes.
 *
 * An edge has a KIND:
 *
 * - `static`  — `import x from`, `import 'x'`, `export … from`, `export *`:
 *               loaded with the importing module (the bundler's static graph);
 * - `dynamic` — `import('x')` with a string literal: a chunk boundary;
 * - `type`    — `import type`, `export type … from`, and an import whose every
 *               binding is used in type positions only (the compiler erases
 *               it): reported, never part of a runtime cycle.
 *
 * `@/` and relative specifiers are resolved like the bundler does (the file,
 * `.ts`, `.tsx`, `index.ts`, `index.tsx`); a name imported from a module that
 * only re-exports it (`export { a } from`, `export *`) is followed to the
 * module that defines it, so a barrel cannot hide where an import lands. A
 * specifier that cannot be placed, and an `import()` whose argument is not a
 * string literal, are diagnostics — never a silently missing edge. Packages
 * and static assets are kept apart from source modules.
 */
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve, sep } from 'node:path'
import ts from 'typescript'

export type EdgeKind = 'static' | 'dynamic' | 'type'

export interface Edge {
  from: string
  /** a source file (root-relative, `/`-separated), `pkg:<name>` or `asset:<path>` */
  to: string
  kind: EdgeKind
  /** imported names (`default`, `*` for a namespace or `export *`, `` for a side effect) */
  symbols: string[]
  line: number
  /** the re-exporting modules a name came through */
  via: string[]
}

export interface Unresolved {
  from: string
  line: number
  specifier: string
  why: string
}

export interface Graph {
  root: string
  /** product source files */
  files: string[]
  /** tests, fixtures and checker helpers: outside the product graph */
  outside: string[]
  edges: Edge[]
  unresolved: Unresolved[]
}

export const RUNTIME: readonly EdgeKind[] = ['static', 'dynamic']

const posix = (p: string): string => p.split(sep).join('/')

/** tests, fixtures and checker helpers — never imported by the product */
export const isOutside = (file: string): boolean =>
  /\.test\.tsx?$/.test(file) ||
  /\.fixture\.(ts|tsx|json)$/.test(file) ||
  /\.support\.ts$/.test(file)

function sourceFiles(dir: string, root: string): string[] {
  return readdirSync(dir, { withFileTypes: true })
    .sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0))
    .flatMap((entry) =>
      entry.isDirectory()
        ? sourceFiles(join(dir, entry.name), root)
        : /\.tsx?$/.test(entry.name)
          ? [posix(relative(root, join(dir, entry.name)))]
          : [],
    )
}

interface RawImport {
  specifier: string
  kind: EdgeKind
  /** [exported name in the target, local name here] */
  names: [string, string][]
  line: number
  reexport: boolean
}

interface Parsed {
  imports: RawImport[]
  /** names this module defines and exports itself */
  own: Set<string>
  /** exported name → [specifier, name there] */
  reexports: Map<string, [string, string]>
  /** `export * from` specifiers */
  stars: string[]
  dynamicUnresolved: { line: number; text: string }[]
}

const TYPE_ONLY_PARENTS = new Set<ts.SyntaxKind>([
  ts.SyntaxKind.InterfaceDeclaration,
  ts.SyntaxKind.TypeAliasDeclaration,
])

/** Is this identifier a VALUE use of a name (not a type use, not a property name)? */
function isValueUse(node: ts.Identifier): boolean {
  const parent = node.parent
  if (
    (ts.isPropertyAccessExpression(parent) && parent.name === node) ||
    (ts.isPropertyAssignment(parent) && parent.name === node) ||
    (ts.isPropertySignature(parent) && parent.name === node) ||
    (ts.isPropertyDeclaration(parent) && parent.name === node) ||
    (ts.isMethodDeclaration(parent) && parent.name === node) ||
    (ts.isMethodSignature(parent) && parent.name === node) ||
    (ts.isBindingElement(parent) && parent.propertyName === node) ||
    (ts.isJsxAttribute(parent) && parent.name === node) ||
    (ts.isEnumMember(parent) && parent.name === node) ||
    (ts.isQualifiedName(parent) && parent.right === node)
  )
    return false
  for (let at: ts.Node | undefined = parent; at !== undefined; at = at.parent) {
    if (ts.isTypeNode(at) || TYPE_ONLY_PARENTS.has(at.kind)) return false
    if (ts.isHeritageClause(at))
      return at.token === ts.SyntaxKind.ExtendsKeyword && ts.isClassLike(at.parent)
    if (ts.isExportDeclaration(at)) return !at.isTypeOnly
    if (ts.isImportDeclaration(at) || ts.isImportEqualsDeclaration(at)) return false
  }
  return true
}

function parse(file: string, text: string): Parsed {
  const source = ts.createSourceFile(
    file,
    text,
    ts.ScriptTarget.ESNext,
    true,
    file.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS,
  )
  const line = (node: ts.Node) =>
    source.getLineAndCharacterOfPosition(node.getStart(source)).line + 1
  const parsed: Parsed = {
    imports: [],
    own: new Set(),
    reexports: new Map(),
    stars: [],
    dynamicUnresolved: [],
  }
  const valueUsed = new Set<string>()
  const visit = (node: ts.Node): void => {
    if (ts.isIdentifier(node) && isValueUse(node)) valueUsed.add(node.text)
    if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) {
      const argument = node.arguments[0]
      if (argument !== undefined && ts.isStringLiteralLike(argument)) {
        parsed.imports.push({
          specifier: argument.text,
          kind: 'dynamic',
          names: [['*', '*']],
          line: line(node),
          reexport: false,
        })
      } else {
        parsed.dynamicUnresolved.push({
          line: line(node),
          text: node.getText(source).slice(0, 120),
        })
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(source)

  const exported = (node: ts.Node): boolean =>
    (ts.canHaveModifiers(node) ? (ts.getModifiers(node) ?? []) : []).some(
      (m) => m.kind === ts.SyntaxKind.ExportKeyword,
    )
  for (const statement of source.statements) {
    if (ts.isImportDeclaration(statement) && ts.isStringLiteralLike(statement.moduleSpecifier)) {
      const clause = statement.importClause
      const names: [string, string][] = []
      let typed = clause?.isTypeOnly ?? false
      if (clause !== undefined) {
        const locals: [string, string, boolean][] = []
        if (clause.name !== undefined) locals.push(['default', clause.name.text, false])
        const bindings = clause.namedBindings
        if (bindings !== undefined && ts.isNamespaceImport(bindings))
          locals.push(['*', bindings.name.text, false])
        if (bindings !== undefined && ts.isNamedImports(bindings))
          for (const element of bindings.elements)
            locals.push([
              (element.propertyName ?? element.name).text,
              element.name.text,
              element.isTypeOnly,
            ])
        // erased by the compiler: marked `type`, or never used as a value
        const live = locals.filter(([, local, marked]) => !marked && valueUsed.has(local))
        if (!typed && locals.length > 0 && live.length === 0) typed = true
        for (const [name, local] of typed ? locals : live) names.push([name, local])
      } else {
        names.push(['', ''])
      }
      parsed.imports.push({
        specifier: statement.moduleSpecifier.text,
        kind: typed ? 'type' : 'static',
        names,
        line: line(statement),
        reexport: false,
      })
    } else if (ts.isExportDeclaration(statement)) {
      const from = statement.moduleSpecifier
      if (from !== undefined && ts.isStringLiteralLike(from)) {
        const names: [string, string][] = []
        if (statement.exportClause === undefined) {
          parsed.stars.push(from.text)
          names.push(['*', '*'])
        } else if (ts.isNamedExports(statement.exportClause)) {
          for (const element of statement.exportClause.elements) {
            const there = (element.propertyName ?? element.name).text
            names.push([there, element.name.text])
            if (!statement.isTypeOnly && !element.isTypeOnly)
              parsed.reexports.set(element.name.text, [from.text, there])
          }
        } else {
          names.push(['*', statement.exportClause.name.text])
        }
        parsed.imports.push({
          specifier: from.text,
          kind: statement.isTypeOnly ? 'type' : 'static',
          names,
          line: line(statement),
          reexport: true,
        })
      } else if (
        statement.exportClause !== undefined &&
        ts.isNamedExports(statement.exportClause)
      ) {
        for (const element of statement.exportClause.elements) parsed.own.add(element.name.text)
      }
    } else if (exported(statement)) {
      if (ts.isVariableStatement(statement)) {
        for (const declaration of statement.declarationList.declarations)
          if (ts.isIdentifier(declaration.name)) parsed.own.add(declaration.name.text)
      } else if (
        (ts.isFunctionDeclaration(statement) ||
          ts.isClassDeclaration(statement) ||
          ts.isEnumDeclaration(statement)) &&
        statement.name !== undefined
      ) {
        parsed.own.add(statement.name.text)
      }
    }
  }
  return parsed
}

/** The graph of one source root. Deterministic: sorted, root-relative. */
export function scan(root: string): Graph {
  if (!existsSync(root) || !statSync(root).isDirectory())
    throw new Error(`SCAN: no source directory ${root}`)
  const all = sourceFiles(root, root)
  if (all.length === 0) throw new Error(`SCAN: no TypeScript files under ${root}`)
  const known = new Set(all)
  const parsed = new Map<string, Parsed>()
  for (const file of all) parsed.set(file, parse(file, readFileSync(join(root, file), 'utf8')))

  const resolveSpecifier = (from: string, raw: string): string | null => {
    const specifier = raw.replace(/\?.*$/, '') // `?url`, `?raw`: the same file
    const base = specifier.startsWith('@/')
      ? join(root, specifier.slice(2))
      : specifier.startsWith('.')
        ? resolve(join(root, dirname(from)), specifier)
        : null
    if (base === null) {
      const [scope = '', name = ''] = specifier.split('/')
      return `pkg:${specifier.startsWith('@') ? `${scope}/${name}` : scope}`
    }
    const inside = posix(relative(root, base))
    if (inside.startsWith('..')) return null
    for (const candidate of [
      inside,
      `${inside}.ts`,
      `${inside}.tsx`,
      `${inside}/index.ts`,
      `${inside}/index.tsx`,
    ])
      if (known.has(candidate)) return candidate
    if (existsSync(base) && statSync(base).isFile()) return `asset:${inside}`
    return null
  }

  /** the module that defines `name` as seen from `file` (re-exports followed) */
  const provider = (file: string, name: string, seen: Set<string>): [string, string[]] | null => {
    const key = `${file}\n${name}`
    if (seen.has(key)) return null
    seen.add(key)
    const module = parsed.get(file)
    if (module === undefined) return null
    if (module.own.has(name) || name === 'default' || name === '*' || name === '') return [file, []]
    const named = module.reexports.get(name)
    const tryThrough = (specifier: string, there: string): [string, string[]] | null => {
      const target = resolveSpecifier(file, specifier)
      if (target === null || !known.has(target)) return null
      const found = provider(target, there, seen)
      return found === null ? null : [found[0], [file, ...found[1]]]
    }
    if (named !== undefined) return tryThrough(named[0], named[1])
    for (const star of module.stars) {
      const found = tryThrough(star, name)
      if (found !== null) return found
    }
    return null
  }

  const edges: Edge[] = []
  const unresolved: Unresolved[] = []
  for (const file of all) {
    const module = parsed.get(file)
    if (module === undefined) continue
    for (const dynamic of module.dynamicUnresolved)
      unresolved.push({ from: file, line: dynamic.line, specifier: dynamic.text, why: 'dynamic' })
    for (const imported of module.imports) {
      const target = resolveSpecifier(file, imported.specifier)
      if (target === null) {
        unresolved.push({
          from: file,
          line: imported.line,
          specifier: imported.specifier,
          why: 'no such module under the scanned root',
        })
        continue
      }
      const direct: Edge = {
        from: file,
        to: target,
        kind: imported.kind,
        symbols: imported.names.map(([name]) => name).sort(),
        line: imported.line,
        via: [],
      }
      edges.push(direct)
      if (!known.has(target)) continue
      // a name the target only re-exports: also an edge to where it is defined
      const through = new Map<string, { symbols: string[]; via: string[] }>()
      for (const [name] of imported.names) {
        const found = provider(target, name, new Set())
        if (found === null || found[0] === target) continue
        const entry = through.get(found[0]) ?? { symbols: [], via: found[1] }
        entry.symbols.push(name)
        through.set(found[0], entry)
      }
      for (const [definedIn, entry] of through)
        edges.push({
          from: file,
          to: definedIn,
          kind: imported.kind,
          symbols: entry.symbols.sort(),
          line: imported.line,
          via: entry.via,
        })
    }
  }
  const order = (e: Edge) => `${e.from}\n${e.to}\n${e.kind}\n${e.line}\n${e.symbols.join(',')}`
  edges.sort((a, b) => (order(a) < order(b) ? -1 : order(a) > order(b) ? 1 : 0))
  return {
    root,
    files: all.filter((f) => !isOutside(f)),
    outside: all.filter(isOutside),
    edges,
    unresolved,
  }
}

// --------------------------------------------------------------------------- //
// owners
// --------------------------------------------------------------------------- //
export interface OwnerRule {
  owner: string
  role: string
  include: string[]
  exclude?: string[]
  what?: string
}

export interface Exception {
  rule: string
  from: string
  to: string
  kind: EdgeKind
  symbols?: string[]
  reason: string
  since: string
  resolveWhen: string
}

export interface Policy {
  baselineCommit?: string
  owners: OwnerRule[]
  /** role → the roles it may import at runtime, and the rule a forbidden one breaks */
  allowed: Record<string, { rule: string; roles: string[] }>
  /** FE-02: the comparison-only modules (`reserved`: patterns for the ones
   * to come, e.g. experiments) and the one place that mounts them */
  comparison: {
    modules: string[]
    reserved: string[]
    mountedBy: string[]
    mayNotBeImportedBy: string[]
  }
  /** FE-02: what a comparison module may not CALL */
  forbiddenCalls: { pattern: string; why: string }[]
  /** FE-03: the entry and the packages that must stay behind a dynamic import */
  entry: string
  deferredPackages: string[]
  exceptions: Exception[]
  cycles: { members: string[]; reason: string; since: string; resolveWhen: string }[]
}

const pattern = (text: string): RegExp =>
  new RegExp(
    `^${text
      .split('**')
      .map((part) =>
        part
          .split('*')
          .map((p) => p.replace(/[.+?^${}()|[\]\\]/g, '\\$&'))
          .join('[^/]*'),
      )
      .join('.*')}$`,
  )

export function classify(
  graph: Graph,
  policy: Policy,
): { owners: Map<string, string>; problems: string[] } {
  const problems: string[] = []
  const owners = new Map<string, string>()
  const rules = policy.owners.map((o) => ({
    owner: o.owner,
    include: o.include.map(pattern),
    exclude: (o.exclude ?? []).map(pattern),
  }))
  for (const o of policy.owners)
    if (policy.allowed[o.role] === undefined && o.role !== 'assembly')
      problems.push(`POLICY: owner '${o.owner}' has no known role ('${o.role}')`)
  for (const file of graph.files) {
    const claimed = rules
      .filter((r) => r.include.some((p) => p.test(file)) && !r.exclude.some((p) => p.test(file)))
      .map((r) => r.owner)
    if (claimed.length === 0)
      problems.push(`UNCLASSIFIED: ${file} belongs to no owner of the policy`)
    else if (claimed.length > 1)
      problems.push(`AMBIGUOUS: ${file} is claimed by ${claimed.sort().join(' and ')}`)
    else owners.set(file, claimed[0] ?? '')
  }
  return { owners, problems }
}

// --------------------------------------------------------------------------- //
// rules
// --------------------------------------------------------------------------- //
export interface Violation {
  rule: string
  from: string
  to: string
  kind: EdgeKind
  symbols: string[]
  line: number
  detail: string
}

export const violationText = (v: Violation): string =>
  `${v.rule}: ${v.from}:${v.line} → ${v.to}${
    v.symbols.filter((s) => s !== '').length > 0 ? ` (${v.symbols.join(', ')})` : ''
  } [${v.kind}] — ${v.detail}`

export function violations(graph: Graph, policy: Policy): Violation[] {
  const { owners } = classify(graph, policy)
  const roleOf = new Map(policy.owners.map((o) => [o.owner, o.role]))
  const product = new Set(graph.files)
  const outside = new Set(graph.outside)
  const reserved = policy.comparison.reserved.map(pattern)
  const comparison = new Set([
    ...policy.comparison.modules,
    ...graph.files.filter((f) => reserved.some((p) => p.test(f))),
  ])
  const mounts = new Set(policy.comparison.mountedBy)
  const barred = policy.comparison.mayNotBeImportedBy.map(pattern)
  const out: Violation[] = []
  for (const e of graph.edges) {
    if (!product.has(e.from)) continue
    const through = e.via.length > 0 ? `, re-exported through ${e.via.join(' → ')}` : ''
    if (outside.has(e.to)) {
      out.push({
        ...e,
        rule: 'FE-00',
        detail: `the product imports a test, fixture or checker file${through}`,
      })
      continue
    }
    if (e.kind === 'type' || !product.has(e.to)) continue
    // a file without ONE owner is already a problem of its own
    if (!owners.has(e.from) || !owners.has(e.to)) continue
    const fromOwner = owners.get(e.from) ?? ''
    const toOwner = owners.get(e.to) ?? ''
    const fromRole = roleOf.get(fromOwner) ?? ''
    const toRole = roleOf.get(toOwner) ?? ''
    // FE-02: a comparison-only module is imported by its mount and by nothing else
    if (comparison.has(e.to) && !comparison.has(e.from) && !mounts.has(e.from)) {
      const kind = barred.some((p) => p.test(e.from))
        ? 'the baseline 4D, the scene and the exports never read a comparison'
        : 'a comparison-only module is mounted in one place'
      out.push({ ...e, rule: 'FE-02', detail: `${fromOwner} → ${toOwner}: ${kind}${through}` })
      continue
    }
    const allowed = policy.allowed[fromRole]
    if (allowed === undefined || allowed.roles.includes(toRole)) continue
    out.push({
      ...e,
      rule: allowed.rule,
      detail: `${fromOwner} (${fromRole}) → ${toOwner} (${toRole})${through}`,
    })
  }
  return out
}

// --------------------------------------------------------------------------- //
// cycles and reachability
// --------------------------------------------------------------------------- //
function adjacency(graph: Graph, kinds: readonly EdgeKind[]): Map<string, Set<string>> {
  const product = new Set(graph.files)
  const out = new Map<string, Set<string>>(graph.files.map((f) => [f, new Set<string>()]))
  for (const e of graph.edges)
    if (kinds.includes(e.kind) && product.has(e.from) && product.has(e.to))
      out.get(e.from)?.add(e.to)
  return out
}

/** Strongly connected components of more than one module, and self-imports. */
export function cycles(graph: Graph, kinds: readonly EdgeKind[] = RUNTIME): string[][] {
  const next = adjacency(graph, kinds)
  const index = new Map<string, number>()
  const low = new Map<string, number>()
  const onStack = new Set<string>()
  const stack: string[] = []
  const found: string[][] = []
  let counter = 0
  // iterative Tarjan: the graph is a few hundred modules, but no recursion limit
  for (const start of graph.files) {
    if (index.has(start)) continue
    const work: [string, string[], number][] = [[start, [...(next.get(start) ?? [])].sort(), 0]]
    index.set(start, counter)
    low.set(start, counter)
    counter += 1
    stack.push(start)
    onStack.add(start)
    while (work.length > 0) {
      const frame = work[work.length - 1]
      if (frame === undefined) break
      const [node, targets, at] = frame
      if (at < targets.length) {
        frame[2] = at + 1
        const target = targets[at] ?? ''
        if (!index.has(target)) {
          index.set(target, counter)
          low.set(target, counter)
          counter += 1
          stack.push(target)
          onStack.add(target)
          work.push([target, [...(next.get(target) ?? [])].sort(), 0])
        } else if (onStack.has(target)) {
          low.set(node, Math.min(low.get(node) ?? 0, index.get(target) ?? 0))
        }
        continue
      }
      work.pop()
      const parent = work[work.length - 1]
      if (parent !== undefined)
        low.set(parent[0], Math.min(low.get(parent[0]) ?? 0, low.get(node) ?? 0))
      if (low.get(node) === index.get(node)) {
        const component: string[] = []
        for (;;) {
          const member = stack.pop()
          if (member === undefined) break
          onStack.delete(member)
          component.push(member)
          if (member === node) break
        }
        if (component.length > 1 || next.get(node)?.has(node)) found.push(component.sort())
      }
    }
  }
  return found.sort((a, b) => (a.join() < b.join() ? -1 : 1))
}

/** One concrete closed path inside a component (for the failure text). */
export function closedPath(
  graph: Graph,
  members: string[],
  kinds: readonly EdgeKind[] = RUNTIME,
): string[] {
  const inside = new Set(members)
  const next = adjacency(graph, kinds)
  const start = [...members].sort()[0] ?? ''
  const queue: string[][] = [[start]]
  const seen = new Set<string>()
  while (queue.length > 0) {
    const path = queue.shift() ?? []
    const last = path[path.length - 1] ?? ''
    for (const target of [...(next.get(last) ?? [])].sort()) {
      if (!inside.has(target)) continue
      if (target === start) return [...path, start]
      if (!seen.has(target)) {
        seen.add(target)
        queue.push([...path, target])
      }
    }
  }
  return [start, start]
}

/** What the entry loads statically: module → the module that first reached it. */
export function staticReach(
  graph: Graph,
  entry: string,
): { modules: Map<string, string | null>; packages: Map<string, string> } {
  const modules = new Map<string, string | null>([[entry, null]])
  const packages = new Map<string, string>()
  const outgoing = new Map<string, Edge[]>()
  for (const e of graph.edges) {
    if (e.kind !== 'static') continue
    const list = outgoing.get(e.from) ?? []
    list.push(e)
    outgoing.set(e.from, list)
  }
  const queue = [entry]
  while (queue.length > 0) {
    const file = queue.shift() ?? ''
    for (const e of outgoing.get(file) ?? []) {
      if (e.to.startsWith('pkg:')) {
        if (!packages.has(e.to.slice(4))) packages.set(e.to.slice(4), file)
      } else if (!e.to.startsWith('asset:') && !modules.has(e.to)) {
        modules.set(e.to, file)
        queue.push(e.to)
      }
    }
  }
  return { modules, packages }
}

export function pathFromEntry(reach: Map<string, string | null>, file: string): string {
  const chain: string[] = []
  for (let at: string | null = file; at !== null; at = reach.get(at) ?? null) chain.unshift(at)
  return chain.join(' → ')
}

// --------------------------------------------------------------------------- //
// all of it
// --------------------------------------------------------------------------- //
export interface Report {
  graph: Graph
  owners: Map<string, string>
  violations: Violation[]
  problems: string[]
}

const exceptionKey = (x: { rule: string; from: string; to: string; kind: string }): string =>
  `${x.rule} ${x.from} ${x.to} ${x.kind}`

export function check(root: string, policy: Policy): Report {
  const graph = scan(root)
  const { owners, problems } = classify(graph, policy)
  for (const u of graph.unresolved)
    if (!isOutside(u.from))
      problems.push(`UNRESOLVED: ${u.from}:${u.line}: ${u.specifier} (${u.why})`)
  const found = violations(graph, policy)

  // exceptions: rule + from + to + kind, narrowed to symbols where named
  const recorded = new Map<string, Exception>()
  for (const x of policy.exceptions) {
    const key = exceptionKey(x)
    if (recorded.has(key)) problems.push(`EXCEPTION-DUPLICATE: ${key}`)
    recorded.set(key, x)
    for (const end of [x.from, x.to])
      if (!end.startsWith('pkg:') && !graph.files.includes(end) && !graph.outside.includes(end))
        problems.push(`EXCEPTION-NO-SUCH-FILE: ${key} (${end})`)
    for (const needed of ['reason', 'since', 'resolveWhen'] as const)
      if (x[needed].trim() === '') problems.push(`EXCEPTION-INCOMPLETE: ${key} has no ${needed}`)
  }
  const used = new Set<string>()
  for (const v of found) {
    const key = exceptionKey(v)
    const x = recorded.get(key)
    if (x === undefined) {
      problems.push(violationText(v))
      continue
    }
    const extra = x.symbols === undefined ? [] : v.symbols.filter((s) => !x.symbols?.includes(s))
    if (extra.length > 0) {
      problems.push(`${violationText(v)} — the exception covers ${JSON.stringify(x.symbols)} only`)
      continue
    }
    used.add(key)
  }
  for (const key of [...recorded.keys()].sort())
    if (!used.has(key))
      problems.push(`EXCEPTION-STALE: ${key} matches no import any more — remove it`)

  // cycles: exactly the recorded ones
  const now = cycles(graph).map((c) => c.join(' '))
  const then = new Map(policy.cycles.map((c) => [[...c.members].sort().join(' '), c]))
  for (const members of now)
    if (!then.has(members)) {
      const list = members.split(' ')
      const grew = [...then.keys()].some((k) => k.split(' ').some((m) => list.includes(m)))
      problems.push(
        `${grew ? 'CYCLE-GREW' : 'CYCLE-NEW'}: ${list.length} modules, e.g. ${closedPath(graph, list).join(' → ')}`,
      )
    }
  for (const members of then.keys())
    if (!now.includes(members))
      problems.push(
        `CYCLE-GONE: the recorded cycle of ${members.split(' ').join(', ')} no longer exists — remove it`,
      )

  // FE-03: what the entry loads statically
  if (!graph.files.includes(policy.entry)) {
    problems.push(`POLICY: the entry ${policy.entry} does not exist`)
  } else {
    const reach = staticReach(graph, policy.entry)
    for (const name of policy.deferredPackages) {
      const importer = reach.packages.get(name)
      if (importer !== undefined)
        problems.push(
          `FE-03: ${name} is loaded with the entry: ${pathFromEntry(reach.modules, importer)} → pkg:${name}`,
        )
    }
  }

  // FE-02: what a comparison-only module may not call
  for (const file of policy.comparison.modules)
    if (!graph.files.includes(file))
      problems.push(`POLICY: comparison module ${file} does not exist`)
  const reservedFiles = policy.comparison.reserved.map(pattern)
  for (const file of graph.files) {
    if (!policy.comparison.modules.includes(file) && !reservedFiles.some((p) => p.test(file)))
      continue
    const lines = readFileSync(join(root, file), 'utf8').split('\n')
    for (const call of policy.forbiddenCalls) {
      const expression = new RegExp(call.pattern)
      lines.forEach((text, index) => {
        if (!/^\s*(\/\/|\*|\/\*)/.test(text) && expression.test(text))
          problems.push(
            `FE-02: ${file}:${index + 1} calls ${text.trim().slice(0, 80)} — ${call.why}`,
          )
      })
    }
  }
  for (const file of policy.comparison.mountedBy)
    if (!graph.files.includes(file))
      problems.push(`POLICY: comparison mount ${file} does not exist`)
  return { graph, owners, violations: found, problems }
}

export function summary(report: Report): Record<string, number> {
  const g = report.graph
  const product = new Set(g.files)
  const internal = g.edges.filter((e) => product.has(e.from) && product.has(e.to))
  const pairs = new Map<string, Set<EdgeKind>>()
  for (const e of internal) {
    const key = `${e.from}\n${e.to}`
    pairs.set(key, (pairs.get(key) ?? new Set<EdgeKind>()).add(e.kind))
  }
  const count = (test: (k: Set<EdgeKind>) => boolean) => [...pairs.values()].filter(test).length
  return {
    files: g.files.length,
    outside: g.outside.length,
    owners: new Set(report.owners.values()).size,
    internalEdges: pairs.size,
    staticEdges: count((k) => k.has('static')),
    dynamicOnlyEdges: count((k) => k.has('dynamic') && !k.has('static')),
    typeOnlyEdges: count((k) => k.size === 1 && k.has('type')),
    packages: new Set(
      g.edges.filter((e) => product.has(e.from) && e.to.startsWith('pkg:')).map((e) => e.to),
    ).size,
    unresolved: g.unresolved.filter((u) => !isOutside(u.from)).length,
    runtimeCycles: cycles(g).length,
    violations: report.violations.length,
    problems: report.problems.length,
  }
}

/** Sorted, root-relative, free of time stamps: two runs are the same text. */
export function evidence(report: Report): Record<string, unknown> {
  const g = report.graph
  return {
    summary: summary(report),
    files: g.files.map((file) => ({ file, owner: report.owners.get(file) ?? null })),
    outside: g.outside,
    edges: g.edges.filter((e) => !isOutside(e.from)),
    unresolved: g.unresolved.filter((u) => !isOutside(u.from)),
    cycles: cycles(g).map((members) => ({ members, path: closedPath(g, members) })),
    violations: report.violations.map(violationText),
    problems: report.problems,
  }
}
