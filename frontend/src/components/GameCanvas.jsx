import { lazy, Suspense, useState, useEffect } from 'react'
import { useGameStore } from '../store'
import {
  fetchEngineAvailability,
  fetchJournal,
  fetchHistory,
  fetchInventory as fetchInventoryApi,
  fetchScenarioView,
  regenerateOpening,
  fetchTraces,
  fetchDomainEvents,
  fetchCampaignRequests,
  fetchActionRecord,
  getAgents,
  getAgentCalls,
  deleteTraces,
  fetchCampaignCharacter,
  fetchCampaignSuggestions,
  fetchCampaignStory,
} from '../api'
import Sidebar from './Sidebar'
import CombatOverlay from './CombatOverlay'
import MiniMap from './MiniMap'
import GameHeader from './game/GameHeader'
import MessageFeed from './game/MessageFeed'
import ComposerBar from './game/ComposerBar'
import useTurnController from './game/useTurnController'
// 地图看一眼才用到，ForceGraph2D 连同 d3 有 300KB+，不能让它压在游玩首屏上。
const WorldMapModal = lazy(() => import('./WorldMapModal'))
// 工具面板连同 13 个编辑器（WorldStudio 三千多行）只在真的点开时才下载。
// 以前这里静态 import 了整组面板（且大半根本没用上），进游戏的 chunk 被拖到
// 首屏就要解析全部编辑器代码。
const ToolDock = lazy(() => import('./ToolDock'))

/**
 * 游戏主画布。本文件保留战役会话状态（本地 UI 状态 + store 订阅）、加载流程和
 * 页面骨架；叙述流、顶部状态栏、底部输入区按职责拆到 ./game/ 下，只通过 props
 * 拿数据与回调。回合提交与流式写入在 ./game/useTurnController.js。
 */
export default function GameCanvas() {
  const {
    messages,
    isStreaming,
    combatMode,
    appendMessages,
    activeCampaignId,
    activeScenario,
    journal,
    setJournal,
    inventory,
    setInventory,
    restoreSession,
    persistMessages,
    updateSettings,
    lastUsage,
    traces,
    clearTraces,
    setTraces,
  } = useGameStore()
  // 所有工具面板共用右侧停靠区的同一个槽位：null 表示收起。
  // 'character' | 'inventory' | 'map' | 'journal' | 'story' | 'plotgen'
  // 'timeskip' | 'npc' | 'memory' | 'worldstudio' | 'devtools' | 'settings'
  const [activeTool, setActiveTool] = useState(null)
  const [playerCharacter, setPlayerCharacter] = useState(null)
  const [rewinding, setRewinding] = useState(false)
  const [scenarioView, setScenarioView] = useState(null)
  const [regenerating, setRegenerating] = useState(false)
  const [suggestions, setSuggestions] = useState([])
  const [draft, setDraft] = useState(null)
  // 'engine' = the campaign has an authoritative world bound, so rules decide
  // every outcome; 'narrative' = the legacy free-form LLM lane.
  const [engineLane, setEngineLane] = useState({ checked: false, bound: false, reachable: null, state: null })
  // Storyline progress for the bound campaign: entered nodes, armed event
  // packs. Read-only; the engine advances it, the UI only reports it.
  const [campaignStory, setCampaignStory] = useState(null)


  // Restore session on mount if state is missing
  useEffect(() => {
    if (!activeCampaignId) restoreSession()
  }, [])

  // 叙述流只在内存里追加，正常结束由 setStreaming(false) 落盘；但切标签、刷新、
  // 关窗口都不会等到那一刻。页面转入后台时补一次写，别把这一回合弄丢。
  useEffect(() => {
    const flush = () => persistMessages()
    const onVisibility = () => { if (document.visibilityState === 'hidden') flush() }
    window.addEventListener('pagehide', flush)
    window.addEventListener('beforeunload', flush)
    document.addEventListener('visibilitychange', onVisibility)
    return () => {
      window.removeEventListener('pagehide', flush)
      window.removeEventListener('beforeunload', flush)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [persistMessages])

  // Pull the per-campaign resolved scenario surface (interpolated opening,
  // tone, lore) so we never render raw {var} tokens in-game. Falls back to
  // the raw activeScenario when the request fails.
  useEffect(() => {
    if (!activeCampaignId) {
      setScenarioView(null)
      return
    }
    let cancelled = false
    fetchScenarioView(activeCampaignId)
      .then((view) => {
        if (cancelled) return
        setScenarioView(view)
        if (view && typeof view.combat_enabled === 'boolean') {
          // 情景自带的默认战斗开关，不是用户改动：进本机设置但不刷新时间戳，
          // 免得它把服务端更新的设置挡在门外。
          updateSettings({ combatEnabled: view.combat_enabled }, { stamp: false })
        }
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [activeCampaignId])

  // Restore chat history from backend when campaign has no local messages.
  // The same effect runs twice under StrictMode, so every async result is
  // canceled by its cleanup before the second pass can append it.
  useEffect(() => {
    if (!activeCampaignId) return undefined
    let cancelled = false
    if (messages.length === 0) {
      fetchHistory(activeCampaignId)
        .then(({ messages: history }) => {
          if (cancelled) return
          if (history && history.length > 0) {
            // 一次性追加并只写一次 localStorage；逐条 append 会把整段历史写 N 遍。
            appendMessages(history)
          }
        })
        .catch(() => {})
    }
    fetchInventoryApi(activeCampaignId)
      .then((items) => {
        if (!cancelled) setInventory(items)
      })
      .catch(() => {})
    fetchJournal(activeCampaignId)
      .then((entries) => {
        if (!cancelled) setJournal(entries)
      })
      .catch(() => {})
    return () => { cancelled = true }
  }, [activeCampaignId])

  const loadPlayerCharacter = async () => {
    if (!activeCampaignId) {
      setPlayerCharacter(null)
      return
    }
    try {
      const data = await fetchCampaignCharacter(activeCampaignId)
      const look = data?.look || null
      setPlayerCharacter(
        data?.character
          ? { ...data.character, currentLook: look }
          : null
      )
    } catch {
      setPlayerCharacter(null)
    }
  }

  useEffect(() => {
    loadPlayerCharacter()
  }, [activeCampaignId])

  const loadTraces = async () => {
    if (!activeCampaignId) return
    const list = await fetchTraces(activeCampaignId)
    setTraces(list)
  }

  useEffect(() => {
    loadTraces()
  }, [activeCampaignId])

  // Choices for the state we are in right now. The turn response carries the
  // next three, but the first screen of a campaign has no turn yet, and a
  // refusal leaves none either — so ask the engine for the current ones.
  useEffect(() => {
    if (!activeCampaignId) return undefined
    let alive = true
    fetchCampaignSuggestions(activeCampaignId)
      .then((list) => {
        if (!alive) return
        setSuggestions((current) => (current.length ? current : list))
      })
      .catch(() => {
        /* hints are advisory: a missing list just means no buttons */
      })
    return () => {
      alive = false
    }
  }, [activeCampaignId])

  // A campaign is rule-driven as soon as it has a bound world. The lane probe
  // answers 200 for unbound campaigns too, so a failed probe sets reachable:false
  // and must not be read as "unbound": the engine-only affordances stay closed.
  useEffect(() => {
    let cancelled = false
    if (!activeCampaignId) {
      setEngineLane({ checked: false, bound: false, reachable: null, state: null })
      return () => { cancelled = true }
    }
    fetchEngineAvailability(activeCampaignId).then((availability) => {
      if (cancelled) return
      setEngineLane({ checked: true, ...availability })
      if (availability && availability.bound) {
        fetchCampaignStory(activeCampaignId).then((story) => { if (!cancelled) setCampaignStory(story) }).catch(() => {})
      }
    })
    return () => { cancelled = true }
  }, [activeCampaignId])

  const resolvedOpening = scenarioView?.opening_narrative ?? activeScenario?.opening_narrative ?? ''
  const resolvedTone = scenarioView?.tone_instructions ?? activeScenario?.tone_instructions ?? ''
  const canRerollOpening =
    !!scenarioView &&
    scenarioView.opening_mode === 'ai' &&
    messages.length === 0 &&
    !isStreaming &&
    !regenerating

  const {
    applyEngineResult,
    stopStreaming,
    handleStructuredAction,
    handleAction,
    handleRewind,
    handleTimeskip,
  } = useTurnController({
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
  })

  const handleRerollOpening = async () => {
    if (!activeCampaignId || !canRerollOpening) return
    setRegenerating(true)
    try {
      const result = await regenerateOpening(activeCampaignId)
      setScenarioView((prev) => ({
        ...(prev || {}),
        opening_narrative: result.opening_narrative,
        has_generated_opening: true,
        opening_mode: prev?.opening_mode ?? 'ai',
      }))
    } catch (err) {
      const detail = err?.detail || '无法重新生成开场。'
      window.alert(detail)
    } finally {
      setRegenerating(false)
    }
  }

  const refreshStory = async () => {
    if (!activeCampaignId) return
    try {
      setCampaignStory(await fetchCampaignStory(activeCampaignId))
    } catch {
      /* 剧情进度是可选数据 */
    }
  }

  const loadJournal = async () => {
    if (activeCampaignId) {
      try {
        const entries = await fetchJournal(activeCampaignId)
        setJournal(entries)
      } catch {
        /* journal is optional */
      }
    }
  }

  // 打开工具前先把数据取回来（日志、调试台依赖每次实时的后端数据），
  // 然后再把面板切到停靠区。
  const openTool = async (id) => {
    if (!id) { setActiveTool(null); return }
    if (id === 'journal') loadJournal()
    if (id === 'story') refreshStory()
    if (id === 'devtools') loadTraces()
    if (id === 'character') loadPlayerCharacter()
    if (id === 'worldstudio') setActiveTool(id)
    setActiveTool(id)
  }

  const refreshJournal = async () => {
    if (activeCampaignId) {
      try {
        const entries = await fetchJournal(activeCampaignId)
        setJournal(entries)
      } catch {
        /* journal is optional */
      }
    }
  }

  return (
    <div className="flex h-screen [height:100dvh] bg-[#f6f5f1] bg-cover bg-center bg-fixed overflow-hidden">
      <Sidebar variant="play" activeTool={activeTool} onTool={openTool} traces={traces.length} />
      <div className="flex-1 min-w-0 flex flex-col h-full bg-[#fbfaf8]/90 backdrop-blur-md">

        {/* Combat Overlay */}
        <CombatOverlay
          active={engineLane.bound && combatMode}
          campaignId={activeCampaignId}
          onResolved={applyEngineResult}
        />

        {/* 常驻小地图：固定在右上角，点击展开完整地图。 */}
        <MiniMap campaignId={activeCampaignId} onOpen={() => setActiveTool('map')} />

        <GameHeader
          activeScenario={activeScenario}
          activeCampaignId={activeCampaignId}
          activeTool={activeTool}
          combatMode={combatMode}
          engineLane={engineLane}
          campaignStory={campaignStory}
          lastUsage={lastUsage}
          playerCharacter={playerCharacter}
          onSelectTool={setActiveTool}
        />

        {/* Main content area */}
        <div className="flex flex-1 overflow-hidden">
          <MessageFeed
            messages={messages}
            isStreaming={isStreaming}
            combatMode={combatMode}
            opening={resolvedOpening}
            canRerollOpening={canRerollOpening}
            regenerating={regenerating}
            onRerollOpening={handleRerollOpening}
          />
        </div>

        <ComposerBar
          engineLane={engineLane}
          suggestions={suggestions}
          isStreaming={isStreaming}
          draft={draft}
          hasMessages={messages.length > 0}
          rewinding={rewinding}
          onStructuredAction={handleStructuredAction}
          onSend={(input, picked) => { setSuggestions([]); handleAction(input, picked) }}
          onEdit={(input, picked) => {
            setSuggestions([])
            setDraft({ text: input, target: picked, at: Date.now() })
          }}
          onSubmit={handleAction}
          onStop={stopStreaming}
          onRewind={handleRewind}
        />
      </div>

      <Suspense fallback={null}>
        <ToolDock
          tool={activeTool}
          onClose={() => setActiveTool(null)}
          campaignId={activeCampaignId}
          context={{
            inventory,
            setInventory,
            engineBound: engineLane.bound,
            engineState: engineLane.state,
            onEngineAction: handleStructuredAction,
            busy: isStreaming,
            journal,
            refreshJournal,
            campaignStory,
            refreshStory,
            language: activeScenario?.language ?? 'zh',
            scenarioId: activeScenario?.id,
            onTimeskip: handleTimeskip,
            traces,
            fetchDomainEvents,
            fetchRequests: fetchCampaignRequests,
            fetchRequestDetail: fetchActionRecord,
            fetchAgents: getAgents,
            fetchAgentCalls: getAgentCalls,
            clearTraces: async () => { await deleteTraces(activeCampaignId); clearTraces() },
          }}
        />
      </Suspense>
    </div>
  )
}
