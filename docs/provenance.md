# 来源与溯源记录（Provenance）

这份文件说明本仓库各部分的来源、授权许可与修改记录，供维护者与贡献者查验。

## 一句话结论

本仓库采用 MIT 协议。除 `skills/hakowire/`（原 `skills/ink/`）与 `skills/_reserved/` 两个技能包源自 MIT 许可的
[zenstory-ai/oh-story-dsh](https://github.com/zenstory-ai/oh-story-dsh)（提交 `b920a75afe`）外，
核心插件功能由本项目独立实现；部分创作工作流受到 `Narcooo/inkos` 的启发。

> 专项审核说明：在与 `Narcooo/inkos` 完成源码、提示词和词表的表达层对照审核前，本文档不作进一步无侵权声明。

## 逐文件来源

| 路径 | 来源 | 许可 |
|---|---|---|
| `plugin.yaml` `__init__.py` `hakowire_state.py` | 本仓库编写 | MIT |
| `hakowire_files.py` `hakowire_boards.py` `hakowire_drafter.py` | 本仓库编写，统一文件操作、可选白板适配与专职写手起草层 | MIT |
| `scripts/build-css.py` `scripts/build-desktop.py` `scripts/package-local.py` `requirements-dev.txt` | 本仓库编写，生成桌面插件单文件与内嵌样式、测试包和开发环境 | MIT |
| `docs/hermes-guide.md` | 本仓库编写，离线自检与写作约定 | MIT |
| `dashboard/plugin_api.py` `dashboard/manifest.json` | 本仓库编写 | MIT |
| `desktop/src/**` `desktop/plugin.js` `desktop/workbench.css` | 本仓库编写（布局参考上游设计） | MIT |
| `tests/` | 本仓库编写 | MIT |
| `assets/AGENTS.template.md` `assets/screenshot-workbench.png` | 本仓库编写 / 本机截图 | MIT |
| `skills/hakowire/**` | 上游 `zenstory-ai/oh-story-dsh`（`b920a75afe`），由 `skills/ink/` 更名而来 | MIT（版权归原作者） |
| `skills/_reserved/**` | 上游 `zenstory-ai/oh-story-dsh`（`b920a75afe`），原样保留、未注册 | MIT（版权归原作者） |
| `THIRD_PARTY_NOTICES.md` `docs/port-architecture.md` `docs/provenance.md` `README*` `CONTRIBUTING.md` `SECURITY.md` `CHANGELOG.md` | 本仓库编写 | MIT |

## 启发来源登记

| 项目 | 许可 | 启发的概念 | 本仓库的实现位置 |
|---|---|---|---|
| `Narcooo/inkos` | AGPL-3.0 | ① 每章写完结算状态；② 审校只产出 observations、不判通过/失败；③ token 估算口径 | `hakowire_state.py`（四表 + 状态机）、`dashboard/plugin_api.py` 的 `/review`、`hakowire_state.py::estimate_tokens` |
| `redmaplewww/novel-ai-agent` | 无 LICENSE | 反例：整体覆写多个 JSON 会吃掉用户改动 → 改为只追加 + 状态流转；「约束与描述分离」的注入集思路 | `hakowire_state.py` 的追加式写入、`/context` 的注入集组装 |

说明：上述条目登记的是工作流设计参考，具体表达层核查作为独立专项跟进。

## 治理约定

1. **CI 检查**：`.github/workflows/ci.yml` 的 `license-guard` job 会在源码文件出现 AGPL 标记时失败。
2. **DCO 签名**：每个提交须包含 `Signed-off-by:`，见 `CONTRIBUTING.md`。
3. **第三方授权记录**：完整上游 MIT 版权声明与修改记录见 `THIRD_PARTY_NOTICES.md`。

## 维护方式

新增来源时，在上表及 `THIRD_PARTY_NOTICES.md` 同步登记**仓库 + 提交哈希 + 许可 + 修改内容**。
