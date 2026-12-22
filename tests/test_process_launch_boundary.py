"""No child process opens a console window on Windows: own code launches through the shared helper."""

import ast
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from nightingale.hoard_link import _process
from nightingale.sheets import reference

ROOT = Path(__file__).resolve().parents[1]
#: the development runner keeps both servers in the terminal it was typed in, so their logs are seen
IN_A_TERMINAL = {"scripts/dev.py"}

LAUNCHERS = {
    "subprocess.run", "subprocess.Popen", "subprocess.call", "subprocess.check_call",
    "subprocess.check_output", "subprocess.getoutput", "subprocess.getstatusoutput",
    "os.system", "os.popen", "os.startfile", "webbrowser.open", "webbrowser.open_new", "webbrowser.open_new_tab",
    "_winapi.CreateProcess", "pty.spawn",
}
LAUNCH_PREFIXES = ("asyncio.create_subprocess_", "asyncio.subprocess.create_subprocess_",
                   "os.exec", "os.spawn", "os.posix_spawn")
PROCESS_MODULES = {"subprocess", "asyncio", "os", "webbrowser", "_winapi", "pty"}
BOUNDARY_MODULES = {"_process", "hoard_link._process"}
IMPORTERS = {"__import__", "builtins.__import__", "importlib.import_module"}
GETTERS = {"getattr", "builtins.getattr"}


def _standard_name(name):
    for module in BOUNDARY_MODULES:
        if name.startswith(module + ".subprocess"):
            return name.removeprefix(module + ".")
    return name


def _is_standard_launcher(name):
    return name in LAUNCHERS or any(name.startswith(prefix) and "." not in name[len(prefix):]
                                    for prefix in LAUNCH_PREFIXES)


def _is_launcher(name):
    return (_is_standard_launcher(name)
            or name.endswith((".subprocess_exec", ".subprocess_shell")))


def _direct_launches(source, path):
    tree = ast.parse(source, filename=path)
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    annotations = set()
    aliases = {}
    imports = {}
    assignments = []

    def bind(identifier, names):
        if not names:
            return False
        bound = aliases.setdefault(identifier, set())
        added = names - bound
        bound.update(added)
        return bool(added)

    for node in ast.walk(tree):
        for value in (getattr(node, "annotation", None), getattr(node, "returns", None)):
            if value is not None:
                annotations.update(ast.walk(value))
        if isinstance(node, ast.Import):
            for item in node.names:
                root = item.name.split(".")[0]
                bind(item.asname or root, {item.name if item.asname else root})
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level and module not in ("", "_process", "hoard_link._process"):
                continue
            imported = set()
            for item in node.names:
                name = _standard_name(f"{module}.{item.name}" if module else item.name)
                imported.add(name)
                if item.name != "*":
                    bind(item.asname or item.name, {name})
            imports[node] = imported
        elif isinstance(node, ast.Assign):
            assignments.extend((target, node.value) for target in node.targets)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
            assignments.append((node.target, node.value))

    def qualified(node):
        if isinstance(node, ast.Name):
            return aliases.get(node.id, {node.id})
        if isinstance(node, ast.Attribute):
            return {_standard_name(f"{base}.{node.attr}") for base in qualified(node.value)}
        if isinstance(node, ast.NamedExpr):
            return qualified(node.value)
        if isinstance(node, ast.Call):
            func = qualified(node.func)
            if func & GETTERS and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                return {_standard_name(f"{base}.{node.args[1].value}") for base in qualified(node.args[0])}
            imported = dynamic_import(node, func)
            if imported:
                return {imported}
        return set()

    def dynamic_import(node, func):
        if not (func & IMPORTERS):
            return None
        module = node.args[0] if node.args else next(
            (kw.value for kw in node.keywords if kw.arg == "name"), None)
        if isinstance(module, ast.Constant) and isinstance(module.value, str):
            return module.value
        return None

    # Only track names that can reach a process launcher. This also bounds
    # the fixed point for ordinary assignments such as value = value.field.
    tracked_modules = PROCESS_MODULES | BOUNDARY_MODULES | {
        "asyncio.subprocess", "hoard_link", "importlib", "builtins",
    }
    changed = True
    while changed:
        changed = False
        for target, value in assignments:
            if isinstance(target, ast.Name):
                names = {name for name in qualified(value)
                         if name in tracked_modules or name in IMPORTERS or name in GETTERS
                         or _is_standard_launcher(name)}
                changed |= bind(target.id, names)

    for node in ast.walk(tree):
        if node in annotations:
            continue
        names = imports[node] if node in imports else qualified(node)
        names = {name for name in names if _is_launcher(name) or (
            name.endswith(".*") and name[:-2] in tracked_modules)}
        if isinstance(node, ast.Call):
            imported = dynamic_import(node, qualified(node.func))
            if imported and (imported.split(".")[0] in PROCESS_MODULES or imported in BOUNDARY_MODULES):
                names.add(f"dynamic import of {imported}")
        for name in sorted(names):
            parent = parents.get(node)
            command = ""
            if isinstance(parent, ast.Call) and parent.func is node and parent.args:
                argv = parent.args[0]
                if isinstance(argv, (ast.List, ast.Tuple)) and argv.elts:
                    argv = argv.elts[0]
                command = argv.value if isinstance(argv, ast.Constant) else ast.unparse(argv)
            while parent is not None and not isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
                parent = parents.get(parent)
            yield (path, parent.name if parent else "", name, command), node.lineno


def own_sources():
    for folder in ("nightingale", "laplaces_hoard", "fusion", "scripts"):
        for file in sorted((ROOT / folder).rglob("*.py")):
            path = file.relative_to(ROOT).as_posix()
            if "/hoard_link/" not in path and "/node_modules/" not in path and "_tests/" not in path and path not in IN_A_TERMINAL:
                yield path, file
    yield "mcp_server.py", ROOT / "mcp_server.py"


def test_own_code_starts_processes_through_the_hidden_helper():
    found = [f"{site[0]}:{line}: {site[2]}" for path, file in own_sources()
             for site, line in _direct_launches(file.read_text(encoding="utf-8-sig"), path)]
    assert not found, "Use hoard_link._process or hoard_link.proc:\n" + "\n".join(found)


@pytest.mark.parametrize("source", [
    "import subprocess as sp\nsp.check_output(['git'])", "from subprocess import run as launch\nlaunch(['git'])",
    "from subprocess import *\nrun(['git'])", "__import__('subprocess').run(['git'])",
    "import importlib\nimportlib.import_module('subprocess')", "import asyncio\nasyncio.create_subprocess_exec('git')",
    "import os\nos.system('git')", "import subprocess\ngetattr(subprocess, 'Popen')(['git'])",
])
def test_the_guard_sees_every_way_of_launching(source):
    assert list(_direct_launches(source, "example.py"))


def test_recalculation_asks_for_no_window(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(_process, "IS_WIN", True)
    monkeypatch.setattr(_process.subprocess, "run", lambda *args, **options: seen.append(options) or SimpleNamespace(returncode=0))
    reference.recalc([tmp_path / "book.xlsx"], "excel", tmp_path, 5)
    assert seen[0]["creationflags"] & _process.CREATE_NO_WINDOW
