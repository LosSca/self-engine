export default function KnowledgePreview({ preview }) {
  if (!preview) return null

  return (
    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3">
      <div className="text-xs text-[#5c574f]">
        模式 {preview.stats.mode === 'free' ? '自由' : '故事线'} · 载入{' '}
        {preview.stats.included}/{preview.stats.total} 条 · 深度上限{' '}
        {preview.stats.max_depth}
      </div>
      <p className="text-xs text-[#8a857c]">优先知识来源节点：{(preview.story_nodes || []).join('、') || '无'}</p>
      <div className="flex flex-col gap-2">
        {preview.blocks.map((block) => (
          <div key={block.entry_id} className="text-xs text-[#3a3630]">
            <span className="text-[#8a857c] font-mono mr-2">[{block.layer}]</span>
            {block.title}
            <span className="text-[#8a857c] font-mono ml-2">深度 {block.depth}</span>
          </div>
        ))}
        {preview.blocks.length === 0 && (
          <span className="text-xs text-[#8a857c]">没有条目会被载入</span>
        )}
      </div>
      {preview.stats.excluded.length > 0 && (
        <div className="text-xs text-[#8a857c]">
          <p>另有 {preview.stats.excluded.length} 条被排除</p>
          <ul className="mt-2 list-disc pl-5 space-y-1">
            {preview.stats.excluded.map((entry) => <li key={entry.entry_id}>{entry.title}：{entry.reason}</li>)}
          </ul>
        </div>
      )}
    </div>
  )
}
