"""Tests for Hakowire legacy workspace root resolution (no silent merge)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_init():
    spec = importlib.util.spec_from_file_location("hakowire_init_migration", ROOT / "__init__.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_resolve_workspaces_root_scenarios(tmp_path, monkeypatch):
    mod = _load_init()
    monkeypatch.delenv("HAKOWIRE_WORKSPACES_DIR", raising=False)

    # 1. Fresh install -> new root
    docs = tmp_path / "docs"
    docs.mkdir()
    p, mode = mod.resolve_workspaces_root(docs)
    assert mode == "new"
    assert p == docs / "hakowire-workspaces"

    # 2. Only legacy ink-workspaces exists -> reuse legacy
    legacy = docs / "ink-workspaces"
    legacy.mkdir()
    p, mode = mod.resolve_workspaces_root(docs)
    assert mode == "legacy"
    assert p == legacy

    # 3. Both exist -> report "both" (never auto-merge)
    new_dir = docs / "hakowire-workspaces"
    new_dir.mkdir()
    p, mode = mod.resolve_workspaces_root(docs)
    assert mode == "both"
    assert p == new_dir

    # 4. Explicit override env var wins
    custom = tmp_path / "custom-ws"
    monkeypatch.setenv("HAKOWIRE_WORKSPACES_DIR", str(custom))
    p, mode = mod.resolve_workspaces_root(docs)
    assert mode == "override"
    assert p == custom
