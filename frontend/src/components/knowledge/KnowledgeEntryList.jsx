import KnowledgeEntryCard from './KnowledgeEntryCard.jsx'

export default function KnowledgeEntryList({ layers, grouped, entries, onEdit, onRemove }) {
  return (
    <>
      {entries.length === 0 && (
        <div className="rounded-2xl border border-dashed border-[#e4e0d8] py-10 text-center text-[#8a857c] text-xs">
          还没有知识条目。先写一条世界总览，再逐步补充场景与人物。
        </div>
      )}

      {layers.map((layer) => {
        const list = grouped[layer.id] || []
        if (list.length === 0) return null
        return (
          <div key={layer.id} className="flex flex-col gap-3">
            <div className="flex items-center gap-3 text-[10px] font-mono uppercase tracking-[0.25em] text-[#8a857c]">
              <span>{layer.label}</span>
              <span className="text-[#a8a29a]">{list.length}</span>
              <div className="flex-1 h-px bg-[#f3f1ec]" />
            </div>
            {list.map((entry) => (
              <KnowledgeEntryCard
                key={entry.id}
                entry={entry}
                onEdit={onEdit}
                onRemove={onRemove}
              />
            ))}
          </div>
        )
      })}
    </>
  )
}
