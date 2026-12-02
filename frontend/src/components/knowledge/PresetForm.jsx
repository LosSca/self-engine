import { inputClass } from './constants.js'
import { FieldLabel } from './ui.jsx'

export default function PresetForm({
  presetDraft, setPresetDraft, savingPreset, editingPresetId, onSave, onCancelEdit,
}) {
  return (
    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-4">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <label>
          <FieldLabel>名称</FieldLabel>
          <input
            className={inputClass}
            value={presetDraft.name}
            onChange={(e) => setPresetDraft({ ...presetDraft, name: e.target.value })}
          />
        </label>
        <label>
          <FieldLabel>用途</FieldLabel>
          <select
            className={inputClass}
            value={presetDraft.role}
            onChange={(e) => setPresetDraft({ ...presetDraft, role: e.target.value })}
          >
            <option value="narrator">叙事</option>
            <option value="intent">意图解析</option>
            <option value="dialogue">对话</option>
            <option value="summary">摘要</option>
            <option value="judge">判定</option>
            <option value="any">通用</option>
          </select>
        </label>
        <label>
          <FieldLabel>供应商（留空跟随全局）</FieldLabel>
          <input
            className={inputClass}
            value={presetDraft.provider}
            onChange={(e) => setPresetDraft({ ...presetDraft, provider: e.target.value })}
            placeholder="openai / local / anthropic"
          />
        </label>
        <label>
          <FieldLabel>模型（留空跟随全局）</FieldLabel>
          <input
            className={inputClass}
            value={presetDraft.model}
            onChange={(e) => setPresetDraft({ ...presetDraft, model: e.target.value })}
          />
        </label>
        <label>
          <FieldLabel>温度</FieldLabel>
          <input
            type="number"
            step="0.05"
            min="0"
            max="2"
            className={inputClass}
            value={presetDraft.temperature}
            onChange={(e) =>
              setPresetDraft({ ...presetDraft, temperature: Number(e.target.value) })
            }
          />
        </label>
        <label>
          <FieldLabel>最大输出 token</FieldLabel>
          <input
            type="number"
            min="1"
            className={inputClass}
            value={presetDraft.max_tokens}
            onChange={(e) =>
              setPresetDraft({ ...presetDraft, max_tokens: Number(e.target.value) })
            }
          />
        </label>
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
        {[
          ['top_p', 'top_p（0-1）', 0, 1, 0.05],
          ['top_k', 'top_k（0-1000）', 0, 1000, 1],
          ['min_p', 'min_p（0-1）', 0, 1, 0.01],
          ['repetition_penalty', '重复惩罚（0-3）', 0, 3, 0.05],
          ['presence_penalty', '存在惩罚（-2~2）', -2, 2, 0.1],
          ['frequency_penalty', '频率惩罚（-2~2）', -2, 2, 0.1],
          ['seed', '随机种子', 0, 2147483647, 1],
          ['context_window', '上下文窗口', 0, 2000000, 1024],
        ].map(([key, label, min, max, step]) => (
          <label key={key}>
            <FieldLabel>{label}</FieldLabel>
            <input
              type="number"
              className={inputClass}
              min={min}
              max={max}
              step={step}
              value={presetDraft[key] ?? ''}
              placeholder="留空跟随默认"
              onChange={(e) => setPresetDraft({
                ...presetDraft,
                [key]: e.target.value === '' ? null : Number(e.target.value),
              })}
            />
          </label>
        ))}
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <label>
          <FieldLabel>停止词（每行一个）</FieldLabel>
          <textarea
            className={inputClass + ' min-h-[80px]'}
            value={(presetDraft.stop || []).join('\n')}
            onChange={(e) => setPresetDraft({
              ...presetDraft,
              stop: e.target.value.split('\n').map((line) => line.trim()).filter(Boolean),
            })}
            placeholder={'\nUser:\n###'}
          />
        </label>
        <label>
          <FieldLabel>预设系统提示（追加到规则前，不能推翻规则）</FieldLabel>
          <textarea
            className={inputClass + ' min-h-[80px]'}
            value={presetDraft.system_prompt || ''}
            onChange={(e) => setPresetDraft({ ...presetDraft, system_prompt: e.target.value })}
            placeholder="保持冷峻、短句、第三人称。"
          />
        </label>
      </div>
      <label>
        <FieldLabel>备注</FieldLabel>
        <input
          className={inputClass}
          value={presetDraft.notes}
          onChange={(e) => setPresetDraft({ ...presetDraft, notes: e.target.value })}
        />
      </label>
      <div className="flex items-center gap-3">
        <button
          onClick={onSave}
          disabled={savingPreset}
          className="px-5 py-2 rounded-xl bg-white text-black text-xs font-bold tracking-[0.15em] hover:bg-gray-200 disabled:opacity-50"
        >
          {savingPreset ? '保存中…' : editingPresetId ? '保存预设' : '创建预设'}
        </button>
        {editingPresetId && (
          <button
            onClick={onCancelEdit}
            className="px-4 py-2 rounded-xl border border-[#e4e0d8] text-[#5c574f] text-xs hover:border-white/30 hover:text-[#1a1a1a]"
          >
            取消编辑
          </button>
        )}
      </div>
    </div>
  )
}
