"""A1 — the module boundaries of a Python source root, read from the AST alone.

Test-only: nothing under ``src/`` imports this file, and it imports nothing
from ``minegen`` — the product is never executed to find out what it imports.
The same functions check the real tree and any other root (a temporary copy
with one planted violation, a virtual source of three files), so a negative
test fails through the checker the real test passes through.

What it builds, in this order:

1. ``scan(root)`` — every ``*.py`` under ``root/<package>``; per file every
   import with its KIND (``eager``: executed when the module is imported;
   ``lazy``: inside a function; ``type``: under ``if TYPE_CHECKING:``), the
   module it lands on and — for ``from pkg import name`` — the module that
   really provides ``name`` when ``pkg`` only re-exports it. A package
   ``__init__`` that itself imports is a dependency of whoever imports
   anything below it. An import that cannot be placed is a diagnostic, never
   a silently missing edge; an empty root and a file that does not parse are
   errors.
2. ``classify(graph, policy)`` — ONE owner per file from the policy's path
   patterns; a file no pattern claims, or two claim, is a problem.
3. ``violations(graph, policy)`` — the direction rules ``BE-01 … BE-05`` on
   every runtime edge (eager and lazy), re-exports followed.
4. ``cycles(graph, kinds)`` — strongly connected components and
   self-imports; the eager graph must have none, the runtime graph exactly
   the recorded ones, member for member and edge for edge.
5. ``writers(graph, policy)`` — the functions from which a write or a
   deletion of a persisted file can be reached through calls this scan can
   resolve: a name, an alias, a module attribute, ``self.method``, a local
   wrapper, and a method on a receiver whose class is declared — a parameter
   or attribute annotation, an ``Annotated[...]`` alias, a constructor call,
   the return annotation of a called function. Each writer is pinned by
   ``file::function``. A receiver without a declared class (an object taken
   out of a container, a function pointer) is NOT followed and nothing is
   claimed about it: those paths are covered by the no-change tests.

6. ``evaluation_problems(graph, policy)`` — ``EV-01``, the evaluation
   boundary: the modules the policy names as the calculation entry import no
   storage, service, API or application code (type-only imports included),
   and from their functions no such code and no file-system call is reachable
   through resolvable calls. No exception exists for this rule.

``check(root, policy)`` is all of it; ``verify`` raises on any problem. Run
as a script it prints the problems and exits 1, and ``--report`` writes the
sorted evidence (files, owners, edges, cycles, writers) as JSON — to a path
the caller names, never into the source tree.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import networkx as nx  # already a product dependency (rule 69); SCCs only

__all__ = [
    "BoundaryProblems",
    "Edge",
    "Graph",
    "Report",
    "ScanError",
    "check",
    "classify",
    "cycles",
    "evaluation_problems",
    "evaluation_reach",
    "load_policy",
    "scan",
    "verify",
    "violations",
    "writers",
]

EAGER, LAZY, TYPE = "eager", "lazy", "type"
RUNTIME = frozenset({EAGER, LAZY})

#: owner role → the roles its files may import at runtime, and the rule a
#: forbidden target breaks. ``assembly`` (the application entry) may import
#: anything; nothing but ``assembly`` and ``tool`` may import a ``tool``.
ALLOWED: dict[str, tuple[str, frozenset[str]]] = {
    "core": ("BE-01", frozenset({"core"})),
    "domain": ("BE-02", frozenset({"core", "domain"})),
    "exchange": ("BE-04", frozenset({"core", "domain", "exchange", "adapter", "result"})),
    "adapter": ("BE-04", frozenset({"core", "exchange", "adapter", "result"})),
    "result": ("BE-04", frozenset({"core", "exchange", "adapter", "result"})),
    "service": (
        "BE-03",
        frozenset({"core", "domain", "exchange", "adapter", "result", "service"}),
    ),
    "api": (
        "BE-03",
        frozenset(
            {"core", "domain", "exchange", "adapter", "result", "service", "api", "composition"}
        ),
    ),
    "composition": (
        "BE-03",
        frozenset({"core", "domain", "exchange", "adapter", "result", "service", "composition"}),
    ),
    "tool": (
        "BE-03",
        frozenset({"core", "domain", "exchange", "adapter", "result", "service", "tool"}),
    ),
    # 24A onwards: an experiment reaches the engines through the public
    # evaluation entry only (`publicEvaluation` in the policy), an optimizer
    # through the experiments only
    "experiment": ("BE-05", frozenset({"core", "experiment"})),
    "optimization": ("BE-05", frozenset({"core", "experiment", "optimization"})),
}
ROLES = frozenset({*ALLOWED, "assembly"})
RULES: dict[str, str] = {
    "BE-01": "core contracts and numerics import nothing above them",
    "BE-02": "domain code imports core and domain only — no service, API, FastAPI, "
    "application, tool, experiment or optimizer",
    "BE-03": "API → service → domain; a service never imports the API or the application, "
    "and only the application imports a tool",
    "BE-04": "MineExchange, adapters and MineResult keep their side: no service, API or "
    "application, and an adapter no domain internals",
    "BE-05": "an experiment imports the public evaluation entry only, an optimizer the "
    "experiments only",
}
#: not a direction rule and never excepted: see ``evaluation_problems``
EVALUATION_RULE = "EV-01"
#: web-framework packages: an import of one is an import of the API layer
WEB_PACKAGES = frozenset({"fastapi", "starlette", "uvicorn"})
WEB_ROLES = frozenset({"api", "composition", "assembly", "tool"})

#: the ONE module that puts bytes on disk (rule 60; ``test_publication.py``)
PUBLICATION = "core/publication.py"
PUBLISHERS = frozenset({"publish_text", "publish_bytes", "publish_npz"})
#: deletions by spelling — the receiver of ``.unlink()`` is not resolvable
DELETING_METHODS = frozenset({"unlink", "rmdir"})
DELETING_FUNCTIONS = frozenset({"rmtree"})
#: file-system access by spelling, reads included (``EV-01``): a bare call,
#: a method on any receiver, and anything called on these modules
IO_FUNCTIONS = frozenset({"open", "file_revision", *PUBLISHERS, *DELETING_FUNCTIONS})
IO_METHODS = frozenset(
    {
        "read_text",
        "read_bytes",
        "write_text",
        "write_bytes",
        "open",
        "stat",
        "exists",
        "is_file",
        "is_dir",
        "iterdir",
        "glob",
        "rglob",
        "mkdir",
        "touch",
        *DELETING_METHODS,
    }
)
IO_MODULES = frozenset({"os", "shutil", "socket", "subprocess", "tempfile", "urllib", "http"})
#: ``json.load(file)`` reads a file, ``json.loads(text)`` does not
IO_MODULE_CALLS = frozenset(
    {
        ("json", "load"),
        ("json", "dump"),
        ("pickle", "load"),
        ("pickle", "dump"),
        ("np", "load"),
        ("np", "save"),
        ("np", "savez"),
        ("np", "savez_compressed"),
        ("numpy", "load"),
        ("numpy", "save"),
        ("numpy", "savez"),
        ("numpy", "savez_compressed"),
    }
)


class ScanError(Exception):
    """The root could not be scanned at all (missing, empty, not parseable)."""


class BoundaryProblems(AssertionError):  # noqa: N818 - a list of findings, not one error
    def __init__(self, problems: Sequence[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = list(problems)


@dataclass(frozen=True)
class Edge:
    source: str  # package-relative posix path
    target: str  # package-relative posix path, or ``ext:<top-level package>``
    kind: str  # eager | lazy | type
    symbol: str  # the imported name; "" for ``import x``; "*" for a star import
    line: int
    how: str  # import | from | dynamic | package (an ancestor ``__init__``)
    via: tuple[str, ...] = ()  # the re-exporting modules the name came through

    @property
    def internal(self) -> bool:
        return not self.target.startswith("ext:")


@dataclass
class Call:
    name: str
    receiver: str | None  # source text of ``x`` in ``x.name(…)``
    line: int
    #: (file, qualified function) when the callee is resolvable
    target: tuple[str, str] | None = None


@dataclass
class Graph:
    root: Path
    package: str
    files: dict[str, str]  # path → dotted module name
    edges: list[Edge]
    unresolved: list[dict[str, Any]]
    #: path → function qualname → its calls ("<module>" = top-level code)
    calls: dict[str, dict[str, list[Call]]] = field(default_factory=dict)
    stdlib_imports: int = 0

    def runtime_adjacency(self, kinds: Iterable[str] = RUNTIME) -> dict[str, set[str]]:
        wanted = frozenset(kinds)
        adjacency: dict[str, set[str]] = {f: set() for f in self.files}
        for e in self.edges:
            if e.internal and e.kind in wanted:
                adjacency[e.source].add(e.target)
        return adjacency


# --------------------------------------------------------------------------- #
# 1. scan
# --------------------------------------------------------------------------- #
def _module_name(rel: str, package: str) -> str:
    parts = [package, *Path(rel).with_suffix("").parts]
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


class _Imports(ast.NodeVisitor):
    """Every import of one file with its kind, and every call per function."""

    def __init__(self) -> None:
        self.depth = 0
        self.typing = 0
        self.scope: list[str] = []
        self.classes: list[str] = []
        self.found: list[tuple[str, int, str | None, str, str, int, str]] = []
        self.dynamic: list[tuple[int, str]] = []
        self.defined: set[str] = set()
        self.raw_calls: list[tuple[str, str | None, ast.Call]] = []
        #: class → its base expressions; class → attribute → annotation / value
        self.bases: dict[str, list[ast.expr]] = {}
        self.attributes: dict[str, dict[str, ast.expr]] = defaultdict(dict)
        #: function → local name → annotation or assigned value
        self.locals: dict[str, dict[str, ast.expr]] = defaultdict(dict)
        self.returns: dict[str, ast.expr] = {}
        #: module-level ``Name = <expression>`` (type aliases)
        self.aliases: dict[str, ast.expr] = {}

    def _kind(self) -> str:
        return TYPE if self.typing else (LAZY if self.depth else EAGER)

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        self.scope.append(node.name)
        name = ".".join(self.scope)
        self.defined.add(name)
        arguments = node.args
        for arg in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs):
            if arg.annotation is not None:
                self.locals[name][arg.arg] = arg.annotation
        if node.returns is not None:
            self.returns[name] = node.returns
        self.depth += 1
        self.generic_visit(node)
        self.depth -= 1
        self.scope.pop()

    visit_FunctionDef = _function  # noqa: N815 - the NodeVisitor protocol
    visit_AsyncFunctionDef = _function  # noqa: N815

    def _bind(self, target: ast.expr, value: ast.expr) -> None:
        where = ".".join(self.scope) if self.depth else None
        if isinstance(target, ast.Name):
            if where is None and not self.classes:
                self.aliases[target.id] = value
            elif where is None and self.classes:
                self.attributes[self.classes[-1]].setdefault(target.id, value)
            elif where is not None:
                self.locals[where].setdefault(target.id, value)
        elif (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == "self"
            and self.classes
            and where is not None
        ):
            # ``self.x = <parameter>`` takes the parameter's annotation
            source = value
            if isinstance(value, ast.Name) and value.id in self.locals[where]:
                source = self.locals[where][value.id]
            self.attributes[self.classes[-1]].setdefault(target.attr, source)

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            self._bind(target, node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        self._bind(node.target, node.annotation)
        self.generic_visit(node)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self.depth += 1
        self.generic_visit(node)
        self.depth -= 1

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.classes.append(".".join(self.scope))
        self.bases[self.classes[-1]] = list(node.bases)
        self.generic_visit(node)
        self.classes.pop()
        self.scope.pop()

    def visit_If(self, node: ast.If) -> None:
        test = ast.unparse(node.test)
        if test == "TYPE_CHECKING" or test.endswith(".TYPE_CHECKING"):
            self.typing += 1
            for child in node.body:
                self.visit(child)
            self.typing -= 1
            for child in node.orelse:
                self.visit(child)
        else:
            self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            bound = alias.asname or alias.name.split(".")[0]
            self.found.append((alias.name, 0, None, bound, self._kind(), node.lineno, "import"))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            self.found.append(
                (
                    node.module or "",
                    node.level,
                    alias.name,
                    alias.asname or alias.name,
                    self._kind(),
                    node.lineno,
                    "from",
                )
            )

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        text = ast.unparse(func)
        if text in ("importlib.import_module", "import_module", "__import__"):
            first = node.args[0] if node.args else None
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                if first.value.startswith("."):
                    self.dynamic.append((node.lineno, f"relative dynamic import {first.value!r}"))
                else:
                    kind = TYPE if self.typing else (LAZY if self.depth else EAGER)
                    self.found.append((first.value, 0, None, "", kind, node.lineno, "dynamic"))
            else:
                self.dynamic.append((node.lineno, ast.unparse(node)[:120]))
        where = ".".join(self.scope) if self.depth else "<module>"
        owner = self.classes[-1] if self.classes else None
        self.raw_calls.append((where, owner, node))
        self.generic_visit(node)


def scan(root: Path, package: str = "minegen") -> Graph:
    """The import graph of ``root/<package>``. Deterministic: paths are
    relative to the package, everything is sorted, nothing depends on the
    working directory or on the order the file system lists files in."""
    base = Path(root) / package
    if not base.is_dir():
        raise ScanError(f"no package directory {package!r} under {root}")
    paths = sorted(p for p in base.rglob("*.py") if "__pycache__" not in p.parts)
    if not paths:
        raise ScanError(f"no Python files under {base}")
    files = {p.relative_to(base).as_posix(): "" for p in paths}
    for rel in files:
        files[rel] = _module_name(rel, package)
    by_module = {module: rel for rel, module in files.items()}
    packages = {m for m, rel in by_module.items() if rel.endswith("__init__.py")}

    parsed: dict[str, _Imports] = {}
    for rel in files:
        text = (base / rel).read_text(encoding="utf-8")
        try:
            tree = ast.parse(text, filename=rel)
        except SyntaxError as err:
            raise ScanError(f"{rel}:{err.lineno}: does not parse: {err.msg}") from err
        visitor = _Imports()
        visitor.visit(tree)
        parsed[rel] = visitor

    def absolute(rel: str, module: str, level: int) -> str | None:
        if level == 0:
            return module
        current = files[rel]
        anchor = current.split(".") if current in packages else current.split(".")[:-1]
        if level - 1 > len(anchor) - 1:
            return None  # above the package
        anchor = anchor[: len(anchor) - (level - 1)]
        return ".".join([*anchor, *(module.split(".") if module else [])])

    def internal(name: str) -> bool:
        return name == package or name.startswith(package + ".")

    # names a module binds by importing them at runtime: re-export candidates
    bound: dict[str, dict[str, tuple[str, str]]] = defaultdict(dict)
    for rel, visitor in parsed.items():
        for module, level, symbol, local, kind, _line, how in visitor.found:
            if how != "from" or symbol in (None, "*") or kind == TYPE:
                continue
            target = absolute(rel, module, level)
            if target is not None and internal(target):
                bound[files[rel]][local] = (target, symbol or "")

    def provider(target: str, symbol: str) -> tuple[str, tuple[str, ...]]:
        """``from target import symbol`` → (the module that provides it, the
        re-exporting modules passed on the way)."""
        via: list[str] = []
        seen: set[tuple[str, str]] = set()
        while True:
            if f"{target}.{symbol}" in by_module:
                return f"{target}.{symbol}", tuple(via)
            step = bound.get(target, {}).get(symbol)
            if target not in by_module or step is None or (target, symbol) in seen:
                return target, tuple(via)
            seen.add((target, symbol))
            via.append(by_module[target])
            target, symbol = step

    #: ancestors whose ``__init__`` imports something: executed, hence edges
    importing_inits = {
        files[rel]
        for rel, visitor in parsed.items()
        if rel.endswith("__init__.py")
        and any(internal(absolute(rel, m, lv) or "") for m, lv, *_ in visitor.found)
    }

    edges: set[Edge] = set()
    unresolved: list[dict[str, Any]] = []
    stdlib = 0
    stdlib_names = sys.stdlib_module_names

    def ancestors(rel: str, dotted: str, kind: str, line: int) -> None:
        parts = dotted.split(".")
        for i in range(1, len(parts)):
            parent = ".".join(parts[:i])
            # a module inside ``parent`` is imported while ``parent`` is
            # already being imported: that is not a dependency on it
            inside = files[rel] == parent or files[rel].startswith(parent + ".")
            if parent in importing_inits and not inside:
                edges.add(Edge(rel, by_module[parent], kind, "", line, "package"))

    for rel, visitor in parsed.items():
        for line, text in visitor.dynamic:
            unresolved.append({"source": rel, "line": line, "import": text, "why": "dynamic"})
        for module, level, symbol, _local, kind, line, how in visitor.found:
            target = absolute(rel, module, level)
            if target is None:
                unresolved.append(
                    {"source": rel, "line": line, "import": module, "why": "above the package"}
                )
                continue
            if not internal(target):
                top = target.split(".")[0]
                if top in stdlib_names or top == "__future__":
                    stdlib += 1
                else:
                    edges.add(Edge(rel, f"ext:{top}", kind, symbol or "", line, how))
                continue
            via: tuple[str, ...] = ()
            if how == "from" and symbol not in (None, "*"):
                final, via = provider(target, symbol or "")
            else:
                final = target
            if final not in by_module:
                unresolved.append(
                    {
                        "source": rel,
                        "line": line,
                        "import": f"{target}{'.' + symbol if symbol else ''}",
                        "why": "no such module in the scanned root",
                    }
                )
                continue
            ancestors(rel, final, kind, line)
            for facade in via:
                if facade != rel:
                    edges.add(Edge(rel, facade, kind, symbol or "", line, how))
            if by_module[final] != rel:
                edges.add(Edge(rel, by_module[final], kind, symbol or "", line, how, via))
            elif not via:
                # a module importing itself: kept, it is a cycle of one
                edges.add(Edge(rel, rel, kind, symbol or "", line, how))

    graph = Graph(
        root=Path(root),
        package=package,
        files=files,
        edges=sorted(edges, key=lambda e: (e.source, e.target, e.kind, e.symbol, e.line, e.how)),
        unresolved=sorted(unresolved, key=lambda u: (u["source"], u["line"], u["import"])),
        stdlib_imports=stdlib,
    )
    graph.calls = _resolve_calls(graph, parsed, by_module, bound, absolute, provider)
    return graph


def _resolve_calls(
    graph: Graph,
    parsed: Mapping[str, _Imports],
    by_module: Mapping[str, str],
    bound: Mapping[str, Mapping[str, tuple[str, str]]],
    absolute: Any,
    provider: Any,
) -> dict[str, dict[str, list[Call]]]:
    """Who calls whom, as far as the source SAYS it: names, aliases, module
    attributes, ``self.method`` and methods on receivers of a declared class."""
    modules: dict[str, dict[str, str]] = {}  # file → local name → internal file
    symbols: dict[str, dict[str, tuple[str, str]]] = {}  # file → local → (file, name)
    for rel, visitor in parsed.items():
        modules[rel], symbols[rel] = {}, {}
        for module, level, symbol, local, _kind, _line, how in visitor.found:
            target = absolute(rel, module, level)
            if target is None or not (
                target == graph.package or target.startswith(graph.package + ".")
            ):
                continue
            if how == "import":
                if target in by_module and local:
                    modules[rel][local] = by_module[target]
            elif how == "from" and symbol not in (None, "*"):
                if f"{target}.{symbol}" in by_module:
                    modules[rel][local] = by_module[f"{target}.{symbol}"]
                    continue
                at, name = target, symbol
                seen = {(at, name)}
                while at in by_module and name in bound.get(at, {}):
                    step = bound[at][name]
                    if step in seen:
                        break
                    seen.add(step)
                    at, name = step
                    if f"{at}.{name}" in by_module:
                        break
                if f"{at}.{name}" in by_module:
                    modules[rel][local] = by_module[f"{at}.{name}"]
                elif at in by_module:
                    symbols[rel][local] = (by_module[at], name)

    Class = tuple[str, str]  # noqa: N806 - (file, class scope path)

    def named(rel: str, name: str) -> tuple[str, str] | None:
        """A bare name of ``rel`` → the (file, name) it stands for."""
        visitor = parsed[rel]
        if name in visitor.bases or name in visitor.defined or name in visitor.aliases:
            return (rel, name)
        return symbols[rel].get(name)

    def class_of(rel: str, expression: ast.expr | None, depth: int = 0) -> Class | None:
        """The class a type expression names: ``C``, ``module.C``,
        ``Annotated[C, …]``, ``C | None``, ``Optional[C]``, a string, an alias,
        ``C(…)`` or a call of a function that declares what it returns."""
        if expression is None or depth > 6:
            return None
        if isinstance(expression, ast.Constant) and isinstance(expression.value, str):
            try:
                return class_of(rel, ast.parse(expression.value, mode="eval").body, depth + 1)
            except SyntaxError:
                return None
        if isinstance(expression, ast.Name):
            at = named(rel, expression.id)
            if at is None:
                return None
            file, name = at
            if name in parsed[file].bases:
                return (file, name)
            if name in parsed[file].aliases:
                return class_of(file, parsed[file].aliases[name], depth + 1)
            return None
        if isinstance(expression, ast.Attribute) and isinstance(expression.value, ast.Name):
            file = modules[rel].get(expression.value.id)
            if file is not None and expression.attr in parsed[file].bases:
                return (file, expression.attr)
            return None
        if isinstance(expression, ast.Subscript):
            inner = expression.slice
            first = inner.elts[0] if isinstance(inner, ast.Tuple) and inner.elts else inner
            return class_of(rel, first, depth + 1)
        if isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.BitOr):
            return class_of(rel, expression.left, depth + 1) or class_of(
                rel, expression.right, depth + 1
            )
        if isinstance(expression, ast.Call):
            made = class_of(rel, expression.func, depth + 1)
            if made is not None:
                return made
            if isinstance(expression.func, ast.Name):
                at = named(rel, expression.func.id)
                if at is not None and at[1] in parsed[at[0]].returns:
                    return class_of(at[0], parsed[at[0]].returns[at[1]], depth + 1)
        return None

    def method(owner: Class, name: str, depth: int = 0) -> tuple[str, str] | None:
        """``owner.name`` where it is defined — the class or a base of it."""
        file, cls = owner
        if f"{cls}.{name}" in parsed[file].defined:
            return (file, f"{cls}.{name}")
        if depth > 6:
            return None
        for base in parsed[file].bases.get(cls, []):
            parent = class_of(file, base)
            if parent is not None and parent != owner:
                found = method(parent, name, depth + 1)
                if found is not None:
                    return found
        return None

    def receiver_class(rel: str, where: str, owner: str | None, value: ast.expr) -> Class | None:
        visitor = parsed[rel]
        if isinstance(value, ast.Name):
            if value.id in ("self", "cls") and owner is not None:
                return (rel, owner)
            declared = visitor.locals.get(where, {}).get(value.id)
            return class_of(rel, declared) if declared is not None else None
        if (
            isinstance(value, ast.Attribute)
            and isinstance(value.value, ast.Name)
            and value.value.id == "self"
            and owner is not None
        ):
            return class_of(rel, visitor.attributes.get(owner, {}).get(value.attr))
        if isinstance(value, ast.Call):
            return class_of(rel, value)
        return None

    out: dict[str, dict[str, list[Call]]] = {}
    for rel, visitor in parsed.items():
        functions: dict[str, list[Call]] = defaultdict(list)
        for where, owner, node in visitor.raw_calls:
            func = node.func
            if isinstance(func, ast.Name):
                call = Call(func.id, None, node.lineno)
                at = named(rel, func.id)
                if at is not None:
                    file, name = at
                    if name in parsed[file].bases:  # a constructor
                        call.target = method((file, name), "__init__")
                    elif name in parsed[file].defined:
                        call.target, call.name = (file, name), name
            elif isinstance(func, ast.Attribute):
                call = Call(func.attr, ast.unparse(func.value), node.lineno)
                if isinstance(func.value, ast.Name) and func.value.id in modules[rel]:
                    file = modules[rel][func.value.id]
                    if func.attr in parsed[file].defined:
                        call.target = (file, func.attr)
                else:
                    cls = receiver_class(rel, where, owner, func.value)
                    if cls is not None:
                        call.target = method(cls, func.attr)
            else:
                continue
            functions[where].append(call)
        out[rel] = dict(functions)
    return out


# --------------------------------------------------------------------------- #
# 2. owners
# --------------------------------------------------------------------------- #
def _pattern(pattern: str) -> re.Pattern[str]:
    out = ""
    i = 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif pattern[i] == "*":
            out += "[^/]*"
            i += 1
        else:
            out += re.escape(pattern[i])
            i += 1
    return re.compile(f"^{out}$")


def load_policy(path: Path) -> dict[str, Any]:
    policy: dict[str, Any] = json.loads(Path(path).read_text(encoding="utf-8"))
    return policy


def classify(graph: Graph, policy: Mapping[str, Any]) -> tuple[dict[str, str], list[str]]:
    """file → owner. Exactly one owner entry may claim a file."""
    problems: list[str] = []
    owners: dict[str, str] = {}
    entries = [
        (
            o["owner"],
            [_pattern(p) for p in o["include"]],
            [_pattern(p) for p in o.get("exclude", [])],
        )
        for o in policy["owners"]
    ]
    names = [name for name, _i, _e in entries]
    for name in sorted({n for n in names if names.count(n) > 1}):
        problems.append(f"POLICY: owner {name!r} is declared more than once")
    for o in policy["owners"]:
        if o.get("role") not in ROLES:
            problems.append(f"POLICY: owner {o['owner']!r} has no known role ({o.get('role')!r})")
    for rel in graph.files:
        claimed = [
            name
            for name, include, exclude in entries
            if any(p.match(rel) for p in include) and not any(p.match(rel) for p in exclude)
        ]
        if not claimed:
            problems.append(f"UNCLASSIFIED: {rel} belongs to no owner of the policy")
        elif len(claimed) > 1:
            problems.append(f"AMBIGUOUS: {rel} is claimed by {' and '.join(sorted(claimed))}")
        else:
            owners[rel] = claimed[0]
    return owners, problems


# --------------------------------------------------------------------------- #
# 3. direction rules
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Violation:
    rule: str
    source: str
    target: str
    kind: str
    symbol: str
    line: int
    detail: str

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.rule, self.source, self.target, self.kind)

    def text(self) -> str:
        symbol = f" ({self.symbol})" if self.symbol else ""
        return (
            f"{self.rule}: {self.source}:{self.line} → {self.target}{symbol} "
            f"[{self.kind}] — {self.detail}"
        )


def violations(graph: Graph, policy: Mapping[str, Any]) -> list[Violation]:
    owners, _problems = classify(graph, policy)
    role_of = {o["owner"]: o["role"] for o in policy["owners"]}
    public = frozenset(policy.get("publicEvaluation", []))
    out: list[Violation] = []
    for e in graph.edges:
        if e.kind not in RUNTIME or e.source not in owners:
            continue
        source_role = role_of.get(owners[e.source], "")
        if source_role == "assembly" or source_role not in ALLOWED:
            continue
        rule, allowed = ALLOWED[source_role]
        if not e.internal:
            package = e.target[4:]
            if package in WEB_PACKAGES and source_role not in WEB_ROLES:
                out.append(
                    Violation(
                        rule,
                        e.source,
                        e.target,
                        e.kind,
                        e.symbol,
                        e.line,
                        f"{owners[e.source]} ({source_role}) imports the web framework",
                    )
                )
            continue
        if e.target not in owners or e.how == "package":
            continue
        target_owner = owners[e.target]
        target_role = role_of.get(target_owner, "")
        if target_role in allowed:
            continue
        # the public evaluation entry, and the names it re-exports: importing
        # ``X`` FROM the entry is the entry's contract wherever ``X`` is defined
        through_entry = e.target in public or (bool(e.via) and e.via[0] in public)
        if source_role == "experiment" and through_entry:
            if e.symbol.startswith("_"):
                out.append(
                    Violation(
                        "BE-05",
                        e.source,
                        e.target,
                        e.kind,
                        e.symbol,
                        e.line,
                        "a private name of the evaluation entry",
                    )
                )
            continue
        through = f", re-exported through {' → '.join(e.via)}" if e.via else ""
        out.append(
            Violation(
                rule,
                e.source,
                e.target,
                e.kind,
                e.symbol,
                e.line,
                f"{owners[e.source]} ({source_role}) → {target_owner} ({target_role}){through}",
            )
        )
    return sorted(out, key=lambda v: (v.rule, v.source, v.target, v.kind, v.symbol, v.line))


def _exception_problems(
    found: Sequence[Violation], graph: Graph, policy: Mapping[str, Any]
) -> list[str]:
    """Every violation is either excepted — by rule, source, target and kind,
    narrowed to symbols where the policy names them — or a problem; and every
    exception is used, unique, well formed and points at real files."""
    problems: list[str] = []
    exceptions = policy.get("exceptions", [])
    seen: dict[tuple[str, str, str, str], Mapping[str, Any]] = {}
    for x in exceptions:
        key = (x.get("rule", ""), x.get("from", ""), x.get("to", ""), x.get("kind", ""))
        label = " ".join(key)
        if key in seen:
            problems.append(f"EXCEPTION-DUPLICATE: {label}")
        seen[key] = x
        if key[0] not in RULES:
            problems.append(f"EXCEPTION-UNKNOWN-RULE: {label}")
        if key[3] not in RUNTIME:
            problems.append(f"EXCEPTION-KIND: {label} (kind must be eager or lazy)")
        for end in (key[1], key[2]):
            if not end.startswith("ext:") and end not in graph.files:
                problems.append(f"EXCEPTION-NO-SUCH-FILE: {label} ({end})")
        for required in ("reason", "since", "resolveWhen"):
            if not str(x.get(required, "")).strip():
                problems.append(f"EXCEPTION-INCOMPLETE: {label} has no {required}")
    used: set[tuple[str, str, str, str]] = set()
    for v in found:
        x = seen.get(v.key)
        if x is None:
            problems.append(v.text())
            continue
        symbols = x.get("symbols")
        if symbols is not None and v.symbol not in symbols:
            problems.append(f"{v.text()} — the exception covers {sorted(symbols)} only")
            continue
        used.add(v.key)
    for key in sorted(set(seen) - used):
        problems.append(f"EXCEPTION-STALE: {' '.join(key)} matches no import any more — remove it")
    return problems


# --------------------------------------------------------------------------- #
# 4. cycles
# --------------------------------------------------------------------------- #
def cycles(graph: Graph, kinds: Iterable[str] = RUNTIME) -> list[list[str]]:
    """Strongly connected components of more than one file, and self-imports,
    over the edges of ``kinds`` — sorted members, sorted list."""
    adjacency = graph.runtime_adjacency(kinds)
    g: nx.DiGraph[str] = nx.DiGraph()
    g.add_nodes_from(sorted(adjacency))
    g.add_edges_from((s, t) for s in sorted(adjacency) for t in sorted(adjacency[s]))
    found = [sorted(c) for c in nx.strongly_connected_components(g) if len(c) > 1]
    found.extend([s] for s in sorted(adjacency) if s in adjacency[s])
    return sorted(found)


def closed_path(graph: Graph, members: Sequence[str], kinds: Iterable[str] = RUNTIME) -> list[str]:
    """One concrete closed path inside a component (for the failure text)."""
    inside = set(members)
    adjacency = {s: sorted(t & inside) for s, t in graph.runtime_adjacency(kinds).items()}
    start = sorted(inside)[0]
    stack: list[tuple[str, list[str]]] = [(start, [start])]
    visited: set[str] = set()
    while stack:
        node, path = stack.pop()
        for nxt in adjacency.get(node, []):
            if nxt == start:
                return [*path, start]
            if nxt not in visited:
                visited.add(nxt)
                stack.append((nxt, [*path, nxt]))
    return [start, start]


def _cycle_problems(graph: Graph, policy: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    for members in cycles(graph, {EAGER}):
        path = " → ".join(closed_path(graph, members, {EAGER}))
        problems.append(f"CYCLE-EAGER: {len(members)} modules import each other on import: {path}")
    recorded = {tuple(sorted(c["members"])): c for c in policy.get("lazyCycles", [])}
    adjacency = graph.runtime_adjacency()
    found = {tuple(c) for c in cycles(graph)}
    for members in sorted(found - set(recorded)):
        partly = [r for r in recorded if set(r) & set(members)]
        what = "CYCLE-GREW" if partly else "CYCLE-NEW"
        path = " → ".join(closed_path(graph, list(members)))
        problems.append(f"{what}: {len(members)} modules, e.g. {path}")
    for members in sorted(set(recorded) - found):
        problems.append(
            f"CYCLE-GONE: the recorded cycle of {', '.join(members)} no longer exists — "
            "remove it from the policy"
        )
    for members in sorted(found & set(recorded)):
        inside = set(members)
        now = sorted((s, t) for s in members for t in sorted(adjacency[s] & inside))
        then = sorted((a, b) for a, b in recorded[members].get("edges", []))
        for s, t in sorted(set(now) - set(then)):
            problems.append(f"CYCLE-EDGE-NEW: {s} → {t} inside a recorded cycle")
        for s, t in sorted(set(then) - set(now)):
            problems.append(f"CYCLE-EDGE-GONE: {s} → {t} — update the recorded cycle")
        for required in ("reason", "since", "resolveWhen"):
            if not str(recorded[members].get(required, "")).strip():
                problems.append(f"CYCLE-INCOMPLETE: {', '.join(members)} has no {required}")
    return problems


# --------------------------------------------------------------------------- #
# 5. writers
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Writer:
    function: str  # file::qualified name
    #: how a write is reached from it: the calls, down to the publication or
    #: the deletion
    chain: tuple[str, ...]


def writers(graph: Graph, policy: Mapping[str, Any]) -> list[Writer]:
    """Every function from which a publication or a deletion is reachable
    through resolvable calls. ``conditionalWriters`` of the policy (a read
    that migrates) are writers themselves but their callers are not."""
    conditional = frozenset(policy.get("conditionalWriters", []))
    chains: dict[str, tuple[str, ...]] = {}

    def name_of(rel: str, function: str) -> str:
        return f"{rel}::{function}"

    for rel, functions in graph.calls.items():
        if rel == PUBLICATION:
            continue
        for function, calls in functions.items():
            for c in calls:
                direct = (
                    c.name in PUBLISHERS
                    or (c.receiver is not None and c.name in DELETING_METHODS)
                    or c.name in DELETING_FUNCTIONS
                    or (c.receiver == "os" and c.name in ("remove", "unlink", "rmdir"))
                )
                if direct:
                    chains.setdefault(
                        name_of(rel, function),
                        (f"{c.receiver + '.' if c.receiver else ''}{c.name}() line {c.line}",),
                    )
    changed = True
    while changed:
        changed = False
        for rel, functions in graph.calls.items():
            if rel == PUBLICATION:
                continue
            for function, calls in functions.items():
                me = name_of(rel, function)
                if me in chains:
                    continue
                for c in calls:
                    if c.target is None:
                        continue
                    callee = name_of(*c.target)
                    if callee in chains and callee not in conditional and callee != me:
                        chains[me] = (f"{callee} line {c.line}", *chains[callee])
                        changed = True
                        break
    return [Writer(f, chains[f]) for f in sorted(chains)]


def _writer_problems(found: Sequence[Writer], graph: Graph, policy: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    allowed: dict[str, Mapping[str, Any]] = {}
    for entry in policy.get("writeAuthority", []):
        for function in entry["functions"]:
            name = f"{entry['file']}::{function}"
            if name in allowed:
                problems.append(f"WRITE-DUPLICATE: {name} is listed twice")
            allowed[name] = entry
        if entry["file"] not in graph.files:
            problems.append(f"WRITE-NO-SUCH-FILE: {entry['file']}")
        for required in ("target", "reason"):
            if not str(entry.get(required, "")).strip():
                problems.append(f"WRITE-INCOMPLETE: {entry['file']} has no {required}")
    names = {w.function for w in found}
    for w in found:
        if w.function not in allowed:
            problems.append(
                f"WRITE-UNAUTHORIZED: {w.function} reaches a write or a deletion: "
                + " → ".join(w.chain)
            )
    for name in sorted(set(allowed) - names):
        problems.append(f"WRITE-STALE: {name} no longer reaches a write — remove it")
    for name in sorted(policy.get("conditionalWriters", [])):
        if name not in names:
            problems.append(f"WRITE-STALE: conditional writer {name} no longer writes")
    return problems


# --------------------------------------------------------------------------- #
# 6. the evaluation boundary
# --------------------------------------------------------------------------- #
def _io_call(call: Call) -> bool:
    if call.receiver is None:
        return call.name in IO_FUNCTIONS
    if call.receiver.split(".")[0] in IO_MODULES:
        return True
    return (call.receiver, call.name) in IO_MODULE_CALLS or call.name in IO_METHODS


def evaluation_reach(graph: Graph, policy: Mapping[str, Any]) -> list[str]:
    """Every ``file::function`` the evaluation modules reach through
    resolvable calls, themselves included — what ``EV-01`` looked at."""
    entry = policy.get("evaluation") or {}
    seen: set[tuple[str, str]] = set()
    queue = [
        (module, function)
        for module in entry.get("modules", [])
        for function in graph.calls.get(module, {})
    ]
    while queue:
        node = queue.pop()
        if node in seen:
            continue
        seen.add(node)
        for c in graph.calls.get(node[0], {}).get(node[1], []):
            if c.target is not None and c.target not in seen:
                queue.append(c.target)
    return sorted(f"{rel}::{function}" for rel, function in seen)


def evaluation_problems(graph: Graph, policy: Mapping[str, Any]) -> list[str]:
    """``EV-01``. The policy's ``evaluation`` entry names the modules that
    calculate from data they are handed (``modules``), what they may never
    touch (``forbidden`` path patterns; ``forbiddenSymbols`` per file, for a
    module that holds calculation and storage side by side) and nothing else:

    * an import of a forbidden file or symbol by an evaluation module is a
      problem whatever its kind — eager, lazy or type-only;
    * so is a forbidden file or symbol, or a file-system call by spelling,
      REACHED from any function of an evaluation module through the calls
      this scan can resolve (the same resolution ``writers`` uses). The chain
      is printed; an unresolvable receiver is not followed and nothing is
      claimed about it — the no-I/O tests of the real evaluation cover that.
    """
    entry = policy.get("evaluation")
    if not entry:
        return []
    problems: list[str] = []
    modules = list(entry.get("modules", []))
    forbidden = [_pattern(p) for p in entry.get("forbidden", [])]
    symbols = {f: frozenset(names) for f, names in entry.get("forbiddenSymbols", {}).items()}
    for module in modules:
        if module not in graph.files:
            problems.append(f"POLICY: evaluation module {module} does not exist")
    for file in sorted(symbols):
        if file not in graph.files:
            problems.append(f"POLICY: evaluation forbiddenSymbols names a missing file, {file}")
    if not str(entry.get("reason", "")).strip():
        problems.append("POLICY: the evaluation boundary has no reason")

    def barred(rel: str, name: str) -> str | None:
        if any(p.match(rel) for p in forbidden):
            return f"{rel} is storage, service, API or application code"
        leaf = name.split(".")[0]
        if leaf in symbols.get(rel, ()):
            return f"{rel}::{leaf} reads or writes the store"
        return None

    inside = frozenset(m for m in modules if m in graph.files)
    for e in graph.edges:
        if e.source not in inside or not e.internal or e.how == "package":
            continue
        why = barred(e.target, e.symbol)
        if why is not None:
            symbol = f" ({e.symbol})" if e.symbol else ""
            problems.append(
                f"{EVALUATION_RULE}: {e.source}:{e.line} imports {e.target}{symbol} "
                f"[{e.kind}] — {why}"
            )
    # reach: breadth first, so the printed chain is a shortest one
    for module in sorted(inside):
        for start in sorted(graph.calls.get(module, {})):
            origin = (module, start)
            parent: dict[tuple[str, str], tuple[str, str] | None] = {origin: None}
            queue = [origin]
            reported: set[str] = set()

            def chain(node: tuple[str, str]) -> str:
                steps: list[str] = []
                at: tuple[str, str] | None = node
                while at is not None:
                    steps.append(f"{at[0]}::{at[1]}")
                    at = parent[at]  # noqa: B023 - read within this iteration only
                return " → ".join(reversed(steps))

            while queue:
                rel, function = queue.pop(0)
                for c in graph.calls.get(rel, {}).get(function, []):
                    if _io_call(c):
                        spelled = f"{c.receiver + '.' if c.receiver else ''}{c.name}()"
                        text = (
                            f"{EVALUATION_RULE}: {chain((rel, function))} calls {spelled} "
                            f"at {rel}:{c.line} — file-system access from the evaluation"
                        )
                        if text not in reported:
                            reported.add(text)
                            problems.append(text)
                    if c.target is None or c.target in parent:
                        continue
                    parent[c.target] = (rel, function)
                    why = barred(*c.target)
                    if why is not None:
                        problems.append(f"{EVALUATION_RULE}: {chain(c.target)} — {why}")
                        continue  # reported at the boundary, not followed into it
                    queue.append(c.target)
    return sorted(dict.fromkeys(problems))


# --------------------------------------------------------------------------- #
# all of it
# --------------------------------------------------------------------------- #
@dataclass
class Report:
    graph: Graph
    owners: dict[str, str]
    violations: list[Violation]
    writers: list[Writer]
    problems: list[str]
    #: ``file::function`` reached from the evaluation boundary (EV-01)
    evaluation: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        g = self.graph
        internal = [e for e in g.edges if e.internal]
        pairs = {(e.source, e.target) for e in internal}
        kinds = defaultdict(set)
        for e in internal:
            kinds[(e.source, e.target)].add(e.kind)
        return {
            "files": len(g.files),
            "owners": len(set(self.owners.values())),
            "internalEdges": len(pairs),
            "eagerEdges": sum(EAGER in k for k in kinds.values()),
            "lazyOnlyEdges": sum(k == {LAZY} for k in kinds.values()),
            "typeOnlyEdges": sum(k == {TYPE} for k in kinds.values()),
            "externalPackages": sorted({e.target[4:] for e in g.edges if not e.internal}),
            "stdlibImports": g.stdlib_imports,
            "unresolved": len(g.unresolved),
            "eagerCycles": len(cycles(g, {EAGER})),
            "runtimeCycles": len(cycles(g)),
            "typeEdges": sum(e.kind == TYPE for e in internal),
            "violations": len(self.violations),
            "writers": len(self.writers),
            "evaluationReach": len(self.evaluation),
            "evaluationReachFiles": len({name.split("::")[0] for name in self.evaluation}),
            "problems": len(self.problems),
        }

    def evidence(self) -> dict[str, Any]:
        """Sorted, path-relative, free of time stamps: two runs are equal."""
        g = self.graph
        return {
            "package": g.package,
            "summary": self.summary(),
            "files": [{"file": f, "owner": self.owners.get(f)} for f in sorted(g.files)],
            "edges": [
                {
                    "from": e.source,
                    "to": e.target,
                    "kind": e.kind,
                    "symbol": e.symbol,
                    "line": e.line,
                    "how": e.how,
                    "via": list(e.via),
                }
                for e in g.edges
            ],
            "unresolved": g.unresolved,
            "cycles": {
                "eager": cycles(g, {EAGER}),
                "runtime": [{"members": c, "path": closed_path(g, c)} for c in cycles(g)],
            },
            "violations": [v.text() for v in self.violations],
            "writers": [{"function": w.function, "chain": list(w.chain)} for w in self.writers],
            "evaluation": self.evaluation,
            "problems": self.problems,
        }


def check(root: Path, policy: Mapping[str, Any]) -> Report:
    graph = scan(root, policy.get("package", "minegen"))
    owners, problems = classify(graph, policy)
    for u in graph.unresolved:
        problems.append(f"UNRESOLVED: {u['source']}:{u['line']}: {u['import']} ({u['why']})")
    found = violations(graph, policy)
    problems.extend(_exception_problems(found, graph, policy))
    problems.extend(_cycle_problems(graph, policy))
    writing = writers(graph, policy)
    problems.extend(_writer_problems(writing, graph, policy))
    for entry in policy.get("publicEvaluation", []):
        if entry not in graph.files:
            problems.append(f"POLICY: public evaluation entry {entry} does not exist")
    problems.extend(evaluation_problems(graph, policy))
    return Report(graph, owners, found, writing, problems, evaluation_reach(graph, policy))


def verify(root: Path, policy: Mapping[str, Any]) -> Report:
    """``check`` that raises: the entry the real test and the negative tests share."""
    report = check(root, policy)
    if report.problems:
        raise BoundaryProblems(report.problems)
    return report


def _edges_of(report: Report, members: Sequence[str]) -> Iterator[list[str]]:
    adjacency = report.graph.runtime_adjacency()
    inside = set(members)
    for s in members:
        for t in sorted(adjacency[s] & inside):
            yield [s, t]


def main(argv: Sequence[str] | None = None) -> int:
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="A1: module boundaries of a Python root")
    parser.add_argument("--root", type=Path, default=here.parent / "src")
    parser.add_argument("--policy", type=Path, default=here / "module_boundaries.policy.json")
    parser.add_argument("--report", type=Path, help="write the sorted evidence JSON here")
    args = parser.parse_args(argv)
    try:
        report = check(args.root, load_policy(args.policy))
    except ScanError as err:
        print(f"SCAN FAILED: {err}", file=sys.stderr)
        return 2
    if args.report is not None:
        args.report.write_text(
            json.dumps(report.evidence(), indent=1, sort_keys=True) + "\n", encoding="utf-8"
        )
    print(json.dumps(report.summary(), sort_keys=True))
    for problem in report.problems:
        print(problem, file=sys.stderr)
    return 1 if report.problems else 0


if __name__ == "__main__":
    sys.exit(main())
