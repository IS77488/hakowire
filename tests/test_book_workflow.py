"""测试从新书到续写的流程，兼容有自定义约定和分卷的目录。"""

from concurrent.futures import ThreadPoolExecutor

import pytest


def test_browse_does_not_modify_books_and_first_edit_is_idempotent(desk, client):
    legacy = desk.book / "AGENTS.md"
    desk.book.mkdir(parents=True)
    before = "作者的约定\r\n保持第一人称。\r\n".encode()
    legacy.write_bytes(before)
    empty = desk.base / "新书"
    empty.mkdir()
    assert client.get("/tree").status_code == 200
    assert desk.tool("list")["entries"]
    assert legacy.read_bytes() == before and not list(empty.iterdir())
    desk.tool("write", book="月港", path="大纲/总纲.md", content="主线")
    first = legacy.read_bytes()
    assert first.startswith(before)
    assert first.decode().count(desk.files.AGENTS_MARKER) == 1
    assert b"expected_revision" in first
    assert client.put("/file", json={"path": "月港/正文/第001章.md", "content": "第一稿"}).is_success
    assert legacy.read_bytes() == first
    assert not list(empty.iterdir())


def test_create_next_chapter_and_scope_list(desk, client):
    assert client.post("/chapter", json={"book": "月港"}).status_code == 404
    assert client.post("/book", json={"book": "月港"}).json()["ok"]
    assert client.post("/chapter", json={"book": "月港", "title": "·" * 121}).status_code == 400
    new = client.post("/chapter", json={"book": "月港", "title": "潮汐 / 返航\n后记"}).json()
    assert new["chapter"] == 1 and new["path"] == "月港/正文/第001章.md"
    assert desk.tool("read", book="月港", path=new["path"])["content"] == "# 第001章 潮汐 / 返航 后记\n\n"
    desk.tool("write", path="月港/正文/第2卷/第009章 旧港.md", content="海")
    desk.tool("write", path="雪城/正文/第100章.md", content="雪")
    assert client.post("/chapter", json={"book": "月港"}).json()["chapter"] == 10
    entries = desk.tool("list", book="月港")["entries"]
    assert {entry["path"] for entry in entries} == {"大纲", "正文"}
    assert desk.tool("read", book="月港", path="正文/第010章.md")["content"] == "# 第010章\n\n"


def test_concurrent_chapter_creation(desk):
    desk.book.mkdir(parents=True)

    def create(_):
        try:
            return desk.api.create_chapter({"book": "月港"})["path"]
        except desk.api.HTTPException as exc:
            assert exc.status_code == 409
            return ""

    with ThreadPoolExecutor(max_workers=2) as pool:
        paths = [path for path in pool.map(create, [1, 2]) if path]
    assert len(set(paths)) == len(paths) > 0
    assert len(list((desk.book / "正文").glob("*.md"))) == len(paths)
    assert not (desk.book / "正文/.versions").exists()


def test_replace_requires_scope_and_excludes_backups_and_references(desk):
    for path in ("草稿/初稿.md", "参考/星河/序.md", "正文/第001章.md", "大纲/总纲.md"):
        assert desk.tool("write", book="月港", path=path, content="月港")["ok"]
    assert desk.tool("write", path="雪城/正文/第001章.md", content="月港")["ok"]
    opts = {"pattern": "月港", "replacement": "渔港", "dry_run": False}
    assert "error" in desk.tool("replace", **opts)
    assert "error" in desk.tool("replace", glob="*/正文/*.md", **opts)
    assert desk.tool("replace", glob="月港/正文/*.md", **opts)["files_changed"] == 1
    assert desk.tool("replace", book="月港", glob="*.md", **opts)["files_changed"] == 1
    assert desk.tool("search", book="月港", pattern="月港")["hits"] == 2
    assert desk.tool("replace", book="月港", glob="参考/*.md", **opts)["files_changed"] == 1
    assert desk.tool("read", book="月港", path="草稿/初稿.md")["content"] == "月港"
    assert desk.tool("read", path="雪城/正文/第001章.md")["content"] == "月港"


def test_actual_utf8_size_includes_crlf_and_bom(desk, client, monkeypatch):
    path = "月港/正文/第001章.md"
    target = desk.base / path
    target.parent.mkdir(parents=True)
    original = b"\xef\xbb\xbf1\r\n"
    target.write_bytes(original)
    monkeypatch.setattr(desk.api, "MAX_FILE_BYTES", 8)
    save = client.put("/file", json={"path": path, "content": "1234\n"})
    assert save.status_code == 413
    assert target.read_bytes() == original
    assert not (target.parent / ".versions").exists()


@pytest.mark.parametrize("revision", [False, 0, []])
def test_expected_revision_rejects_nonstrings(desk, client, revision):
    path = "月港/正文/第001章.md"
    desk.tool("write", path=path, content="原稿")
    args = {"path": path, "content": "新稿", "expected_revision": revision}
    assert "error" in desk.tool("write", **args)
    assert client.put("/file", json=args).status_code == 400
    assert desk.tool("read", path=path)["content"] == "原稿"


def test_reviews_and_pacing_stay_with_each_volume(desk, client, monkeypatch):
    def result(system, prompt, *_):
        if system == desk.api.REVIEW_SYSTEM:
            return {"observations": [], "overall": "海风" if "第一卷" in prompt else "细雨"}
        return {"tension": 4, "emotion": 5, "info_density": 7, "cliffhanger": True}

    monkeypatch.setattr(desk.api, "_llm_json", result)
    for volume in ("第一卷", "第二卷", "第一卷"):
        path = f"月港/正文/{volume}/第001章 归来.md"
        desk.tool("write", path=path, content=volume)
        for url in ("/review", "/pacing"):
            assert client.post(url, json={"path": path, "book": "月港", "chapter": 1}).status_code == 200
    saved = client.get("/review", params={"book": "月港"}).json()
    for key in ("review", "pacing"):
        records = saved[key]["chapters"]
        assert len(records) == 2 and len({r["path"] for r in records}) == 2
    assert {r["overall"] for r in saved["review"]["chapters"]} == {"海风", "细雨"}
    text = (desk.book / "追踪/审校.md").read_text(encoding="utf-8")
    assert "第一卷" in text and "第二卷" in text and "归来" in text


def test_open_folder_prefers_prose_and_falls_back_without_creating_dirs(desk, client, monkeypatch):
    opened = []
    monkeypatch.setattr(desk.api, "_open_in_file_manager", lambda target: opened.append(target))

    assert client.post("/open-folder", json={"book": "不存在的书", "subdir": "正文"}).status_code == 404
    assert client.post("/book", json={"book": "月港"}).json()["ok"]
    assert client.post("/open-folder", json={"book": "月港", "subdir": "../x"}).status_code == 400
    assert client.post("/open-folder", json={"book": "月港", "subdir": "unknown"}).status_code == 400

    # 新书尚无 正文/ 时回退书根目录，且不创建空 正文/
    res = client.post("/open-folder", json={"book": "月港", "subdir": "正文"})
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True and body["subdir"] == ""
    assert opened[-1] == desk.book.resolve() or opened[-1] == desk.book
    assert not (desk.book / "正文").exists()

    # 创建第一章后优先打开 正文/
    assert client.post("/chapter", json={"book": "月港"}).status_code == 200
    res2 = client.post("/open-folder", json={"book": "月港", "subdir": "正文"})
    assert res2.status_code == 200
    body2 = res2.json()
    assert body2["ok"] is True and body2["subdir"] == "正文"
    assert opened[-1] == desk.book / "正文"

    # 打开失败时返回 500 并给出路径提示
    def boom(_target):
        raise OSError("desktop unavailable")

    monkeypatch.setattr(desk.api, "_open_in_file_manager", boom)
    res3 = client.post("/open-folder", json={"book": "月港", "subdir": "正文"})
    assert res3.status_code == 500
    assert str(desk.book / "正文") in res3.json()["detail"]


def test_writer_model_get_put_and_validation(desk, client, monkeypatch):
    monkeypatch.setattr(
        desk.api,
        "_provider_targets",
        lambda: [
            {"id": "localwriter", "label": "Local Writer", "base_url": "http://127.0.0.1:8090/v1", "model": "gem4b", "models": ["gem4b"], "_key": "local"},
            {"id": "amd", "label": "AMD", "base_url": "https://amd.example/v1", "model": "Qwen3.8-27B", "models": ["Qwen3.8-27B"], "_key": "k"},
        ],
    )
    monkeypatch.setattr(desk.api, "_root", lambda: desk.base.parent)

    r0 = client.get("/writer-model")
    assert r0.status_code == 200
    assert r0.json()["mode"] == "single"
    assert r0.json()["provider"] == "" and r0.json()["default_provider"] == "localwriter"

    r_bad_mode = client.put("/writer-model", json={"mode": "invalid"})
    assert r_bad_mode.status_code == 400

    r_bad = client.put("/writer-model", json={"provider": "unknown", "model": "x"})
    assert r_bad.status_code == 400

    r_bad_polish = client.put("/writer-model", json={"mode": "multi", "polish_provider": "unknown", "polish_model": "x"})
    assert r_bad_polish.status_code == 400

    r_set = client.put("/writer-model", json={"mode": "multi", "provider": "amd", "model": "Qwen3.8-27B", "polish_provider": "localwriter", "polish_model": "gem4b"})
    assert r_set.status_code == 200
    assert r_set.json()["mode"] == "multi"
    assert r_set.json()["provider"] == "amd" and r_set.json()["model"] == "Qwen3.8-27B"
    assert r_set.json()["polish_provider"] == "localwriter" and r_set.json()["polish_model"] == "gem4b"
    g = client.get("/writer-model").json()
    assert g["mode"] == "multi" and g["model"] == "Qwen3.8-27B" and g["polish_model"] == "gem4b"

    r_clear = client.put("/writer-model", json={"mode": "single", "provider": "", "model": "ignored", "polish_provider": "", "polish_model": "ignored"})
    assert r_clear.status_code == 200
    assert r_clear.json()["mode"] == "single"
    assert r_clear.json()["provider"] == "" and r_clear.json()["model"] == ""
    assert r_clear.json()["polish_provider"] == "" and r_clear.json()["polish_model"] == ""


def test_usage_sqlite_uri_escapes_hash_in_hermes_home(tmp_path, desk, client, monkeypatch):
    import sqlite3

    special_home = tmp_path / "hermes#1dir"
    special_home.mkdir(parents=True)
    db_path = special_home / "state.db"
    with sqlite3.connect(db_path) as con:
        con.execute(
            "CREATE TABLE session_model_usage ("
            "session_id TEXT, model TEXT, billing_provider TEXT, "
            "api_call_count INTEGER, input_tokens INTEGER, output_tokens INTEGER, "
            "cache_read_tokens INTEGER, estimated_cost_usd REAL)"
        )
        con.execute(
            "INSERT INTO session_model_usage VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("sess-1", "test-model", "test-prov", 2, 100, 50, 10, 0.0125),
        )
        con.commit()

    monkeypatch.setattr(desk.api, "_home", lambda: special_home)
    res = client.get("/usage", params={"session": "sess-1"})
    assert res.status_code == 200
    body = res.json()
    assert body["calls"] == 2
    assert body["input_tokens"] == 100
    assert body["output_tokens"] == 50
    assert body["cost"] == 0.0125


def test_browse_normalizes_bare_windows_drive(desk, client, monkeypatch):
    import os
    from pathlib import Path

    if os.name != "nt":
        pytest.skip("Windows-specific drive normalization")

    seen = []
    real_path_cls = desk.api.Path

    class SpyPath:
        home = real_path_cls.home

        def __new__(cls, val):
            seen.append(str(val))
            return real_path_cls(val)

    monkeypatch.setattr(desk.api, "Path", SpyPath)
    drive = Path(desk.root).drive  # e.g. "C:"
    assert drive
    res = client.get("/browse", params={"path": drive})
    assert res.status_code == 200
    assert f"{drive}\\" in seen
    assert res.json()["path"].upper() == f"{drive}\\".upper()
