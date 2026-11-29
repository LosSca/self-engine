import { Badge, EmptyHint, SectionNote } from './ui'
import { ghostButton, inputClass, primaryButton } from './constants'


export default function ChatTab({ studio }) {
  const { worldId, chatLog, setChatLog, chatDraft, setChatDraft, chatBusy, chatError, setChatError, chatProposal, setChatProposal, sendChat, commitChatProposal } = studio

  return (
                <div className="flex flex-col gap-5">
                  <SectionNote>
                    用一句话不断补全这个世界：说「加一条通往河边的小路」「这扇门需要黄铜钥匙」，系统会把它变成具体的编辑操作。模型只能提出操作，所有改动都先在副本上校验，确认无误才写入世界文档；游戏状态、任务进度、存档一律不动。
                  </SectionNote>

                  {!worldId && <p className="text-xs text-[#8a857c]">先选择一个世界。</p>}

                  {worldId && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3">
                      {chatLog.length === 0 ? (
                        <p className="text-xs text-[#8a857c]">还没有对话。试试：「在广场东边加一条通往河边的小路，并写一条关于这条河的设定」。</p>
                      ) : (
                        <div className="flex flex-col gap-2">
                          {chatLog.map((turn, index) => (
                            <div
                              key={`turn-${index}`}
                              className={`rounded-xl px-3 py-2 text-xs ${turn.role === 'user' ? 'bg-[#efede8] text-[#1a1a1a]' : 'bg-[#fbfaf7] text-[#3a3630] border border-[#e4e0d8]'}`}
                            >
                              <div className="text-[10px] text-[#8a857c] mb-1">{turn.role === 'user' ? '你' : '助手'}</div>
                              <div>{turn.text}</div>
                              {(turn.warnings || []).length > 0 && (
                                <ul className="mt-1 text-[10px] text-amber-300/70 list-disc list-inside">
                                  {(turn.warnings || []).map((line, i) => <li key={`w-${i}`}>{line}</li>)}
                                </ul>
                              )}
                            </div>
                          ))}
                        </div>
                      )}

                      <textarea
                        className={inputClass}
                        rows={2}
                        placeholder="描述你想补全的内容…"
                        value={chatDraft}
                        onChange={(e) => setChatDraft(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === 'Enter' && !e.shiftKey) {
                            e.preventDefault()
                            sendChat()
                          }
                        }}
                      />
                      <div className="flex flex-wrap items-center gap-3">
                        <button className={primaryButton} onClick={sendChat} disabled={chatBusy || !chatDraft.trim()}>
                          {chatBusy ? '生成中…' : '发送'}
                        </button>
                        {chatLog.length > 0 && (
                          <button
                            className={ghostButton}
                            onClick={() => {
                              setChatLog([])
                              setChatProposal(null)
                              setChatError('')
                            }}
                          >
                            清空对话
                          </button>
                        )}
                      </div>
                      {chatError && <p className="text-xs text-red-300">{chatError}</p>}
                    </div>
                  )}

                  {chatProposal && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-bold text-[#1a1a1a]">待确认的改动</span>
                        <Badge tone={chatProposal.empty ? 'muted' : 'good'}>
                          {(chatProposal.ops || []).length} 个操作
                        </Badge>
                        {(chatProposal.knowledge_titles || []).length > 0 && (
                          <Badge tone="accent">{chatProposal.knowledge_titles.length} 条知识</Badge>
                        )}
                      </div>

                      {(chatProposal.changes || []).length > 0 && (
                        <div className="flex flex-wrap gap-2">
                          {(chatProposal.changes || []).map((row) => (
                            <span key={row.label} className="text-xs text-[#5c574f]">
                              {row.label} {row.before} → {row.after}
                            </span>
                          ))}
                        </div>
                      )}

                      {(chatProposal.ops || []).length > 0 ? (
                        <ul className="text-xs text-[#3a3630] list-disc list-inside">
                          {(chatProposal.ops || []).map((op, index) => (
                            <li key={`op-${index}`}><span className="text-[#8a857c]">{op.kind}</span> {op.summary}</li>
                          ))}
                        </ul>
                      ) : (
                        <p className="text-xs text-[#8a857c]">模型没有给出可执行的改动。</p>
                      )}

                      {(chatProposal.warnings || []).length > 0 && (
                        <div>
                          <div className="text-[10px] text-[#8a857c] mb-1">被拒绝或跳过的部分</div>
                          <ul className="text-[10px] text-amber-300/70 list-disc list-inside">
                            {(chatProposal.warnings || []).map((line, i) => <li key={`pw-${i}`}>{line}</li>)}
                          </ul>
                        </div>
                      )}

                      <div className="flex flex-wrap items-center gap-3">
                        <button
                          className={primaryButton}
                          onClick={commitChatProposal}
                          disabled={chatBusy || (chatProposal.ops || []).length === 0}
                        >
                          {chatBusy ? '写入中…' : '确认写入'}
                        </button>
                        <button className={ghostButton} onClick={() => setChatProposal(null)} disabled={chatBusy}>
                          丢弃
                        </button>
                        <span className="text-[10px] text-[#8a857c]">只写世界文档与知识库，不改游戏状态</span>
                      </div>
                    </div>
                  )}
                </div>
  )
}
