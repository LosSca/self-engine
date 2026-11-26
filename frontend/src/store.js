import { create } from 'zustand'
import { fetchPrefs } from './api'

const OPENAI_MODEL = 'gpt-5.6-sol'
const MESSAGES_KEY = 'lunar_messages'
const SCENARIO_KEY = 'lunar_activeScenario'
const CAMPAIGN_KEY = 'lunar_activeCampaignId'
const SETTINGS_KEY = 'lunar_settings'
const SETTINGS_STAMP_KEY = 'lunar_settingsUpdatedAt'

const normalizeSettings = (settings) => (
  settings?.llmProvider === 'openai'
    ? { ...settings, llmModel: OPENAI_MODEL }
    : settings
)

// localStorage 只做「写穿」。每个 key 独立读取：损坏的一项（JSON 被截断、
// 配额满、隐私模式禁用存储）只丢自己，不会让整段存档都恢复不了。
const readJson = (key) => {
  let raw = null
  try {
    raw = localStorage.getItem(key)
  } catch {
    return { ok: false, value: null }
  }
  if (raw == null || raw === '') return { ok: true, value: null }
  try {
    return { ok: true, value: JSON.parse(raw) }
  } catch {
    return { ok: false, value: null }
  }
}

const readText = (key) => {
  try {
    return { ok: true, value: localStorage.getItem(key) }
  } catch {
    return { ok: false, value: null }
  }
}

const writeJson = (key, value) => {
  try {
    localStorage.setItem(key, JSON.stringify(value))
    return true
  } catch {
    return false
  }
}

const writeText = (key, value) => {
  try {
    localStorage.setItem(key, value)
    return true
  } catch {
    return false
  }
}

const removeKey = (key) => {
  try {
    localStorage.removeItem(key)
  } catch {
    /* 存储不可用时内存态才是真相；清不掉旧副本也不影响本次会话。 */
  }
}

// 流式叙事每来一个 delta 都写一次 localStorage 会让主线程随 token 抖动
// （序列化整段历史 + 同步磁盘写）。追加只改内存，流结束（setStreaming(false)）
// 时一次落盘。
const writeMessages = (messages) => writeJson(MESSAGES_KEY, messages)

// 服务端 prefs 的 updated_at 是 datetime.utcnow() 的裸时间，本地戳是带 Z 的
// ISO 字符串；统一按 UTC 解析成毫秒再比较，不能直接比字符串。
const toTime = (value) => {
  if (!value) return 0
  const text = String(value)
  const withZone = /([zZ]|[+-]\d\d:?\d\d)$/.test(text) ? text : `${text}Z`
  const stamp = Date.parse(withZone)
  return Number.isFinite(stamp) ? stamp : 0
}

const restoredSettings = (raw) => {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {}
  const s = normalizeSettings(raw)
  const restored = {}
  if (s.llmProvider) restored.llmProvider = s.llmProvider
  if (s.llmModel) restored.llmModel = s.llmModel
  if (s.temperature != null) restored.temperature = s.temperature
  if (s.maxTokens != null) restored.maxTokens = s.maxTokens
  if (s.combatEnabled != null) restored.combatEnabled = s.combatEnabled
  if (s.nsfwMode != null) restored.nsfwMode = s.nsfwMode
  if (s.refusalFallback != null) restored.refusalFallback = s.refusalFallback
  return restored
}

export const useGameStore = create((set) => ({
  // Scenario state
  scenarios: [],
  activeScenario: null,
  activeCampaignId: null,

  // Narrative state
  messages: [],
  isStreaming: false,
  combatMode: false,

  // Devtools: last turn's LLM token usage summary (FASE 0 instrumentation)
  lastUsage: null,
  // Devtools: rolling history of per-turn LLM call traces (input + output + usage)
  traces: [],

  // Journal state
  journal: [],

  // Inventory state
  inventory: [],

  // Settings
  llmProvider: 'deepseek',
  llmModel: 'deepseek-v4-flash',
  temperature: 0.85,
  maxTokens: 2000,
  combatEnabled: true,
  // NSFW mode: narration (and every other model call) prefers the local model,
  // and an upstream refusal is retried there once. Stored per browser and
  // pushed to the backend router from the settings panel.
  nsfwMode: false,
  refusalFallback: true,

  // Actions
  setScenarios: (scenarios) => set({ scenarios }),
  setActiveScenario: (scenario) => {
    writeJson(SCENARIO_KEY, scenario)
    return set({ activeScenario: scenario })
  },
  setActiveCampaignId: (id) => {
    writeText(CAMPAIGN_KEY, id)
    return set({ activeCampaignId: id })
  },
  setStreaming: (isStreaming) => set((s) => {
    // 叙述结束才把整段消息写盘；中途每个 delta 只更新内存。
    if (!isStreaming) writeMessages(s.messages)
    return { isStreaming }
  }),
  setCombatMode: (combatMode) => set({ combatMode }),
  setLastUsage: (lastUsage) => set({ lastUsage }),
  pushTrace: (entries) =>
    set((s) => {
      if (!entries?.length) return {}
      const key = `tr${Date.now()}-${s.traces.length + 1}`
      const label = `turn ${s.traces.length + 1}`
      const next = [...s.traces, { key, label, entries }]
      // Cap history; traces carry full prompt bodies.
      return { traces: next.slice(-25) }
    }),
  clearTraces: () => set({ traces: [] }),
  setTraces: (traces) => set({ traces: Array.isArray(traces) ? traces.slice(-25) : [] }),

  appendMessage: (msg) =>
    set((s) => {
      const updated = [...s.messages, msg]
      writeMessages(updated)
      return { messages: updated }
    }),

  // 一次性追加多条（例如从后端拉回整段历史）：只写一次盘，而不是每条一次。
  appendMessages: (list) =>
    set((s) => {
      if (!Array.isArray(list) || list.length === 0) return {}
      const updated = [...s.messages, ...list]
      writeMessages(updated)
      return { messages: updated }
    }),

  appendToLastMessage: (chunk) =>
    set((s) => {
      const messages = [...s.messages]
      const last = messages[messages.length - 1]
      if (last && last.role === 'assistant') {
        messages[messages.length - 1] = { ...last, content: last.content + chunk }
      } else {
        messages.push({ role: 'assistant', content: chunk })
      }
      // 流式中间态不落盘：结束（setStreaming(false)）时统一写。
      return { messages }
    }),

  persistMessages: () =>
    set((s) => {
      writeMessages(s.messages)
      return {}
    }),

  setLastMessageImage: (image) =>
    set((s) => {
      const messages = [...s.messages]
      for (let i = messages.length - 1; i >= 0; i--) {
        if (messages[i].role === 'assistant') {
          messages[i] = { ...messages[i], image }
          writeMessages(messages)
          return { messages }
        }
      }
      return {}
    }),

  replaceLastAssistantMessage: (content) =>
    set((s) => {
      const messages = [...s.messages]
      for (let i = messages.length - 1; i >= 0; i--) {
        if (messages[i].role === 'assistant') {
          messages[i] = { ...messages[i], content }
          break
        }
      }
      writeMessages(messages)
      return { messages }
    }),

  popLastPair: () =>
    set((s) => {
      const messages = [...s.messages]
      // Remove last assistant message
      if (messages.length > 0 && messages[messages.length - 1].role === 'assistant') {
        messages.pop()
      }
      // Remove last user message
      if (messages.length > 0 && messages[messages.length - 1].role === 'user') {
        messages.pop()
      }
      writeMessages(messages)
      return { messages }
    }),

  clearMessages: () => {
    removeKey(MESSAGES_KEY)
    return set({ messages: [] })
  },

  addJournalEntry: (entry) =>
    set((s) => ({ journal: [...s.journal, entry] })),

  setJournal: (journal) => set({ journal }),

  setInventory: (inventory) => set({ inventory }),
  addInventoryItem: (item) =>
    set((s) => ({ inventory: [...s.inventory, item] })),
  updateInventoryItem: (name, status) =>
    set((s) => ({
      inventory: s.inventory.map((i) =>
        i.name === name ? { ...i, status } : i
      ),
    })),

  // options.stamp=false 用于「引擎回报的情境默认值」：它要进本机设置，但不算
  // 用户刚改过，否则这个时间戳会挡住服务端那批更新的设置。
  updateSettings: (settings, options = {}) => {
    const normalized = normalizeSettings(settings)
    const current = readJson(SETTINGS_KEY)
    const merged = normalizeSettings({
      ...(current.ok && current.value ? current.value : {}),
      ...normalized,
    })
    writeJson(SETTINGS_KEY, merged)
    // 本机改动的时刻：与后端 updated_at 比较，决定下次加载谁覆盖谁。
    if (options?.stamp !== false) writeText(SETTINGS_STAMP_KEY, new Date().toISOString())
    return set(normalized)
  },

  // Session persistence
  restoreSession: () => {
    const restored = {}

    // 每个 key 单独容错：一个损坏（比如写到一半断电）不连累其余存档。
    const scenario = readJson(SCENARIO_KEY)
    if (scenario.ok && scenario.value) restored.activeScenario = scenario.value

    const campaign = readText(CAMPAIGN_KEY)
    if (campaign.ok && campaign.value) restored.activeCampaignId = campaign.value

    const messages = readJson(MESSAGES_KEY)
    if (messages.ok && Array.isArray(messages.value)) restored.messages = messages.value

    const settings = readJson(SETTINGS_KEY)
    if (settings.ok && settings.value) Object.assign(restored, restoredSettings(settings.value))

    if (Object.keys(restored).length > 0) set(restored)
    return Object.keys(restored).length > 0
  },

  clearSession: () => {
    removeKey(SCENARIO_KEY)
    removeKey(CAMPAIGN_KEY)
    removeKey(MESSAGES_KEY)
    set({ activeScenario: null, activeCampaignId: null, messages: [], journal: [], inventory: [], traces: [], lastUsage: null })
  },

  // Restore settings on app load (called independently of restoreSession)
  restoreSettings: () => {
    const settings = readJson(SETTINGS_KEY)
    if (!settings.ok || !settings.value) return false
    const restored = restoredSettings(settings.value)
    if (Object.keys(restored).length === 0) return false
    writeJson(SETTINGS_KEY, normalizeSettings(settings.value))
    set(restored)
    return true
  },

  /**
   * 后端保存的设置只在「它比本机更新」时覆盖本地：换浏览器/换设备后依然生效，
   * 但本机刚改过、还没被旧后端记住的设置不会被回滚。
   * 比较依据是本地保存时刻与后端 user_prefs 的最大 updated_at。
   */
  restoreServerSettings: async () => {
    try {
      const data = await fetchPrefs()
      const prefs = data?.prefs || {}
      const localStamp = readText(SETTINGS_STAMP_KEY)
      const serverStamp = data?.updated_at || ''
      if (localStamp.ok && localStamp.value) {
        // 没有后端时间戳（旧后端）时也按本地优先，避免旧值覆盖新改动。
        if (!serverStamp || toTime(serverStamp) <= toTime(localStamp.value)) return false
      }
      const restored = {}
      if (prefs.provider) restored.llmProvider = prefs.provider
      if (prefs.model) restored.llmModel = prefs.model
      if (prefs.custom_model) restored.llmModel = prefs.custom_model
      if (prefs.temperature != null) restored.temperature = prefs.temperature
      if (prefs.max_tokens != null) restored.maxTokens = prefs.max_tokens
      if (prefs.combat_enabled != null) restored.combatEnabled = prefs.combat_enabled
      if (prefs.nsfw_mode != null) restored.nsfwMode = !!prefs.nsfw_mode
      if (prefs.local_fallback_on_refusal != null) {
        restored.refusalFallback = !!prefs.local_fallback_on_refusal
      }
      if (Object.keys(restored).length === 0) return false
      set(restored)
      // 同步回 localStorage，离线时仍有值可读；时间戳记成后端那份，
      // 下次加载不会把同一批值再套一遍。
      const current = readJson(SETTINGS_KEY)
      const merged = normalizeSettings({
        ...(current.ok && current.value ? current.value : {}),
        ...restored,
      })
      writeJson(SETTINGS_KEY, merged)
      writeText(SETTINGS_STAMP_KEY, serverStamp || new Date().toISOString())
      return true
    } catch {
      return false
    }
  },
}))
