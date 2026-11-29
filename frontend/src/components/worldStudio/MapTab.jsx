import { Badge, EmptyHint, SectionNote } from './ui'
import { dangerButton, inputClass, primaryButton } from './constants'
import ResourceForm from './ResourceForm'
import GenerationFeedback from '../GenerationFeedback'
import WorldMapGraph from '../WorldMapGraph'

export default function MapTab({ studio }) {
  const { world, mapData, worldId, editor, setEditor, save, saving, openEditor, editLocationById, removeExit, remove, saveLocationPosition, previewCampaignId, setPlayCampaignId, playthroughs, aiWorldPrompt, setAiWorldPrompt, aiWorldBusy, aiWorldSearch, setAiWorldSearch, aiWorldResult, generateAiWorld, sim } = studio

  return (
                <div className="flex flex-col gap-4">
                  <div className="rounded-2xl border border-cyan-400/20 bg-cyan-400/[0.04] p-4 flex flex-col gap-3">
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="text-sm font-bold text-cyan-100">AI 生成完整世界</span>
                      <span className="text-[10px] text-[#1a1a1a]/35">生成后直接保存为新世界，可继续在地图上编辑</span>
                    </div>
                    <textarea
                      className={inputClass + ' min-h-[72px]'}
                      value={aiWorldPrompt}
                      onChange={(e) => setAiWorldPrompt(e.target.value)}
                      placeholder="例如：一座被潮汐封锁的渔村，中央灯塔、地下盐窖和一位隐瞒海难的船主。"
                    />
                    <div className="flex flex-wrap items-center gap-3">
                      <button
                        onClick={() => generateAiWorld()}
                        disabled={aiWorldBusy || !aiWorldPrompt.trim()}
                        className="px-4 py-2 rounded-xl bg-[#0e7c8c] text-white text-xs font-bold hover:bg-[#0b6b79] disabled:opacity-40"
                      >
                        {aiWorldBusy ? '生成中…' : 'AI 生成并保存世界'}
                      </button>
                      <label className="flex items-center gap-2 text-[11px] text-[#5c574f]">
                        <input
                          type="checkbox"
                          checked={aiWorldSearch}
                          onChange={(e) => setAiWorldSearch(e.target.checked)}
                        />
                        联网检索
                      </label>
                    </div>
                    <GenerationFeedback
                      result={aiWorldResult}
                      onRetry={(query) => generateAiWorld(query)}
                      busy={aiWorldBusy}
                      tone="dark"
                      testId="ai-world-feedback"
                    />
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <SectionNote>
                      起点：{(mapData && mapData.start_location_id) || world.start_location_id}。出口、门与物品都已经由世界定义解析出来；点击编辑可以增删地点与连线。
                    </SectionNote>
                    <button onClick={() => openEditor('location', null)} className={primaryButton}>
                      新建地点
                    </button>
                  </div>

                  {editor && editor.kind === 'location' && (
                    <ResourceForm
                      editor={editor}
                      world={world}
                      onChange={setEditor}
                      onSave={save}
                      onCancel={() => setEditor(null)}
                      saving={saving}
                    />
                  )}

                  <div className="flex flex-wrap items-center gap-3">
                    <span className="text-[11px] uppercase tracking-[0.2em] text-[#8a857c]">游玩进度</span>
                    <select
                      value={previewCampaignId}
                      onChange={(event) => setPlayCampaignId(event.target.value)}
                      className={inputClass + ' max-w-xs'}
                    >
                      {playthroughs.length === 0 && <option value="">（这个场景还没有冒险）</option>}
                      {playthroughs.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.label}
                        </option>
                      ))}
                    </select>
                    <span className="text-[11px] text-[#8a857c]">地图上的玩家标记来自这份存档的权威状态；不会改变它。</span>
                  </div>

                  {(world?.locations || []).length > 0 && (
                    <WorldMapGraph
                      worldId={worldId}
                      mapData={mapData}
                      onEditLocation={editLocationById}
                      onDeleteExit={removeExit}
                      onSavePosition={saveLocationPosition}
                      campaignId={previewCampaignId}
                    />
                  )}

                  {(world?.locations || []).length === 0 && <EmptyHint>还没有地点。</EmptyHint>}

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {((mapData && mapData.locations) || []).map((location) => (
                      <div
                        key={location.id}
                        className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-bold text-[#1a1a1a]">{location.name}</span>
                          <Badge>{location.id}</Badge>
                          {location.region && <Badge>{location.region}</Badge>}
                          {typeof location.x === 'number' && typeof location.y === 'number' && (
                            <Badge tone="muted">({location.x}, {location.y})</Badge>
                          )}
                          {location.is_start && <Badge tone="accent">起点</Badge>}
                        </div>
                        <p className="text-xs text-[#8a857c] leading-relaxed">{location.description || '（无描述）'}</p>
                        <div className="text-[10px] font-mono text-[#8a857c] flex flex-col gap-1">
                          <div>
                            出口：
                            {location.exits.length === 0
                              ? '无'
                              : location.exits
                                  .map(
                                    (exitDef) =>
                                      (exitDef.label || '?') +
                                      '→' +
                                      exitDef.target_id +
                                      (exitDef.door
                                        ? '（门：' + exitDef.door.name + (exitDef.door.locked ? '·上锁' : '') + '）'
                                        : '')
                                  )
                                  .join('，')}
                          </div>
                          <div>
                            物品：
                            {location.items.length === 0
                              ? '无'
                              : location.items.map((item) => item.name + (item.known ? '' : '（悬空）')).join('，')}
                          </div>
                          <div>
                            实体：
                            {location.npcs.length === 0
                              ? '无'
                              : location.npcs.map((npc) => npc.name + (npc.known ? '' : '（悬空）')).join('，')}
                          </div>
                        </div>
                        <div className="flex items-center gap-3">
                          <button
                            onClick={() =>
                              openEditor(
                                'location',
                                (world.locations || []).find((item) => item.id === location.id) || null
                              )
                            }
                            className="text-[10px] text-[#5c574f] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
                          >
                            编辑
                          </button>
                          <button
                            onClick={() =>
                              remove(
                                'location',
                                (world.locations || []).find((item) => item.id === location.id) || {
                                  id: location.id,
                                  name: location.name,
                                }
                              )
                            }
                            className={dangerButton}
                          >
                            删除
                          </button>
                        </div>
                      </div>
                    ))}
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
