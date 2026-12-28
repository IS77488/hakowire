"""专职写手（如 localwriter）直连起草层。

定位：**主编（主模型）编辑/审稿 + 专职写手写正文**。
- 本模块只给写手发送干净的「系统写作指令 + 本书硬约束/连续性/前情提要/文风/本章细纲」，
  不传任何 tool schema，彻底避免小参数量本地模型跳过工具调用或编造复盘报告。
- 默认从当前 Hermes profile（或其主 home）的 ``config.yaml`` 与 ``.env`` 解析 ``localwriter``，
  也支持传入其他已配置的 OpenAI 兼容 provider。
- 返回纯正文 JSON，定稿落盘与账本结算始终由主编调用 ``hakowire_workspace`` 完成。
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_PROVIDER = "localwriter"
WRITER_CONFIG_NAME = "_writer-config.json"
DEFAULT_TARGET_CHARS = 2200
DEFAULT_TEMPERATURE = 0.8
DEFAULT_MAX_TOKENS = 4096
DEFAULT_TIMEOUT = 300

WRITER_SYSTEM_PROMPT = (
    "你是专职中文长篇小说正文写手。你只负责把本章细纲和主编要求写成有追读力、自然流畅的小说正文。\n"
    "硬性输出规则：\n"
    "1. 只输出纯正文：第一行写 `# 第NNN章 标题`（无标题则写 `# 第NNN章`），空一行后直接写正文。\n"
    "2. 严禁输出思考过程、工具调用、字数统计、编辑说明、自我评价或复盘报告。\n"
    "3. 严格遵守全部 `⚠` 硬约束、既定事实、持有物状态与承诺时限，绝不擅自改写设定；"
    "严格保持时间、表盘、金额、物理地点、人物留/离场状态前后自洽，"
    "严守人物已知信息边界（角色不得凭空知道未曾告知的他人往事）。\n"
    "4. 叙述自然段以 40–120 字为主，禁止连续 4 行及以上一句一段（快节奏短对话除外）；"
    "对话驱动，动作与台词分行；不同角色说话有明显口吻差异，对手有合理私心。\n"
    "5. 严禁堆砌高频 AI 腔（如“瞳孔骤缩/指节泛白/声音沙哑/空气瞬间凝固/不是……而是……”），"
    "禁止大段设定说明书和旁白哲理总结。"
)

REVISION_SYSTEM_PROMPT = (
    "你是专职中文长篇小说正文写手，现在按主编审稿意见对本章原稿进行返工修订。\n"
    "硬性输出规则：\n"
    "1. 只输出修订后的完整本章纯正文（首行 `# 第NNN章 标题`），不要输出改动说明、思考过程、字数统计或复盘。\n"
    "2. 逐条落实主编意见，同时保留原稿中有效的冲突、人物口吻与既有事实，绝不违反 `⚠` 硬约束；"
    "核对时间、表盘、金额、物理地点、人物留/离场状态及人物已知信息边界前后自洽。\n"
    "3. 叙述自然段以 40–120 字为主，禁止连续 4 行及以上一句一段（快节奏短对话除外）；"
    "对话驱动；严禁堆砌高频 AI 腔和旁白哲理总结。"
)

_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)
_THINK_STRAY_RE = re.compile(r"</?think>", re.I)
_OUTER_FENCE_RE = re.compile(r"^\s*```(?:markdown|md|text)?\s*\r?\n(.*?)\r?\n```\s*$", re.S | re.I)


def _sibling(name: str):
    """按文件路径复用同级模块，兼容 Hermes 独立插件加载器。"""
    target = Path(__file__).with_name(name + ".py").resolve()
    cached = sys.modules.get(name)
    if cached is not None:
        cached_file = getattr(cached, "__file__", None)
        if cached_file and Path(cached_file).resolve() == target:
            return cached
    spec = importlib.util.spec_from_file_location(name, target)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _dotenv(home: Path) -> dict[str, str]:
    env_path = home / ".env"
    values: dict[str, str] = {}
    try:
        text = env_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _config_homes() -> list[Path]:
    """按优先级返回候选 Hermes home（当前 profile 优先，主 home 兜底）。"""
    state = _sibling("hakowire_state")
    base_home = Path(state.boards.hermes_home()).expanduser()
    profile = (os.environ.get("HERMES_PROFILE") or "").strip()
    homes: list[Path] = []
    if profile and profile != "default" and base_home.parts[-2:] != ("profiles", profile):
        homes.append(base_home / "profiles" / profile)
    homes.append(base_home)
    if len(base_home.parts) >= 2 and base_home.parts[-2] == "profiles":
        homes.append(base_home.parent.parent)
    unique: list[Path] = []
    seen: set[str] = set()
    for path in homes:
        key = str(path.resolve()) if path.exists() else str(path)
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def _is_loopback(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in ("localhost", "::1") or host.startswith("127.")


def _sanitize_error(text: str, secret: str = "") -> str:
    cleaned = " ".join(str(text or "").split())
    if secret and secret != "local":
        cleaned = cleaned.replace(secret, "***")
    cleaned = re.sub(r"(?i)bearer\s+\S+", "Bearer ***", cleaned)
    return cleaned[:240]


def _resolve_key(conf: dict[str, Any], homes: list[Path]) -> str:
    key = str(conf.get("api_key") or "").strip()
    if key:
        return key
    env_name = str(conf.get("key_env") or "").strip()
    if not env_name:
        return ""
    env_val = str(os.environ.get(env_name) or "").strip()
    if env_val:
        return env_val
    for home in homes:
        val = _dotenv(home).get(env_name, "").strip()
        if val:
            return val
    return ""


def _pick_model(conf: dict[str, Any], override: str = "") -> str:
    wanted = str(override or "").strip()
    if wanted:
        return wanted
    default_model = str(conf.get("model") or "").strip()
    if default_model:
        return default_model
    raw_models = conf.get("models")
    candidates = raw_models if isinstance(raw_models, (list, dict)) else []
    for item in candidates:
        name = item.get("id") or item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and name.strip():
            return name.strip()
    return ""


def resolve_writer_target(provider_id: str = DEFAULT_PROVIDER, model: str = "") -> dict[str, Any]:
    """从 Hermes config.yaml 与 .env 解析专职写手连接信息。"""
    pid = str(provider_id or DEFAULT_PROVIDER).strip() or DEFAULT_PROVIDER
    try:
        import yaml
    except ImportError as exc:
        raise ValueError("缺少 PyYAML，无法读取 config.yaml 中的写手 provider 配置") from exc

    homes = _config_homes()
    found_conf: dict[str, Any] | None = None
    found_home: Path | None = None
    for home in homes:
        cfg_path = home / "config.yaml"
        if not cfg_path.is_file():
            continue
        try:
            config = yaml.safe_load(cfg_path.read_text(encoding="utf-8-sig"))
        except (OSError, yaml.YAMLError):
            continue
        providers = config.get("providers") if isinstance(config, dict) else None
        if isinstance(providers, dict) and isinstance(providers.get(pid), dict):
            found_conf = providers[pid]
            found_home = home
            break

    if found_conf is None:
        checked = "、".join(str(home / "config.yaml") for home in homes)
        raise ValueError(f"未在 config.yaml 中找到写手 provider {pid!r}（已检查：{checked}）")

    base_url = str(found_conf.get("base_url") or "").strip()
    if not base_url:
        raise ValueError(f"写手 provider {pid!r} 缺少 base_url")

    picked_model = _pick_model(found_conf, model)
    if not picked_model:
        raise ValueError(f"写手 provider {pid!r} 缺少可用 model")

    key = _resolve_key(found_conf, homes)
    if not key:
        if _is_loopback(base_url):
            key = "local"
        else:
            env_name = str(found_conf.get("key_env") or "").strip() or "api_key"
            raise ValueError(f"写手 provider {pid!r} 为非本机地址，缺少可用密钥（{env_name}）")

    return {
        "id": pid,
        "label": str(found_conf.get("name") or pid),
        "base_url": base_url,
        "model": picked_model,
        "home": str(found_home) if found_home else "",
        "_key": key,
    }


def strip_thinking(text: str) -> str:
    """清理 <think>...</think> 残留、单一外层代码围栏与首尾多余空行。"""
    cleaned = _THINK_BLOCK_RE.sub("", str(text or ""))
    cleaned = _THINK_STRAY_RE.sub("", cleaned)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n").strip()
    fence = _OUTER_FENCE_RE.match(cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    return cleaned


def _read_clipped(path: Path, limit: int) -> str:
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace").strip()
    except OSError:
        return ""
    if len(text) > limit:
        return text[:limit].rstrip() + "\n…（已按长度截断）"
    return text


def build_draft_messages(
    book: Path,
    *,
    chapter: int = 0,
    title: str = "",
    outline: str = "",
    style: str = "",
    target_chars: int = DEFAULT_TARGET_CHARS,
    revision_notes: str = "",
    current_draft: str = "",
) -> tuple[list[dict[str, str]], list[str]]:
    """自动组装本书硬约束、追踪状态、文风与细纲，返回 (messages, context_used)。"""
    state = _sibling("hakowire_state")
    context_used: list[str] = []
    sections: list[str] = []

    chap_no = int(chapter or 0)
    chap_label = f"第{chap_no:03d}章" if chap_no > 0 else "未编号章节"
    clean_title = " ".join(str(title or "").split())
    heading = f"{chap_label} {clean_title}" if clean_title else chap_label
    chars = max(200, min(8000, int(target_chars or DEFAULT_TARGET_CHARS)))

    sections.append(f"书名：《{book.name}》\n目标章节：{heading}\n目标字数：约 {chars} 字（允许上下浮动 15%）")

    try:
        constraints = state.hard_constraints(book)
    except OSError:
        constraints = []
    if constraints:
        lines = ["## 硬约束（来自 设定/，绝对不可违反）"]
        for row in constraints[:25]:
            lines.append(f"- {row['text']}（{row['file']}）")
        sections.append("\n".join(lines))
        context_used.append("设定/硬约束")

    continuity = _read_clipped(book / state.CONTINUITY_MD, 2600)
    if continuity:
        sections.append("## 连续性账本（追踪/连续性.md）\n" + continuity)
        context_used.append(state.CONTINUITY_MD)

    recap = _read_clipped(book / state.RECAP_MD, 2800)
    if recap:
        sections.append("## 前情提要（追踪/前情提要.md）\n" + recap)
        context_used.append(state.RECAP_MD)

    style_md = _read_clipped(book / state.STYLE_MD, 1200)
    if style_md:
        sections.append("## 文风参考（追踪/文风.md）\n" + style_md)
        context_used.append(state.STYLE_MD)

    if str(style or "").strip():
        sections.append("## 主编额外文风要求\n" + str(style).strip())
        context_used.append("主编额外文风要求")

    outline_text = str(outline or "").strip()
    if not outline_text and chap_no > 0:
        for candidate in (f"大纲/第{chap_no:03d}章细纲.md", f"大纲/细纲_第{chap_no:03d}章.md"):
            found = _read_clipped(book / candidate, 2000)
            if found:
                outline_text = found
                context_used.append(candidate)
                break
    elif outline_text:
        context_used.append("参数:outline")

    if outline_text:
        sections.append("## 本章细纲与场景要求\n" + outline_text)

    rev_text = str(revision_notes or "").strip()
    if rev_text:
        draft_text = str(current_draft or "").strip()
        if not draft_text and chap_no > 0:
            prose_rel = f"正文/第{chap_no:03d}章.md"
            draft_text = _read_clipped(book / prose_rel, 6000)
            if draft_text:
                context_used.append(prose_rel)
        elif draft_text:
            context_used.append("参数:current_draft")
        if draft_text:
            sections.append("## 待修订原稿\n" + draft_text)
        sections.append("## 主编审稿意见（请逐条落实，保留原稿优点）\n" + rev_text)
        context_used.append("参数:revision_notes")
        system_prompt = REVISION_SYSTEM_PROMPT
        sections.append("请现在直接输出修订后的完整正文，不要输出任何额外说明。")
    else:
        system_prompt = WRITER_SYSTEM_PROMPT
        sections.append("请现在直接开始写正文。第一行写 `# " + heading + "`，空一行后直接进入场景和冲突。")

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": "\n\n".join(sections)},
    ]
    return messages, context_used


def call_writer(
    target: dict[str, Any],
    messages: list[dict[str, str]],
    *,
    temperature: float = DEFAULT_TEMPERATURE,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    timeout: int = DEFAULT_TIMEOUT,
) -> str:
    """直连 OpenAI 兼容 /chat/completions 生成纯文本（刻意不传 tools）。"""
    temp = max(0.1, min(1.3, float(temperature)))
    tokens = max(256, min(8192, int(max_tokens)))
    key = str(target.get("_key") or "")
    url = str(target["base_url"]).rstrip("/") + "/chat/completions"

    payload = json.dumps({
        "model": target["model"],
        "stream": False,
        "temperature": temp,
        "max_tokens": tokens,
        "messages": messages,
    }, ensure_ascii=False).encode("utf-8")

    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if _is_loopback(url)
        else urllib.request.build_opener()
    )

    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = ""
        try:
            body = exc.read(400).decode("utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
        snippet = _sanitize_error(body, key)
        detail = f"写手服务（{target['id']}）返回 HTTP {exc.code}"
        if snippet:
            detail += f"：{snippet}"
        raise RuntimeError(detail) from exc
    except Exception as exc:  # noqa: BLE001
        reason = _sanitize_error(f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__, key)
        raise RuntimeError(f"写手服务（{target['id']}）调用失败：{reason}") from exc

    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise RuntimeError(f"写手服务（{target['id']}）返回的不是合法 JSON：{exc}") from exc

    choice = (data.get("choices") or [{}])[0] or {}
    msg = choice.get("message") or {}
    content = msg.get("content")
    if not isinstance(content, str):
        raise RuntimeError(f"写手服务（{target['id']}）回复中没有文本内容")

    prose = strip_thinking(content)
    if not prose:
        raise RuntimeError(f"写手服务（{target['id']}）返回了空正文")
    return prose


def writer_config_path(root: Path | None = None) -> Path:
    """写手副模型配置文件（存工作区根，与单本书解耦）。"""
    base = root if root is not None else (Path.home() / "Documents" / "hakowire-workspaces")
    return base / WRITER_CONFIG_NAME


def load_writer_config(root: Path | None = None) -> dict[str, str]:
    path = writer_config_path(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"provider": "", "model": ""}
    if not isinstance(data, dict):
        return {"provider": "", "model": ""}
    provider = str(data.get("provider") or "").strip()
    model = str(data.get("model") or "").strip() if provider else ""
    return {"provider": provider, "model": model}


def save_writer_config(provider: str, model: str = "", root: Path | None = None) -> dict[str, str]:
    files = _sibling("hakowire_files")
    clean_provider = str(provider or "").strip()
    clean_model = str(model or "").strip() if clean_provider else ""
    payload = {"provider": clean_provider, "model": clean_model}
    path = writer_config_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    files.write_if_changed(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return payload


def draft_chapter(book: Path, args: dict[str, Any]) -> dict[str, Any]:
    """执行一次专职写手起草/返工任务，可选保存到 草稿/ 目录，绝不覆盖 正文/。"""
    files = _sibling("hakowire_files")
    raw_provider = str(args.get("provider") or "").strip()
    raw_model = str(args.get("model") or "").strip()
    if not raw_provider and not raw_model:
        saved_cfg = load_writer_config(book.parent.parent)
        provider_id = saved_cfg["provider"] or DEFAULT_PROVIDER
        model_override = saved_cfg["model"] if saved_cfg["provider"] else ""
    else:
        provider_id = raw_provider or DEFAULT_PROVIDER
        model_override = raw_model
    chapter = int(args.get("chapter") or 0)
    title = str(args.get("title") or "").strip()
    outline = str(args.get("outline") or "")
    style = str(args.get("style") or "")
    target_chars = int(args.get("target_chars") or DEFAULT_TARGET_CHARS)
    temperature = float(args.get("temperature") if args.get("temperature") is not None else DEFAULT_TEMPERATURE)
    max_tokens = int(args.get("max_tokens") if args.get("max_tokens") is not None else DEFAULT_MAX_TOKENS)
    revision_notes = str(args.get("revision_notes") or "")
    current_draft = str(args.get("current_draft") or "")
    save_as_draft = bool(args.get("save_as_draft"))

    target = resolve_writer_target(provider_id, model_override)
    messages, context_used = build_draft_messages(
        book,
        chapter=chapter,
        title=title,
        outline=outline,
        style=style,
        target_chars=target_chars,
        revision_notes=revision_notes,
        current_draft=current_draft,
    )
    prose = call_writer(target, messages, temperature=temperature, max_tokens=max_tokens)

    saved_rel = ""
    if save_as_draft:
        draft_name = f"草稿/第{chapter:03d}章.写手初稿.md" if chapter > 0 else "草稿/写手初稿.md"
        draft_path = files.safe(book, draft_name)
        files.save_text(draft_path, prose + "\n", archive=False, expected=None)
        saved_rel = f"{book.name}/{draft_name}"

    return {
        "ok": True,
        "book": book.name,
        "chapter": chapter,
        "provider": target["id"],
        "model": target["model"],
        "chars": files.han_count(prose),
        "context_used": context_used,
        "draft_file": saved_rel,
        "prose": prose,
        "next_step": (
            "主编审稿提示：请逐条核对⚠硬约束、连续性锚点、AI腔与人物口吻，直接编辑润色"
            "（或传 revision_notes 再次调用 hakowire_draft 让写手返工）；"
            "定稿后调用 hakowire_workspace(action='write') 落盘正文，并完成 track/summary 结算。"
        ),
    }
