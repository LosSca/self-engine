import { ROLE_LABELS } from './constants.js'

export default function PresetList({ presets, onEdit, onRemove }) {
  return (
    <div className="flex flex-col gap-3">
      {presets.map((preset) => (
        <div
          key={preset.id}
          className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-wrap items-center gap-3"
        >
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <span className="text-sm font-bold text-[#1a1a1a]">{preset.name}</span>
              {preset.is_builtin && (
                <span className="text-[10px] font-mono px-2 py-0.5 rounded-full border border-[#e4e0d8] text-[#8a857c]">
                  内置
                </span>
              )}
            </div>
            <div className="text-[10px] font-mono text-[#8a857c] mt-1">
              {ROLE_LABELS[preset.role] || preset.role} · {preset.provider || '全局供应商'} ·{' '}
              {preset.model || '全局模型'} · 温度 {preset.temperature} · 上限{' '}
              {preset.max_tokens}
            </div>
          </div>
          <div className="flex-1" />
          <button
            onClick={() => onEdit(preset)}
            className="text-[10px] text-[#5c574f] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
          >
            编辑
          </button>
          {!preset.is_builtin && (
            <button
              onClick={() => onRemove(preset)}
              className="text-[10px] text-[#8a857c] hover:text-rose-400 tracking-[0.15em] uppercase"
            >
              删除
            </button>
          )}
        </div>
      ))}
    </div>
  )
}
