import { useEffect, useRef, useState } from 'react'
import { useGameStore } from '../store'
import {
  updateCampaignSettings, updateContentPolicy, updateModelRoute, fetchContentPolicy,
  fetchPrefs, savePrefs, fetchPlayConfig, savePlayConfig,
  fetchProviders, saveProvider, forgetProvider, testProvider,
} from '../api'
import { Settings, X, Save } from 'lucide-react'
import { applyTheme, currentTheme } from '../lib/theme'
import { readApiToken, writeApiToken } from '../main.jsx'
import { C, PROVIDERS, NAV_ITEMS } from './settings/constants.js'
import { narratorStyleText } from '../lib/narratorStyle.js'
import { parseBoundedNumber } from './settings/validation.js'
import SettingsNav from './settings/SettingsNav.jsx'
import GeneralPage from './settings/pages/GeneralPage.jsx'
import ApiPage from './settings/pages/ApiPage.jsx'
import SearchPage from './settings/pages/SearchPage.jsx'
import NarrativePage from './settings/pages/NarrativePage.jsx'

// 选项参数的默认值与后端 _suggestion_settings 保持一致：留空保存时写回
// 默认值，用户清空输入就等同于恢复默认，不会留下一个删不掉的旧数字。
const EMPTY_SUGGESTIONS = {
  count: '',
  temperature: '',
  maxTokens: '',
  timeout: '',
  extraRules: '',
  allowSpeech: true,
  allowInvestigate: true,
  useStory: true,
}

/**
 * 设置面板。两个用途共用一个组件：
 * - 游戏内（sidebar / tool dock）：可以额外保存「战斗模式」，因为那是战役级开关；
 * - 首页 / 新建世界 / 角色库：只有全局设置，不显示战役开关。
 *
 * 渲染按大类拆到 ./settings/pages/ 下；本文件只保留共享状态、读取与保存流程。
 */
export default function SettingsPanel({ onClose, activeScenarioId }) {
  const {
    llmProvider, llmModel, temperature, maxTokens, combatEnabled,
    nsfwMode, refusalFallback, activeCampaignId, updateSettings,
  } = useGameStore()
  const [activeItem, setActiveItem] = useState('general')
  const [searchErrorField, setSearchErrorField] = useState('')
  const contentRef = useRef(null)
  const [provider, setProvider] = useState(llmProvider)
  const [model, setModel] = useState(llmModel)
  // 全局模型默认值没有界面入口后仍要原样写回，避免保存设置时把旧值改掉。
  const temp = temperature
  const tokens = maxTokens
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
  const [narrTemp, setNarrTemp] = useState('')
  const [narrTokens, setNarrTokens] = useState('')
  const [topP, setTopP] = useState('')
  const [presence, setPresence] = useState('')
  const [frequency, setFrequency] = useState('')
  // 可点选项：条数/温度/输出上限/超时/额外要求 + 三个类型开关。
  const [suggestions, setSuggestions] = useState(EMPTY_SUGGESTIONS)
  const [extraRules, setExtraRules] = useState('')
  const [narrativeError, setNarrativeError] = useState('')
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

  const updateSuggestion = (key, value) => {
    setSuggestions((prev) => ({ ...prev, [key]: value }))
  }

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
        if (typeof prefs.narrator_style === 'string') setNarrStyle(narratorStyleText(prefs.narrator_style))
        if (typeof prefs.narrator_perspective === 'string') setNarrPerspective(prefs.narrator_perspective)
        if (typeof prefs.narrator_length === 'string') setNarrLength(prefs.narrator_length)
        if (typeof prefs.narrator_language_hint === 'string') setNarrHint(prefs.narrator_language_hint)
        setShowRules(!!prefs.narrator_show_rules)
        setAllowOoc(!!prefs.narrator_allow_ooc)
        if (prefs.narrator_temperature != null) setNarrTemp(String(prefs.narrator_temperature))
        if (prefs.narrator_max_tokens != null) setNarrTokens(String(prefs.narrator_max_tokens))
        if (prefs.top_p != null) setTopP(String(prefs.top_p))
        if (prefs.presence_penalty != null) setPresence(String(prefs.presence_penalty))
        if (prefs.frequency_penalty != null) setFrequency(String(prefs.frequency_penalty))
        setSuggestions({
          ...EMPTY_SUGGESTIONS,
          count: prefs.suggestions_count != null ? String(prefs.suggestions_count) : '',
          temperature: prefs.suggestions_temperature != null ? String(prefs.suggestions_temperature) : '',
          maxTokens: prefs.suggestions_max_tokens != null ? String(prefs.suggestions_max_tokens) : '',
          timeout: prefs.suggestions_timeout != null ? String(prefs.suggestions_timeout) : '',
          extraRules: typeof prefs.suggestions_extra_rules === 'string' ? prefs.suggestions_extra_rules : '',
          allowSpeech: prefs.suggestions_allow_speech !== false,
          allowInvestigate: prefs.suggestions_allow_investigate !== false,
          useStory: prefs.suggestions_use_story !== false,
        })
        if (typeof prefs.narrator_extra_rules === 'string') setExtraRules(prefs.narrator_extra_rules)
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

  useEffect(() => {
    contentRef.current?.scrollTo({ top: 0 })
  }, [activeItem])

  const providerRow = (id) => providers.find((p) => p && p.id === id) || null

  const saveKey = async (id) => {
    setProviderBusy(id)
    setProviderMsg({ id: '', kind: '', text: '' })
    try {
      const requestBody = {}
      const key = (keyDraft[id] || '').trim()
      if (key) requestBody.apiKey = key
      if (id === 'local' || id === 'custom') {
        requestBody.baseUrl = (urlDraft[id] || '').trim()
        // 模型名跟着地址一起存：自定义端点发的是这个名字，缺了它路由就没有
        // 可用的默认模型，设置面板也永远读不回它。
        requestBody.model = (modelDraft[id] || '').trim()
      }
      const list = await saveProvider(id, requestBody)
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
    setNarrativeError('')
    const maxResults = Number.parseInt(searchMax, 10)
    const timeoutSeconds = Number.parseFloat(searchTimeout)
    const baseUrl = searchBaseUrl.trim()
    if (!Number.isInteger(maxResults) || maxResults < 1 || maxResults > 10) {
      setSearchError('检索结果数必须是 1～10 的整数。')
      setSearchErrorField('search-max')
      setActiveItem('search')
      return
    }
    if (!Number.isFinite(timeoutSeconds) || timeoutSeconds < 1 || timeoutSeconds > 60) {
      setSearchError('检索超时必须是 1～60 秒。')
      setSearchErrorField('search-timeout')
      setActiveItem('search')
      return
    }
    if (baseUrl && !/^https?:\/\/[^\s]+$/i.test(baseUrl)) {
      setSearchError('自定义端点必须为空，或以 http:// / https:// 开头的地址。')
      setSearchErrorField('search-base-url')
      setActiveItem('search')
      return
    }
    setSearchError('')
    setSearchErrorField('')
    // 叙事采样：空串表示跟随世界/预设（保存时写 null 删除旧覆盖），非法值停在本页。
    const parsedNarrTemp = parseBoundedNumber(narrTemp, { min: 0, max: 2 })
    if (!parsedNarrTemp.ok) {
      setNarrativeError(`叙事温度${parsedNarrTemp.error}。`)
      setActiveItem('narrative')
      return
    }
    const parsedNarrTokens = parseBoundedNumber(narrTokens, { min: 60, max: 200000, integer: true })
    if (!parsedNarrTokens.ok) {
      setNarrativeError(`叙事最大 Token${parsedNarrTokens.error}。`)
      setActiveItem('narrative')
      return
    }
    const parsedTopP = parseBoundedNumber(topP, { min: 0, max: 1 })
    if (!parsedTopP.ok) {
      setNarrativeError(`top_p${parsedTopP.error}。`)
      setActiveItem('narrative')
      return
    }
    const parsedPresence = parseBoundedNumber(presence, { min: -2, max: 2 })
    if (!parsedPresence.ok) {
      setNarrativeError(`存在惩罚${parsedPresence.error}。`)
      setActiveItem('narrative')
      return
    }
    const parsedFrequency = parseBoundedNumber(frequency, { min: -2, max: 2 })
    if (!parsedFrequency.ok) {
      setNarrativeError(`频率惩罚${parsedFrequency.error}。`)
      setActiveItem('narrative')
      return
    }
    // 选项参数：空串保存默认值，非法值停在本页并指出具体字段。
    const parsedCount = parseBoundedNumber(suggestions.count, { min: 2, max: 5, integer: true, fallback: 3 })
    if (!parsedCount.ok) {
      setNarrativeError(`选项条数${parsedCount.error}。`)
      setActiveItem('narrative')
      return
    }
    const parsedSuggestionTemperature = parseBoundedNumber(suggestions.temperature, { min: 0, max: 2, fallback: 0.8 })
    if (!parsedSuggestionTemperature.ok) {
      setNarrativeError(`选项温度${parsedSuggestionTemperature.error}。`)
      setActiveItem('narrative')
      return
    }
    const parsedSuggestionTokens = parseBoundedNumber(suggestions.maxTokens, { min: 60, max: 2000, integer: true, fallback: 400 })
    if (!parsedSuggestionTokens.ok) {
      setNarrativeError(`选项最大输出${parsedSuggestionTokens.error}。`)
      setActiveItem('narrative')
      return
    }
    const parsedSuggestionTimeout = parseBoundedNumber(suggestions.timeout, { min: 2, max: 120, fallback: 12 })
    if (!parsedSuggestionTimeout.ok) {
      setNarrativeError(`选项超时${parsedSuggestionTimeout.error}。`)
      setActiveItem('narrative')
      return
    }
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
      narrator_style: narrStyle.slice(0, 60),
      narrator_perspective: narrPerspective,
      narrator_length: narrLength,
      narrator_language_hint: narrHint.slice(0, 40),
      narrator_extra_rules: extraRules.slice(0, 4000),
      narrator_show_rules: showRules,
      narrator_allow_ooc: allowOoc,
      narrator_temperature: narrTemp.trim() === '' ? null : parsedNarrTemp.value,
      narrator_max_tokens: narrTokens.trim() === '' ? null : parsedNarrTokens.value,
      top_p: topP.trim() === '' ? null : parsedTopP.value,
      presence_penalty: presence.trim() === '' ? null : parsedPresence.value,
      frequency_penalty: frequency.trim() === '' ? null : parsedFrequency.value,
      suggestions_count: parsedCount.value,
      suggestions_temperature: parsedSuggestionTemperature.value,
      suggestions_max_tokens: parsedSuggestionTokens.value,
      suggestions_timeout: parsedSuggestionTimeout.value,
      suggestions_extra_rules: suggestions.extraRules.slice(0, 600),
      suggestions_allow_speech: suggestions.allowSpeech,
      suggestions_allow_investigate: suggestions.allowInvestigate,
      suggestions_use_story: suggestions.useStory,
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
  const renderItem = () => {
    switch (activeItem) {
      case 'general':
        return (
          <GeneralPage
            theme={theme}
            setTheme={setTheme}
            nsfw={nsfw}
            setNsfw={setNsfw}
            refusalFallbackOn={refusalFallbackOn}
            setRefusalFallbackOn={setRefusalFallbackOn}
            combat={combat}
            setCombat={setCombat}
            hasCampaign={!!activeCampaignId}
          />
        )
      case 'api':
        return (
          <ApiPage
            apiToken={apiToken}
            setApiToken={setApiToken}
            provider={provider}
            availableProviders={availableProviders}
            onProviderChange={handleProviderChange}
            model={model}
            customModel={customModel}
            setCustomModel={setCustomModel}
            setModel={setModel}
            currentProviderModels={currentProviderModels}
            modelError={modelError}
            providerRow={providerRow}
            keyDraft={keyDraft}
            setKeyDraft={setKeyDraft}
            urlDraft={urlDraft}
            setUrlDraft={setUrlDraft}
            modelDraft={modelDraft}
            setModelDraft={setModelDraft}
            providerBusy={providerBusy}
            providerMsg={providerMsg}
            saveKey={saveKey}
            probeKey={probeKey}
            clearKey={clearKey}
          />
        )
      case 'search':
        return (
          <SearchPage
            searchEngine={searchEngine}
            setSearchEngine={setSearchEngine}
            searchMax={searchMax}
            setSearchMax={setSearchMax}
            searchTimeout={searchTimeout}
            setSearchTimeout={setSearchTimeout}
            searchBaseUrl={searchBaseUrl}
            setSearchBaseUrl={setSearchBaseUrl}
            maxError={searchErrorField === 'search-max' ? searchError : ''}
            timeoutError={searchErrorField === 'search-timeout' ? searchError : ''}
            baseUrlError={searchErrorField === 'search-base-url' ? searchError : ''}
          />
        )
      case 'narrative':
        return (
          <NarrativePage
            directive={directive}
            setDirective={setDirective}
            activeScenarioId={activeScenarioId}
            worldDirective={worldDirective}
            setWorldDirective={setWorldDirective}
            directiveNotice={directiveNotice}
            extraRules={extraRules}
            setExtraRules={setExtraRules}
            narrStyle={narrStyle}
            setNarrStyle={setNarrStyle}
            narrPerspective={narrPerspective}
            setNarrPerspective={setNarrPerspective}
            narrLength={narrLength}
            setNarrLength={setNarrLength}
            narrHint={narrHint}
            setNarrHint={setNarrHint}
            showRules={showRules}
            setShowRules={setShowRules}
            allowOoc={allowOoc}
            setAllowOoc={setAllowOoc}
            narrTemp={narrTemp}
            setNarrTemp={setNarrTemp}
            narrTokens={narrTokens}
            setNarrTokens={setNarrTokens}
            topP={topP}
            setTopP={setTopP}
            presence={presence}
            setPresence={setPresence}
            frequency={frequency}
            setFrequency={setFrequency}
            suggestions={suggestions}
            onSuggestionsChange={updateSuggestion}
            error={narrativeError}
          />
        )
      default:
        return null
    }
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/50 p-3 sm:p-6">
      <div
        data-testid="settings-panel"
        className={'w-full max-w-4xl max-h-[92vh] flex flex-col overflow-hidden rounded-2xl border shadow-[0_24px_60px_-30px_rgba(24,20,16,0.5)] ' + C.panel}
      >
        <div className="flex items-center justify-between gap-4 px-5 sm:px-8 py-4 sm:py-5 border-b border-[#e2ded6]">
          <div className="flex items-center gap-3">
            <Settings size={20} />
            <h2 className="text-lg font-bold tracking-[0.14em] uppercase">设置</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭设置"
            data-testid="settings-close"
            className="text-[#8a857c] hover:text-[#1a1a1a] transition-colors p-1"
          >
            <X size={22} />
          </button>
        </div>

        <div className="flex-1 min-h-0 flex">
          <aside className="hidden md:flex w-56 shrink-0 flex-col border-r border-[#e2ded6] overflow-y-auto custom-scrollbar px-3 py-5">
            <SettingsNav items={NAV_ITEMS} activeItem={activeItem} onSelect={setActiveItem} />
          </aside>

          <div className="flex-1 min-w-0 flex flex-col">
            <div className="md:hidden px-5 pt-4 pb-3 border-b border-[#e2ded6]">
              <label htmlFor="settings-item-select" className={C.label}>设置大类</label>
              <select
                id="settings-item-select"
                data-testid="settings-item-select"
                value={activeItem}
                onChange={(e) => setActiveItem(e.target.value)}
                className={C.input}
              >
                {NAV_ITEMS.map((item) => (
                  <option key={item.id} value={item.id}>{item.label}</option>
                ))}
              </select>
            </div>

            <div ref={contentRef} data-testid="settings-content" className="flex-1 overflow-y-auto custom-scrollbar px-5 sm:px-7 py-5 sm:py-6">
              {modelError && activeItem !== 'api' && (
                <div className="mb-5 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
                  {modelError}
                </div>
              )}
              {renderItem()}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 px-5 sm:px-8 py-4 border-t border-[#e2ded6]">
          <span className="text-xs text-[#6f6a62]">
            设置保存到后端，换浏览器或换设备后依然生效。
          </span>
          <div className="flex items-center gap-2.5">
            <button type="button" onClick={onClose} className={C.ghost}>关闭</button>
            <button
              type="button"
              onClick={handleSave}
              disabled={busy}
              data-testid="settings-save"
              className={C.primary + ' inline-flex items-center gap-2'}
            >
              <Save size={15} />
              {saved ? '已保存' : busy ? '保存中…' : '保存设置'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
