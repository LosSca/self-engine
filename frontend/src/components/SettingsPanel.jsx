import { useEffect, useState } from 'react'
import { useGameStore } from '../store'
import {
  updateCampaignSettings, updateContentPolicy, updateModelRoute, fetchContentPolicy,
  fetchPrefs, savePrefs, fetchPlayConfig, savePlayConfig,
  fetchProviders, saveProvider, forgetProvider, testProvider,
} from '../api'
import { Settings, X, PenLine, Save } from 'lucide-react'
import { THEME_LABELS, applyTheme, currentTheme } from '../lib/theme'
import { readApiToken, writeApiToken } from '../main.jsx'

const PROVIDERS = [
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
const API_KEY_ROWS = [
  { id: 'deepseek', label: 'DeepSeek' },
  { id: 'openai', label: 'OpenAI' },
  { id: 'anthropic', label: 'Anthropic' },
  { id: 'local', label: '本地 / 自建接口（OpenAI 兼容）' },
  { id: 'custom', label: '自定义兼容接口' },
]

const TABS = [
  { id: 'general', label: '通用' },
  { id: 'model', label: '模型' },
  { id: 'search', label: '搜索' },
  { id: 'narrative', label: '叙事' },
  { id: 'writing', label: '写作指令' },
]

// 叙事风格开关：都只是给模型的语气提示，不改变规则判定。
const STYLE_OPTIONS = [
  { id: '', label: '跟随世界' },
  { id: 'concise', label: '简洁' },
  { id: 'balanced', label: '均衡' },
  { id: 'literary', label: '文学' },
  { id: 'gothic', label: '阴郁' },
  { id: 'wuxia', label: '武侠' },
  { id: 'pulp', label: '通俗冒险' },
]
const PERSPECTIVE_OPTIONS = [
  { id: '', label: '跟随世界' },
  { id: 'second', label: '第二人称' },
  { id: 'third', label: '第三人称' },
  { id: 'first', label: '第一人称' },
]
const LENGTH_OPTIONS = [
  { id: '', label: '跟随世界' },
  { id: 'short', label: '简短' },
  { id: 'medium', label: '标准' },
  { id: 'long', label: '铺陈' },
]

// 面板统一走纸白配色：旧的「白字」类在浅色主题下会被 light.css 反向映射成墨底，
// 这里直接写死纸面颜色，保证无论主题如何切换、从哪个入口打开都清晰可读。
const C = {
  panel: 'bg-[#f6f5f1] text-[#1a1a1a] border-[#e2ded6]',
  card: 'bg-white border-[#e2ded6]',
  label: 'block text-[10px] font-bold uppercase tracking-[0.2em] text-[#8a857c] mb-2',
  input:
    'w-full bg-[#fbfaf7] border border-[#d8d4cc] rounded-lg px-3 py-2.5 text-sm text-[#1a1a1a] '
    + 'placeholder-[#9a958c] focus:outline-none focus:border-[#8a857c] transition-colors',
  help: 'text-[10px] leading-relaxed text-[#8a857c] mt-2',
  primary:
    'bg-[#3f3a34] text-white hover:bg-[#3a3733] rounded-lg px-5 py-2.5 text-xs font-bold '
    + 'tracking-[0.15em] transition-colors disabled:opacity-50',
  ghost:
    'border border-[#d8d4cc] text-[#5c574f] hover:border-[#8a857c] hover:text-[#1a1a1a] '
    + 'rounded-lg px-4 py-2 text-xs transition-colors',
  option: (on) => (
    'px-3 py-2.5 rounded-lg border text-xs font-semibold tracking-wide transition-colors '
    + (on
      ? 'bg-[#3f3a34] text-white border-[#262421]'
      : 'bg-white text-[#5c574f] border-[#d8d4cc] hover:border-[#8a857c]')
  ),
}

const numOrNull = (raw, min, max) => {
  const value = Number.parseFloat(raw)
  if (!Number.isFinite(value)) return undefined
  return Math.min(max, Math.max(min, value))
}

/**
 * 设置面板。两个用途共用一个组件：
 * - 游戏内（sidebar / tool dock）：可以额外保存「战斗模式」，因为那是战役级开关；
 * - 首页 / 新建世界 / 角色库：只有全局设置，不显示战役开关。
 */
export default function SettingsPanel({ onClose, activeScenarioId }) {
  const {
    llmProvider, llmModel, temperature, maxTokens, combatEnabled,
    nsfwMode, refusalFallback, activeCampaignId, updateSettings,
  } = useGameStore()
  const [tab, setTab] = useState('general')
  const [provider, setProvider] = useState(llmProvider)
  const [model, setModel] = useState(llmModel)
  const [temp, setTemp] = useState(temperature)
  const [tokens, setTokens] = useState(maxTokens)
  const [combat, setCombat] = useState(combatEnabled)
  const [nsfw, setNsfw] = useState(!!nsfwMode)
  const [refusalFallbackOn, setRefusalFallbackOn] = useState(refusalFallback !== false)
  const [saved, setSaved] = useState(false)
  const [busy, setBusy] = useState(false)
  const [customModel, setCustomModel] = useState(llmModel || '')
  const [modelError, setModelError] = useState('')
  const [theme, setTheme] = useState(currentTheme())
  const [apiToken, setApiToken] = useState(() => readApiToken())
  // 叙事可调项：风格/人称/长度/两个开关/采样参数。空串代表「跟随世界」。
  const [narrStyle, setNarrStyle] = useState('')
  const [narrPerspective, setNarrPerspective] = useState('')
  const [narrLength, setNarrLength] = useState('')
  const [narrHint, setNarrHint] = useState('')
  const [showRules, setShowRules] = useState(false)
  const [allowOoc, setAllowOoc] = useState(false)
  const [topP, setTopP] = useState('')
  const [presence, setPresence] = useState('')
  const [frequency, setFrequency] = useState('')
  // 联网检索：四个值都存在后端 prefs，下次启动仍生效；默认值由后端给。
  const [searchEngine, setSearchEngine] = useState('auto')
  const [searchMax, setSearchMax] = useState('5')
  const [searchTimeout, setSearchTimeout] = useState('8')
  const [searchBaseUrl, setSearchBaseUrl] = useState('')
  const [searchError, setSearchError] = useState('')
  // 写作指令：全局一份（所有世界都吃），世界自己的一行覆盖全局。
  const [directive, setDirective] = useState('')
  const [worldDirective, setWorldDirective] = useState('')
  const [directiveNotice, setDirectiveNotice] = useState('')
  // 模型密钥：存后端，不再只能改 .env。列表只说「有没有配」，不回显明文。
  const [providers, setProviders] = useState([])
  const [keyDraft, setKeyDraft] = useState({ deepseek: '', openai: '', anthropic: '', local: '', custom: '' })
  const [urlDraft, setUrlDraft] = useState({ local: '', custom: '' })
  // 每行自己的模型名：local/custom 这两类只有地址不够，还得知道该发哪个模型。
  const [modelDraft, setModelDraft] = useState({ local: '', custom: '' })
  const [providerBusy, setProviderBusy] = useState('')
  const [providerMsg, setProviderMsg] = useState({ id: '', kind: '', text: '' })

  // 「自定义兼容接口」必须常驻：它以前只在 custom_route_available 为真时才出现，
  // 而那个值要地址和密钥都已配置才为真——于是没配置的人看不见入口，也就永远
  // 配置不了。入口属于界面，可用性由下面的提示语负责。
  const availableProviders = PROVIDERS
  const currentProviderModels = PROVIDERS.find((p) => p.id === provider)?.models || []

  const handleProviderChange = (newProvider) => {
    setProvider(newProvider)
    const providerModels = PROVIDERS.find((p) => p.id === newProvider)?.models || []
    if (newProvider === 'custom') {
      // The model name typed in the provider row is the truth; the box above is
      // only a mirror of it until the user overwrites it.
      setModel(customModel || modelDraft.custom || '')
    } else if (newProvider === 'local') {
      setModel(modelDraft.local || providerModels[0] || '')
    } else {
      setModel(providerModels[0] || '')
    }
  }

  useEffect(() => {
    let alive = true
    fetchContentPolicy()
      .then((data) => {
        if (!alive) return
        if (data?.custom_route_available) {
          if (data.custom_model) setCustomModel(data.custom_model)
          const current = useGameStore.getState().llmProvider
          if (current === 'openai' && data.custom_model) {
            setProvider('custom')
            setModel(data.custom_model)
          }
        }
      })
      .catch(() => {})
    return () => { alive = false }
  }, [])

  // 后端保存的设置与写作指令：换浏览器之后仍然读得到。
  useEffect(() => {
    let alive = true
    fetchPrefs()
      .then((data) => {
        if (!alive) return
        const prefs = data?.prefs || {}
        if (typeof prefs.custom_model === 'string' && prefs.custom_model.trim()) {
          setCustomModel(prefs.custom_model.trim())
        }
        if (typeof prefs.default_narrator_prompt === 'string') {
          setDirective(prefs.default_narrator_prompt)
        }
        if (prefs.theme) {
          setTheme(applyTheme(prefs.theme))
        }
        if (typeof prefs.narrator_style === 'string') setNarrStyle(prefs.narrator_style)
        if (typeof prefs.narrator_perspective === 'string') setNarrPerspective(prefs.narrator_perspective)
        if (typeof prefs.narrator_length === 'string') setNarrLength(prefs.narrator_length)
        if (typeof prefs.narrator_language_hint === 'string') setNarrHint(prefs.narrator_language_hint)
        setShowRules(!!prefs.narrator_show_rules)
        setAllowOoc(!!prefs.narrator_allow_ooc)
        if (prefs.top_p != null) setTopP(String(prefs.top_p))
        if (prefs.presence_penalty != null) setPresence(String(prefs.presence_penalty))
        if (prefs.frequency_penalty != null) setFrequency(String(prefs.frequency_penalty))
        // 展示后端解析后的有效值（含 .env 里的旧配置），而不是只看 prefs 里
        // 有没有写过：没写过的用户也应该看到当前真正会用的引擎与端点。
        const search = data?.search || {}
        if (typeof search.engine === 'string') setSearchEngine(search.engine)
        if (search.max_results != null) setSearchMax(String(search.max_results))
        if (search.timeout_seconds != null) setSearchTimeout(String(search.timeout_seconds))
        if (typeof search.base_url === 'string') setSearchBaseUrl(search.base_url)
      })
      .catch(() => {})
    return () => { alive = false }
  }, [])

  useEffect(() => {
    if (!activeScenarioId) return
    let alive = true
    fetchPlayConfig(activeScenarioId)
      .then((cfg) => { if (alive) setWorldDirective(cfg?.narrator_prompt || '') })
      .catch(() => {})
    return () => { alive = false }
  }, [activeScenarioId])


  // 服务商清单：每个 provider 是否已配置、密钥来源、地址。
  const reloadProviders = async () => {
    try {
      const list = await fetchProviders()
      setProviders(list)
      const urls = { local: '', custom: '' }
      const models = { local: '', custom: '' }
      list.forEach((p) => {
        if (p && (p.id === 'local' || p.id === 'custom')) {
          urls[p.id] = p.base_url || ''
          models[p.id] = p.model || ''
        }
      })
      setUrlDraft(urls)
      setModelDraft(models)
      if (models.custom && !customModel) setCustomModel(models.custom)
    } catch {
      // 后端不可用时保持空列表，面板仍然可以改其它设置。
    }
  }

  useEffect(() => { reloadProviders() }, [])

  const providerRow = (id) => providers.find((p) => p && p.id === id) || null

  const saveKey = async (id) => {
    setProviderBusy(id)
    setProviderMsg({ id: '', kind: '', text: '' })
    try {
      const body = {}
      const key = (keyDraft[id] || '').trim()
      if (key) body.apiKey = key
      if (id === 'local' || id === 'custom') {
        body.baseUrl = (urlDraft[id] || '').trim()
        // 模型名跟着地址一起存：自定义端点发的是这个名字，缺了它路由就没有
        // 可用的默认模型，设置面板也永远读不回它。
        body.model = (modelDraft[id] || '').trim()
      }
      const list = await saveProvider(id, body)
      setProviders(list)
      setKeyDraft((d) => ({ ...d, [id]: '' }))
      setProviderMsg({ id, kind: 'ok', text: '已保存，下一次请求就会用它。' })
    } catch (err) {
      setProviderMsg({ id, kind: 'err', text: err?.message || '保存失败' })
    } finally {
      setProviderBusy('')
    }
  }

  const clearKey = async (id) => {
    setProviderBusy(id)
    setProviderMsg({ id: '', kind: '', text: '' })
    try {
      const list = await forgetProvider(id)
      setProviders(list)
      setProviderMsg({ id, kind: 'ok', text: '已清除保存在本机的密钥。' })
    } catch (err) {
      setProviderMsg({ id, kind: 'err', text: err?.message || '清除失败' })
    } finally {
      setProviderBusy('')
    }
  }

  const probeKey = async (id) => {
    setProviderBusy(id)
    setProviderMsg({ id, kind: '', text: '正在测试…' })
    try {
      const res = await testProvider(id, providerRow(id)?.model || '')
      if (res && res.status === 'ok') {
        setProviderMsg({ id, kind: 'ok', text: `连接成功：${res.reply || 'ok'}` })
      } else {
        setProviderMsg({ id, kind: 'err', text: res?.error || '服务端没有返回内容' })
      }
    } catch (err) {
      setProviderMsg({ id, kind: 'err', text: err?.message || '测试失败' })
    } finally {
      setProviderBusy('')
    }
  }

  const handleSave = async () => {
    const maxResults = Number.parseInt(searchMax, 10)
    const timeoutSeconds = Number.parseFloat(searchTimeout)
    const baseUrl = searchBaseUrl.trim()
    if (!Number.isInteger(maxResults) || maxResults < 1 || maxResults > 10) {
      setSearchError('检索结果数必须是 1～10 的整数。')
      setTab('search')
      return
    }
    if (!Number.isFinite(timeoutSeconds) || timeoutSeconds < 1 || timeoutSeconds > 60) {
      setSearchError('检索超时必须是 1～60 秒。')
      setTab('search')
      return
    }
    if (baseUrl && !/^https?:\/\/[^\s]+$/i.test(baseUrl)) {
      setSearchError('自定义端点必须为空，或以 http:// / https:// 开头的地址。')
      setTab('search')
      return
    }
    setSearchError('')
    const token = apiToken.trim()
    writeApiToken(token)
    setBusy(true)
    setModelError('')
    const prefs = {
      provider,
      model: provider === 'custom' ? customModel.trim() : model,
      temperature: temp,
      max_tokens: tokens,
      content_policy: nsfw ? 'nsfw' : 'standard',
      nsfw_mode: nsfw,
      local_fallback_on_refusal: refusalFallbackOn,
      combat_enabled: combat,
      theme,
      custom_model: provider === 'custom' ? customModel.trim() : undefined,
      default_narrator_prompt: directive,
      // 空串表示「跟随世界」：后端看到空值就不加任何提示词。
      narrator_style: narrStyle,
      narrator_perspective: narrPerspective,
      narrator_length: narrLength,
      narrator_language_hint: narrHint,
      narrator_show_rules: showRules,
      narrator_allow_ooc: allowOoc,
      top_p: topP === '' ? undefined : numOrNull(topP, 0, 1),
      presence_penalty: presence === '' ? undefined : numOrNull(presence, -2, 2),
      frequency_penalty: frequency === '' ? undefined : numOrNull(frequency, -2, 2),
      search_engine: searchEngine,
      search_max_results: maxResults,
      search_timeout_seconds: timeoutSeconds,
      search_base_url: baseUrl,
    }
    const resolvedModel = provider === 'custom' ? customModel.trim() : model
    updateSettings({
      llmProvider: provider,
      llmModel: resolvedModel,
      temperature: temp,
      maxTokens: tokens,
      combatEnabled: combat,
      nsfwMode: nsfw,
      refusalFallback: refusalFallbackOn,
    })
    // Each request can fail on its own; report what actually failed instead of
    // showing "已保存" whenever the local store changed (the old behaviour).
    const failures = []
    try {
      // 先落后端：内容策略要让路由立刻按新策略发请求。
      await updateContentPolicy({ nsfwMode: nsfw, refusalFallback: refusalFallbackOn })
    } catch {
      failures.push('内容策略')
    }
    try {
      // provider=openai is how the router reaches a custom compatible endpoint;
      // it decides which base URL and key to use from .env.
      await updateModelRoute({
        provider: provider === 'custom' ? 'openai' : provider,
        model: resolvedModel,
        temperature: temp,
        maxTokens: tokens,
      })
    } catch (err) {
      failures.push('模型路由')
      setModelError(err?.message || '保存模型设置失败')
    }
    try {
      await savePrefs(prefs)
    } catch {
      failures.push('偏好设置')
    }
    if (activeCampaignId) {
      try {
        await updateCampaignSettings(activeCampaignId, { combatEnabled: combat })
      } catch {
        // Persistence failure is non-fatal: the per-request flag still
        // applies for the current session.
      }
    }
    if (activeScenarioId) {
      try {
        // 只提交写作指令：后端会沿用未传字段，免得把用户没动过的深度/预算一起改写。
        await savePlayConfig(activeScenarioId, { narrator_prompt: worldDirective })
        setDirectiveNotice('世界专属指令已保存')
      } catch {
        setDirectiveNotice('世界专属指令保存失败（不影响全局指令）')
      }
    }
    setBusy(false)
    if (failures.length) {
      setSaved(false)
      setModelError(`以下设置未能写入后端：${failures.join('、')}（本机副本仍已更新）`)
      return
    }
    setSaved(true)
    setTimeout(() => setSaved(false), 2000)
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-4">
      <div
        data-testid="settings-panel"
        className={`w-full max-w-2xl max-h-[88vh] flex flex-col rounded-2xl border shadow-[0_24px_60px_-30px_rgba(24,20,16,0.5)] ${C.panel}`}
      >
        <div className="flex items-center justify-between px-6 py-4 border-b border-[#e2ded6]">
          <div className="flex items-center gap-3">
            <Settings size={16} />
            <h2 className="text-sm font-bold tracking-[0.18em] uppercase">设置</h2>
          </div>
          <button type="button" onClick={onClose} aria-label="关闭设置" data-testid="settings-close" className="text-[#8a857c] hover:text-[#1a1a1a] transition-colors">
            <X size={18} />
          </button>
        </div>

        <div className="flex gap-1 px-6 pt-3">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              data-testid={`settings-tab-${t.id}`}
              className={`px-3 py-2 text-xs rounded-lg transition-colors ${
                tab === t.id ? 'bg-[#e8e5de] text-[#1a1a1a] font-semibold' : 'text-[#8a857c] hover:text-[#1a1a1a]'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="flex-1 overflow-y-auto custom-scrollbar p-6 space-y-6">
          {tab === 'general' && (
            <>
              <div>
                <span className={C.label}>界面主题</span>
                <div className="grid grid-cols-2 gap-2">
                  {['light', 'dark'].map((t) => (
                    <button
                      key={t}
                      type="button"
                      onClick={() => setTheme(applyTheme(t))}
                      className={C.option(theme === t)}
                    >
                      {THEME_LABELS[t]}（{t === 'light' ? '默认' : '夜间'}）
                    </button>
                  ))}
                </div>
                <p className={C.help}>切换立刻生效，并写入后端设置，换设备后仍是同一主题。</p>
              </div>

              <div>
                <span className={C.label}>内容策略</span>
                <div className="grid grid-cols-2 gap-2">
                  {[{ id: false, label: '标准' }, { id: true, label: 'NSFW（本地）' }].map((mode) => (
                    <button
                      key={String(mode.id)}
                      type="button"
                      onClick={() => setNsfw(mode.id)}
                      className={C.option(nsfw === mode.id)}
                    >
                      {mode.label}
                    </button>
                  ))}
                </div>
                <label className="flex items-center gap-2 mt-3 text-[11px] text-[#5c574f]">
                  <input
                    type="checkbox"
                    checked={refusalFallbackOn}
                    onChange={(e) => setRefusalFallbackOn(e.target.checked)}
                    className="accent-[#262421]"
                  />
                  上游拒绝时自动改走本地模型重试一次
                </label>
              </div>

              <div>
                <span className={C.label}>API 访问令牌（可选）</span>
                <input
                  type="password"
                  value={apiToken}
                  onChange={(e) => setApiToken(e.target.value)}
                  placeholder="后端未启用 API_TOKEN 时留空"
                  autoComplete="off"
                  className={C.input}
                />
                <p className={C.help}>
                  仅当后端以 API_TOKEN 启动时填写；令牌只留在本机这一标签页的会话里（不写 localStorage，关掉标签页即失效），不会被后端保存或回传。
                </p>
              </div>

              {activeCampaignId && (
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <span className={C.label}>战斗模式</span>
                    <p className="text-[10px] leading-relaxed text-[#8a857c]">
                      无对抗场景可关闭，将跳过战斗相关的模型调用。
                    </p>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={combat}
                    onClick={() => setCombat((v) => !v)}
                    className={`relative inline-flex shrink-0 items-center w-11 h-6 rounded-full border transition-colors ${
                      combat ? 'bg-[#3f3a34] border-[#262421]' : 'bg-[#e8e5de] border-[#d8d4cc]'
                    }`}
                  >
                    <span
                      className={`inline-block w-4 h-4 rounded-full transition-transform ${
                        combat ? 'translate-x-6 bg-white' : 'translate-x-1 bg-[#8a857c]'
                      }`}
                    />
                  </button>
                </div>
              )}
            </>
          )}

          {tab === 'model' && (
            <>
              <div>
                <span className={C.label}>模型服务商</span>
                <select
                  value={provider}
                  onChange={(e) => handleProviderChange(e.target.value)}
                  className={C.input}
                >
                  {availableProviders.map((p) => (
                    <option key={p.id} value={p.id}>{p.label}</option>
                  ))}
                </select>
              </div>

              <div>
                <span className={C.label}>模型</span>
                {provider === 'custom' ? (
                  <input
                    type="text"
                    value={customModel}
                    onChange={(e) => setCustomModel(e.target.value)}
                    placeholder="spark-x2.6 / deepseek-v4.1-flash"
                    spellCheck={false}
                    className={C.input}
                  />
                ) : (
                  <select value={model} onChange={(e) => setModel(e.target.value)} className={C.input}>
                    {currentProviderModels.map((m) => (
                      <option key={m} value={m}>{m}</option>
                    ))}
                  </select>
                )}
                {provider === 'custom' && (
                  <p className={C.help}>
                    地址、密钥与默认模型在下方「自定义兼容接口」那一行填（也可以写在 .env：CUSTOM_LLM_BASE_URL /
                    CUSTOM_LLM_API_KEY / CUSTOM_LLM_MODEL）。填什么模型就发什么模型名，密钥不会回到浏览器。
                  </p>
                )}
                {provider === 'local' && (
                  <p className={C.help}>
                    需要本地 NInfer 服务：127.0.0.1:8094（运行 start-local.ps1）。地址与密钥来自 .env：LOCAL_LLM_BASE_URL / LOCAL_LLM_API_KEY。
                  </p>
                )}
                {modelError && <p className="text-[10px] leading-relaxed mt-2 text-rose-600">{modelError}</p>}
              </div>

              <div className="border-t border-[#e2ded6] pt-4">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-[10px] font-bold uppercase tracking-[0.2em] text-[#8a857c]">API 密钥</span>
                  <span className="text-[10px] text-[#6f6a62]">只存在本机后端，不回显明文</span>
                </div>
                <div className="space-y-2">
                  {API_KEY_ROWS.map((row) => {
                    const info = providerRow(row.id)
                    const configured = !!info?.configured
                    const source = info?.source === 'settings' ? '设置页填写' : (info?.source || '')
                    const busyRow = providerBusy === row.id
                    const msg = providerMsg.id === row.id ? providerMsg : null
                    const withUrl = row.id === 'local' || row.id === 'custom'
                    const typedKey = (keyDraft[row.id] || '').trim()
                    const typedUrl = (urlDraft[row.id] || '').trim()
                    // 只填地址也算一次有效编辑：本地 Ollama 这类端点不需要密钥。
                    const typedModel = (modelDraft[row.id] || '').trim()
                    return (
                      <div key={row.id} data-testid={`provider-row-${row.id}`} className={`${C.card} rounded-lg border p-3`}>
                        <div className="flex items-center justify-between gap-2 mb-2">
                          <div className="min-w-0">
                            <div className="text-xs font-semibold truncate">{row.label}</div>
                            <div className="text-[10px] text-[#6f6a62] truncate">
                              {configured ? `已配置 · ${info?.preview || ''} · ${source}` : '尚未配置'}
                            </div>
                          </div>
                          <span className={`text-[9px] px-2 py-0.5 rounded-full border ${configured ? 'border-emerald-300 text-emerald-800 bg-emerald-50' : 'border-[#d8d4cc] text-[#8a857c]'}`}>
                            {configured ? '可用' : '缺密钥'}
                          </span>
                        </div>
                        <input
                          type="password"
                          value={keyDraft[row.id] || ''}
                          onChange={(e) => setKeyDraft((d) => ({ ...d, [row.id]: e.target.value }))}
                          placeholder={configured ? '替换密钥（留空则不改）' : '粘贴 API Key'}
                          spellCheck={false}
                          autoComplete="off"
                          data-testid={`provider-key-${row.id}`}
                          className={C.input}
                        />
                        {withUrl && (
                          <input
                            type="text"
                            value={modelDraft[row.id] || ''}
                            onChange={(e) => setModelDraft((d) => ({ ...d, [row.id]: e.target.value }))}
                            placeholder="模型名，例如 spark-x2.6"
                            spellCheck={false}
                            autoComplete="off"
                            data-testid={`provider-model-${row.id}`}
                            className={`${C.input} mt-2`}
                          />
                        )}
                        {withUrl && (
                          <input
                            type="text"
                            value={urlDraft[row.id] || ''}
                            onChange={(e) => setUrlDraft((d) => ({ ...d, [row.id]: e.target.value }))}
                            placeholder="http://127.0.0.1:8094/v1"
                            spellCheck={false}
                            autoComplete="off"
                            data-testid={`provider-url-${row.id}`}
                            className={`${C.input} mt-2`}
                          />
                        )}
                        <div className="flex flex-wrap items-center gap-2 mt-2">
                          <button
                            type="button"
                            disabled={
                              busyRow ||
                              (!typedKey && !(withUrl && (typedUrl || typedModel)))
                            }
                            onClick={() => saveKey(row.id)}
                            data-testid={`provider-save-${row.id}`}
                            className="text-[10px] px-2.5 py-1 rounded-md bg-[#262421] text-white disabled:opacity-40"
                          >
                            保存
                          </button>
                          <button
                            type="button"
                            disabled={busyRow || !configured}
                            onClick={() => probeKey(row.id)}
                            data-testid={`provider-test-${row.id}`}
                            className="text-[10px] px-2.5 py-1 rounded-md border border-[#d8d4cc] text-[#4a453f] disabled:opacity-40"
                          >
                            测试连接
                          </button>
                          <button
                            type="button"
                            disabled={busyRow || !configured || info?.source !== 'settings'}
                            onClick={() => clearKey(row.id)}
                            data-testid={`provider-clear-${row.id}`}
                            className="text-[10px] px-2.5 py-1 rounded-md text-[#8a857c] disabled:opacity-30"
                          >
                            清除
                          </button>
                        </div>
                        {msg && msg.text && (
                          <p className={`text-[10px] leading-relaxed mt-2 ${msg.kind === 'err' ? 'text-rose-600' : 'text-[#4a6b57]'}`}>
                            {msg.text}
                          </p>
                        )}
                      </div>
                    )
                  })}
                </div>
                <p className={C.help}>
                  填了就用这里的密钥；清空后回落到 .env 里的同名变量。Ollama、讯飞星火这类服务把地址和模型名填上即可，
                  不需要密钥的端点留空也行。想用它跑叙事，记得在上面的「模型服务商」里选中对应项并点「保存」。
                </p>
              </div>

              <div>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-[10px] font-bold uppercase tracking-[0.2em] text-[#8a857c]">创造性（温度）</span>
                  <span className="text-xs font-mono">{temp.toFixed(2)}</span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={2}
                  step={0.05}
                  value={temp}
                  onChange={(e) => setTemp(parseFloat(e.target.value))}
                  className="w-full accent-[#262421]"
                />
                <div className="flex justify-between text-[9px] text-[#6f6a62] mt-1">
                  <span>精准</span><span>均衡</span><span>天马行空</span>
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-[10px] font-bold uppercase tracking-[0.2em] text-[#8a857c]">最大 Token 数</span>
                  <span className="text-xs font-mono">{tokens}</span>
                </div>
                <input
                  type="range"
                  min={256}
                  max={8192}
                  step={256}
                  value={tokens}
                  onChange={(e) => setTokens(parseInt(e.target.value, 10))}
                  className="w-full accent-[#262421]"
                />
                <div className="flex justify-between text-[9px] text-[#6f6a62] mt-1">
                  <span>简短</span><span>标准</span><span>扩展</span>
                </div>
              </div>
            </>
          )}

          {tab === 'narrative' && (
            <>
              <div>
                <span className={C.label}>叙事风格</span>
                <div className="grid grid-cols-3 gap-2">
                  {STYLE_OPTIONS.map((o) => (
                    <button
                      key={o.id || 'auto'}
                      type="button"
                      onClick={() => setNarrStyle(o.id)}
                      data-testid={`settings-style-${o.id || 'auto'}`}
                      className={C.option(narrStyle === o.id)}
                    >
                      {o.label}
                    </button>
                  ))}
                </div>
                <p className={C.help}>只是语气与句式提示，和写作指令叠加使用，不会改变规则判定。</p>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <span className={C.label}>人称</span>
                  <select
                    value={narrPerspective}
                    onChange={(e) => setNarrPerspective(e.target.value)}
                    className={C.input}
                  >
                    {PERSPECTIVE_OPTIONS.map((o) => (
                      <option key={o.id || 'auto'} value={o.id}>{o.label}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <span className={C.label}>篇幅</span>
                  <select
                    value={narrLength}
                    onChange={(e) => setNarrLength(e.target.value)}
                    className={C.input}
                  >
                    {LENGTH_OPTIONS.map((o) => (
                      <option key={o.id || 'auto'} value={o.id}>{o.label}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <span className={C.label}>语气参考（可选）</span>
                <input
                  type="text"
                  value={narrHint}
                  maxLength={200}
                  onChange={(e) => setNarrHint(e.target.value)}
                  placeholder="例如：像说书人，句子短促，少用成语"
                  className={C.input}
                />
              </div>

              <div className="space-y-2">
                <label className="flex items-center gap-2 text-[11px] text-[#5c574f]">
                  <input
                    type="checkbox"
                    checked={showRules}
                    onChange={(e) => setShowRules(e.target.checked)}
                    className="accent-[#262421]"
                  />
                  在叙事里点出判定结果（例如「察觉检定失败」）
                </label>
                <label className="flex items-center gap-2 text-[11px] text-[#5c574f]">
                  <input
                    type="checkbox"
                    checked={allowOoc}
                    onChange={(e) => setAllowOoc(e.target.checked)}
                    className="accent-[#262421]"
                  />
                  允许场外提示（用 [] 包裹，用于提问或调整方向）
                </label>
              </div>

              <div>
                <span className={C.label}>采样参数（留空跟随世界/预设）</span>
                <div className="grid grid-cols-3 gap-2">
                  {[
                    { label: 'top_p', value: topP, set: setTopP, placeholder: '0-1' },
                    { label: '存在惩罚', value: presence, set: setPresence, placeholder: '-2~2' },
                    { label: '频率惩罚', value: frequency, set: setFrequency, placeholder: '-2~2' },
                  ].map((field) => (
                    <label key={field.label} className="block">
                      <span className="block text-[9px] uppercase tracking-[0.15em] text-[#6f6a62] mb-1">
                        {field.label}
                      </span>
                      <input
                        type="text"
                        inputMode="decimal"
                        value={field.value}
                        onChange={(e) => field.set(e.target.value)}
                        placeholder={field.placeholder}
                        className={C.input}
                      />
                    </label>
                  ))}
                </div>
                <p className={C.help}>
                  只有填了才会覆盖世界自带的采样值；温度与最大 token 在「模型」页。
                </p>
              </div>
            </>
          )}

          {tab === 'search' && (
            <>
              <div className={`rounded-xl border p-4 ${C.card}`}>
                <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-[#8a857c] mb-2">
                  联网检索
                </div>
                <p className={C.help + ' mt-0 mb-4'}>
                  所有生成入口（快速生成、世界生成、剧本作者）默认先检索再生成；
                  这里改的是后端实际使用的搜索引擎与上限，保存后立即生效，重启后仍保留。
                </p>

                <label className="block mb-4">
                  <span className={C.label}>搜索方式</span>
                  <select
                    value={searchEngine}
                    onChange={(e) => setSearchEngine(e.target.value)}
                    data-testid="settings-search-engine"
                    className={C.input}
                  >
                    <option value="auto">自动（DuckDuckGo → Bing）</option>
                    <option value="duckduckgo">DuckDuckGo</option>
                    <option value="bing">Bing</option>
                    <option value="custom">自定义 SearxNG / 兼容端点</option>
                  </select>
                </label>

                <div className="grid grid-cols-2 gap-3">
                  <label>
                    <span className={C.label}>结果数（1～10）</span>
                    <input
                      type="number"
                      min="1"
                      max="10"
                      step="1"
                      value={searchMax}
                      onChange={(e) => setSearchMax(e.target.value)}
                      data-testid="settings-search-max"
                      className={C.input}
                    />
                  </label>
                  <label>
                    <span className={C.label}>超时秒数（1～60）</span>
                    <input
                      type="number"
                      min="1"
                      max="60"
                      step="0.5"
                      value={searchTimeout}
                      onChange={(e) => setSearchTimeout(e.target.value)}
                      data-testid="settings-search-timeout"
                      className={C.input}
                    />
                  </label>
                </div>

                <label className="block mt-4">
                  <span className={C.label}>自定义端点（可选）</span>
                  <input
                    type="url"
                    value={searchBaseUrl}
                    onChange={(e) => setSearchBaseUrl(e.target.value)}
                    maxLength={500}
                    placeholder="https://searxng.example.com"
                    data-testid="settings-search-base-url"
                    className={C.input}
                  />
                </label>
                <p className={C.help}>
                  留空则使用后端 .env / 内置默认。选择「自定义」时必须填写可访问的 http(s) 地址。
                  检索为空或失败时，生成仍按你的原提示继续，并可在结果旁补充关键词重试。
                </p>
                {searchError && (
                  <p className="text-[11px] text-rose-600 mt-3" data-testid="settings-search-error">{searchError}</p>
                )}
              </div>
            </>
          )}

          {tab === 'writing' && (
            <>
              <div className={`rounded-xl border p-4 ${C.card}`}>
                <div className="flex items-center gap-2 mb-2">
                  <PenLine size={14} />
                  <span className="text-[10px] font-bold uppercase tracking-[0.2em] text-[#8a857c]">全局写作指令</span>
                </div>
                <textarea
                  data-testid="settings-directive"
                  value={directive}
                  onChange={(e) => setDirective(e.target.value)}
                  rows={7}
                  maxLength={4000}
                  placeholder="例如：第三人称、冷峻短句，不写内心独白；每次回应不超过三段。"
                  className={C.input + ' leading-relaxed resize-y min-h-[140px]'}
                />
                <p className={C.help}>
                  追加在系统规则之后、随每次叙事发送，立刻生效：作为文风与人称约束，但不会推翻规则判定
                  （奖励、伤害、事件结果仍由规则决定）。{directive.length}/4000
                </p>
              </div>

              <div className={`rounded-xl border p-4 ${C.card}`}>
                <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-[#8a857c] mb-2">
                  本世界专属指令（可选）
                </div>
                {activeScenarioId ? (
                  <>
                    <textarea
                      data-testid="settings-world-directive"
                      value={worldDirective}
                      onChange={(e) => setWorldDirective(e.target.value)}
                      rows={5}
                      maxLength={4000}
                      placeholder="留空则跟随全局写作指令。"
                      className={C.input + ' leading-relaxed resize-y min-h-[110px]'}
                    />
                    <p className={C.help}>
                      只影响当前世界；填写后覆盖全局指令。在「世界工坊 → 运行模式」里也能改。
                    </p>
                  </>
                ) : (
                  <p className={C.help}>
                    当前不在某个世界里：从首页选一个世界（或进入游戏）后，这里会多出一份只属于那个世界的指令。
                  </p>
                )}
                {directiveNotice && <p className="text-[10px] mt-2 text-emerald-700">{directiveNotice}</p>}
              </div>
            </>
          )}
        </div>

        <div className="flex items-center justify-between gap-3 px-6 py-4 border-t border-[#e2ded6]">
          <span className="text-[10px] text-[#6f6a62]">
            设置保存到后端，换浏览器或换设备后依然生效。
          </span>
          <div className="flex items-center gap-2">
            <button type="button" onClick={onClose} className={C.ghost}>关闭</button>
            <button
              type="button"
              onClick={handleSave}
              disabled={busy}
              data-testid="settings-save"
              className={C.primary + ' inline-flex items-center gap-2'}
            >
              <Save size={13} />
              {saved ? '已保存' : busy ? '保存中…' : '保存设置'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
