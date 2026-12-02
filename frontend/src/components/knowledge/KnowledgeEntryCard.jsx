import { SCOPE_LABELS } from './constants.js'

export default function KnowledgeEntryCard({ entry, onEdit, onRemove }) {
  return (
    <div
      className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-bold text-[#1a1a1a]">{entry.title}</span>
        <span className="text-[10px] font-mono px-2 py-0.5 rounded-full border border-[#e4e0d8] text-[#5c574f]">
          深度 {entry.depth}
        </span>
        <span className="text-[10px] font-mono px-2 py-0.5 rounded-full border border-[#e4e0d8] text-[#5c574f]">
          {SCOPE_LABELS[entry.mode_scope] || entry.mode_scope}
        </span>
        {entry.always_on && (
          <span className="text-[10px] font-mono px-2 py-0.5 rounded-full border border-amber-500/40 text-amber-400">
            常驻
          </span>
        )}
        {(entry.audience_npc_ids || []).length > 0 && (
          <span className="text-[10px] font-mono px-2 py-0.5 rounded-full border border-cyan-500/40 text-cyan-300">
            仅 {entry.audience_npc_ids.join('、')}
          </span>
        )}
        {!entry.enabled && (
          <span className="text-[10px] font-mono px-2 py-0.5 rounded-full border border-rose-500/40 text-rose-400">
            已停用
          </span>
        )}
        <div className="flex-1" />
        <button
          onClick={() => onEdit(entry)}
          className="text-[10px] text-[#5c574f] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
        >
          编辑
        </button>
        <button
          onClick={() => onRemove(entry)}
          className="text-[10px] text-[#8a857c] hover:text-rose-400 tracking-[0.15em] uppercase"
        >
          删除
        </button>
      </div>
      <p className="text-xs text-[#5c574f] leading-relaxed whitespace-pre-wrap">
        {entry.content}
      </p>
      {entry.tags && entry.tags.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {entry.tags.map((tag) => (
            <span
              key={tag}
              className="text-[10px] font-mono text-[#8a857c] border border-[#eae6de] rounded-md px-2 py-0.5"
            >
              {tag}
            </span>
          ))}
        </div>
      )}
    </div>
  )
}
