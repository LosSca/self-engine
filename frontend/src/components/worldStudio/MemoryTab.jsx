import { Badge, EmptyHint, SectionNote } from './ui'
import { inputClass, primaryButton } from './constants'


export default function MemoryTab({ studio }) {
  const { playthroughs, memoryTarget, setMemoryTarget, memoryDryRun, setMemoryDryRun, memoryBusy, memoryResult, scenarioId, extractMemories } = studio

  return (
                <div className="flex flex-col gap-5">
                  <SectionNote>
                    从这段冒险已经写下的叙事里提炼知识条目。系统只读取已提交的叙述文本，用确定性规则挑句子（提问不算事实，谈玩家本人的归入人物，其余归入事件），并跳过场景里已有的条目。默认只预览不写入；写入的只是知识库内容，规则与状态都不会被改动。
                  </SectionNote>

                  <div className="flex flex-wrap items-center gap-3">
                    <select
                      className={inputClass + " max-w-[18rem]"}
                      value={memoryTarget}
                      onChange={(e) => setMemoryTarget(e.target.value)}
                      aria-label="提取来源冒险"
                    >
                      <option value="">选择冒险</option>
                      {playthroughs.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.label}
                        </option>
                      ))}
                    </select>
                    <label className="flex items-center gap-2 text-[11px] text-[#5c574f]">
                      <input
                        type="checkbox"
                        checked={memoryDryRun}
                        onChange={(e) => setMemoryDryRun(e.target.checked)}
                      />
                      只预览，不写入
                    </label>
                    <button
                      className={primaryButton}
                      disabled={memoryBusy || !scenarioId || !memoryTarget}
                      onClick={extractMemories}
                    >
                      {memoryBusy ? "提取中…" : memoryDryRun ? "预览" : "提取并写入"}
                    </button>
                    {!memoryTarget && (
                      <span className="text-[11px] text-amber-300/70">先选一段冒险，提取才有文本可读。</span>
                    )}
                    {!scenarioId && (
                      <span className="text-[11px] text-amber-300/70">先选一个场景。</span>
                    )}
                  </div>

                  {memoryResult && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone="accent">回合 {memoryResult.turns_read}</Badge>
                        <Badge tone="accent">提案 {(memoryResult.proposals || []).length}</Badge>
                        <Badge tone="accent">待写入 {(memoryResult.entries || []).length}</Badge>
                        <Badge tone={memoryResult.applied ? "good" : "muted"}>
                          {memoryResult.applied ? "已写入 " + (memoryResult.created_ids || []).length : "仅预览"}
                        </Badge>
                      </div>
                      {(memoryResult.warnings || []).length > 0 && (
                        <ul className="flex flex-col gap-1">
                          {memoryResult.warnings.map((item, index) => (
                            <li key={index} className="text-[11px] text-amber-200/70 leading-relaxed">
                              {item}
                            </li>
                          ))}
                        </ul>
                      )}
                      <ul className="flex flex-col gap-2">
                        {(memoryResult.entries || []).map((entry, index) => (
                          <li key={index} className="text-xs text-[#5c574f]">
                            <span className="font-mono uppercase tracking-[0.2em] text-[#1a1a1a]/35 text-[10px]">
                              {entry.layer}
                            </span>
                            <div className="text-[#1a1a1a]">{entry.title}</div>
                            <div className="text-[11px] text-[#8a857c]">{entry.content}</div>
                          </li>
                        ))}
                      </ul>
                      {(memoryResult.entries || []).length === 0 && (
                        <div className="text-[11px] text-[#1a1a1a]/35">没有新内容：这段冒险的叙述都已收录，或还没有可提炼的句子。</div>
                      )}
                    </div>
                  )}
                </div>
  )
}
