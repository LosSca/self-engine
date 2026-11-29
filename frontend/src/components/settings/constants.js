export const PROVIDERS = [
  { id: 'deepseek', label: 'DeepSeek', models: ['deepseek-v4-flash'] },
  { id: 'anthropic', label: 'Anthropic', models: ['claude-opus-5', 'claude-sonnet-5'] },
  { id: 'openai', label: 'OpenAI', models: ['gpt-5.6-sol'] },
  // Local OpenAI-compatible server (NInfer). The alias must match the server's
  // --model-id and .env LOCAL_LLM_MODEL; start it with E:\ninfer\start-local.ps1.
  { id: 'local', label: '本地 NInfer', models: ['qwen3.8-27b'] },
  // A custom OpenAI-compatible vendor. Listed only when the backend reports a
  // Any OpenAI-dialect endpoint: the address, key and model name are filled in
  // the panel itself (or CUSTOM_LLM_* in .env).
  { id: 'custom', label: '自定义兼容接口', models: [] },
]

// 设置页可直接填密钥的服务商；local/custom 还要地址，其它只要 key。
export const API_KEY_ROWS = [
  { id: 'deepseek', label: 'DeepSeek' },
  { id: 'openai', label: 'OpenAI' },
  { id: 'anthropic', label: 'Anthropic' },
  { id: 'local', label: '本地 / 自建接口（OpenAI 兼容）' },
  { id: 'custom', label: '自定义兼容接口' },
]

export const NAV_GROUPS = [
  {
    id: 'general',
    label: '通用',
    items: [
      { id: 'theme', label: '界面主题' },
      { id: 'content-policy', label: '内容策略' },
      { id: 'api-token', label: 'API 令牌' },
      { id: 'combat', label: '战斗模式', requiresCampaign: true },
    ],
  },
  {
    id: 'model',
    label: '模型',
    items: [
      { id: 'provider', label: '模型服务商' },
      { id: 'model', label: '模型' },
      { id: 'provider-keys', label: 'API 密钥' },
      { id: 'temperature', label: '创造性' },
      { id: 'max-tokens', label: '最大 Token' },
    ],
  },
  {
    id: 'search',
    label: '搜索',
    items: [
      { id: 'search-engine', label: '搜索方式' },
      { id: 'search-max', label: '结果数' },
      { id: 'search-timeout', label: '超时' },
      { id: 'search-base-url', label: '自定义端点' },
    ],
  },
  {
    id: 'narrative',
    label: '叙事',
    items: [
      { id: 'narrative-style', label: '叙事风格' },
      { id: 'narrative-perspective', label: '人称' },
      { id: 'narrative-length', label: '篇幅' },
      { id: 'narrative-hint', label: '语气参考' },
      { id: 'narrative-rules', label: '判定提示' },
      { id: 'narrative-ooc', label: '场外提示' },
      { id: 'narrative-sampling', label: '采样参数' },
    ],
  },
  {
    id: 'writing',
    label: '写作',
    items: [
      { id: 'writing-global', label: '全局写作指令' },
      { id: 'writing-world', label: '世界专属指令' },
    ],
  },
]

// 叙事风格开关：都只是给模型的语气提示，不改变规则判定。
export const STYLE_OPTIONS = [
  { id: '', label: '跟随世界' },
  { id: 'concise', label: '简洁' },
  { id: 'balanced', label: '均衡' },
  { id: 'literary', label: '文学' },
  { id: 'gothic', label: '阴郁' },
  { id: 'wuxia', label: '武侠' },
  { id: 'pulp', label: '通俗冒险' },
]
export const PERSPECTIVE_OPTIONS = [
  { id: '', label: '跟随世界' },
  { id: 'second', label: '第二人称' },
  { id: 'third', label: '第三人称' },
  { id: 'first', label: '第一人称' },
]
export const LENGTH_OPTIONS = [
  { id: '', label: '跟随世界' },
  { id: 'short', label: '简短' },
  { id: 'medium', label: '标准' },
  { id: 'long', label: '铺陈' },
]

// 面板统一走纸白配色：旧的「白字」类在浅色主题下会被 light.css 反向映射成墨底，
// 这里直接写死纸面颜色，保证无论主题如何切换、从哪个入口打开都清晰可读。
// 字号按 html 100% 的基准放大：标签 12px，正文/输入 14px，按钮 14px。
export const C = {
  panel: 'bg-[#f6f5f1] text-[#1a1a1a] border-[#e2ded6]',
  card: 'bg-white border-[#e2ded6]',
  label: 'block text-xs font-bold uppercase tracking-[0.16em] text-[#8a857c] mb-2.5',
  input:
    'w-full bg-[#fbfaf7] border border-[#d8d4cc] rounded-lg px-3.5 py-3 text-sm leading-relaxed text-[#1a1a1a] '
    + 'placeholder-[#9a958c] focus:outline-none focus:border-[#8a857c] transition-colors',
  help: 'text-xs leading-relaxed text-[#8a857c] mt-2.5',
  primary:
    'bg-[#3f3a34] text-white hover:bg-[#3a3733] rounded-lg px-6 py-3 text-sm font-bold '
    + 'tracking-[0.12em] transition-colors disabled:opacity-50',
  ghost:
    'border border-[#d8d4cc] text-[#5c574f] hover:border-[#8a857c] hover:text-[#1a1a1a] '
    + 'rounded-lg px-5 py-2.5 text-sm transition-colors',
  option: (on) => (
    'px-4 py-3 rounded-lg border text-sm font-semibold tracking-wide transition-colors '
    + (on
      ? 'bg-[#3f3a34] text-white border-[#262421]'
      : 'bg-white text-[#5c574f] border-[#d8d4cc] hover:border-[#8a857c]')
  ),
  navItem: (on) => (
    'w-full text-left px-3 py-2.5 rounded-lg text-sm transition-colors '
    + (on
      ? 'bg-[#e8e5de] text-[#1a1a1a] font-semibold'
      : 'text-[#5c574f] hover:bg-[#efede8] hover:text-[#1a1a1a]')
  ),
}

export const numOrNull = (raw, min, max) => {
  const value = Number.parseFloat(raw)
  if (!Number.isFinite(value)) return undefined
  return Math.min(max, Math.max(min, value))
}
