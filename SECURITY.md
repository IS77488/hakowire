# 安全策略 / Security Policy

## 报告漏洞 / Reporting a vulnerability

**不要**在公开 issue 里贴可利用细节。

- 首选：GitHub 仓库页 → **Security** → **Report a vulnerability**（私密通道，只有维护者可见）
- 或者直接联系仓库 owner

请附上：Hermes 版本、插件版本（`plugin.yaml`）、复现步骤、影响范围（能否读到工作区以外的文件、
能否让插件向外部地址发请求）。48 小时内会回。

Please **do not** open a public issue for an exploitable bug. Use
**Security → Report a vulnerability** on this repo, or contact the owner directly.
Include the Hermes version, the plugin version from `plugin.yaml`, reproduction steps, and impact.

## 设计上的安全边界 / By design

| 项 | 约束 |
|---|---|
| 监听 | 插件不自己监听端口，也不包含独立 HTTP 服务器；API 挂在 Hermes 网关的 `/api/plugins/hakowire/*`，默认只听 `127.0.0.1`，需登录会话 |
| 工作区隔离 | 按 `HERMES_PROFILE` 隔离：`default` 使用 `~/Documents/hakowire-workspaces/`（兼容旧版 `ink-workspaces/`），非默认 profile 隔离在 `~/Documents/hakowire-workspaces/profiles/<profile>/`；`_safe()` 用 `resolve()` + 父目录判断，越界返回 400 |
| 插件目录外访问 | 见下方「插件目录外文件访问说明」 |
| 凭据 | **不直接读取 `.env` 或任何 API key 文件**；所有模型调用（辅助审校/节奏/文风/卷摘要/起草）均通过 Hermes 托管的 `agent.auxiliary_client.call_llm` 与 profile 作用域配置执行 |
| 浏览器登录态 | 已彻底移除 `browser-cdp` 及所有 CDP 抓取脚本；插件不读取或复制任何浏览器登录态、Cookie 或用户配置目录 |
| 更新指引 | 通过 Hermes 官方机制更新：`hermes plugins update hakowire` 或在 Hermes Market 界面更新 |
| 出网 | 插件本身不直连第三方 LLM 或榜单站点；模型请求统一由 Hermes 宿主发起 |

## 插件目录外文件访问说明 / Outside-Folder File Access

| 路径 | 权限 | 用途 |
|---|---|---|
| `~/Documents/hakowire-workspaces/`（或 `profiles/<profile>/` / `HAKOWIRE_WORKSPACES_DIR`） | 读 / 写 | 小说项目、素材库与草稿（用户可见的 Markdown 工作区） |
| `<profile_home>/plugin-data/whiteboard/boards/*.json` | 只读（写进度仅限 `inbox`） | 可选读取 Whiteboard 白板副本作为写作参考 |
| `<profile_home>/state.db` | 只读（`?mode=ro`） | 可选读取当前会话的 token/费用统计 |
| 用户通过 `/browse` 或 `/open-folder` 主动选择的目录 | 只读列表 / 系统打开 | 导入参考原文或用系统文件管理器打开当前书目目录 |

## 不受支持的用法 / Out of scope

- 把网关暴露到公网（插件假定网关只在本机）
- 在共享机器上多人共用同一个 Hermes profile
- 自行修改 `_safe()` / `/browse` 的边界检查

## 已知的第三方行为

`skills/hakowire/story-long-scan/` 与 `story-short-scan/` 仅保留手动整理/文本分析指引，不再包含浏览器登录态或站点抓取脚本。
