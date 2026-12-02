import { useEffect, useRef } from 'react'
import { useGameStore } from '../../store'
import {
  streamAction,
  submitTextActionStream,
  submitAction,
  fetchCampaignSuggestions,
  fetchCampaignStory,
  fetchInventory as fetchInventoryApi,
  rewindLastAction,
} from '../../api'
import { formatAutoPlotMessage } from './format.js'

/**
 * Turn controller for the play screen. It owns the AbortController that keeps a
 * single writer at a time (a second action, or the stop button, cancels the
 * previous stream) and it submits an action down whichever lane owns the
 * campaign: the rules engine when a world is bound, the free-form narrative
 * lane otherwise. Responses are turned into narrative bubbles, suggestions,
 * inventory/combat state and traces.
 *
 * GameCanvas keeps owning the session state and the panel/feed state; this hook
 * only writes it through the store and the setters passed in here.
 */
export default function useTurnController({
  activeScenario,
  scenarioView,
  resolvedOpening,
  resolvedTone,
  engineLane,
  setEngineLane,
  setCampaignStory,
  setSuggestions,
  setDraft,
  rewinding,
  setRewinding,
}) {
  const {
    messages,
    isStreaming,
    appendMessage,
    appendToLastMessage,
    setLastMessageImage,
    setStreaming,
    setCombatMode,
    activeCampaignId,
    addJournalEntry,
    setInventory,
    addInventoryItem,
    updateInventoryItem: updateInventoryStore,
    maxTokens,
    llmProvider,
    llmModel,
    temperature,
    combatEnabled,
    replaceLastAssistantMessage,
    popLastPair,
    setLastUsage,
    pushTrace,
  } = useGameStore()
  const streamAbortRef = useRef(null)
  useEffect(() => () => streamAbortRef.current?.abort(), [])

  const stopStreaming = () => {
    if (!streamAbortRef.current) return
    streamAbortRef.current.abort()
    streamAbortRef.current = null
    setStreaming(false)
    appendMessage({
      role: 'assistant',
      content: '（已停止接收这一回合的叙述。行动可能已经提交，刷新页面可确认当前状态。）',
    })
  }

  // opts.reuseLastMessage: the prose was already painted chunk by chunk, so the
  // final render replaces that bubble instead of appending a second one.
  const applyEngineResult = (result, opts = {}) => {
    const narrative = result?.narrative
    const text = narrative?.text?.trim()
    const parts = []
    const fallback = []
    if (result?.ok) {
      ;(result.effects_applied || []).forEach((effect) => {
        if (effect.kind === 'give_item') fallback.push(`获得 ${effect.target}。`)
        else if (effect.kind === 'open_door') fallback.push(`${effect.target} 打开了。`)
        else if (effect.kind === 'move_player') fallback.push(`你来到了 ${effect.target}。`)
      })
      ;(result.events_fired || []).forEach((execution) => {
        if (execution?.name) fallback.push(`（触发了事件：${execution.name}）`)
      })
    }
    if (text) {
      parts.push(text)
      if (result?.narrative?.model === 'fallback') {
        // Say it out loud: the model was unavailable, this text is the
        // deterministic description of what the engine actually committed.
        parts.push('（叙事模型不可用，以上为规则结果的机器描述，状态已提交。）')
      }
    } else if (result?.status === 'rejected') {
      // 被拒绝时 message 已经写成「没听懂 + 现在能做什么」，直接给玩家看，
      // 不要再套一层括号当成错误日志。
      parts.push(result.message || `（${result.code || '行动被规则拒绝'}）`)
    } else if (result?.status === 'conflict') {
      parts.push(`（${result.message || '状态已变化，请重试'}）`)
    } else if (result?.status === 'duplicate') {
      parts.push('（这条行动之前已经处理过，本次没有产生新的变化。）')
    } else if (narrative?.status === 'failed') {
      if (result?.ok && fallback.length > 0) {
        parts.push(fallback.join(' '))
        parts.push('（叙事模型不可用，以上为规则结果的机器描述，状态已提交。）')
      } else {
        parts.push(`（叙事生成失败：${narrative.error || '未知错误'}。行动结果与状态已经提交，当前状态版本 ${result.state_version}。）`)
      }
    }
    if (parts.length === 0) parts.push('（无叙事输出）')
    const rendered = parts.join('\n\n')
    if (opts.reuseLastMessage) replaceLastAssistantMessage(rendered)
    else appendMessage({ role: 'assistant', content: rendered })
    if (result?.state_version != null) {
      setEngineLane((prev) => ({ ...prev, checked: true, bound: true, version: result.state_version }))
    }
    if (result?.state) {
      setEngineLane((prev) => ({ ...prev, checked: true, bound: true, state: result.state }))
      setCombatMode(Boolean(result.state.combat?.active))
      fetchInventoryApi(activeCampaignId).then(setInventory).catch((err) => console.warn('Inventory refresh failed:', err))
    }
    if (engineLane.bound || result?.state_version != null) {
      fetchCampaignStory(activeCampaignId).then(setCampaignStory).catch(() => {})
    }
    if (result?.events_fired?.length) {
      pushTrace([{
        label: '规则事件',
        entries: result.events_fired.map((event) => `${event.event_id} ${event.status}${event.reason ? ` (${event.reason})` : ''}`),
      }])
    }
  }

  const handleStructuredAction = async ({ action, targetId, label, params }) => {
    if (isStreaming) return null
    setSuggestions([])
    appendMessage({ role: 'user', content: label || `${action} ${targetId || ''}`.trim() })
    setStreaming(true)
    try {
      const result = await submitAction(activeCampaignId, { action, targetId, params })
      applyEngineResult(result)
      return result
    } catch (err) {
      appendMessage({ role: 'assistant', content: `（行动请求未成功返回：${err.message}。请刷新确认当前状态，避免重复提交。）` })
      return null
    } finally {
      setStreaming(false)
    }
  }

  const handleEngineAction = async (action, target) => {
    streamAbortRef.current?.abort()
    const controller = new AbortController()
    streamAbortRef.current = controller
    setSuggestions([])
    appendMessage({ role: 'user', content: action })
    setStreaming(true)
    let streamed = false
    let appliedEarly = false
    let upgraded = null
    const isCurrent = () => streamAbortRef.current === controller
    try {
      // 规则链路也认 @目标：把「对谁说话」写进行动文本，解析器才能绑定人物。
      const spoken = target?.name && !String(action).includes(`@${target.name}`)
        ? `${action} @${target.name}`
        : action
      // 叙事一边生成一边落字：delta 直接追加到气泡。
      const result = await submitTextActionStream(activeCampaignId, spoken, {
        onDelta: (chunk) => {
          if (!isCurrent()) return
          streamed = true
          appendToLastMessage(chunk)
        },
        onResult: (early) => {
          // Server sends the scene as soon as the turn is committed; the
          // model's three options arrive in a later frame. Render now so the
          // player is not held at the skeleton for the option call.
          if (!isCurrent() || appliedEarly) return
          appliedEarly = true
          applyEngineResult(early, { reuseLastMessage: streamed })
          setStreaming(false)
        },
        onSuggestions: (list) => {
          if (!isCurrent()) return
          upgraded = list
          setSuggestions(list)
        },
        signal: controller.signal,
      })
      if (!isCurrent()) return
      if (!appliedEarly) applyEngineResult(result, { reuseLastMessage: streamed })
      const finalSuggestions = upgraded?.length ? upgraded : result?.suggestions
      if (Array.isArray(finalSuggestions) && finalSuggestions.length) {
        setSuggestions(finalSuggestions)
      } else {
        // 被拒或这一轮没给建议时，别把玩家丢在空输入框前：按当前状态再取一次。
        const fallback = await fetchCampaignSuggestions(activeCampaignId).catch(() => [])
        if (fallback.length) setSuggestions(fallback)
      }
    } catch (err) {
      // A superseded stream must not write into the turn that replaced it.
      if (!isCurrent()) return
      appendMessage({
        role: 'assistant',
        content: `（规则引擎请求未成功返回：${err.message || err}。请刷新确认当前状态，避免重复提交。）`,
      })
    } finally {
      if (isCurrent()) {
        streamAbortRef.current = null
        setStreaming(false)
      }
    }
  }

  const handleAction = (action, target) => {
    if (engineLane.checked && engineLane.bound) {
      return handleEngineAction(action, target)
    }
    streamAbortRef.current?.abort()
    const controller = new AbortController()
    streamAbortRef.current = controller
    setSuggestions([])
    appendMessage({ role: 'user', content: action })
    setStreaming(true)
    streamAction({
      campaignId: activeCampaignId,
      scenarioTone: resolvedTone,
      language: scenarioView?.language ?? activeScenario?.language ?? 'zh',
      action,
      targetName: target?.name || '',
      targetId: target?.id || '',
      openingNarrative: resolvedOpening,
      maxTokens: maxTokens || 2000,
      provider: llmProvider,
      model: llmModel,
      temperature,
      combatEnabled,
      onChunk: appendToLastMessage,
      onJournal: addJournalEntry,
      onMode: (mode) => {
        const normalized = String(mode || '').trim().split('.').pop()?.trim().toUpperCase()
        setCombatMode(normalized === 'COMBAT')
      },
      onInventory: (item) => {
        if (item.action === 'add') addInventoryItem(item)
        else if (item.action === 'use') updateInventoryStore(item.name, 'used')
        else if (item.action === 'lose') updateInventoryStore(item.name, 'lost')
      },
      onPlotAuto: (plot) => {
        appendMessage({ role: 'assistant', content: formatAutoPlotMessage(plot) })
      },
      onImage: setLastMessageImage,
      onSuggestions: setSuggestions,
      onTruncateClean: (cleanText) => {
        replaceLastAssistantMessage(cleanText)
      },
      onUsage: setLastUsage,
      onTrace: pushTrace,
      signal: controller.signal,
      onDone: () => {
        if (streamAbortRef.current === controller) streamAbortRef.current = null
        setStreaming(false)
        // Clear combat mode after response completes
        const COMBAT_CLEAR_DELAY_MS = 3000
        setTimeout(() => setCombatMode(false), COMBAT_CLEAR_DELAY_MS)
      },
      onError: (err) => {
        if (streamAbortRef.current !== controller) return
        streamAbortRef.current = null
        setStreaming(false)
        if (err?.name === 'AbortError') {
          appendMessage({ role: 'assistant', content: '（已停止接收这一回合的叙述。行动可能已经提交，刷新页面可确认当前状态。）' })
          return
        }
        // A rejected request (e.g. 409: no bound world) must not disappear:
        // the player otherwise sees nothing after their turn.
        appendMessage({
          role: 'assistant',
          content: `（这一回合没有提交：${err?.message || err}。请刷新确认当前状态，避免重复提交。）`,
        })
      },
    })
  }

  const handleRewind = async () => {
    // reachable === false means we could not ask which lane owns the campaign;
    // rewinding then could roll back a rules turn behind the engine's back.
    if (
      !activeCampaignId
      || engineLane.bound
      || engineLane.reachable === false
      || isStreaming
      || rewinding
      || messages.length === 0
    ) return
    if (!window.confirm('撤销上一步行动？此操作不可恢复。')) return
    setRewinding(true)
    try {
      await rewindLastAction(activeCampaignId)
      popLastPair()
      setSuggestions([])
      setDraft(null)
    } catch (err) {
      appendMessage({
        role: 'assistant',
        content: `（撤销失败：${err?.message || err}。当前进度未改动。）`,
      })
    } finally {
      setRewinding(false)
    }
  }

  const handleTimeskip = (data) => {
    if (data.summary) {
      appendMessage({ role: 'assistant', content: `*时间流逝……*\n\n${data.summary}` })
    }
  }

  return {
    applyEngineResult,
    stopStreaming,
    handleStructuredAction,
    handleAction,
    handleRewind,
    handleTimeskip,
  }
}
