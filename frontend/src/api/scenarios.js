// 情景与战役：情景列表、开局预览、草稿/续写、剧本导入导出与 AI 写作。
import { BASE, V1, jsonOrThrow } from './client.js'

export async function fetchScenarios() {
  const r = await fetch(`${BASE}/scenarios/`)
  if (!r.ok) throw new Error('Failed to fetch scenarios')
  return r.json()
}

export async function fetchCampaigns(scenarioId) {
  const r = await fetch(`${BASE}/scenarios/${scenarioId}/campaigns`)
  if (!r.ok) throw new Error('Failed to fetch campaigns')
  return r.json()
}

export async function createCampaign(scenarioId, playerName = '旅人') {
  const r = await fetch(`${BASE}/scenarios/${scenarioId}/campaigns`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ player_name: playerName }),
  })
  if (!r.ok) throw new Error('Failed to create campaign')
  return r.json()
}

export async function deleteCampaign(scenarioId, campaignId) {
  const r = await fetch(`${BASE}/scenarios/${scenarioId}/campaigns/${campaignId}`, {
    method: 'DELETE',
  })
  if (!r.ok) throw new Error('Failed to delete campaign')
  return r.json()
}

export async function deleteScenario(scenarioId) {
  const r = await fetch(`${BASE}/scenarios/${scenarioId}`, {
    method: 'DELETE',
  })
  if (!r.ok) throw new Error('Failed to delete scenario')
  return r.json()
}

export async function importScenario(data) {
  const r = await fetch(`${BASE}/scenarios/import`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  if (!r.ok) {
    const err = new Error('创建情景失败')
    err.status = r.status
    try {
      const body = await r.json()
      err.detail = body.detail
      if (typeof body.detail === 'string') err.message = body.detail
      else if (Array.isArray(body.detail)) {
        err.message = body.detail
          .map((item) => (item.loc ? item.loc.slice(1).join('.') + '：' + item.msg : item.msg))
          .join('；')
      }
    } catch {
      // 响应不是 JSON 时使用默认文案
    }
    throw err
  }
  return r.json()
}

export async function exportScenario(scenarioId, title) {
  const r = await fetch(`${BASE}/scenarios/${scenarioId}/export`)
  if (!r.ok) throw new Error('Failed to export scenario')
  const blob = await r.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = `${title || scenarioId}.json`
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

export async function previewOpening({
  language,
  tone,
  lore,
  directive,
  setup_questions,
  sample_answers,
}) {
  const r = await fetch(`${BASE}/scenarios/preview-opening`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      language: language || 'zh',
      tone: tone || '',
      lore: lore || '',
      directive: directive || '',
      setup_questions: setup_questions || [],
      sample_answers: sample_answers || {},
    }),
  })
  if (!r.ok) throw new Error('Failed to preview opening')
  return r.json()
}

/**
 * 让后端写一段草稿（角色设定 / 世界背景 / 地点 / 势力 / 物品 / 设定）。
 * 没有配模型时后端会回退到模板文本，所以按钮永远不会「死」；此时返回的
 * provider 为 template、search.status 为 skipped，界面必须明确标注「模板兜底」。
 * 默认先联网检索主题，再把检索要点交给模型；`searchQuery` 是用户补充的检索词。
 * @param {{kind: string, topic?: string, context?: string, language?: string, search?: boolean, searchQuery?: string}} req
 * @returns {Promise<{text: string, provider: 'llm'|'template', fallback_reason?: string, search?: object}>}
 */
export async function generateDraft({ kind, topic = '', context = '', language = 'zh', search = true, searchQuery = '' }) {
  const r = await fetch(`${BASE}/scenarios/draft`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind, topic, context, language, search, search_query: searchQuery }),
  })
  if (!r.ok) throw new Error('生成失败')
  return r.json()
}

/**
 * 在作者已写的文字后面续写（不覆盖原文）。
 * @param {{kind: string, text: string, topic?: string, language?: string, search?: boolean, searchQuery?: string}} req
 * @returns {Promise<{text: string, provider: 'llm'|'template', fallback_reason?: string, search?: object}>}
 */
export async function expandDraft({ kind, text, topic = '', language = 'zh', search = true, searchQuery = '' }) {
  const r = await fetch(`${BASE}/scenarios/draft/expand`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind, text, topic, language, search, search_query: searchQuery }),
  })
  if (!r.ok) throw new Error('续写失败')
  return r.json()
}

/**
 * 预览一次联网检索的命中结果，界面上让作者先看清再决定要不要用。
 * @returns {Promise<{results: {title: string, url: string, snippet: string}[], count: number}>}
 */
export async function searchWeb({ query, limit = 5 }) {
  const r = await fetch(`${BASE}/scenarios/draft/search`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, limit }),
  })
  if (!r.ok) throw new Error('检索失败')
  return r.json()
}

export async function regenerateOpening(campaignId) {
  const r = await fetch(`${BASE}/game/${campaignId}/regenerate-opening`, {
    method: 'POST',
  })
  if (!r.ok) {
    const err = new Error('Failed to regenerate opening')
    err.status = r.status
    try {
      err.detail = (await r.json()).detail
    } catch { /* optional */ }
    throw err
  }
  return r.json()
}

export async function authorScenario({
  prompt,
  scenarioId = '',
  title = '',
  presetId = '',
  language = '中文',
  locationCount = 6,
  save = true,
  search = true,
  searchQuery = '',
} = {}) {
  const r = await fetch(`${V1}/scenarios/author`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      prompt,
      scenario_id: scenarioId,
      title,
      preset_id: presetId,
      language,
      location_count: locationCount,
      save,
      search,
      search_query: searchQuery,
    }),
  })
  return jsonOrThrow(r, '生成剧本失败')
}
