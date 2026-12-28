// 网关按 dashboard/manifest.json 的 name 挂路由。改名 ink 后旧进程可能还挂在
// /api/plugins/hakowire-legacy 上，所以两个都试，谁通用谁，重启后自动收敛到 ink。
const API_BASES = ['/api/plugins/hakowire']
let API = API_BASES[0]
const ROUTE = '/hakowire'
const STYLE_ID = 'hakowire-workbench-css'
const PANE_ID = 'hakowire'


// Upstream WORKBENCH_MODES order and labels.
const WORKBENCHES = [
  { id: 'story', label: '小说' },
  { id: 'drama', label: '短剧' },
  { id: 'game', label: '互动游戏' },
  { id: 'video', label: '视频解说' }
]

// 和 skills/hakowire/ 下实际注册的技能保持一致。
const HAKOWIRE_SKILLS = [
  { name: "browser-cdp", label: "browser-cdp · 浏览器 CDP 控制" },
  { name: "story", label: "story · 网络小说工具箱主入口" },
  { name: "story-cover", label: "story-cover · 小说封面生成与提示词设计" },
  { name: "story-deslop", label: "story-deslop · 网文去AI味" },
  { name: "story-import", label: "story-import · 逆向导入已有小说" },
  { name: "story-long-analyze", label: "story-long-analyze · 长篇网文拆文" },
  { name: "story-long-scan", label: "story-long-scan · 长篇网文扫榜" },
  { name: "story-long-write", label: "story-long-write · 长篇网文规划与写作" },
  { name: "story-publish", label: "story-publish · 小说发布准备" },
  { name: "story-review", label: "story-review · 多视角对抗式审查" },
  { name: "story-setup", label: "story-setup · 网文写作工具集基础设施部署与检查" },
  { name: "story-short-analyze", label: "story-short-analyze · 短篇网文拆文" },
  { name: "story-short-scan", label: "story-short-scan · 短篇网文扫榜" },
  { name: "story-short-write", label: "story-short-write · 短篇网文写作" },
]

const BOOK_SESSIONS_KEY = 'hakowire.book-sessions.v1'
// 素材库是全局的，自己一条会话；用保留名，避免和真实书名撞。
const REFERENCE_SESSION_KEY = '@reference'
// 写作台会话默认跟随桌面端当前激活的智能体；右栏「智能体」下拉可以指定一个固定 profile，
// 选择只记在本机 localStorage（换 profile 就换一条会话）。
const SESSION_PROFILE_KEY = 'hakowire.session.profile'
const DEFAULT_SESSION_PROFILE = ''


const PORTED = new Set(['story'])
const WORKSPACE_FOR = { story: 'novel', drama: 'drama', game: 'game', video: 'recap' }


const TOOL_ITEMS = [
  { kind: 'ctx', label: '上下文', title: '这一章会喂给模型什么（token 估算、保护层级）' },
  { kind: 'hist', label: '历史', title: '历史版本、行级差异、回滚', needsFile: true },
  { kind: 'review', label: '审校', title: '审校这一章：连续性 / 大纲偏离 / 节奏 / 文风' },
  { kind: 'pacing', label: '节奏', title: '节奏打分与四条规则检测' },
  { kind: 'usage', label: '成本', title: '这本书的 token 用量与估算费用' },
  { kind: 'volume', label: '卷摘要', title: '把若干章摘要压成卷摘要' },
  { kind: 'ideas', label: '灵感', title: '灵感库：记一条、标记已用/弃用' },
  { kind: 'style', label: '文风', title: '从已完稿章节提炼文风指纹' },
  { kind: 'boards', label: '白板', title: '这本书的白板：人物关系、卷结构、伏笔（只读摘要）' }
]
const DEFAULT_TOOL_PINS = ['ctx', 'hist', 'review', 'pacing']

const PANEL_TITLES = {
  ctx: '这一章会读到',
  hist: '历史版本',
  review: '审校意见',
  pacing: '节奏体检',
  usage: '成本',
  volume: '卷摘要',
  ideas: '灵感库',
  style: '文风指纹',
  boards: '白板',
  tools: '自定义按钮'
}


const manuscriptDrafts = new Map()
const DRAFTS_STORAGE_KEY = 'hakowire.drafts.v1'
const MAX_PERSISTED_DRAFT_CHARS = 500000
const MAX_PERSISTED_DRAFTS_TOTAL = 2000000

const LEGACY_STORAGE_KEYS = [
  ['ink.drafts.v1', 'hakowire.drafts.v1'],
  ['ink.book-sessions.v1', 'hakowire.book-sessions.v1'],
  ['ink.session.profile', 'hakowire.session.profile'],
  ['ink.model.pins', 'hakowire.model.pins'],
  ['ink.audit.model', 'hakowire.audit.model'],
  ['ink.autosave', 'hakowire.autosave'],
  ['ink.tools.pinned', 'hakowire.tools.pinned'],
  ['ink.tree-w', 'hakowire.tree-w'],
  ['ink.chat-w', 'hakowire.chat-w'],
]
const LEGACY_STORAGE_PREFIX = ['ink.last.', 'hakowire.last.']

/** Copy legacy ink.* localStorage keys to hakowire.* when absent; keep old keys for rollback. */
function migrateLegacyStorage(storage = (typeof localStorage !== 'undefined' ? localStorage : null)) {
  if (!storage || typeof storage.getItem !== 'function' || typeof storage.setItem !== 'function') return 0
  let migrated = 0
  try {
    for (const [oldKey, newKey] of LEGACY_STORAGE_KEYS) {
      if (storage.getItem(newKey) !== null) continue
      const val = storage.getItem(oldKey)
      if (val === null) continue
      storage.setItem(newKey, val)
      migrated++
    }
    if (typeof storage.length === 'number' && typeof storage.key === 'function') {
      const [oldPrefix, newPrefix] = LEGACY_STORAGE_PREFIX
      const legacyLastKeys = []
      for (let i = 0; i < storage.length; i++) {
        const k = storage.key(i)
        if (typeof k === 'string' && k.startsWith(oldPrefix)) legacyLastKeys.push(k)
      }
      for (const oldKey of legacyLastKeys) {
        const newKey = newPrefix + oldKey.slice(oldPrefix.length)
        if (storage.getItem(newKey) !== null) continue
        const val = storage.getItem(oldKey)
        if (val === null) continue
        storage.setItem(newKey, val)
        migrated++
      }
    }
  } catch { /* storage unavailable or quota exceeded */ }
  return migrated
}
migrateLegacyStorage()
