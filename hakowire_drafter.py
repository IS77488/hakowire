"""专职写手（如 localwriter）直连起草层。

定位：**主编（主模型）编辑/审稿 + 专职写手写正文**。
- 本模块只给写手发送干净的「系统写作指令 + 本书硬约束/连续性/前情提要/文风/本章细纲」，
  不传任何 tool schema，彻底避免小参数量本地模型跳过工具调用或编造复盘报告。
- 默认通过 Hermes 托管的 profile 作用域客户端（``agent.auxiliary_client.call_llm``）调用配置的写手 provider，
  本模块不直接读取 ``.env`` 或任何凭据文件。
- 返回纯正文 JSON，定稿落盘与账本结算始终由主编调用 ``hakowire_workspace`` 完成。
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_PROVIDER = "localwriter"
WRITER_CONFIG_NAME = "_writer-config.json"
VALID_WRITER_MODES = ("single", "multi")
DEFAULT_TARGET_CHARS = 2200
DEFAULT_TEMPERATURE = 0.8
DEFAULT_MAX_TOKENS = 4096
DEFAULT_TIMEOUT = 420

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
    "严禁擅自新增原稿与细纲之外的暗格、锁抽屉、新人物、新往事或额外道具；"
    "严格核对人称台词归属（角色不得自喊自己名字）及时间、表盘、金额、物理地点、人物留/离场状态、已知信息边界前后自洽。\n"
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


def _sanitize_error(text: str, secret: str = "") -> str:
    cleaned = " ".join(str(text or "").split())
    if secret and secret != "local":
        cleaned = cleaned.replace(secret, "***")
    cleaned = re.sub(r"(?i)bearer\s+\S+", "Bearer ***", cleaned)
    return cleaned[:240]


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


def _load_hermes_config_readonly() -> dict[str, Any]:
    """Read non-secret provider metadata through Hermes's profile-scoped config loader."""
    try:
        from hermes_cli.config import load_config_readonly  # type: ignore
        cfg = load_config_readonly()
        return cfg if isinstance(cfg, dict) else {}
    except Exception:
        return {}


def resolve_writer_target(provider_id: str = DEFAULT_PROVIDER, model: str = "") -> dict[str, Any]:
    """Resolve non-secret writer provider/model metadata for Hermes-managed calls."""
    pid = str(provider_id or DEFAULT_PROVIDER).strip() or DEFAULT_PROVIDER
    config = _load_hermes_config_readonly()
    providers = config.get("providers") if isinstance(config, dict) else None
    found_conf = providers.get(pid) if isinstance(providers, dict) and isinstance(providers.get(pid), dict) else {}
    picked_model = _pick_model(found_conf, model) if found_conf else str(model or "").strip()
    return {
        "id": pid,
        "label": str(found_conf.get("name") or pid),
        "model": picked_model,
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
            for rel_candidate in (f"正文/第{chap_no:03d}章.md", f"草稿/第{chap_no:03d}章.写手初稿.md"):
                found_draft = _read_clipped(book / rel_candidate, 6000)
                if found_draft:
                    draft_text = found_draft
                    context_used.append(rel_candidate)
                    break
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
    """Delegate writer generation to Hermes's profile-scoped ``agent.auxiliary_client.call_llm``."""
    temp = max(0.1, min(1.3, float(temperature)))
    tokens = max(256, min(8192, int(max_tokens)))
    try:
        from agent.auxiliary_client import call_llm, extract_content_or_reasoning  # type: ignore
    except ImportError as exc:
        raise RuntimeError("当前环境未提供 Hermes 托管模型客户端（agent.auxiliary_client）") from exc

    try:
        resp = call_llm(
            task="hakowire_draft",
            provider=target.get("id") or None,
            model=target.get("model") or None,
            messages=messages,
            temperature=temp,
            max_tokens=tokens,
            timeout=float(timeout),
        )
        content = extract_content_or_reasoning(resp)
    except Exception as exc:  # noqa: BLE001
        reason = _sanitize_error(f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__)
        raise RuntimeError(f"写手服务（{target.get('id') or 'auto'}）调用失败：{reason}") from exc

    prose = strip_thinking(content)
    if not prose:
        raise RuntimeError(f"写手服务（{target.get('id') or 'auto'}）返回了空正文")
    return prose


def writer_config_path(root: Path | None = None) -> Path:
    """写手副模型配置文件（存工作区根，与单本书解耦）。"""
    base = root if root is not None else (Path.home() / "Documents" / "hakowire-workspaces")
    return base / WRITER_CONFIG_NAME


def load_writer_config(root: Path | None = None) -> dict[str, str]:
    path = writer_config_path(root)
    default = {"mode": "single", "provider": "", "model": "", "polish_provider": "", "polish_model": ""}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default
    if not isinstance(data, dict):
        return default
    provider = str(data.get("provider") or "").strip()
    model = str(data.get("model") or "").strip() if provider else ""
    polish_provider = str(data.get("polish_provider") or "").strip()
    polish_model = str(data.get("polish_model") or "").strip() if polish_provider else ""
    raw_mode = str(data.get("mode") or "").strip().lower()
    inferred_mode = "multi" if (provider or polish_provider) else "single"
    mode = raw_mode if raw_mode in VALID_WRITER_MODES else inferred_mode
    return {
        "mode": mode,
        "provider": provider,
        "model": model,
        "polish_provider": polish_provider,
        "polish_model": polish_model,
    }


def save_writer_config(
    provider: str,
    model: str = "",
    root: Path | None = None,
    *,
    mode: str | None = None,
    polish_provider: str = "",
    polish_model: str = "",
) -> dict[str, str]:
    files = _sibling("hakowire_files")
    clean_provider = str(provider or "").strip()
    clean_model = str(model or "").strip() if clean_provider else ""
    clean_polish_provider = str(polish_provider or "").strip()
    clean_polish_model = str(polish_model or "").strip() if clean_polish_provider else ""
    raw_mode = str(mode or "").strip().lower() if mode is not None else ""
    if raw_mode in VALID_WRITER_MODES:
        clean_mode = raw_mode
    else:
        clean_mode = "multi" if (clean_provider or clean_polish_provider) else "single"
    payload = {
        "mode": clean_mode,
        "provider": clean_provider,
        "model": clean_model,
        "polish_provider": clean_polish_provider,
        "polish_model": clean_polish_model,
    }
    path = writer_config_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    files.write_if_changed(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return payload


def draft_chapter(book: Path, args: dict[str, Any]) -> dict[str, Any]:
    """执行一次专职写手起草/返工任务，可选保存到 草稿/ 目录，绝不覆盖 正文/。"""
    files = _sibling("hakowire_files")
    raw_provider = str(args.get("provider") or "").strip()
    raw_model = str(args.get("model") or "").strip()
    revision_notes = str(args.get("revision_notes") or "")
    if not raw_provider and not raw_model:
        saved_cfg = load_writer_config(book.parent.parent)
        if revision_notes.strip() and saved_cfg.get("polish_provider"):
            provider_id = saved_cfg["polish_provider"]
            model_override = saved_cfg["polish_model"]
        else:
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
