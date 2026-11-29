import { useCallback, useEffect, useState } from 'react'
import {
  authorScenario,
  bindCampaignWorld,
  commitWorldEdits,
  createWorld,
  enterWork,
  explainAction,
  extractKnowledge,
  fetchActionDetail,
  fetchActionTypes,
  fetchCampaignDiagnostics,
  fetchCampaignEngineState,
  fetchCampaignSnapshots,
  fetchCampaignStory,
  fetchCampaignStateDiff,
  fetchCampaigns,
  fetchEventExecutions,
  fetchQuestProgress,
  fetchWorld,
  fetchWorldMap,
  fetchWorlds,
  fetchWorks,
  generateWorldFromPrompt,
  simulateWorldEvent,
  validateWorldEvent,
  planRoom,
  progressQuestObjective,
  proposeWorldEdits,
  rollbackCampaign,
  saveWorldLocation,
} from '../api'
import GenerationFeedback from './GenerationFeedback'
import { WORLD_TEMPLATES } from '../data/worldTemplates'
import { EmptyHint, TabButton } from './worldStudio/ui'
import {
  TABS,
  ghostButton,
  inputClass,
  primaryButton,
  tinyInput,
} from './worldStudio/constants'
import {
  DELETERS,
  EMPTY_FOR,
  SAVERS,
  TAB_KIND,
  demoWorldTemplate,
} from './worldStudio/model'
import MapTab from './worldStudio/MapTab'
import WorksTab from './worldStudio/WorksTab'
import AuthorTab from './worldStudio/AuthorTab'
import MemoryTab from './worldStudio/MemoryTab'
import ChatTab from './worldStudio/ChatTab'
import DebugTab from './worldStudio/DebugTab'
import EvolutionTab from './worldStudio/EvolutionTab'
import { ActionsTab, DoorsTab, EntitiesTab, EventsTab, ItemsTab, QuestsTab } from './worldStudio/ResourceTabs'

const RESOURCE_TABS = {
  item: ItemsTab,
  door: DoorsTab,
  entity: EntitiesTab,
  event: EventsTab,
  quest: QuestsTab,
  action: ActionsTab,
}

export default function WorldStudio({ open, onClose, scenarioId, campaignId }) {
  // 后端的世界定义里，locations/items/entities 都可能是 null（旧存档或部分写入），
  // 直接 .map 会抛 "Cannot read properties of null"，整页被 ErrorBoundary 接住。
  const [worlds, setWorlds] = useState([])
  const [worldId, setWorldId] = useState('')
  const [world, setWorld] = useState(null)
  const [mapData, setMapData] = useState(null)
  const [tab, setTab] = useState('map')
  const [errors, setErrors] = useState([])
  const [notice, setNotice] = useState('')
  const [editor, setEditor] = useState(null)
  const [saving, setSaving] = useState(false)
  const [sim, setSim] = useState(null)
  const [debug, setDebug] = useState({ progress: null, story: null, executions: [], diagnostics: null, state: null, snapshots: [] })
  const [diff, setDiff] = useState(null)
  const [busyVersion, setBusyVersion] = useState(null)
  const [debugBusy, setDebugBusy] = useState(false)
  const [debugNonce, setDebugNonce] = useState(0)
  const [binding, setBinding] = useState(false)
  const [archiveBusy, setArchiveBusy] = useState(false)
  const [archiveMessage, setArchiveMessage] = useState('')
  const [templateKey, setTemplateKey] = useState('demo')
  const [aiWorldPrompt, setAiWorldPrompt] = useState('')
  const [aiWorldBusy, setAiWorldBusy] = useState(false)
  const [aiWorldSearch, setAiWorldSearch] = useState(true)
  const [aiWorldResult, setAiWorldResult] = useState(null)
  const [builtinActions, setBuiltinActions] = useState([])
  const [works, setWorks] = useState([])
  const [worksBusy, setWorksBusy] = useState(false)
  const [selectedWork, setSelectedWork] = useState('')
  const [selectedCharacter, setSelectedCharacter] = useState('')
  const [authorPrompt, setAuthorPrompt] = useState('')
  const [authorBusy, setAuthorBusy] = useState(false)
  const [authorDryRun, setAuthorDryRun] = useState(true)
  const [authorSearch, setAuthorSearch] = useState(true)
  const [authorResult, setAuthorResult] = useState(null)
  const [memoryTarget, setMemoryTarget] = useState('')
  const [memoryBusy, setMemoryBusy] = useState(false)
  const [memoryDryRun, setMemoryDryRun] = useState(true)
  const [memoryResult, setMemoryResult] = useState(null)
  const [plan, setPlan] = useState(null)
  const [planBusy, setPlanBusy] = useState(false)
  const [planError, setPlanError] = useState('')
  const [explain, setExplain] = useState(null)
  const [chatLog, setChatLog] = useState([])
  const [chatDraft, setChatDraft] = useState('')
  const [chatProposal, setChatProposal] = useState(null)
  const [chatBusy, setChatBusy] = useState(false)
  const [chatError, setChatError] = useState('')

  const report = useCallback((err) => {
    if (Array.isArray(err && err.detail)) setErrors(err.detail)
    else if (typeof (err && err.detail) === 'string') setErrors([err.detail])
    else setErrors([(err && err.message) || '操作失败'])
    setNotice('')
  }, [])

  const loadWorld = useCallback(async (id) => {
    if (!id) {
      setWorld(null)
      setMapData(null)
      return
    }
    const [definition, map] = await Promise.all([fetchWorld(id), fetchWorldMap(id)])
    setWorld(definition)
    setMapData(map)
  }, [])

  const fetchActionCatalogue = useCallback(async () => {
    try {
      setBuiltinActions((await fetchActionTypes()) || [])
    } catch {
      // The catalogue is a convenience reference; failing to load it must not
      // block editing the world itself.
      setBuiltinActions([])
    }
  }, [])

  useEffect(() => {
    if (!open || tab !== 'actions' || builtinActions.length > 0) return undefined
    fetchActionCatalogue()
    return undefined
  }, [open, tab, builtinActions.length, fetchActionCatalogue])

  useEffect(() => {
    if (!open || tab !== 'works' || works.length > 0) return undefined
    let cancelled = false
    ;(async () => {
      try {
        const list = await fetchWorks()
        if (cancelled) return
        setWorks(list || [])
        if (!selectedWork && list && list[0]) setSelectedWork(list[0].title)
      } catch (err) {
        if (!cancelled) report(err)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [open, tab, works.length, selectedWork, report])

  useEffect(() => {
    if (!open) return undefined
    let cancelled = false
    setErrors([])
    setNotice('')
    setEditor(null)
    setSim(null)
    setTab('map')
    ;(async () => {
      try {
        const list = await fetchWorlds(scenarioId || undefined)
        if (cancelled) return
        setWorlds(list || [])
        if (list && list.length > 0) {
          const chosen = list.find((item) => item.scenario_id === scenarioId) || list[0]
          setWorldId(chosen.world_id)
          await loadWorld(chosen.world_id)
        } else {
          setWorldId('')
          setWorld(null)
          setMapData(null)
        }
      } catch (err) {
        if (!cancelled) report(err)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [open, scenarioId, loadWorld, report])

  // A world can be played without the current session: any campaign bound to
  // it is a valid playthrough to preview. The active campaign wins.
  const [campaigns, setCampaigns] = useState([])
  const [playCampaignId, setPlayCampaignId] = useState('')

  useEffect(() => {
    if (!open || !scenarioId) return undefined
    let cancelled = false
    fetchCampaigns(scenarioId)
      .then((list) => {
        if (!cancelled) setCampaigns(list || [])
      })
      .catch(() => {
        if (!cancelled) setCampaigns([])
      })
    return () => {
      cancelled = true
    }
  }, [open, scenarioId])

  const playthroughs = []
  for (const campaign of campaigns) {
    const id = campaign.id || campaign.campaign_id
    if (id) playthroughs.push({ id, label: campaign.player_name || id })
  }
  if (campaignId && !playthroughs.some((item) => item.id === campaignId)) {
    playthroughs.unshift({ id: campaignId, label: '当前冒险' })
  }
  const previewCampaignId = playCampaignId || campaignId || (playthroughs[0] ? playthroughs[0].id : '')

  useEffect(() => {
    if (!open || tab !== 'debug' || !campaignId) return undefined
    let cancelled = false
    ;(async () => {
      setDebugBusy(true)
      try {
        const [progress, story, executions, diagnostics, state, snapshots] = await Promise.all([
          fetchQuestProgress(campaignId).catch(() => null),
          fetchCampaignStory(campaignId).catch(() => null),
          fetchEventExecutions(campaignId, { limit: 50 }).catch(() => []),
          fetchCampaignDiagnostics(campaignId).catch(() => null),
          fetchCampaignEngineState(campaignId).catch(() => null),
          fetchCampaignSnapshots(campaignId, 30).catch(() => []),
        ])
        if (!cancelled)
          setDebug({ progress, story, executions: executions || [], diagnostics, state, snapshots: snapshots || [] })
      } finally {
        if (!cancelled) setDebugBusy(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [open, tab, campaignId, debugNonce])

  /**
   * Manual progress is an authoring/debug action, not a player action: it goes
   * through the same commit path as an action (validated effect, new state
   * version, domain event) so the campaign's history stays coherent. The
   * backend refuses it outside the debug/dev environment.
   */
  const loadPlan = async () => {
    if (!worldId) return
    setPlanBusy(true)
    setPlanError('')
    setExplain(null)
    try {
      const data = await planRoom(worldId, campaignId || '')
      setPlan(data)
    } catch (err) {
      setPlanError(err.message || '规划失败')
      setPlan(null)
    } finally {
      setPlanBusy(false)
    }
  }

  const explainRow = async (action, target) => {
    if (!worldId) return
    setPlanError('')
    try {
      const data = await explainAction(worldId, action, target, campaignId || '')
      setExplain(data)
    } catch (err) {
      setPlanError(err.message || '解释失败')
    }
  }

  const sendChat = async () => {
    const message = chatDraft.trim()
    if (!message || !worldId) return
    setChatBusy(true)
    setChatError('')
    const history = chatLog.map((turn) => ({ role: turn.role, text: turn.text }))
    try {
      const data = await proposeWorldEdits(worldId, message, { history })
      setChatLog((log) => [
        ...log,
        { role: 'user', text: message },
        { role: 'assistant', text: data.reply || '（没有说明）', warnings: data.warnings || [] },
      ])
      setChatDraft('')
      setChatProposal(data)
    } catch (err) {
      setChatError(err.message || '生成失败')
    } finally {
      setChatBusy(false)
    }
  }

  const commitChatProposal = async () => {
    if (!chatProposal || !worldId) return
    setChatBusy(true)
    setChatError('')
    try {
      const result = await commitWorldEdits(worldId, chatProposal)
      if (result.world_saved) {
        setChatLog((log) => [...log, { role: 'assistant', text: '已写入世界：' + chatProposal.ops.map((op) => op.summary).join('、') }])
        await selectWorld(worldId)
      } else {
        setChatLog((log) => [...log, { role: 'assistant', text: '没有写入：' + (result.warnings || []).join('、') }])
      }
      setChatProposal(null)
    } catch (err) {
      setChatError(err.message || '保存失败')
    } finally {
      setChatBusy(false)
    }
  }

  const progressObjective = async (questId, objectiveId) => {
    if (!campaignId) return
    setNotice('')
    setErrors([])
    try {
      await progressQuestObjective(campaignId, questId, objectiveId, 1)
      const progress = await fetchQuestProgress(campaignId).catch(() => null)
      setDebug((prev) => ({ ...prev, progress }))
      setDebugNonce((value) => value + 1)
    } catch (err) {
      report(err)
    }
  }

  const selectWorld = async (id) => {
    setPlayCampaignId('')
    setErrors([])
    setNotice('')
    setEditor(null)
    setSim(null)
    setWorldId(id)
    try {
      await loadWorld(id)
    } catch (err) {
      report(err)
    }
  }

  const generateAiWorld = async (searchQuery = '') => {
    if (!aiWorldPrompt.trim() || aiWorldBusy) return
    setAiWorldBusy(true)
    setErrors([])
    setNotice('')
    setAiWorldResult(null)
    try {
      const result = await generateWorldFromPrompt({
        scenarioId: scenarioId || '',
        prompt: aiWorldPrompt,
        search: aiWorldSearch,
        searchQuery,
      })
      setAiWorldResult(result)
      const list = await fetchWorlds(scenarioId || undefined)
      setWorlds(list || [])
      setWorldId(result.world_id)
      await loadWorld(result.world_id)
      setAiWorldPrompt('')
      setNotice(`已生成世界：${result.name}（${result.counts?.locations ?? 0} 地点）`)
    } catch (err) {
      report(err)
    } finally {
      setAiWorldBusy(false)
    }
  }

  const loadWorks = async () => {
    setWorksBusy(true)
    setErrors([])
    try {
      const list = await fetchWorks()
      setWorks(list || [])
      if (!selectedWork || !(list || []).some((item) => item.title === selectedWork)) {
        setSelectedWork((list && list[0] && list[0].title) || '')
      }
    } catch (err) {
      report(err)
    } finally {
      setWorksBusy(false)
    }
  }

  const currentWork = (works || []).find((item) => item.title === selectedWork) || null

  const enterCurrentWork = async () => {
    if (!currentWork || worksBusy) return
    const character = currentWork.characters.find((item) => item.name === selectedCharacter) || currentWork.characters[0]
    if (!character) return
    setWorksBusy(true)
    setErrors([])
    setNotice('')
    try {
      const result = await enterWork({
        workTitle: currentWork.title,
        characterName: character.name,
        scenarioId: scenarioId || '',
        campaignId: campaignId || '',
      })
      const list = await fetchWorlds(scenarioId || undefined)
      setWorlds(list || [])
      setWorldId(result.world_id)
      await loadWorld(result.world_id)
      const pickNote = result.character_pick ? `，角色已记录为 ${result.character_pick.name}` : ''
      setNotice(`已穿越到《${result.work.title}》：${result.world_name}（${result.locations} 地点）${pickNote}`)
    } catch (err) {
      report(err)
    } finally {
      setWorksBusy(false)
    }
  }

  const authorCurrentScenario = async (searchQuery = '') => {
    if (!authorPrompt.trim() || authorBusy) return
    setAuthorBusy(true)
    setErrors([])
    setNotice('')
    setAuthorResult(null)
    try {
      const result = await authorScenario({
        prompt: authorPrompt,
        scenarioId: scenarioId || '',
        save: !authorDryRun,
        search: authorSearch,
        searchQuery,
      })
      setAuthorResult(result)
      if (result.status === 'saved') {
        const list = await fetchWorlds(scenarioId || undefined)
        setWorlds(list || [])
        setNotice(`剧本已保存：${result.scenario_title}`)
      }
    } catch (err) {
      report(err)
    } finally {
      setAuthorBusy(false)
    }
  }

  const extractMemories = async () => {
    if (!scenarioId || !memoryTarget || memoryBusy) return
    setMemoryBusy(true)
    setErrors([])
    setNotice("")
    setMemoryResult(null)
    try {
      const result = await extractKnowledge(scenarioId, {
        campaignId: memoryTarget,
        apply: !memoryDryRun,
      })
      setMemoryResult(result)
      if (result.applied) setNotice("已写入 " + (result.created_ids || []).length + " 条知识")
    } catch (err) {
      report(err)
    } finally {
      setMemoryBusy(false)
    }
  }

  const createTemplateWorld = async () => {
    setErrors([])
    setNotice('')
    const stem = (scenarioId || 'world').replace(/[^a-zA-Z0-9]/g, '').slice(0, 12) || 'world'
    const suffix = templateKey === 'demo' ? '' : '_' + templateKey.replace(/[^a-z0-9]/g, '')
    let id = 'world_' + stem + suffix
    if (worlds.some((item) => item.world_id === id)) {
      id = id + '_' + Date.now().toString(36).slice(-4)
    }
    const template = WORLD_TEMPLATES.find((item) => item.key === templateKey)
    const definition = template
      ? template.build(scenarioId || '', id)
      : demoWorldTemplate(scenarioId || '', id)
    try {
      await createWorld(definition)
      const list = await fetchWorlds(scenarioId || undefined)
      setWorlds(list || [])
      setWorldId(id)
      await loadWorld(id)
      setNotice('已创建世界：' + definition.name)
    } catch (err) {
      report(err)
    }
  }

  const saveLocationPosition = async (locationId, position) => {
    if (!worldId || !world) return
    const source = (world.locations || []).find((item) => item.id === locationId)
    if (!source) return
    // Only an actual move is worth a write: dragging a node a few pixels must not
    // churn the world document or the notice line.
    if (source.x === position.x && source.y === position.y) return
    setErrors([])
    setNotice('')
    try {
      const updated = await saveWorldLocation(worldId, locationId, { ...source, ...position })
      setWorld(updated)
      setMapData(await fetchWorldMap(worldId))
      setNotice(`已写入坐标：${locationId} (${position.x}, ${position.y})`)
    } catch (err) {
      report(err)
    }
  }

  const removeExit = async (sourceId, targetId) => {
    if (!worldId || !world) return
    const source = (world.locations || []).find((item) => item.id === sourceId)
    if (!source) return
    const exits = (source.exits || []).filter((exit) => exit.target_id !== targetId)
    setErrors([])
    setNotice('')
    try {
      const updated = await saveWorldLocation(worldId, sourceId, { ...source, exits })
      setWorld(updated)
      setMapData(await fetchWorldMap(worldId))
      setNotice('已删除出口 ' + sourceId + ' → ' + targetId)
    } catch (err) {
      report(err)
    }
  }

  const openEditor = (kind, value) => {
    setErrors([])
    setNotice('')
    setEditor({
      kind,
      value: value ? JSON.parse(JSON.stringify(value)) : { ...EMPTY_FOR[kind] },
      isNew: !value,
    })
  }

  const editLocationById = (locationId) => {
    const location = ((world && world.locations) || []).find((item) => item.id === locationId)
    if (location) openEditor('location', location)
  }

  const save = async () => {
    if (!editor || !worldId) return
    const { kind, value } = editor
    if (!value.id) {
      setErrors(['ID 不能为空'])
      return
    }
    setSaving(true)
    setErrors([])
    setNotice('')
    try {
      const updated = await SAVERS[kind](worldId, value.id, value)
      setWorld(updated)
      setEditor(null)
      setNotice('已保存 ' + (value.name || value.title || value.label || value.id))
      setMapData(await fetchWorldMap(worldId))
      setWorlds((prev) =>
        prev.map((item) =>
          item.world_id === updated.world_id
            ? { ...item, name: updated.name, scenario_id: updated.scenario_id }
            : item
        )
      )
    } catch (err) {
      report(err)
    } finally {
      setSaving(false)
    }
  }

  const remove = async (kind, value) => {
    if (!worldId) return
    const label = value.name || value.title || value.label || value.id
    if (!window.confirm('删除「' + label + '」？引用它的出口与列表项也会被清理。')) return
    setErrors([])
    setNotice('')
    try {
      const updated = await DELETERS[kind](worldId, value.id)
      setWorld(updated)
      setEditor(null)
      setNotice('已删除「' + label + '」')
      setMapData(await fetchWorldMap(worldId))
    } catch (err) {
      report(err)
    }
  }

  const runValidate = async (eventId) => {
    setErrors([])
    setNotice('')
    try {
      const result = await validateWorldEvent(worldId, eventId)
      if (result.valid) setNotice('事件「' + eventId + '」校验通过')
      else setErrors(result.errors || [])
    } catch (err) {
      report(err)
    }
  }

  const runSimulate = async (eventId) => {
    setErrors([])
    setNotice('')
    try {
      const result = await simulateWorldEvent(worldId, eventId, campaignId || undefined)
      setSim({ eventId, result })
      setNotice('事件「' + eventId + '」模拟完成；模拟不会写入真实状态')
    } catch (err) {
      report(err)
    }
  }

  const compareWithPrevious = async (version) => {
    if (!campaignId) return
    setErrors([])
    setBusyVersion(version)
    try {
      const result = await fetchCampaignStateDiff(campaignId, version - 1, version)
      setDiff({ from: version - 1, to: version, changed: result.changed || {} })
    } catch (err) {
      report(err)
      setDiff(null)
    } finally {
      setBusyVersion(null)
    }
  }

  const rollbackTo = async (version) => {
    if (!campaignId) return
    if (!window.confirm('把当前冒险回滚到版本 ' + version + '？回滚会生成一个新的版本，历史记录不会删除。')) return
    setErrors([])
    setBusyVersion(version)
    try {
      const result = await rollbackCampaign(campaignId, version, 'via world studio debug')
      setNotice('已回滚到版本 ' + version + '，当前版本 ' + (result.state?.version ?? result.restored_version ?? ''))
      setDebugNonce((n) => n + 1)
    } catch (err) {
      report(err)
    } finally {
      setBusyVersion(null)
    }
  }

  const inspectAction = async (requestId) => {
    if (!requestId) return
    setErrors([])
    try {
      const result = await fetchActionDetail(requestId)
      setDiff({ action: requestId, detail: result })
    } catch (err) {
      report(err)
      setDiff(null)
    }
  }

  const bindWorld = async () => {
    if (!campaignId || !worldId) return
    setErrors([])
    setNotice('')
    setBinding(true)
    try {
      await bindCampaignWorld(campaignId, worldId)
      setNotice('已把世界「' + (world?.name || worldId) + '」绑定到当前冒险')
      setDebugNonce((n) => n + 1)
    } catch (err) {
      report(err)
    } finally {
      setBinding(false)
    }
  }

  if (!open) return null

  const activeKind = TAB_KIND[tab] || null


  const studio = {
    aiWorldBusy,
    aiWorldPrompt,
    aiWorldResult,
    aiWorldSearch,
    archiveBusy,
    archiveMessage,
    authorBusy,
    authorCurrentScenario,
    authorDryRun,
    authorPrompt,
    authorResult,
    authorSearch,
    bindWorld,
    binding,
    builtinActions,
    busyVersion,
    campaignId,
    campaigns,
    chatBusy,
    chatDraft,
    chatError,
    chatLog,
    chatProposal,
    commitChatProposal,
    compareWithPrevious,
    createTemplateWorld,
    currentWork,
    debug,
    debugBusy,
    debugNonce,
    diff,
    editLocationById,
    editor,
    enterCurrentWork,
    errors,
    explain,
    explainRow,
    extractMemories,
    fetchActionCatalogue,
    generateAiWorld,
    inspectAction,
    loadPlan,
    loadWorks,
    loadWorld,
    mapData,
    memoryBusy,
    memoryDryRun,
    memoryResult,
    memoryTarget,
    notice,
    openEditor,
    plan,
    planBusy,
    planError,
    playCampaignId,
    playthroughs,
    previewCampaignId,
    progressObjective,
    remove,
    removeExit,
    report,
    rollbackTo,
    runSimulate,
    runValidate,
    save,
    saveLocationPosition,
    saving,
    scenarioId,
    selectWorld,
    selectedCharacter,
    selectedWork,
    sendChat,
    setAiWorldBusy,
    setAiWorldPrompt,
    setAiWorldResult,
    setAiWorldSearch,
    setArchiveBusy,
    setArchiveMessage,
    setAuthorBusy,
    setAuthorDryRun,
    setAuthorPrompt,
    setAuthorResult,
    setAuthorSearch,
    setBinding,
    setBuiltinActions,
    setBusyVersion,
    setCampaigns,
    setChatBusy,
    setChatDraft,
    setChatError,
    setChatLog,
    setChatProposal,
    setDebug,
    setDebugBusy,
    setDebugNonce,
    setDiff,
    setEditor,
    setErrors,
    setExplain,
    setMapData,
    setMemoryBusy,
    setMemoryDryRun,
    setMemoryResult,
    setMemoryTarget,
    setNotice,
    setPlan,
    setPlanBusy,
    setPlanError,
    setPlayCampaignId,
    setSaving,
    setSelectedCharacter,
    setSelectedWork,
    setSim,
    setTab,
    setTemplateKey,
    setWorks,
    setWorksBusy,
    setWorld,
    setWorldId,
    setWorlds,
    sim,
    tab,
    templateKey,
    works,
    worksBusy,
    world,
    worldId,
    worlds,
  }

  const ResourceView = activeKind ? RESOURCE_TABS[activeKind] : null

  return (
    <div className="fixed inset-0 z-50 bg-[#f6f5f1]/80 flex items-start justify-center overflow-y-auto p-4 sm:p-8">
      <div className="w-full max-w-5xl bg-[#f6f5f1] border border-[#e4e0d8] rounded-[2rem] shadow-2xl">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 p-6 border-b border-[#e4e0d8]">
          <div className="flex items-start gap-4">
            <img
              src="/self-reference-mark.png"
              alt=""
              aria-hidden="true"
              width="44"
              height="44"
              className="mt-1 opacity-70 shrink-0"
              draggable="false"
            />
            <div>
              <div className="text-[10px] font-mono uppercase tracking-[0.3em] text-[#8a857c] mb-2">
                世界 · 实体 · 事件 · 任务
              </div>
              <h2 className="text-2xl font-bold text-[#1a1a1a]">{(world && world.name) || '世界工坊'}</h2>
              <p className="text-xs text-[#8a857c] mt-2">
                这里配置的世界是规则的事实来源；叙事只能描述已经提交的状态变化。
              </p>
            </div>
          </div>
          <button onClick={onClose} className={ghostButton + ' self-start'}>
            关闭
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3 px-6 pt-5">
          <select
            className={tinyInput + ' max-w-[16rem]'}
            value={worldId}
            onChange={(e) => selectWorld(e.target.value)}
          >
            {worlds.length === 0 && <option value="">还没有世界</option>}
            {worlds.map((item) => (
              <option key={item.world_id} value={item.world_id}>
                {item.name}（{item.world_id}）
              </option>
            ))}
          </select>
          <select
            className={inputClass + ' max-w-[15rem]'}
            value={templateKey}
            onChange={(e) => setTemplateKey(e.target.value)}
            aria-label="世界模板"
          >
            <option value="demo">村庄与上锁的仓库</option>
            {WORLD_TEMPLATES.map((template) => (
              <option key={template.key} value={template.key}>{template.name}</option>
            ))}
          </select>
          <button onClick={createTemplateWorld} className={ghostButton}>
            从模板创建工作世界
          </button>
          <div className="flex-1" />
          <button
            onClick={async () => {
              setErrors([])
              try {
                setWorlds((await fetchWorlds(scenarioId || undefined)) || [])
                if (worldId) await loadWorld(worldId)
                setNotice('已刷新')
              } catch (err) {
                report(err)
              }
            }}
            className="text-[10px] text-[#8a857c] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
          >
            刷新
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3 px-6 pt-4">
          {TABS.map(([id, label]) => (
            <TabButton key={id} active={tab === id} onClick={() => setTab(id)}>
              {label}
            </TabButton>
          ))}
        </div>

        {(notice || errors.length > 0) && (
          <div className="px-6 pt-4">
            {notice && (
              <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-emerald-300 text-xs px-4 py-2">
                {notice}
              </div>
            )}
            {errors.length > 0 && (
              <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 text-rose-300 text-xs px-4 py-3 mt-2">
                <div className="font-bold mb-1">配置未通过校验</div>
                <ul className="list-disc pl-5 space-y-1">
                  {errors.map((item, index) => (
                    <li key={index}>{typeof item === 'string' ? item : JSON.stringify(item)}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        <div className="p-6">
          {!world && (
            <div className="flex flex-col items-start gap-4">
              <EmptyHint>
                这个剧本还没有绑定世界。可以从模板创建一个最小可玩世界（村庄、森林、上锁的仓库和一把钥匙），再改成你自己的设定。
              </EmptyHint>
              <div className="flex flex-wrap items-center gap-3">
                <select
                  className={inputClass + ' max-w-[15rem]'}
                  value={templateKey}
                  onChange={(e) => setTemplateKey(e.target.value)}
                  aria-label="世界模板"
                >
                  <option value="demo">村庄与上锁的仓库</option>
                  {WORLD_TEMPLATES.map((template) => (
                    <option key={template.key} value={template.key}>{template.name}</option>
                  ))}
                </select>
                <button onClick={createTemplateWorld} className={primaryButton}>
                  从模板创建工作世界
                </button>
              </div>
              <div className="rounded-2xl border border-cyan-400/20 bg-cyan-400/[0.04] p-4 flex flex-col gap-3 w-full max-w-2xl">
                <span className="text-sm font-bold text-cyan-100">或者用 AI 生成一个世界</span>
                <textarea
                  className={inputClass + ' min-h-[70px]'}
                  value={aiWorldPrompt}
                  onChange={(e) => setAiWorldPrompt(e.target.value)}
                  placeholder="描述地点、人物、冲突与目标，越具体越好。"
                />
                <div className="flex flex-wrap items-center gap-3">
                  <button
                    onClick={() => generateAiWorld()}
                    disabled={aiWorldBusy || !aiWorldPrompt.trim()}
                    className="px-4 py-2 rounded-xl bg-[#0e7c8c] text-white text-xs font-bold hover:bg-[#0b6b79] disabled:opacity-40"
                  >
                    {aiWorldBusy ? '生成中…' : 'AI 生成并保存世界'}
                  </button>
                  <label className="flex items-center gap-2 text-[11px] text-[#5c574f]">
                    <input
                      type="checkbox"
                      checked={aiWorldSearch}
                      onChange={(e) => setAiWorldSearch(e.target.checked)}
                    />
                    联网检索
                  </label>
                </div>
                <GenerationFeedback
                  result={aiWorldResult}
                  onRetry={(query) => generateAiWorld(query)}
                  busy={aiWorldBusy}
                  tone="dark"
                  testId="ai-world-feedback"
                />
              </div>
            </div>
          )}


          {world && tab === 'map' && <MapTab studio={studio} />}

          {world && ResourceView && <ResourceView studio={studio} />}

          {tab === 'works' && <WorksTab studio={studio} />}
          {tab === 'author' && <AuthorTab studio={studio} />}
          {tab === 'memory' && <MemoryTab studio={studio} />}
          {tab === 'chat' && <ChatTab studio={studio} />}
          {tab === 'evolution' && (
            <EvolutionTab
              worldId={worldId}
              campaignId={campaignId}
              world={world}
              onCommitted={() => loadWorld(worldId)}
            />
          )}
          {world && tab === 'debug' && <DebugTab studio={studio} />}
        </div>
      </div>
    </div>
  )
}
