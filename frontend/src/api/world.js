// 世界工坊：世界文档、地图、地点/物品/门/实体/事件/任务、行动规划与作者改动。
import { BASE, V1, jsonOrThrow } from './client.js'

function worldChild(worldId, kind, id, body) {
  const path = `${V1}/worlds/${worldId}/${kind}${id ? `/${encodeURIComponent(id)}` : ''}`
  return fetch(path, body === undefined ? {} : {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
}

export async function fetchWorldGraph(campaignId) {
  const r = await fetch(`${BASE}/game/${campaignId}/world-graph`)
  if (!r.ok) throw new Error('Failed to fetch world graph')
  return r.json()
}

export async function searchWorldGraph(campaignId, query) {
  const res = await fetch(`${BASE}/game/${campaignId}/graph-search?q=${encodeURIComponent(query)}`)
  if (!res.ok) throw new Error('Failed to search world graph')
  return res.json()
}

export async function fetchWorlds(scenarioId) {
  const query = scenarioId ? `?scenario_id=${encodeURIComponent(scenarioId)}` : ''
  const r = await fetch(`${V1}/worlds${query}`)
  return jsonOrThrow(r, '读取世界列表失败')
}

export async function fetchWorks() {
  const r = await fetch(`${V1}/works`)
  return jsonOrThrow(r, '读取作品库失败')
}

export async function enterWork({
  workTitle,
  characterName,
  scenarioId = '',
  campaignId = '',
  worldId = '',
  presetId = '',
  allowModel = true,
} = {}) {
  const r = await fetch(`${V1}/works/enter`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      work_title: workTitle,
      character_name: characterName,
      scenario_id: scenarioId,
      campaign_id: campaignId,
      world_id: worldId,
      preset_id: presetId,
      allow_model: allowModel,
    }),
  })
  return jsonOrThrow(r, '进入作品世界失败')
}

export async function fetchWorld(worldId) {
  const r = await fetch(`${V1}/worlds/${worldId}`)
  return jsonOrThrow(r, '读取世界定义失败')
}

export async function createWorld(definition) {
  const r = await fetch(`${V1}/worlds`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(definition),
  })
  return jsonOrThrow(r, '创建世界失败')
}

export async function fetchWorldMap(worldId) {
  const r = await fetch(`${V1}/worlds/${worldId}/map`)
  return jsonOrThrow(r, '读取世界地图失败')
}

export async function saveWorldLocation(worldId, locationId, body) {
  return jsonOrThrow(await worldChild(worldId, 'locations', locationId, body), '保存地点失败')
}

export async function deleteWorldLocation(worldId, locationId) {
  const r = await fetch(`${V1}/worlds/${worldId}/locations/${encodeURIComponent(locationId)}`, { method: 'DELETE' })
  return jsonOrThrow(r, '删除地点失败')
}

export async function saveWorldItem(worldId, itemId, body) {
  return jsonOrThrow(await worldChild(worldId, 'items', itemId, body), '保存物品失败')
}

export async function deleteWorldItem(worldId, itemId) {
  const r = await fetch(`${V1}/worlds/${worldId}/items/${encodeURIComponent(itemId)}`, { method: 'DELETE' })
  return jsonOrThrow(r, '删除物品失败')
}

export async function saveWorldDoor(worldId, doorId, body) {
  return jsonOrThrow(await worldChild(worldId, 'doors', doorId, body), '保存门失败')
}

export async function deleteWorldDoor(worldId, doorId) {
  const r = await fetch(`${V1}/worlds/${worldId}/doors/${encodeURIComponent(doorId)}`, { method: 'DELETE' })
  return jsonOrThrow(r, '删除门失败')
}

export async function saveWorldEntity(worldId, entityId, body) {
  return jsonOrThrow(await worldChild(worldId, 'entities', entityId, body), '保存实体失败')
}

export async function deleteWorldEntity(worldId, entityId) {
  const r = await fetch(`${V1}/worlds/${worldId}/entities/${encodeURIComponent(entityId)}`, { method: 'DELETE' })
  return jsonOrThrow(r, '删除实体失败')
}

export async function saveWorldEvent(worldId, eventId, body) {
  return jsonOrThrow(await worldChild(worldId, 'events', eventId, body), '保存事件失败')
}

export async function deleteWorldEvent(worldId, eventId) {
  const r = await fetch(`${V1}/worlds/${worldId}/events/${encodeURIComponent(eventId)}`, { method: 'DELETE' })
  return jsonOrThrow(r, '删除事件失败')
}

export async function saveWorldQuest(worldId, questId, body) {
  return jsonOrThrow(await worldChild(worldId, 'quests', questId, body), '保存任务失败')
}

export async function deleteWorldQuest(worldId, questId) {
  const r = await fetch(`${V1}/worlds/${worldId}/quests/${encodeURIComponent(questId)}`, { method: 'DELETE' })
  return jsonOrThrow(r, '删除任务失败')
}

export async function saveWorldCustomAction(worldId, actionId, body) {
  return jsonOrThrow(
    await worldChild(worldId, 'custom-actions', actionId, body),
    '保存自定义行动失败'
  )
}

export async function deleteWorldCustomAction(worldId, actionId) {
  const r = await fetch(
    `${V1}/worlds/${worldId}/custom-actions/${encodeURIComponent(actionId)}`,
    { method: 'DELETE' }
  )
  return jsonOrThrow(r, '删除自定义行动失败')
}

export async function fetchActionTypes() {
  const r = await fetch(`${V1}/action-types`)
  return jsonOrThrow(r, '读取行动目录失败')
}

export async function validateWorldEvent(worldId, eventId) {
  const r = await fetch(`${V1}/worlds/${worldId}/events/${encodeURIComponent(eventId)}/validate`, { method: 'POST' })
  return jsonOrThrow(r, '校验事件失败')
}

export async function simulateWorldEvent(worldId, eventId, campaignId) {
  const query = campaignId ? `?campaign_id=${encodeURIComponent(campaignId)}` : ''
  const r = await fetch(`${V1}/worlds/${worldId}/events/${encodeURIComponent(eventId)}/simulate${query}`, { method: 'POST' })
  return jsonOrThrow(r, '模拟事件失败')
}

/**
 * Plan what every candidate action in the current room would do.
 *
 * Read-only: the backend evaluates each candidate with the real rules engine
 * against a throwaway copy of the state and reports why blocked actions fail.
 */
export async function planRoom(worldId, campaignId = '') {
  const qs = campaignId ? `?campaign_id=${encodeURIComponent(campaignId)}` : ''
  const r = await fetch(`${V1}/worlds/${encodeURIComponent(worldId)}/plan${qs}`, { method: 'POST' })
  return jsonOrThrow(r, '规划行动失败')
}

/** Explain why an action is blocked and how the requirement could be met. */
export async function explainAction(worldId, action, target, campaignId = '') {
  const r = await fetch(`${V1}/worlds/${encodeURIComponent(worldId)}/explain`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ campaign_id: campaignId, action, target }),
  })
  return jsonOrThrow(r, '解释行动失败')
}

/**
 * Turn one sentence into staged world edits. Writes nothing; the reply and
 * the proposal come back for review, and only `commitWorldEdits` persists it.
 */
export async function proposeWorldEdits(worldId, message, { history = [], presetId = '', language = '中文' } = {}) {
  const r = await fetch(`${V1}/worlds/${encodeURIComponent(worldId)}/authoring/propose`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ message, history, preset_id: presetId, language }),
  })
  return jsonOrThrow(r, '生成世界改动失败')
}

/** Persist a proposal the author approved. World document and knowledge only. */
export async function commitWorldEdits(worldId, proposal) {
  const r = await fetch(`${V1}/worlds/${encodeURIComponent(worldId)}/authoring/commit`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ proposal }),
  })
  return jsonOrThrow(r, '保存世界改动失败')
}
