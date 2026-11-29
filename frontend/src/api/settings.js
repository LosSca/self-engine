// 设置、服务商密钥、模型路由与意图学习表。
import { BASE, V1, jsonOrThrow } from './client.js'

export async function checkNeo4j() {
  try {
    const r = await fetch(`${BASE}/health/neo4j`)
    if (!r.ok) return false
    const data = await r.json()
    return data.status === 'ok'
  } catch {
    return false
  }
}

/**
 * Push the content-policy switch to the backend router.
 *
 * Only the policy lives here: provider/model/temperature are applied to the
 * store and forwarded with each request, so sending them would overwrite the
 * live router configuration with whatever the panel happened to show.
 */
export async function updateContentPolicy({ nsfwMode, refusalFallback }) {
  const body = { content_policy: nsfwMode ? 'nsfw' : 'standard' }
  if (refusalFallback != null) body.local_fallback_on_refusal = !!refusalFallback
  const r = await fetch(`${BASE}/settings`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  return jsonOrThrow(r, '保存内容策略失败')
}

export async function fetchContentPolicy() {
  const r = await fetch(`${BASE}/settings`)
  return jsonOrThrow(r, '读取内容策略失败')
}

/**
 * 用户设置的后端副本：让换浏览器、换设备（含桌面壳的独立 WebView 配置）
 * 之后仍读到同一套服务商、温度、主题与写作指令。
 */
export async function fetchPrefs() {
  const r = await fetch(`${BASE}/prefs`)
  return jsonOrThrow(r, '读取设置失败')
}

// ------------------------------------------------------------ 模型服务商密钥
// Keys are written to the backend and never read back: the list only says
// whether one exists and where it came from (settings vs .env).
export async function fetchProviders() {
  const r = await fetch(`${BASE}/providers`)
  const data = await jsonOrThrow(r, '读取模型服务商失败')
  return Array.isArray(data?.providers) ? data.providers : []
}

export async function saveProvider(provider, { apiKey, baseUrl, model } = {}) {
  const body = {}
  if (apiKey !== undefined) body.api_key = apiKey
  if (baseUrl !== undefined) body.base_url = baseUrl
  if (model !== undefined) body.model = model
  const r = await fetch(`${BASE}/providers/${encodeURIComponent(provider)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  const data = await jsonOrThrow(r, '保存密钥失败')
  return Array.isArray(data?.providers) ? data.providers : []
}

export async function forgetProvider(provider) {
  const r = await fetch(`${BASE}/providers/${encodeURIComponent(provider)}`, { method: 'DELETE' })
  const data = await jsonOrThrow(r, '清除密钥失败')
  return Array.isArray(data?.providers) ? data.providers : []
}

export async function testProvider(provider, model = '') {
  const r = await fetch(`${BASE}/providers/${encodeURIComponent(provider)}/test`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ model: model || null }),
  })
  const data = await jsonOrThrow(r, '连接测试失败')
  return data
}

export async function savePrefs(values) {
  const r = await fetch(`${BASE}/prefs`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(values || {}),
  })
  return jsonOrThrow(r, '保存设置失败')
}

// ---- 意图学习表（/api/intent）----
// 顾问模型每读懂一句话就写一行：动作 + 指向目标的原文片段。面板可以列出、
// 手工补充、纠正和删除；写入后同一句话不再调用模型。
export async function fetchIntentLearnings(scope = '', limit = 200) {
  const params = new URLSearchParams()
  if (scope) params.set('scope', scope)
  params.set('limit', String(limit))
  const r = await fetch(`${BASE}/intent?${params.toString()}`)
  const data = await jsonOrThrow(r, '读取学习表失败')
  return Array.isArray(data?.learnings) ? data.learnings : []
}

export async function addIntentLearning(body) {
  const r = await fetch(`${BASE}/intent`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body || {}),
  })
  return jsonOrThrow(r, '新增学习记录失败')
}

export async function updateIntentLearning(id, patch) {
  const r = await fetch(`${BASE}/intent/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch || {}),
  })
  return jsonOrThrow(r, '修改学习记录失败')
}

export async function deleteIntentLearning(id) {
  const r = await fetch(`${BASE}/intent/${id}`, { method: 'DELETE' })
  return jsonOrThrow(r, '删除学习记录失败')
}

export async function clearIntentLearnings(scope) {
  const r = await fetch(`${BASE}/intent?scope=${encodeURIComponent(scope)}`, { method: 'DELETE' })
  return jsonOrThrow(r, '清空学习表失败')
}

/**
 * Which provider answers the narrative call.
 *
 * The custom OpenAI-compatible endpoint is selected through provider "openai":
 * the backend checks for `CUSTOM_LLM_BASE_URL` in .env and, when it is set,
 * sends the chosen model there instead of to OpenAI. Nothing secret leaves the
 * browser — the key stays in the backend's .env.
 */
export async function updateModelRoute({ provider, model, temperature, maxTokens }) {
  const body = { provider }
  if (model) body.model = model
  if (temperature != null) body.temperature = temperature
  if (maxTokens != null) body.max_tokens = maxTokens
  const r = await fetch(`${BASE}/settings`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  return jsonOrThrow(r, '保存模型设置失败')
}

export async function fetchModelPresets() {
  const r = await fetch(`${V1}/model-presets`)
  return jsonOrThrow(r, '读取模型预设失败')
}

export async function createModelPreset(data) {
  const r = await fetch(`${V1}/model-presets`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  return jsonOrThrow(r, '创建模型预设失败')
}

export async function updateModelPreset(presetId, patch) {
  const r = await fetch(`${V1}/model-presets/${presetId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
  return jsonOrThrow(r, '更新模型预设失败')
}

export async function deleteModelPreset(presetId) {
  const r = await fetch(`${V1}/model-presets/${presetId}`, { method: 'DELETE' })
  return jsonOrThrow(r, '删除模型预设失败')
}

/** Which model answers each agent role (keys are never sent by the API). */
export async function getAgents() {
  const r = await fetch(`${V1}/agents`)
  return jsonOrThrow(r, '读取 Agent 路由失败')
}
