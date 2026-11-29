import { Badge, EmptyHint, SectionNote } from './ui'
import { ghostButton, primaryButton, tinyInput } from './constants'
import { exportCampaign, importCampaign } from '../../api'

export default function DebugTab({ studio }) {
  const { worldId, campaignId, debug, debugBusy, plan, planBusy, planError, explain, diff, busyVersion, binding, archiveBusy, archiveMessage, loadPlan, explainRow, bindWorld, compareWithPrevious, rollbackTo, inspectAction, progressObjective, setDebugNonce, setDiff, setArchiveBusy, setArchiveMessage, report, sim } = studio

  return (
                <div className="flex flex-col gap-5">
                  <SectionNote>
                    调试面板读取的是已经提交的权威状态与事件记录；这里不能直接改状态。
                    {!campaignId && ' 当前没有进行中的冒险，任务进度与事件历史为空。'}
                  </SectionNote>

                  <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                    <div className="flex flex-wrap items-center gap-3 mb-2">
                      <span className="text-sm font-bold text-[#1a1a1a]">交互预演</span>
                      {plan && <Badge tone="muted">@ {(plan.allowed || []).length ? plan.allowed[0].label || plan.location_id : plan.location_id}</Badge>}
                      {plan && <Badge tone="good">{(plan.allowed || []).length} 可行</Badge>}
                      {plan && <Badge tone="warn">{(plan.blocked || []).length} 被拒</Badge>}
                      <button className={ghostButton} onClick={loadPlan} disabled={planBusy}>
                        {planBusy ? '推演中…' : plan ? '重新推演' : '推演当前地点'}
                      </button>
                    </div>
                    <p className="text-xs text-[#8a857c] mb-3">
                      对当前地点的每个候选行动，用真实规则引擎在状态副本上判定一次，说明能做什么、为什么不能做、以及缺什么。只读，不写任何状态。
                    </p>
                    {planError && <p className="text-xs text-red-300">{planError}</p>}
                    {plan && (
                      <div className="flex flex-col gap-3">
                        <div className="flex flex-col gap-1">
                          {(plan.allowed || []).map((row) => (
                            <div key={`ok-${row.action}-${row.target}`} className="flex flex-wrap items-center gap-2 text-xs">
                              <Badge tone="good">{row.action}</Badge>
                              <span className="text-[#262421]">{row.label || row.target}</span>
                              <span className="text-[#8a857c]">{row.message}</span>
                            </div>
                          ))}
                        </div>
                        {(plan.blocked || []).length > 0 && (
                          <div className="flex flex-col gap-1 border-t border-[#e4e0d8] pt-2">
                            {(plan.blocked || []).map((row) => (
                              <div key={`no-${row.action}-${row.target}`} className="flex flex-wrap items-center gap-2 text-xs">
                                <Badge tone="warn">{row.action}</Badge>
                                <span className="text-[#5c574f]">{row.label || row.target}</span>
                                <span className="text-[#8a857c]">{row.code}</span>
                                <button className={tinyInput} onClick={() => explainRow(row.action, row.target)}>
                                  为什么
                                </button>
                              </div>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                    {explain && (
                      <div className="mt-3 rounded-xl border border-[#e4e0d8] p-3 text-xs">
                        <div className="flex flex-wrap items-center gap-2 mb-1">
                          <span className="text-[#5c574f]">{explain.action} {explain.target}</span>
                          <Badge tone={explain.ok ? 'good' : 'warn'}>{explain.code}</Badge>
                        </div>
                        <p className="text-[#5c574f]">{explain.message}</p>
                        {(explain.requirements || []).map((req) => (
                          <div key={`${req.kind}-${req.target}`} className="mt-2 text-[#3a3630]">
                            需要 {req.label || req.target}（{req.kind}
                            {req.distance >= 0 ? `，距离 ${req.distance} 步` : ''}）
                            {(req.steps || []).length > 0 && (
                              <span className="text-[#8a857c]">：{req.steps.join(' → ')}</span>
                            )}
                          </div>
                        ))}
                        {(explain.unplannable || []).length > 0 && (
                          <p className="mt-2 text-[#8a857c]">
                            无法自动规划：{explain.unplannable.map((u) => (u.label || u.target)).join('、')}
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                  {campaignId && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                      <div className="flex flex-wrap items-center gap-3 mb-2">
                        <span className="text-sm font-bold text-[#1a1a1a]">冒险绑定</span>
                        {debug.state ? (
                          debug.state.world_id === worldId ? (
                            <Badge tone="good">已绑定此世界</Badge>
                          ) : (
                            <Badge tone="warn">绑定了 {debug.state.world_id}</Badge>
                          )
                        ) : (
                          <Badge tone="muted">未绑定世界</Badge>
                        )}
                        <Badge>版本 {debug.state ? debug.state.version : '—'}</Badge>
                        {debug.state && <Badge>回合 {debug.state.turn}</Badge>}
                      </div>
                      <p className="text-xs text-[#8a857c] mb-3">
                        绑定后游戏内的行动会走确定性链路：规则判定 → 事务提交 → 事件与任务 → 叙事。
                      </p>
                      <button
                        onClick={bindWorld}
                        disabled={binding || !worldId || (debug.state && debug.state.world_id === worldId)}
                        className={primaryButton}
                      >
                        {binding ? '绑定中…' : '把这个世界绑定到当前冒险'}
                      </button>
                    </div>
                  )}

                  {campaignId && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                      <div className="flex flex-wrap items-center gap-3 mb-2">
                        <span className="text-sm font-bold text-[#1a1a1a]">状态版本与回滚</span>
                        <Badge>{(debug.snapshots || []).length} 个快照</Badge>
                        <Badge>当前 {debug.state ? debug.state.version : '—'}</Badge>
                      </div>
                      {(debug.snapshots || []).length === 0 ? (
                        <p className="text-xs text-[#8a857c]">还没有提交过任何版本。</p>
                      ) : (
                        <div className="flex flex-col gap-2">
                          {(debug.snapshots || []).map((snapshot) => (
                            <div
                              key={snapshot.version}
                              className="flex flex-wrap items-center gap-2 rounded-xl border border-[#e4e0d8] px-3 py-2"
                            >
                              <Badge tone={debug.state && snapshot.version === debug.state.version ? 'good' : 'muted'}>
                                v{snapshot.version}
                              </Badge>
                              {snapshot.request_id && (
                                <button
                                  onClick={() => inspectAction(snapshot.request_id)}
                                  className="text-[11px] font-mono text-cyan-300/80 hover:text-cyan-200 underline underline-offset-4"
                                  title="查看这次行动的判定与结果"
                                >
                                  {snapshot.request_id}
                                </button>
                              )}
                              <span className="text-[10px] text-[#8a857c] font-mono">
                                {snapshot.created_at}
                              </span>
                              <div className="flex items-center gap-2 ml-auto">
                                <button
                                  onClick={() => compareWithPrevious(snapshot.version)}
                                  disabled={snapshot.version === 0 || busyVersion === snapshot.version}
                                  className={ghostButton}
                                >
                                  对比上一版
                                </button>
                                <button
                                  onClick={() => rollbackTo(snapshot.version)}
                                  disabled={busyVersion === snapshot.version || (debug.state && snapshot.version === debug.state.version)}
                                  className={ghostButton}
                                >
                                  回滚到此版本
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {diff && (
                    <div className="rounded-2xl border border-cyan-400/20 bg-cyan-400/[0.04] p-4">
                      <div className="flex flex-wrap items-center gap-3 mb-2">
                        <span className="text-sm font-bold text-[#1a1a1a]">
                          {diff.action ? '行动详情 ' + diff.action : '差异 v' + diff.from + ' → v' + diff.to}
                        </span>
                        <button onClick={() => setDiff(null)} className={ghostButton}>
                          关闭
                        </button>
                      </div>
                      <pre className="text-[11px] leading-relaxed text-[#5c574f] whitespace-pre-wrap break-words max-h-64 overflow-auto">
                        {JSON.stringify(diff.action ? diff.detail : diff.changed, null, 2)}
                      </pre>
                    </div>
                  )}

                  {debug.diagnostics && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                      <div className="flex flex-wrap items-center gap-3 mb-2">
                        <span className="text-sm font-bold text-[#1a1a1a]">状态诊断</span>
                        <Badge tone={debug.diagnostics.ok ? 'good' : 'bad'}>
                          {debug.diagnostics.ok ? '一致' : '存在问题'}
                        </Badge>
                        <Badge tone={debug.diagnostics.errors ? 'bad' : 'muted'}>
                          错误 {debug.diagnostics.errors}
                        </Badge>
                        <Badge tone={debug.diagnostics.warnings ? 'warn' : 'muted'}>
                          警告 {debug.diagnostics.warnings}
                        </Badge>
                        <Badge>版本 {debug.diagnostics.version}</Badge>
                      </div>
                      {(debug.diagnostics.issues || []).length === 0 ? (
                        <p className="text-xs text-[#8a857c]">没有发现问题。</p>
                      ) : (
                        <ul className="text-xs text-[#5c574f] list-disc pl-5 space-y-1">
                          {(debug.diagnostics.issues || []).map((issue, index) => (
                            <li key={index}>
                              [{issue.severity}] {issue.code}：{issue.message}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}

                  {campaignId && debug.state && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                      <div className="flex flex-wrap items-center gap-3 mb-3">
                        <span className="text-sm font-bold text-[#1a1a1a]">角色技能与实体关系</span>
                      </div>
                      <div className="flex flex-wrap gap-2 mb-3 text-xs text-[#5c574f]">
                        <Badge tone="accent">货币 {debug.state.currency ?? 0}</Badge>
                        <Badge>经验 {debug.state.xp ?? 0}</Badge>
                        <Badge>等级 {debug.state.level ?? 1}</Badge>
                        {Object.entries(debug.state.equipment || {}).map(([slot, item]) => (
                          <Badge key={slot}>{slot}: {item}</Badge>
                        ))}
                      </div>
                      <div className="flex flex-wrap gap-2 mb-3 text-xs text-[#5c574f]">
                        <span className="text-[#8a857c]">技能</span>
                        {Object.keys(debug.state.skills || {}).length === 0 && (
                          <span className="text-[#8a857c]">尚未获得技能</span>
                        )}
                        {Object.entries(debug.state.skills || {}).map(([name, value]) => (
                          <Badge key={name}>{name} {value}</Badge>
                        ))}
                      </div>
                      {Object.keys(debug.state.entities || {}).length === 0 ? (
                        <p className="text-xs text-[#8a857c]">尚无已实体化的实体状态。</p>
                      ) : (
                        <div className="flex flex-col gap-2">
                          {Object.values(debug.state.entities).map((entity) => (
                            <div key={entity.entity_id} className="flex flex-wrap items-center gap-2 text-xs text-[#5c574f]">
                              <span className="font-mono text-[#3a3630]">{entity.entity_id}</span>
                              <Badge>地点 {entity.location_id || '—'}</Badge>
                              <Badge tone={entity.alert > 0 ? 'warn' : 'muted'}>警戒 {entity.alert || 0}</Badge>
                              {Object.entries(entity.relations || {}).map(([other, value]) => (
                                <Badge key={other} tone={value < 0 ? 'bad' : 'good'}>对 {other} {value > 0 ? '+' : ''}{value}</Badge>
                              ))}
                              {Object.entries(entity.inventory || {}).map(([item, qty]) => (
                                <Badge key={item}>持有 {item} ×{qty}</Badge>
                              ))}
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  {campaignId && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                      <div className="flex flex-wrap items-center gap-3 mb-2">
                        <span className="text-sm font-bold text-[#1a1a1a]">存档导入导出</span>
                        <Badge>权威状态 + 领域事件</Badge>
                      </div>
                      <p className="text-xs text-[#8a857c] mb-3">
                        导出用于备份或迁移；导入会覆盖当前战役，需显式确认。
                      </p>
                      <div className="flex flex-wrap items-center gap-3">
                        <button
                          disabled={archiveBusy}
                          className={ghostButton}
                          onClick={async () => {
                            setArchiveBusy(true)
                            setArchiveMessage('')
                            try {
                              const payload = await exportCampaign(campaignId)
                              const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
                              const url = URL.createObjectURL(blob)
                              const link = document.createElement('a')
                              link.href = url
                              link.download = `campaign-${campaignId}.json`
                              link.click()
                              URL.revokeObjectURL(url)
                              setArchiveMessage('已导出')
                            } catch (err) {
                              report(err)
                            } finally {
                              setArchiveBusy(false)
                            }
                          }}
                        >
                          导出存档
                        </button>
                        <label className={ghostButton + ' cursor-pointer'}>
                          导入存档
                          <input
                            type="file"
                            accept="application/json"
                            className="hidden"
                            disabled={archiveBusy}
                            onChange={async (event) => {
                              const file = event.target.files && event.target.files[0]
                              event.target.value = ''
                              if (!file) return
                              if (!window.confirm('导入会覆盖当前战役，继续？')) return
                              setArchiveBusy(true)
                              setArchiveMessage('')
                              try {
                                const text = await file.text()
                                const parsed = JSON.parse(text)
                                const state = parsed.state || parsed
                                await importCampaign(
                                  campaignId, state, true, parsed.events || [],
                                )
                                setArchiveMessage('已导入，请刷新状态')
                                setDebugNonce((value) => value + 1)
                              } catch (err) {
                                report(err)
                              } finally {
                                setArchiveBusy(false)
                              }
                            }}
                          />
                        </label>
                        {archiveMessage && <span className="text-xs text-emerald-300">{archiveMessage}</span>}
                      </div>
                    </div>
                  )}

                  {campaignId && debug.state && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                      <div className="flex flex-wrap items-center gap-3 mb-3">
                        <span className="text-sm font-bold text-[#1a1a1a]">剧情进度与阻塞原因</span>
                        <button onClick={() => setDebugNonce((value) => value + 1)} disabled={debugBusy} className={ghostButton}>
                          {debugBusy ? '读取中…' : '刷新进度'}
                        </button>
                      </div>
                      {!debug.story ? (
                        <p className="text-xs text-amber-300">{debugBusy ? '正在读取剧情进度…' : '剧情进度读取失败，请重试。'}</p>
                      ) : debug.story.mode === 'free' ? (
                        <p className="text-xs text-[#8a857c]">自由模式不推进剧情节点，已有历史仍保留在存档中。</p>
                      ) : (
                        <div className="flex flex-col gap-3">
                          <p className="text-xs text-[#8a857c]">只有已写入存档的节点显示为「已进入」；条件满足的节点在下一次有效行动时推进。</p>
                          {(debug.story.storyline.lines || []).map((line) => (
                            <div key={line.id} className="flex flex-wrap items-center gap-2 text-xs text-[#5c574f]">
                              <span>{line.title}</span>
                              <Badge>{({ main: '主线', branch: '分支', side: '独立剧情' })[line.kind]}</Badge>
                              <Badge tone={line.enabled ? 'good' : 'warn'}>{line.enabled ? '启用' : '已停用'}</Badge>
                              {line.description && <span className="text-[#8a857c]">{line.description}</span>}
                            </div>
                          ))}
                          {(debug.story.storyline.nodes || []).map((node) => {
                            const entered = (debug.state.story_nodes || []).includes(node.id)
                            const ready = !entered && debug.story.entered.includes(node.id)
                            const line = (debug.story.storyline.lines || []).find((item) => item.id === node.line)
                            return (
                              <div key={node.id} className="rounded-xl border border-[#e4e0d8] p-3 text-xs">
                                <div className="flex flex-wrap items-center gap-2 text-[#3a3630]">
                                  <span>{node.title}</span>
                                  <span className="text-[#8a857c] font-mono">{node.id}</span>
                                  <Badge>{({ main: '主线', branch: '分支', side: '独立剧情' })[node.kind]}</Badge>
                                  <Badge tone={entered ? 'good' : 'muted'}>{entered ? '已进入' : ready ? '条件已满足' : debug.story.locked.includes(node.id) ? '前置未完成' : '等待触发'}</Badge>
                                  <span className="text-[#8a857c]">{line ? line.title : '未分组'}</span>
                                  {line && !line.enabled && <Badge tone="warn">剧情线已停用</Badge>}
                                </div>
                                {node.summary && <p className="mt-2 text-[#8a857c]">{node.summary}</p>}
                                {!entered && debug.story.reasons[node.id] && <p className="mt-2 text-amber-300">{debug.story.reasons[node.id]}</p>}
                              </div>
                            )
                          })}
                        </div>
                      )}
                    </div>
                  )}

                  {debug.progress && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                      <div className="flex flex-wrap items-center gap-3 mb-3">
                        <span className="text-sm font-bold text-[#1a1a1a]">任务进度</span>
                        <Badge>版本 {debug.progress.version}</Badge>
                        {debugBusy && <Badge tone="warn">读取中…</Badge>}
                      </div>
                      {(debug.progress.quests || []).length === 0 && (
                        <p className="text-xs text-[#8a857c]">这个世界还没有配置任务。</p>
                      )}
                      <div className="flex flex-col gap-3">
                        {(debug.progress.quests || []).map((quest) => (
                          <div key={quest.quest_id} className="rounded-xl border border-[#e4e0d8] p-3">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-xs font-bold text-[#1a1a1a]">{quest.title}</span>
                              <Badge
                                tone={
                                  quest.status === 'completed'
                                    ? 'good'
                                    : quest.status === 'failed'
                                    ? 'bad'
                                    : quest.status === 'active'
                                    ? 'accent'
                                    : 'muted'
                                }
                              >
                                {quest.status}
                              </Badge>
                              <span className="text-[10px] font-mono text-[#8a857c]">
                                {quest.completed_objectives}/{quest.total_objectives}
                              </span>
                            </div>
                            <ul className="mt-2 text-[11px] text-[#5c574f] space-y-1">
                              {quest.objectives.map((objective) => (
                                <li key={objective.id} className="flex flex-wrap items-center gap-2">
                                  <span>
                                    {objective.done ? '✓' : '·'} {objective.description || objective.id}（
                                    {objective.count}/{objective.required_count}，{objective.kind} → {objective.target}）
                                  </span>
                                  {!objective.done && quest.status === 'active' && (
                                    <button
                                      className="text-[10px] text-[#8a857c] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
                                      onClick={() => progressObjective(quest.quest_id, objective.id)}
                                    >
                                      手动推进
                                    </button>
                                  )}
                                </li>
                              ))}
                            </ul>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                    <div className="flex flex-wrap items-center gap-3 mb-3">
                      <span className="text-sm font-bold text-[#1a1a1a]">事件执行历史</span>
                      <Badge>{(debug.executions || []).length} 条</Badge>
                    </div>
                    {(debug.executions || []).length === 0 ? (
                      <p className="text-xs text-[#8a857c]">还没有事件被执行过。</p>
                    ) : (
                      <div className="flex flex-col gap-2 max-h-80 overflow-auto">
                        {debug.executions.map((execution, index) => (
                          <div
                            key={index}
                            className="rounded-xl border border-[#e4e0d8] px-3 py-2 text-[11px] text-[#5c574f]"
                            style={{ marginLeft: Math.min(Number(execution.depth) || 0, 6) * 18 }}
                          >
                            <div className="flex flex-wrap items-center gap-2">
                              {(execution.depth || 0) > 0 && (
                                <span className="font-mono text-[#8a857c]">↳ {execution.parent_event_id || 'parent'}</span>
                              )}
                              <Badge
                                tone={
                                  execution.status === 'fired'
                                    ? 'good'
                                    : execution.status === 'failed'
                                    ? 'bad'
                                    : 'warn'
                                }
                              >
                                {execution.status}
                              </Badge>
                              <span className="font-bold text-[#262421]">{execution.name || execution.event_id}</span>
                              {execution.branch && <Badge>{execution.branch}</Badge>}
                              <span className="font-mono text-[#8a857c]">v{execution.state_version}</span>
                            </div>
                            {execution.reason && <div className="text-rose-300/80 mt-1">{execution.reason}</div>}
                            {(execution.effects || []).length > 0 && (
                              <div className="font-mono text-[#8a857c] mt-1">
                                {execution.effects
                                  .map(
                                    (effect) =>
                                      effect.kind + ':' + (effect.target || '') + (effect.amount ? '=' + effect.amount : '')
                                  )
                                  .join('，')}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  {sim && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                      <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c] mb-2">
                        最近一次事件模拟：{sim.eventId}
                      </div>
                      <pre className="text-[11px] text-[#5c574f] whitespace-pre-wrap break-all max-h-64 overflow-auto">
                        {JSON.stringify(sim.result, null, 2)}
                      </pre>
                    </div>
                  )}
                </div>
  )
}
