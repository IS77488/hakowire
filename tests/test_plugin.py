"""Fake-ctx contract tests for the ink plugin.

The most valuable plugin test: what `register()` actually registers must equal
what `plugin.yaml` promises (`provides_tools` / `provides_hooks`), otherwise
`hermes plugins validate` fails catalog CI and the agent sees a half-loaded
plugin.

No Hermes runtime needed — a recording fake `ctx` stands in.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent


def _load_plugin():
    spec = importlib.util.spec_from_file_location("ink_plugin", PLUGIN_DIR / "__init__.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FakeCtx:
    """Records every registration; mirrors the keyword-only ctx API."""

    def __init__(self) -> None:
        self.tools: list[str] = []
        self.hooks: list[str] = []
        self.commands: list[str] = []
        self.skills: list[str] = []

    def register_tool(self, **kwargs) -> None:  # noqa: ANN003
        self.tools.append(str(kwargs.get("name")))

    def register_hook(self, name: str, fn) -> None:  # noqa: ANN001
        self.hooks.append(name)

    def register_command(self, name: str, fn, **kwargs) -> None:  # noqa: ANN001, ANN003
        self.commands.append(name)

    def register_skill(self, name: str, path) -> None:  # noqa: ANN001
        self.skills.append(name)


def _manifest() -> dict:
    text = (PLUGIN_DIR / "plugin.yaml").read_text(encoding="utf-8")
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load(text)


def test_registered_tools_match_manifest():
    plugin = _load_plugin()
    ctx = FakeCtx()
    plugin.register(ctx)

    assert sorted(ctx.tools) == sorted(_manifest()["provides_tools"]), (
        "provides_tools must equal the names register() actually registers"
    )


def test_registered_hooks_match_manifest():
    plugin = _load_plugin()
    ctx = FakeCtx()
    plugin.register(ctx)

    assert sorted(ctx.hooks) == sorted(_manifest()["provides_hooks"])


def test_workspace_tool_rejects_path_escape(tmp_path, monkeypatch):
    plugin = _load_plugin()
    monkeypatch.setattr(plugin, "_root", lambda: tmp_path)
    (tmp_path / "novel").mkdir(parents=True, exist_ok=True)

    out = json.loads(plugin.hakowire_workspace({"action": "read", "path": "../../etc/passwd"}))
    assert "error" in out


def test_workspace_write_then_read_roundtrip(tmp_path, monkeypatch):
    plugin = _load_plugin()
    monkeypatch.setattr(plugin, "_root", lambda: tmp_path)
    (tmp_path / "novel").mkdir(parents=True, exist_ok=True)

    written = json.loads(plugin.hakowire_workspace(
        {"action": "write", "path": "测试书/正文/第001章.md", "content": "# 第一章\n雨夜。"}
    ))
    assert written.get("ok") is True

    read = json.loads(plugin.hakowire_workspace({"action": "read", "path": "测试书/正文/第001章.md"}))
    assert read["content"].startswith("# 第一章")

    # 建书时自动落一份 AGENTS.md
    assert (tmp_path / "novel" / "测试书" / "AGENTS.md").is_file()


def _load_dashboard_api():
    pytest.importorskip("fastapi")
    spec = importlib.util.spec_from_file_location(
        "ink_dashboard_api", PLUGIN_DIR / "dashboard" / "plugin_api.py")
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


AUX_CONFIG = """\
providers:
  alpha:
    name: Alpha
    base_url: https://alpha.example/v1
    model: m-a
    key_env: TEST_KEY_ALPHA
    models:
      m-a: {}
      m-b: {}
  beta:
    base_url: https://beta.example/v1
    model: m-c
    api_key: literal-key
    models: {m-c: {}, m-d: {}}
  gamma:
    base_url: https://gamma.example/v1
    model: m-e
    key_env: TEST_KEY_MISSING
  delta:
    model: m-f
    api_key: literal-key
"""


def test_aux_models_returns_each_providers_model_list(monkeypatch):
    """辅助模型下拉要拿到 provider 下所有模型，且绝不下发 base_url / 密钥字段。"""
    yaml = pytest.importorskip("yaml")
    api = _load_dashboard_api()
    monkeypatch.setattr(api, "_load_hermes_config_readonly", lambda: yaml.safe_load(AUX_CONFIG))

    targets = {item["id"]: item for item in api._provider_targets()}

    # 通过 Hermes 托管 config 读取非敏感 provider/model 元数据，不下发密钥或地址
    assert set(targets) == {"alpha", "beta", "gamma", "delta"}

    # 默认模型排第一，其余按 config 顺序
    assert targets["alpha"]["models"] == ["m-a", "m-b"]
    assert targets["alpha"]["label"] == "Alpha"
    # inline `models: {...}` 也要认；没有 name 就退回 id
    assert targets["beta"]["models"] == ["m-c", "m-d"]
    assert targets["beta"]["label"] == "beta"

    # 端点下发的候选里不能带 base_url / key
    served = api.aux_models()["providers"]
    assert served and all("_key" not in item and "api_key" not in item and "base_url" not in item for item in served)
    assert {item["id"] for item in served} == {"alpha", "beta", "gamma", "delta"}


def test_workspace_session_book_does_not_nest_new_book_path(tmp_path, monkeypatch):
    plugin = _load_plugin()
    monkeypatch.setattr(plugin, "_root", lambda: tmp_path)
    old_book = tmp_path / "novel" / "旧书"
    old_book.mkdir(parents=True)
    get_cwd = lambda: old_book

    # 相对书内路径（无书名前缀）仍自动落到当前会话书
    r1 = json.loads(plugin.hakowire_workspace(
        {"action": "write", "path": "正文/第001章.md", "content": "旧书第一章"},
        get_cwd=get_cwd,
    ))
    assert r1.get("ok") is True and r1["path"] == "旧书/正文/第001章.md"
    assert (old_book / "正文" / "第001章.md").is_file()

    # 未创建的新书带明确书名/标准目录前缀时，不得嵌套进 旧书/
    r2 = json.loads(plugin.hakowire_workspace(
        {"action": "write", "path": "新书/大纲/总纲.md", "content": "新书总纲"},
        get_cwd=get_cwd,
    ))
    assert r2.get("ok") is True and r2["path"] == "新书/大纲/总纲.md"
    assert (tmp_path / "novel" / "新书" / "大纲" / "总纲.md").is_file()
    assert not (old_book / "新书").exists()

    # 显式传入旧书却给出新书路径时，明确报错而不是静默嵌套
    r3 = json.loads(plugin.hakowire_workspace(
        {"action": "write", "book": "旧书", "path": "另一新书/正文/第001章.md", "content": "错位"},
        get_cwd=get_cwd,
    ))
    assert "error" in r3 and "与当前书目「旧书」不一致" in r3["error"]
    assert not (old_book / "另一新书").exists()


def test_package_local_includes_hakowire_drafter():
    spec = importlib.util.spec_from_file_location("package_local", PLUGIN_DIR / "scripts" / "package-local.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    assert "hakowire_drafter.py" in module.FILES
    assert (PLUGIN_DIR / "hakowire_drafter.py") in module.contents()


def test_book_from_args_normalizes_backslashes_and_leading_slashes(tmp_path):
    plugin = _load_plugin()
    base = tmp_path / "novel"
    book_dir = base / "月港"
    book_dir.mkdir(parents=True)

    assert plugin._book_from_args(base, {"path": "月港\\正文\\第001章.md"}) == book_dir
    assert plugin._book_from_args(base, {"path": "/月港/正文/第001章.md"}) == book_dir
    assert plugin._book_from_args(base, {"path": "\\月港\\正文\\第001章.md"}) == book_dir


def test_boards_directory_reuses_sanitized_profile_logic(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("hakowire_boards_test", PLUGIN_DIR / "hakowire_boards.py")
    boards = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(boards)

    default_boards = tmp_path / "plugin-data" / "whiteboard" / "boards"
    default_boards.mkdir(parents=True)
    sanitized_boards = tmp_path / "profiles" / "my_prof_1" / "plugin-data" / "whiteboard" / "boards"
    sanitized_boards.mkdir(parents=True)

    # Case-insensitive "default" resolves to the root home boards directory
    monkeypatch.setenv("HERMES_PROFILE", "Default")
    assert boards.directory(tmp_path) == default_boards

    # Special characters are sanitized consistently with _active_profile()
    monkeypatch.setenv("HERMES_PROFILE", "my prof/1!")
    assert boards.directory(tmp_path) == sanitized_boards

    # Already-profiled home is not double-nested
    assert boards.directory(tmp_path / "profiles" / "my_prof_1") == sanitized_boards

    # Non-ASCII profile names remain isolated instead of collapsing to default
    unicode_boards = tmp_path / "profiles" / "另一个" / "plugin-data" / "whiteboard" / "boards"
    unicode_boards.mkdir(parents=True)
    monkeypatch.setenv("HERMES_PROFILE", "另一个")
    assert boards.directory(tmp_path) == unicode_boards

