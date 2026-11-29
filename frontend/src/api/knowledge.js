// 知识库与运行模式（/api/v1）：知识分层、条目、上下文预览与记忆提取。
import { V1, jsonOrThrow } from './client.js'

export async function fetchKnowledgeLayers() {
  const r = await fetch(`${V1}/knowledge/layers`)
  return jsonOrThrow(r, '读取知识分层失败')
}

export async function fetchKnowledge(scenarioId, includeDisabled = true) {
  const r = await fetch(`${V1}/scenarios/${scenarioId}/knowledge?include_disabled=${includeDisabled}`)
  return jsonOrThrow(r, '读取知识库失败')
}

export async function createKnowledge(scenarioId, data) {
  const r = await fetch(`${V1}/scenarios/${scenarioId}/knowledge`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  return jsonOrThrow(r, '创建知识条目失败')
}

export async function updateKnowledge(entryId, patch) {
  const r = await fetch(`${V1}/knowledge/${entryId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
  return jsonOrThrow(r, '更新知识条目失败')
}

export async function deleteKnowledge(entryId) {
  const r = await fetch(`${V1}/knowledge/${entryId}`, { method: 'DELETE' })
  return jsonOrThrow(r, '删除知识条目失败')
}

export async function fetchPlayConfig(scenarioId) {
  const r = await fetch(`${V1}/scenarios/${scenarioId}/play-config`)
  return jsonOrThrow(r, '读取运行模式失败')
}

export async function savePlayConfig(scenarioId, data) {
  const r = await fetch(`${V1}/scenarios/${scenarioId}/play-config`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  return jsonOrThrow(r, '保存运行模式失败')
}

export async function validateKnowledge(scenarioId) {
  const r = await fetch(`${V1}/scenarios/${scenarioId}/knowledge/validate`, { method: 'POST' })
  return jsonOrThrow(r, '校验知识库失败')
}

export async function previewKnowledgeContext(scenarioId, { mode, maxDepth, storyNode, storyNodes, focus } = {}) {
  const params = new URLSearchParams()
  if (mode) params.set('mode', mode)
  if (maxDepth !== undefined && maxDepth !== null) params.set('max_depth', String(maxDepth))
  if (storyNodes !== undefined) params.set('story_nodes', storyNodes.join(','))
  else if (storyNode) params.set('story_node', storyNode)
  if (focus && focus.length > 0) params.set('focus', focus.join(','))
  const query = params.toString()
  const r = await fetch(`${V1}/scenarios/${scenarioId}/context/preview${query ? `?${query}` : ''}`)
  return jsonOrThrow(r, '预览知识上下文失败')
}

export async function generateKnowledgeDraft(scenarioId, { prompt, count = 6, presetId = '' } = {}) {
  const r = await fetch(`${V1}/scenarios/${scenarioId}/generate/knowledge`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ prompt, count, preset_id: presetId }),
  })
  return jsonOrThrow(r, 'AI 生成知识失败')
}

export async function generateStorylineDraft(scenarioId, { prompt, nodeCount = 6, presetId = '' } = {}) {
  const r = await fetch(`${V1}/scenarios/${scenarioId}/generate/storyline`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ prompt, node_count: nodeCount, preset_id: presetId }),
  })
  return jsonOrThrow(r, 'AI 生成剧情线失败')
}

export async function generateWorldFromPrompt({
  scenarioId = '', prompt, presetId = '', language = '中文', search = true, searchQuery = '',
} = {}) {
  const r = await fetch(`${V1}/worlds/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      scenario_id: scenarioId,
      prompt,
      preset_id: presetId,
      language,
      search,
      search_query: searchQuery,
    }),
  })
  return jsonOrThrow(r, 'AI 生成世界失败')
}

/**
 * Propose knowledge entries from a campaign's committed narration.
 *
 * The backend treats this as a proposal lane: with apply === false nothing is
 * written and the candidates come back for review; with apply === true only
 * the scenario knowledge table is touched (no rule reads it).
 */
export async function extractKnowledge(
  scenarioId,
  { campaignId, apply = false, refine = false, presetId = '', limit = 20, language = 'zh' } = {},
) {
  const r = await fetch(`${V1}/scenarios/${scenarioId}/knowledge/extract`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      campaign_id: campaignId,
      apply,
      refine,
      preset_id: presetId,
      limit,
      language,
    }),
  })
  return jsonOrThrow(r, '提取记忆失败')
}
