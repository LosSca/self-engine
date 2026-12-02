import { useCallback, useEffect, useMemo, useState } from 'react'
import {
  fetchKnowledgeLayers,
  fetchKnowledge,
  createKnowledge,
  updateKnowledge,
  deleteKnowledge,
  fetchPlayConfig,
  savePlayConfig,
  validateKnowledge,
  previewKnowledgeContext,
  generateKnowledgeDraft,
  fetchModelPresets,
  createModelPreset,
  updateModelPreset,
  deleteModelPreset,
} from '../api'
import { EMPTY_ENTRY, EMPTY_PRESET, splitList } from './knowledge/constants.js'
import StudioHeader from './knowledge/StudioHeader.jsx'
import KnowledgeTab from './knowledge/KnowledgeTab.jsx'
import ModeTab from './knowledge/ModeTab.jsx'
import PresetsTab from './knowledge/PresetsTab.jsx'

export default function KnowledgeStudio({ open, onClose, scenarioId, scenarioTitle, initialTab = 'knowledge' }) {
  const [tab, setTab] = useState(initialTab)
  const [layers, setLayers] = useState([])
  const [entries, setEntries] = useState([])
  const [config, setConfig] = useState(null)
  const [presets, setPresets] = useState([])
  const [draft, setDraft] = useState(EMPTY_ENTRY)
  const [editingId, setEditingId] = useState(null)
  const [creating, setCreating] = useState(false)
  const [savingEntry, setSavingEntry] = useState(false)
  const [savingConfig, setSavingConfig] = useState(false)
  const [errors, setErrors] = useState([])
  const [notice, setNotice] = useState('')
  const [preview, setPreview] = useState(null)
  const [previewFocus, setPreviewFocus] = useState('')
  const [aiPrompt, setAiPrompt] = useState('')
  const [aiCount, setAiCount] = useState(6)
  const [aiBusy, setAiBusy] = useState(false)
  const [aiDrafts, setAiDrafts] = useState([])
  const [presetDraft, setPresetDraft] = useState(EMPTY_PRESET)
  const [editingPresetId, setEditingPresetId] = useState(null)
  const [savingPreset, setSavingPreset] = useState(false)

  const loadAll = useCallback(async () => {
    setErrors([])
    try {
      const [layerData, entryData, configData, presetData] = await Promise.all([
        fetchKnowledgeLayers(),
        fetchKnowledge(scenarioId),
        fetchPlayConfig(scenarioId),
        fetchModelPresets(),
      ])
      setLayers(layerData.layers || [])
      setEntries(entryData || [])
      setConfig(configData)
      setPresets(presetData || [])
    } catch (err) {
      setErrors([err.message || '读取配置失败'])
    }
  }, [scenarioId])

  useEffect(() => {
    if (!open || !scenarioId) return
    setTab(initialTab)
    setPreview(null)
    setPreviewFocus('')
    setNotice('')
    setCreating(false)
    setEditingId(null)
    loadAll()
  }, [open, scenarioId, loadAll, initialTab])

  const grouped = useMemo(() => {
    const map = {}
    entries.forEach((entry) => {
      if (!map[entry.layer]) map[entry.layer] = []
      map[entry.layer].push(entry)
    })
    return map
  }, [entries])

  if (!open) return null

  const reportError = (err) => {
    if (Array.isArray(err.detail)) setErrors(err.detail)
    else if (typeof err.detail === 'string') setErrors([err.detail])
    else setErrors([err.message || '操作失败'])
  }

  const saveEntry = async () => {
    setSavingEntry(true)
    setErrors([])
    try {
      if (editingId) await updateKnowledge(editingId, draft)
      else await createKnowledge(scenarioId, draft)
      setCreating(false)
      setEditingId(null)
      setDraft(EMPTY_ENTRY)
      setNotice('知识条目已保存')
      await loadAll()
    } catch (err) {
      reportError(err)
    } finally {
      setSavingEntry(false)
    }
  }

  const removeEntry = async (entry) => {
    if (!confirm('删除知识条目「' + entry.title + '」？')) return
    setErrors([])
    try {
      await deleteKnowledge(entry.id)
      setNotice('已删除')
      await loadAll()
    } catch (err) {
      reportError(err)
    }
  }

  const saveConfig = async (patch) => {
    setSavingConfig(true)
    setErrors([])
    try {
      const next = { ...config, ...patch }
      const saved = await savePlayConfig(scenarioId, {
        mode: next.mode,
        storyline: next.storyline,
        max_depth: next.max_depth,
        context_budget_chars: next.context_budget_chars ?? 0,
        model_preset_id: next.model_preset_id,
        intent_preset_id: next.intent_preset_id ?? '',
        dialogue_preset_id: next.dialogue_preset_id ?? '',
        summary_preset_id: next.summary_preset_id ?? '',
        narrator_prompt: next.narrator_prompt ?? '',
      })
      setConfig(saved)
      setPreview(null)
      setNotice('运行模式已保存')
    } catch (err) {
      reportError(err)
    } finally {
      setSavingConfig(false)
    }
  }

  const runValidate = async () => {
    setErrors([])
    try {
      const result = await validateKnowledge(scenarioId)
      if (result.valid) setNotice('配置校验通过')
      else {
        setNotice('')
        setErrors(result.errors || [])
      }
    } catch (err) {
      reportError(err)
    }
  }

  const runPreview = async () => {
    setErrors([])
    try {
      const context = await previewKnowledgeContext(scenarioId, {
        mode: config.mode,
        maxDepth: config.max_depth,
        focus: splitList(previewFocus),
      })
      setPreview({
        ...context,
        blocks: Array.isArray(context?.blocks) ? context.blocks : [],
        stats: {
          ...(context?.stats || {}),
          excluded: Array.isArray(context?.stats?.excluded) ? context.stats.excluded : [],
        },
      })
    } catch (err) {
      reportError(err)
    }
  }

  const runAiKnowledge = async () => {
    if (!aiPrompt.trim() || aiBusy) return
    setAiBusy(true)
    setErrors([])
    setNotice('')
    try {
      const result = await generateKnowledgeDraft(scenarioId, {
        prompt: aiPrompt,
        count: aiCount,
      })
      setAiDrafts(result.entries || [])
      setNotice(`已生成 ${result.valid ?? 0} 条草稿，确认后再写入知识库`)
    } catch (err) {
      reportError(err)
    } finally {
      setAiBusy(false)
    }
  }

  const applyAiDrafts = async () => {
    const valid = aiDrafts.filter((item) => !item._error)
    if (valid.length === 0 || aiBusy) return
    setAiBusy(true)
    setErrors([])
    const pending = [...valid]
    let written = 0
    try {
      for (const item of valid) {
        await createKnowledge(scenarioId, item)
        pending.shift()
        written += 1
        setAiDrafts([...pending])
      }
      setAiDrafts([])
      setAiPrompt('')
      setNotice(`已写入 ${written} 条知识`)
      await loadAll()
    } catch (err) {
      setAiDrafts(pending)
      reportError(err)
      if (written > 0) {
        setNotice(`已写入 ${written} 条，剩余草稿保留；可直接重试`)
        await loadAll()
      }
    } finally {
      setAiBusy(false)
    }
  }

  const savePreset = async () => {
    setSavingPreset(true)
    setErrors([])
    try {
      if (editingPresetId) await updateModelPreset(editingPresetId, presetDraft)
      else await createModelPreset(presetDraft)
      setEditingPresetId(null)
      setPresetDraft(EMPTY_PRESET)
      setNotice('模型预设已保存')
      await loadAll()
    } catch (err) {
      reportError(err)
    } finally {
      setSavingPreset(false)
    }
  }

  const removePreset = async (preset) => {
    if (!confirm('删除预设「' + preset.name + '」？')) return
    setErrors([])
    try {
      await deleteModelPreset(preset.id)
      setNotice('已删除预设')
      await loadAll()
    } catch (err) {
      reportError(err)
    }
  }

  const startNewEntry = () => {
    setCreating(true)
    setEditingId(null)
    setDraft(EMPTY_ENTRY)
  }

  const startEditEntry = (entry) => {
    setDraft({
      layer: entry.layer,
      title: entry.title,
      content: entry.content,
      tags: entry.tags || [],
      depth: entry.depth,
      always_on: entry.always_on,
      mode_scope: entry.mode_scope,
      enabled: entry.enabled,
      sort_order: entry.sort_order,
      audience_npc_ids: entry.audience_npc_ids || [],
    })
    setEditingId(entry.id)
    setCreating(false)
    setErrors([])
  }

  const cancelEntryEdit = () => {
    setCreating(false)
    setEditingId(null)
    setErrors([])
  }

  const startEditPreset = (preset) => {
    setEditingPresetId(preset.id)
    setPresetDraft({
      name: preset.name,
      role: preset.role,
      provider: preset.provider,
      model: preset.model,
      temperature: preset.temperature,
      max_tokens: preset.max_tokens,
      top_p: preset.top_p ?? null,
      top_k: preset.top_k ?? null,
      min_p: preset.min_p ?? null,
      repetition_penalty: preset.repetition_penalty ?? null,
      presence_penalty: preset.presence_penalty ?? null,
      frequency_penalty: preset.frequency_penalty ?? null,
      seed: preset.seed ?? null,
      stop: preset.stop || [],
      system_prompt: preset.system_prompt || '',
      context_window: preset.context_window ?? 0,
      notes: preset.notes || '',
    })
  }

  const cancelPresetEdit = () => {
    setEditingPresetId(null)
    setPresetDraft(EMPTY_PRESET)
  }

  return (
    <div className="fixed inset-0 z-50 bg-[#f6f5f1]/80 flex items-start justify-center overflow-y-auto p-4 sm:p-8">
      <div className="w-full max-w-5xl bg-[#f6f5f1] border border-[#e4e0d8] rounded-[2rem] shadow-2xl">
        <StudioHeader
          scenarioTitle={scenarioTitle}
          onClose={onClose}
          tab={tab}
          onTabChange={setTab}
          notice={notice}
          errors={errors}
        />

        <div className="p-6">
          {tab === 'knowledge' && (
            <KnowledgeTab
              entries={entries}
              layers={layers}
              grouped={grouped}
              creating={creating}
              editingId={editingId}
              draft={draft}
              setDraft={setDraft}
              savingEntry={savingEntry}
              onNewEntry={startNewEntry}
              onEditEntry={startEditEntry}
              onCancelEdit={cancelEntryEdit}
              onSaveEntry={saveEntry}
              onRemoveEntry={removeEntry}
              aiPrompt={aiPrompt}
              setAiPrompt={setAiPrompt}
              aiCount={aiCount}
              setAiCount={setAiCount}
              aiBusy={aiBusy}
              aiDrafts={aiDrafts}
              setAiDrafts={setAiDrafts}
              onGenerateAi={runAiKnowledge}
              onApplyAiDrafts={applyAiDrafts}
            />
          )}

          {tab === 'mode' && config && (
            <ModeTab
              config={config}
              setConfig={setConfig}
              presets={presets}
              previewFocus={previewFocus}
              setPreviewFocus={setPreviewFocus}
              savingConfig={savingConfig}
              preview={preview}
              onSaveConfig={() => saveConfig({})}
              onValidate={runValidate}
              onPreview={runPreview}
            />
          )}

          {tab === 'presets' && (
            <PresetsTab
              presets={presets}
              presetDraft={presetDraft}
              setPresetDraft={setPresetDraft}
              editingPresetId={editingPresetId}
              savingPreset={savingPreset}
              onSave={savePreset}
              onCancelEdit={cancelPresetEdit}
              onEditPreset={startEditPreset}
              onRemovePreset={removePreset}
            />
          )}
        </div>
      </div>
    </div>
  )
}
