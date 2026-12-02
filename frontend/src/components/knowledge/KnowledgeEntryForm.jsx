import { useState } from 'react'
import { inputClass, splitList } from './constants.js'
import { FieldLabel } from './ui.jsx'

export default function KnowledgeEntryForm({ draft, setDraft, layers, onSubmit, onCancel, saving, submitLabel }) {
  const [tagsText, setTagsText] = useState((draft.tags || []).join(', '))

  const update = (patch) => setDraft({ ...draft, ...patch })

  return (
    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-5 flex flex-col gap-4">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <label>
          <FieldLabel>知识分层</FieldLabel>
          <select
            className={inputClass}
            value={draft.layer}
            onChange={(e) => update({ layer: e.target.value })}
          >
            {layers.map((layer) => (
              <option key={layer.id} value={layer.id}>
                {layer.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          <FieldLabel>标题</FieldLabel>
          <input
            className={inputClass}
            value={draft.title}
            onChange={(e) => update({ title: e.target.value })}
            placeholder="例如：北境的地理与传闻"
          />
        </label>
      </div>
      <label>
        <FieldLabel>内容（会被注入模型上下文，只作背景，不改变权威状态）</FieldLabel>
        <textarea
          className={inputClass + ' min-h-[120px] leading-relaxed'}
          value={draft.content}
          onChange={(e) => update({ content: e.target.value })}
          placeholder="写下玩家应当知道的世界设定、场景细节或人物小传。"
        />
      </label>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <label>
          <FieldLabel>深度（0 最外层，9 最内层）</FieldLabel>
          <input
            type="number"
            min="0"
            max="9"
            className={inputClass}
            value={draft.depth}
            onChange={(e) => update({ depth: Number(e.target.value) })}
          />
        </label>
        <label>
          <FieldLabel>标签（逗号分隔）</FieldLabel>
          <input
            className={inputClass}
            value={tagsText}
            onChange={(e) => {
              setTagsText(e.target.value)
              update({ tags: splitList(e.target.value) })
            }}
            placeholder="world, npc"
          />
        </label>
        <label>
          <FieldLabel>限定 NPC（逗号分隔，留空 = 所有场景）</FieldLabel>
          <input
            className={inputClass}
            value={(draft.audience_npc_ids || []).join(', ')}
            onChange={(e) => update({ audience_npc_ids: splitList(e.target.value) })}
            placeholder="guard, innkeeper"
          />
        </label>
        <label>
          <FieldLabel>模式范围</FieldLabel>
          <select
            className={inputClass}
            value={draft.mode_scope}
            onChange={(e) => update({ mode_scope: e.target.value })}
          >
            <option value="both">两种模式</option>
            <option value="storyline">仅故事线模式</option>
            <option value="free">仅自由模式</option>
          </select>
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-5 text-xs text-[#5c574f]">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={draft.always_on}
            onChange={(e) => update({ always_on: e.target.checked })}
          />
          常驻（不受深度上限与模式过滤影响；事件层的小事件在自由模式下也始终开启）
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={draft.enabled}
            onChange={(e) => update({ enabled: e.target.checked })}
          />
          启用
        </label>
      </div>
      <div className="flex items-center gap-3">
        <button
          onClick={onSubmit}
          disabled={saving}
          className="px-5 py-2 rounded-xl bg-white text-black text-xs font-bold tracking-[0.15em] hover:bg-gray-200 disabled:opacity-50"
        >
          {saving ? '保存中…' : submitLabel}
        </button>
        <button
          onClick={onCancel}
          className="px-5 py-2 rounded-xl border border-[#e4e0d8] text-[#5c574f] text-xs hover:border-white/30 hover:text-[#1a1a1a]"
        >
          取消
        </button>
      </div>
    </div>
  )
}
