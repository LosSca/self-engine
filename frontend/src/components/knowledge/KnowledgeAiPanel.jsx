import { inputClass } from './constants.js'

export default function KnowledgeAiPanel({
  aiPrompt, setAiPrompt, aiCount, setAiCount, aiBusy, aiDrafts, setAiDrafts,
  onGenerate, onApplyAiDrafts,
}) {
  return (
    <div className="rounded-2xl border border-cyan-400/20 bg-cyan-400/[0.04] p-4 flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm font-bold text-cyan-100">AI 生成知识草稿</span>
        <span className="text-[10px] text-[#1a1a1a]/35">生成后先预览，确认再写入</span>
      </div>
      <textarea
        className={inputClass + ' min-h-[80px]'}
        value={aiPrompt}
        onChange={(e) => setAiPrompt(e.target.value)}
        placeholder="例如：为雾港写一组世界总览、酒馆场景、守夜人和一个夜间事件。"
      />
      <div className="flex flex-wrap items-center gap-3">
        <label className="text-xs text-[#5c574f] flex items-center gap-2">
          条数
          <input
            type="number"
            min="1"
            max="20"
            className={inputClass + ' w-20'}
            value={aiCount}
            onChange={(e) => setAiCount(Number(e.target.value))}
          />
        </label>
        <button
          onClick={onGenerate}
          disabled={aiBusy || !aiPrompt.trim()}
          className="px-4 py-2 rounded-xl bg-cyan-400 text-black text-xs font-bold hover:bg-cyan-300 disabled:opacity-40"
        >
          {aiBusy ? '生成中…' : '生成草稿'}
        </button>
        {aiDrafts.length > 0 && (
          <>
            <button onClick={onApplyAiDrafts} disabled={aiBusy} className="px-4 py-2 rounded-xl border border-emerald-400/40 text-emerald-200 text-xs hover:bg-emerald-400/10">
              全部写入知识库
            </button>
            <button onClick={() => setAiDrafts([])} className="text-xs text-[#8a857c] hover:text-[#1a1a1a]">清空</button>
          </>
        )}
      </div>
      {aiDrafts.length > 0 && (
        <div className="flex flex-col gap-2 max-h-72 overflow-auto">
          {aiDrafts.map((item, index) => (
            <div key={index} className="rounded-xl border border-[#e4e0d8] bg-[#fbfaf7] p-3 text-xs">
              {item._error ? (
                <span className="text-rose-300">{item._error}</span>
              ) : (
                <>
                  <div className="flex flex-wrap items-center gap-2 text-[#3a3630]">
                    <span className="font-bold">{item.title}</span>
                    <span className="text-[#8a857c]">[{item.layer}] 深度 {item.depth}</span>
                    {(item.tags || []).map((tag) => <span key={tag} className="text-[#8a857c]">#{tag}</span>)}
                  </div>
                  <p className="mt-1 text-[#1a1a1a]/45 whitespace-pre-wrap">{item.content}</p>
                </>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
