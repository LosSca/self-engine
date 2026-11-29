// 旧版游戏回合：历史与流式行动、日志、物品、记忆、NPC 心智与开局设置。
import { BASE, V1, ENGINE_V1, jsonOrThrow } from './client.js'
import { dispatchSseEvent } from '../streamProtocol.js'

export async function fetchCharacters(campaignId, query = '') {
  const params = query ? `?q=${encodeURIComponent(query)}` : ''
  const r = await fetch(`${BASE}/game/${campaignId}/characters${params}`)
  if (!r.ok) return []
  return r.json()
}

export async function fetchHistory(campaignId) {
  const r = await fetch(`${BASE}/game/${campaignId}/history`)
  if (!r.ok) throw new Error('Failed to fetch history')
  return r.json()
}

export function streamAction({
  campaignId,
  scenarioTone,
  language,
  action,
  targetName = '',
  targetId = '',
  openingNarrative,
  maxTokens,
  provider = null,
  model = null,
  temperature,
  combatEnabled,
  onChunk,
  onJournal,
  onMode,
  onCrystal,
  onPlotAuto,
  onInventory,
  onImage,
  onSuggestions,
  onTruncateClean,
  onUsage,
  onTrace,
  onDone,
  onError,
  signal,
}) {
  fetch(`${BASE}/game/action`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      campaign_id: campaignId,
      scenario_tone: scenarioTone,
      language,
      action,
      opening_narrative: openingNarrative || '',
      // Who the turn is aimed at: the narrator uses the name as a directive,
      // the rule lane uses the id to bind the reaction to one character.
      target_name: targetName || '',
      target_id: targetId || '',
      max_tokens: maxTokens || 2000,
      // Do not invent a model here: an empty value lets the server use its
      // configured provider. Hardcoding a model made every turn fall back.
      provider: provider || '',
      model: model || '',
      temperature: temperature ?? 0.85,
      combat_enabled: combatEnabled,
    }),
    signal,
  })
    .then(async (res) => {
      if (!res.ok) {
        // A 409 here is a real answer ("this campaign has no bound world, use
        // compat_mode"), not a transport failure: keep the detail.
        const raw = await res.text().catch(() => '')
        let detail = raw
        try {
          const parsed = JSON.parse(raw)
          detail = parsed.detail || parsed.message || raw
        } catch { /* plain-text body */ }
        throw new Error(detail ? `${res.status} ${String(detail).slice(0, 300)}` : `HTTP ${res.status}`)
      }
      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''

      const handlers = {
        onChunk,
        onJournal,
        onMode,
        onCrystal,
        onPlotAuto,
        onInventory,
        onImage,
        onSuggestions,
        onTruncateClean,
        onUsage,
        onTrace,
        onDone,
        onError,
      }

      const handleEventBlock = (eventBlock) => {
        if (!eventBlock) return false
        let eventName = ''
        const dataLines = []
        for (const rawLine of eventBlock.split('\n')) {
          const line = rawLine.replace(/\r$/, '')
          if (line.startsWith('event:')) {
            eventName = line.slice(6).trim()
          } else if (line.startsWith('data:')) {
            let payload = line.slice(5)
            if (payload.startsWith(' ')) payload = payload.slice(1)
            dataLines.push(payload)
          }
        }
        if (dataLines.length === 0) return false
        // Frames carry their own type now; prose is never scanned for tags.
        return dispatchSseEvent(eventName, dataLines.join('\n'), handlers) === 'done'
      }

      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        let sepIndex = buffer.indexOf('\n\n')
        while (sepIndex !== -1) {
          const eventBlock = buffer.slice(0, sepIndex)
          buffer = buffer.slice(sepIndex + 2)
          if (handleEventBlock(eventBlock)) return
          sepIndex = buffer.indexOf('\n\n')
        }
      }

      buffer += decoder.decode()
      if (buffer && handleEventBlock(buffer)) {
        return
      }
      onDone?.()
    })
    .catch((err) => onError?.(err))
}

export async function rewindLastAction(campaignId) {
  const r = await fetch(`${BASE}/game/${campaignId}/rewind`, {
    method: 'POST',
  })
  if (!r.ok) throw new Error('Failed to rewind')
  return r.json()
}

export async function fetchJournal(campaignId) {
  const r = await fetch(`${BASE}/game/${campaignId}/journal`)
  if (!r.ok) throw new Error('Failed to fetch journal')
  return r.json()
}

export async function fetchInventory(campaignId) {
  const r = await fetch(`${BASE}/game/${campaignId}/inventory`)
  if (!r.ok) throw new Error('Failed to fetch inventory')
  return r.json()
}

export async function fetchTraces(campaignId, limit = 25) {
  try {
    const r = await fetch(`${BASE}/game/${campaignId}/traces?limit=${limit}`)
    if (!r.ok) return []
    const data = await r.json()
    return data.traces
  } catch {
    return []
  }
}

export async function deleteTraces(campaignId) {
  try {
    const r = await fetch(`${BASE}/game/${campaignId}/traces`, { method: 'DELETE' })
    if (!r.ok) return { deleted: 0 }
    return r.json()
  } catch {
    return { deleted: 0 }
  }
}

export async function updateInventoryItem(campaignId, name, action) {
  const r = await fetch(`${BASE}/game/${campaignId}/inventory`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name, action }),
  })
  if (!r.ok) throw new Error('Failed to update inventory')
  return r.json()
}

export async function fetchMemoryCrystals(campaignId) {
  const r = await fetch(`${BASE}/game/${campaignId}/memory-crystals`)
  if (!r.ok) throw new Error('Failed to fetch memory crystals')
  return r.json()
}

export async function crystallizeMemory(campaignId) {
  const r = await fetch(`${BASE}/game/${campaignId}/crystallize`, { method: 'POST' })
  if (!r.ok) throw new Error('Failed to crystallize')
  return r.json()
}

export async function fetchNpcMinds(campaignId) {
  const r = await fetch(`${BASE}/game/${campaignId}/npc-minds`)
  if (!r.ok) throw new Error('Failed to fetch NPC minds')
  return r.json()
}

export async function deleteNpcMind(campaignId, npcName) {
  const r = await fetch(`${BASE}/game/${campaignId}/npc-minds/${encodeURIComponent(npcName)}`, {
    method: 'DELETE',
  })
  if (!r.ok) throw new Error('Failed to delete NPC mind')
  return r.json()
}

export async function updateNpcMind(campaignId, npcName, thoughts) {
  const r = await fetch(`${BASE}/game/${campaignId}/npc-minds/${encodeURIComponent(npcName)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ thoughts }),
  })
  if (!r.ok) throw new Error('Failed to update NPC mind')
  return r.json()
}

export async function generateContent(campaignId, type, language = 'zh') {
  const r = await fetch(`${BASE}/game/${campaignId}/generate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ type, language }),
  })
  if (!r.ok) throw new Error('Generation failed')
  return r.json()
}

export async function timeskip(campaignId, seconds) {
  const r = await fetch(`${BASE}/game/${campaignId}/timeskip`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ seconds }),
  })
  if (!r.ok) throw new Error('Timeskip failed')
  return r.json()
}

export async function fetchSetupState(campaignId) {
  const r = await fetch(`${BASE}/game/${campaignId}/setup-state`)
  if (!r.ok) throw new Error('Failed to fetch setup state')
  return r.json()
}

export async function saveSetupAnswers(campaignId, answers) {
  const r = await fetch(`${BASE}/game/${campaignId}/setup-answers`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ answers }),
  })
  if (!r.ok) throw new Error('Failed to save setup answers')
  return r.json()
}

export async function fetchScenarioView(campaignId) {
  const r = await fetch(`${BASE}/game/${campaignId}/scenario-view`)
  if (!r.ok) throw new Error('Failed to fetch scenario view')
  return r.json()
}

export async function updateCampaignSettings(campaignId, { combatEnabled }) {
  const r = await fetch(`${BASE}/game/${campaignId}/settings`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ combat_enabled: combatEnabled }),
  })
  if (!r.ok) throw new Error('Failed to update campaign settings')
  return r.json()
}

// Three options for the state the campaign is in right now — no turn needed.
// The opening screen uses this so the first thing a player sees is never an
// empty input box.
export async function fetchCampaignSuggestions(campaignId) {
  const r = await fetch(`${ENGINE_V1}/campaigns/${campaignId}/suggestions`)
  const data = await jsonOrThrow(r, '读取可选行动失败')
  return Array.isArray(data?.suggestions) ? data.suggestions : []
}

export async function fetchCampaignStory(campaignId) {
  const r = await fetch(`${V1}/campaigns/${campaignId}/story`)
  return jsonOrThrow(r, '读取故事线进度失败')
}
