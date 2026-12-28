"""Unit tests for the dedicated-writer tool (hakowire_drafter.py + hakowire_draft)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, PLUGIN_DIR / filename)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_register_includes_hakowire_draft_matching_manifest():
    plugin = _load("ink_plugin_draft_test", "__init__.py")
    yaml = pytest.importorskip("yaml")
    manifest = yaml.safe_load((PLUGIN_DIR / "plugin.yaml").read_text(encoding="utf-8"))

    tools: list[str] = []

    class FakeCtx:
        def register_tool(self, **kwargs):
            tools.append(str(kwargs.get("name")))

        def register_hook(self, *args, **kwargs):
            pass

        def register_command(self, *args, **kwargs):
            pass

        def register_skill(self, *args, **kwargs):
            pass

    plugin.register(FakeCtx())
    assert "hakowire_draft" in tools
    assert "hakowire_workspace" in tools
    assert sorted(tools) == sorted(manifest["provides_tools"])


def test_resolve_writer_target_from_config_and_env(tmp_path, monkeypatch):
    pytest.importorskip("yaml")
    drafter = _load("hakowire_drafter_resolve_test", "hakowire_drafter.py")
    (tmp_path / "config.yaml").write_text(
        """\
providers:
  localwriter:
    name: Local Writer
    base_url: http://127.0.0.1:8090/v1
    model: gem-writer
    key_env: TEST_LW_KEY
  remote_no_key:
    base_url: https://example.com/v1
    model: r1
    key_env: TEST_MISSING_REMOTE_KEY
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.delenv("HERMES_PROFILE", raising=False)
    monkeypatch.delenv("TEST_LW_KEY", raising=False)
    monkeypatch.delenv("TEST_MISSING_REMOTE_KEY", raising=False)

    # Loopback without key falls back to "local"
    local_no_key = drafter.resolve_writer_target("localwriter")
    assert local_no_key["id"] == "localwriter"
    assert local_no_key["model"] == "gem-writer"
    assert local_no_key["_key"] == "local"

    # Reads key from .env and allows model override
    (tmp_path / ".env").write_text('TEST_LW_KEY="secret-local"\n', encoding="utf-8")
    target = drafter.resolve_writer_target("localwriter", "custom-model")
    assert target["model"] == "custom-model"
    assert target["_key"] == "secret-local"

    # Missing provider and remote without key raise ValueError
    with pytest.raises(ValueError, match="未在 config.yaml 中找到"):
        drafter.resolve_writer_target("ghost")
    with pytest.raises(ValueError, match="缺少可用密钥"):
        drafter.resolve_writer_target("remote_no_key")


def test_strip_thinking_cleans_tags_and_outer_fence():
    drafter = _load("hakowire_drafter_strip_test", "hakowire_drafter.py")
    raw = "<think>\n先想一下\n</think>\n```markdown\n# 第001章 夜间\n\n门开了。\n```"
    assert drafter.strip_thinking(raw) == "# 第001章 夜间\n\n门开了。"
    assert drafter.strip_thinking("  正文第一段。\r\n\r\n第二段。  ") == "正文第一段。\n\n第二段。"


def test_build_draft_messages_bundles_context_and_revision_mode(tmp_path):
    drafter = _load("hakowire_drafter_ctx_test", "hakowire_drafter.py")
    book = tmp_path / "午夜典当"
    (book / "设定").mkdir(parents=True)
    (book / "追踪").mkdir(parents=True)
    (book / "大纲").mkdir(parents=True)
    (book / "正文").mkdir(parents=True)

    (book / "设定/规则.md").write_text("⚠ 只收清醒自愿签押的代价。\n背景说明。\n", encoding="utf-8")
    (book / "追踪/连续性.md").write_text("- 既定事实：剩 380 元。\n", encoding="utf-8")
    (book / "追踪/前情提要.md").write_text("上章停在柜台前。\n", encoding="utf-8")
    (book / "追踪/文风.md").write_text("短句冷冽。\n", encoding="utf-8")
    (book / "大纲/第001章细纲.md").write_text("陈姨上门典当记忆。\n", encoding="utf-8")
    (book / "正文/第001章.md").write_text("# 第001章 典当\n\n旧稿内容。\n", encoding="utf-8")

    msgs, used = drafter.build_draft_messages(book, chapter=1, title="典当", target_chars=2200)
    assert msgs[0]["role"] == "system"
    assert "专职中文长篇小说正文写手" in msgs[0]["content"]
    user_text = msgs[1]["content"]
    assert "只收清醒自愿签押的代价" in user_text
    assert "剩 380 元" in user_text
    assert "上章停在柜台前" in user_text
    assert "短句冷冽" in user_text
    assert "陈姨上门典当记忆" in user_text
    assert "大纲/第001章细纲.md" in used
    assert "设定/硬约束" in used

    rev_msgs, rev_used = drafter.build_draft_messages(
        book, chapter=1, title="典当", revision_notes="加强陈姨的戒备心理"
    )
    assert "返工修订" in rev_msgs[0]["content"]
    assert "旧稿内容。" in rev_msgs[1]["content"]
    assert "加强陈姨的戒备心理" in rev_msgs[1]["content"]
    assert "正文/第001章.md" in rev_used
    assert "参数:revision_notes" in rev_used


def test_hakowire_draft_tool_end_to_end_and_error_handling(tmp_path, monkeypatch):
    plugin = _load("ink_plugin_draft_e2e", "__init__.py")
    drafter = plugin._drafter_module()
    monkeypatch.setattr(plugin, "_root", lambda: tmp_path)
    book = tmp_path / "novel" / "测试书"
    (book / "大纲").mkdir(parents=True)
    (book / "正文").mkdir(parents=True)
    (book / "大纲/第001章细纲.md").write_text("冲突开场。\n", encoding="utf-8")

    monkeypatch.setattr(
        drafter,
        "resolve_writer_target",
        lambda pid, model="": {"id": pid, "model": model or "mock-4b", "base_url": "http://127.0.0.1:8090/v1", "_key": "local"},
    )
    monkeypatch.setattr(
        drafter,
        "call_writer",
        lambda target, messages, **kw: "# 第001章 钟声\n\n柜台上的怀表停在了深夜。",
    )

    out = json.loads(plugin.hakowire_draft({"book": "测试书", "chapter": 1, "save_as_draft": True}))
    assert out["ok"] is True
    assert out["provider"] == "localwriter"
    assert out["model"] == "mock-4b"
    assert out["chars"] > 0
    assert out["draft_file"] == "测试书/草稿/第001章.写手初稿.md"
    assert (book / "草稿/第001章.写手初稿.md").is_file()
    assert not (book / "正文/第001章.md").exists()
    assert "主编审稿提示" in out["next_step"]

    # Tool must return JSON error string, never raise
    bad = json.loads(plugin.hakowire_draft({"book": "不存在的书", "chapter": 1}))
    assert "error" in bad


def test_writer_config_roundtrip_and_draft_priority(tmp_path, monkeypatch):
    drafter = _load("hakowire_drafter_cfg_test", "hakowire_drafter.py")
    root = tmp_path / "ws"
    book = root / "novel" / "长夜"
    (book / "大纲").mkdir(parents=True)
    (book / "大纲/第001章细纲.md").write_text("开场。\n", encoding="utf-8")

    # Save & load roundtrip
    assert drafter.load_writer_config(root) == {"provider": "", "model": ""}
    saved = drafter.save_writer_config("amd", "Qwen3.8-27B", root)
    assert saved == {"provider": "amd", "model": "Qwen3.8-27B"}
    assert drafter.load_writer_config(root) == {"provider": "amd", "model": "Qwen3.8-27B"}

    seen = []

    def fake_resolve(pid, model=""):
        seen.append((pid, model))
        return {"id": pid, "model": model or "default-m", "base_url": "http://127.0.0.1:8090/v1", "_key": "local"}

    monkeypatch.setattr(drafter, "resolve_writer_target", fake_resolve)
    monkeypatch.setattr(drafter, "call_writer", lambda target, messages, **kw: "# 第001章\n\n正文。")

    # Omitting provider/model uses saved UI selection
    out1 = drafter.draft_chapter(book, {"chapter": 1})
    assert out1["provider"] == "amd" and out1["model"] == "Qwen3.8-27B"
    assert seen[-1] == ("amd", "Qwen3.8-27B")

    # Explicit args override saved UI selection
    out2 = drafter.draft_chapter(book, {"chapter": 1, "provider": "localwriter", "model": "gem4b"})
    assert out2["provider"] == "localwriter" and out2["model"] == "gem4b"
    assert seen[-1] == ("localwriter", "gem4b")

    # Empty provider clears model and falls back to default
    assert drafter.save_writer_config("", "ignored", root) == {"provider": "", "model": ""}
    out3 = drafter.draft_chapter(book, {"chapter": 1})
    assert out3["provider"] == "localwriter"
    assert seen[-1] == ("localwriter", "")
