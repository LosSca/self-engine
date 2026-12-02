import KnowledgeAiPanel from './KnowledgeAiPanel.jsx'
import KnowledgeEntryForm from './KnowledgeEntryForm.jsx'
import KnowledgeEntryList from './KnowledgeEntryList.jsx'

export default function KnowledgeTab({
  entries, layers, grouped,
  creating, editingId, draft, setDraft, savingEntry,
  onNewEntry, onEditEntry, onCancelEdit, onSaveEntry, onRemoveEntry,
  aiPrompt, setAiPrompt, aiCount, setAiCount, aiBusy, aiDrafts, setAiDrafts,
  onGenerateAi, onApplyAiDrafts,
}) {
  return (
    <div className="flex flex-col gap-5">
      <KnowledgeAiPanel
        aiPrompt={aiPrompt}
        setAiPrompt={setAiPrompt}
        aiCount={aiCount}
        setAiCount={setAiCount}
        aiBusy={aiBusy}
        aiDrafts={aiDrafts}
        setAiDrafts={setAiDrafts}
        onGenerate={onGenerateAi}
        onApplyAiDrafts={onApplyAiDrafts}
      />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-[#8a857c] leading-relaxed max-w-2xl">
          深度链从 0 到 9：数值越小越先载入，超出运行模式上限的条目会被跳过（常驻条目除外）。
          自由模式下「仅故事线」条目不会被载入，但事件层的小事件只要设为常驻就始终开启。
        </p>
        <button
          onClick={onNewEntry}
          className="px-4 py-2 rounded-xl bg-white text-black text-xs font-bold tracking-[0.15em] hover:bg-gray-200"
        >
          新增知识
        </button>
      </div>

      {(creating || editingId) && (
        <KnowledgeEntryForm
          key={editingId || 'new'}
          draft={draft}
          setDraft={setDraft}
          layers={layers}
          saving={savingEntry}
          submitLabel={editingId ? '保存修改' : '创建条目'}
          onSubmit={onSaveEntry}
          onCancel={onCancelEdit}
        />
      )}

      <KnowledgeEntryList
        layers={layers}
        grouped={grouped}
        entries={entries}
        onEdit={onEditEntry}
        onRemove={onRemoveEntry}
      />
    </div>
  )
}
