// 规则引擎通道（/api/v1）：状态、行动、回滚、战斗、任务与行动记录。
import { V1, ENGINE_V1, jsonOrThrow } from './client.js'

/** A fresh request id: the engine treats a repeated id as a replay, not a retry. */
function newRequestId() {
  try {
    if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID()
  } catch { /* optional */ }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

async function fetchEngineState(campaignId) {
  const r = await fetch(`${ENGINE_V1}/campaigns/${campaignId}/state`)
  if (!r.ok) throw new Error('Failed to fetch engine state')
  return r.json()
}

export async function fetchActionCatalogue() {
  const r = await fetch(`${V1}/actions`)
  return jsonOrThrow(r, '读取行动目录失败')
}

/** Dry run: the rules decide, nothing is written. */
export async function previewAction(campaignId, { action, targetId = null, params = {} } = {}) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/actions/preview`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ action, target_id: targetId, params }),
  })
  return jsonOrThrow(r, '预演行动失败')
}

/** Which lane should answer this campaign? 'engine' once a world is bound. */
export async function fetchEngineAvailability(campaignId) {
  // The lane route answers 200 even for a campaign with no world, so a
  // transport error is the engine being unreachable, not an unbound campaign.
  // Callers must keep engine-only affordances (rewind) closed while reachable
  // is false: "we could not ask" is not "there is nothing to ask".
  let r
  try {
    r = await fetch(`${ENGINE_V1}/campaigns/${campaignId}/lane`)
  } catch (err) {
    return { bound: false, state: null, reachable: false, error: String(err) }
  }
  if (!r.ok) return { bound: false, state: null, reachable: false, error: `HTTP ${r.status}` }
  let lane
  try {
    lane = await r.json()
  } catch (err) {
    return { bound: false, state: null, reachable: false, error: String(err) }
  }
  if (!lane.bound) return { bound: false, state: null, reachable: true }
  let state = null
  try {
    state = await fetchEngineState(campaignId)
  } catch { /* the lane is enough to route; state can be refetched */ }
  return { bound: true, state, reachable: true, worldId: lane.world_id }
}

/**
 * Send one utterance to the rules engine.
 *
 * Returns the full ActionResult (status / code / message / state_version /
 * effects / events / narrative). A non-2xx response is not swallowed: the
 * caller needs to distinguish "rejected by rules" from "request failed".
 */
export async function submitTextAction(campaignId, text, options) {
  // 调用方常把「目标」直接当第三个参数传进来（可能是 null / {id,name}），
  // 直接解构会在 null 上抛 "Cannot destructure ... as it is null"，所以这里兜一次。
  const { requestId, narrate = true } = options && typeof options === 'object' ? options : {}
  const r = await fetch(`${ENGINE_V1}/campaigns/${campaignId}/text-actions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      text,
      request_id: requestId || newRequestId(),
      narrate,
    }),
  })
  if (!r.ok) {
    const detail = await r.text().catch(() => '')
    throw new Error(`${r.status} ${detail.slice(0, 300)}`)
  }
  const response = await r.json()
  const result = response.result
  // The turn itself comes from the rules lane; the three options ride along at
  // the envelope level (the SSE lane sends them as a [SUGGESTIONS] tag).
  if (result && !Array.isArray(result.suggestions) && Array.isArray(response.suggestions)) {
    result.suggestions = response.suggestions
  }
  return result
}

/**
 * Same turn as submitTextAction, but delivered while the narrator writes.
 *
 * The server answers text/event-stream with JSON frames: {type:'delta',text}
 * as prose arrives, one {type:'result',payload} carrying the committed state,
 * then {type:'done'}. A failed turn arrives as {type:'error'}. Resolves with
 * the same ActionResult submitTextAction returns, so callers can share one
 * renderer for streamed and non-streamed turns.
 */
export async function submitTextActionStream(campaignId, text, options) {
  const { requestId, narrate = true, onDelta, onResult, onSuggestions, signal } =
    options && typeof options === 'object' ? options : {}
  const r = await fetch(`${ENGINE_V1}/campaigns/${campaignId}/text-actions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      text,
      request_id: requestId || newRequestId(),
      narrate,
      stream: true,
    }),
    signal,
  })
  if (!r.ok) {
    const detail = await r.text().catch(() => '')
    throw new Error(`${r.status} ${detail.slice(0, 300)}`)
  }
  if (!r.body || !r.body.getReader) {
    // No streaming transport (very old browser): fall back to the JSON lane.
    return submitTextAction(campaignId, text, options)
  }

  const reader = r.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let result = null
  let failure = null

  const handleFrame = (frame) => {
    if (!frame || typeof frame !== 'object') return
    if (frame.type === 'delta') {
      if (frame.text && onDelta) onDelta(frame.text)
      return
    }
    if (frame.type === 'result') {
      const payload = frame.payload || {}
      result = payload.result || payload
      if (result && !Array.isArray(result.suggestions) && Array.isArray(payload.suggestions)) {
        result.suggestions = payload.suggestions
      }
      if (result && onResult) onResult(result)
      return
    }
    if (frame.type === 'suggestions') {
      // The scene arrives before the model's buttons; this frame upgrades them.
      const list = Array.isArray(frame.suggestions) ? frame.suggestions : []
      if (list.length && onSuggestions) onSuggestions(list)
      return
    }
    if (frame.type === 'error') {
      failure = new Error(frame.message || '这一回合没能完成')
      return
    }
  }

  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let cut = buffer.indexOf('\n\n')
    while (cut !== -1) {
      const block = buffer.slice(0, cut)
      buffer = buffer.slice(cut + 2)
      const data = block
        .split('\n')
        .filter((line) => line.startsWith('data:'))
        .map((line) => line.slice(5).replace(/^ /, ''))
        .join('\n')
      if (data) {
        try {
          handleFrame(JSON.parse(data))
        } catch {
          /* a frame we cannot parse must not kill the turn */
        }
      }
      cut = buffer.indexOf('\n\n')
    }
  }
  if (failure) throw failure
  if (!result) throw new Error('这一回合没有返回结果')
  return result
}

/** Structured action (used by UI affordances that already know the target). */
export async function submitAction(campaignId, { action, targetId = null, params = {}, requestId, narrate = true }) {
  const r = await fetch(`${ENGINE_V1}/campaigns/${campaignId}/actions`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      campaign_id: campaignId,
      request_id: requestId || newRequestId(),
      action,
      target_id: targetId,
      params,
      narrate,
    }),
  })
  if (!r.ok) {
    const detail = await r.text().catch(() => '')
    throw new Error(`${r.status} ${detail.slice(0, 300)}`)
  }
  return r.json()
}

export async function fetchCampaignSnapshots(campaignId, limit = 50) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/snapshots?limit=${limit}`)
  return jsonOrThrow(r, '读取状态快照失败')
}

export async function fetchCampaignStateDiff(campaignId, fromVersion, toVersion) {
  const query = `?from_version=${fromVersion}&to_version=${toVersion}`
  const r = await fetch(`${V1}/campaigns/${campaignId}/state-diff${query}`)
  return jsonOrThrow(r, '对比状态差异失败')
}

export async function rollbackCampaign(campaignId, version, reason = '') {
  const r = await fetch(`${V1}/campaigns/${campaignId}/rollback`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ version, reason }),
  })
  return jsonOrThrow(r, '回滚状态失败')
}

export async function fetchActionDetail(requestId) {
  const r = await fetch(`${V1}/actions/${encodeURIComponent(requestId)}`)
  return jsonOrThrow(r, '读取行动详情失败')
}

export async function fetchCampaignWorldState(campaignId) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/state`)
  return jsonOrThrow(r, '读取冒险状态失败')
}

export async function bindCampaignWorld(campaignId, worldId, reset = false) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/world`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ world_id: worldId, reset }),
  })
  return jsonOrThrow(r, '绑定世界失败')
}

export async function fetchCampaignEngineState(campaignId) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/state`)
  return jsonOrThrow(r, '读取权威状态失败')
}

export async function exportCampaign(campaignId) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/export`)
  return jsonOrThrow(r, '导出存档失败')
}

export async function importCampaign(campaignId, state, reset = true, events = []) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/import`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ state, reset, events }),
  })
  return jsonOrThrow(r, '导入存档失败')
}

export async function runCombatAction(campaignId, { action = 'attack', targetId = null, requestId = null, narrate = true } = {}) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/combat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      action,
      target_id: targetId,
      request_id: requestId || `ui-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      narrate,
    }),
  })
  return jsonOrThrow(r, '战斗行动失败')
}

export async function fetchQuestProgress(campaignId) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/quest-progress`)
  return jsonOrThrow(r, '读取任务进度失败')
}

export async function progressQuestObjective(campaignId, questId, objectiveId, amount = 1, requestId = '') {
  const r = await fetch(
    `${V1}/campaigns/${campaignId}/quests/${encodeURIComponent(questId)}/objectives/${encodeURIComponent(objectiveId)}/progress`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ amount, request_id: requestId }),
    }
  )
  return jsonOrThrow(r, '推进任务目标失败')
}

export async function fetchEventExecutions(campaignId, { status = '', limit = 100, afterVersion = 0 } = {}) {
  const params = new URLSearchParams()
  if (status) params.set('status', status)
  params.set('limit', String(limit))
  if (afterVersion) params.set('after_version', String(afterVersion))
  const r = await fetch(`${V1}/campaigns/${campaignId}/event-executions?${params.toString()}`)
  return jsonOrThrow(r, '读取事件执行历史失败')
}

export async function fetchCampaignDiagnostics(campaignId) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/diagnostics`)
  return jsonOrThrow(r, '读取状态诊断失败')
}

/** Recent model calls for one campaign, newest first (telemetry only). */
export async function getAgentCalls(campaignId, { role = '', limit = 50 } = {}) {
  const params = new URLSearchParams()
  params.set('limit', String(limit))
  if (role) params.set('role', role)
  const r = await fetch(`${V1}/campaigns/${campaignId}/agent-calls?${params.toString()}`)
  return jsonOrThrow(r, '读取模型调用记录失败')
}

/** Domain events as the store recorded them (newest first). */
export async function fetchDomainEvents(campaignId, { limit = 100, afterVersion = 0 } = {}) {
  const params = new URLSearchParams()
  params.set('limit', String(limit))
  if (afterVersion) params.set('after_version', String(afterVersion))
  const r = await fetch(`${V1}/campaigns/${campaignId}/events?${params.toString()}`)
  return jsonOrThrow(r, '读取事件记录失败')
}

/** The turns this campaign has recorded, newest first (index form). */
export async function fetchCampaignRequests(campaignId, limit = 50) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/requests?limit=${limit}`)
  return jsonOrThrow(r, '读取行动记录失败')
}

/** One recorded turn in full, including the refusal code and its effects. */
export async function fetchActionRecord(requestId) {
  const r = await fetch(`${V1}/actions/${encodeURIComponent(requestId)}`)
  return jsonOrThrow(r, '读取行动详情失败')
}
