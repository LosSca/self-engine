import { ROLE_LABELS, inputClass } from './constants.js'
import { FieldLabel } from './ui.jsx'
import KnowledgePreview from './KnowledgePreview.jsx'

export default function ModeTab({
  config, setConfig, presets, previewFocus, setPreviewFocus,
  savingConfig, preview, onSaveConfig, onValidate, onPreview,
}) {
  return (
    <div className="flex flex-col gap-6">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <button
          onClick={() => setConfig({ ...config, mode: 'free' })}
          className={
            'text-left p-5 rounded-2xl border transition-all ' +
            (config.mode === 'free'
              ? 'border-white/40 bg-white/[0.07]'
              : 'border-[#e4e0d8] bg-[#fbfaf7] hover:border-[#dcd8d0]')
          }
        >
          <div className="text-sm font-bold text-[#1a1a1a] mb-1">自由模式</div>
          <p className="text-xs text-[#5c574f] leading-relaxed">
            不设主故事线，玩家可以自由探索；世界知识与常驻小事件仍然生效。
          </p>
        </button>
        <button
          onClick={() => setConfig({ ...config, mode: 'storyline' })}
          className={
            'text-left p-5 rounded-2xl border transition-all ' +
            (config.mode === 'storyline'
              ? 'border-white/40 bg-white/[0.07]'
              : 'border-[#e4e0d8] bg-[#fbfaf7] hover:border-[#dcd8d0]')
          }
        >
          <div className="text-sm font-bold text-[#1a1a1a] mb-1">故事线模式</div>
          <p className="text-xs text-[#5c574f] leading-relaxed">
            按主干线与分支推进；节点只由前置节点与已满足条件进入，模型无法自行跳转。
          </p>
        </button>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <label>
          <FieldLabel>深度上限（0-9）</FieldLabel>
          <input
            type="number"
            min="0"
            max="9"
            className={inputClass}
            value={config.max_depth}
            onChange={(e) => setConfig({ ...config, max_depth: Number(e.target.value) })}
          />
        </label>
        <label>
          <FieldLabel>上下文预算（字符，0 = 不限）</FieldLabel>
          <input
            type="number"
            min="0"
            className={inputClass}
            value={config.context_budget_chars ?? 0}
            onChange={(e) => setConfig({ ...config, context_budget_chars: Number(e.target.value) })}
          />
        </label>
        <label>
          <FieldLabel>对话模型预设（talk，role = dialogue/any）</FieldLabel>
          <select
            className={inputClass}
            value={config.dialogue_preset_id || ''}
            onChange={(e) => setConfig({ ...config, dialogue_preset_id: e.target.value })}
          >
            <option value="">跟随全局设置</option>
            {presets
              .filter((preset) => preset.role === 'dialogue' || preset.role === 'any')
              .map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.name}（{ROLE_LABELS[preset.role] || preset.role}）
                </option>
              ))}
          </select>
        </label>
        <label>
          <FieldLabel>摘要模型预设（每 4 回合，role = summary/any）</FieldLabel>
          <select
            className={inputClass}
            value={config.summary_preset_id || ''}
            onChange={(e) => setConfig({ ...config, summary_preset_id: e.target.value })}
          >
            <option value="">不启用模型摘要</option>
            {presets
              .filter((preset) => preset.role === 'summary' || preset.role === 'any')
              .map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.name}（{ROLE_LABELS[preset.role] || preset.role}）
                </option>
              ))}
          </select>
        </label>
        <label>
          <FieldLabel>叙事模型预设</FieldLabel>
          <select
            className={inputClass}
            value={config.model_preset_id || ''}
            onChange={(e) => setConfig({ ...config, model_preset_id: e.target.value })}
          >
            <option value="">跟随全局设置</option>
            {presets.map((preset) => (
              <option key={preset.id} value={preset.id}>
                {preset.name}（{ROLE_LABELS[preset.role] || preset.role}）
              </option>
            ))}
          </select>
        </label>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <label>
          <FieldLabel>意图解析预设（role = intent/any）</FieldLabel>
          <select
            className={inputClass}
            value={config.intent_preset_id || ''}
            onChange={(e) => setConfig({ ...config, intent_preset_id: e.target.value })}
          >
            <option value="">跟随全局设置</option>
            {presets
              .filter((preset) => preset.role === 'intent' || preset.role === 'any')
              .map((preset) => (
                <option key={preset.id} value={preset.id}>
                  {preset.name}（{ROLE_LABELS[preset.role] || preset.role}）
                </option>
              ))}
          </select>
        </label>
        <label>
          <FieldLabel>叙事提示词模板（追加到系统规则前，不能推翻规则结果）</FieldLabel>
          <textarea
            className={inputClass + ' min-h-[80px]'}
            value={config.narrator_prompt || ''}
            onChange={(e) => setConfig({ ...config, narrator_prompt: e.target.value })}
            placeholder="例如：使用冷峻、短句的第三人称叙述。"
          />
        </label>
      </div>

      <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 text-xs text-[#5c574f]">
        故事线节点、分组、停用与 AI 生成已移至独立「故事线工坊」；
        这里保留运行模式、知识预算与模型预设。
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <label className="flex-1 min-w-[240px]">
          <FieldLabel>预览聚焦词（逗号分隔，如当前位置/人物 id）</FieldLabel>
          <input
            className={inputClass}
            value={previewFocus}
            onChange={(e) => setPreviewFocus(e.target.value)}
            placeholder="tavern, guard"
          />
        </label>
        <button
          onClick={onSaveConfig}
          disabled={savingConfig}
          className="px-5 py-2 rounded-xl bg-white text-black text-xs font-bold tracking-[0.15em] hover:bg-gray-200 disabled:opacity-50"
        >
          {savingConfig ? '保存中…' : '保存运行模式'}
        </button>
        <button
          onClick={onValidate}
          className="px-4 py-2 rounded-xl border border-[#e4e0d8] text-[#5c574f] text-xs hover:border-white/30 hover:text-[#1a1a1a]"
        >
          校验配置
        </button>
        <button
          onClick={onPreview}
          className="px-4 py-2 rounded-xl border border-[#e4e0d8] text-[#5c574f] text-xs hover:border-white/30 hover:text-[#1a1a1a]"
        >
          预览已保存配置的知识
        </button>
      </div>
      <KnowledgePreview preview={preview} />
    </div>
  )
}
