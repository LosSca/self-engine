import { useState, lazy, Suspense } from 'react'
import { X } from 'lucide-react'

// 面板个个都是编辑器（WorldStudio 三千多行、WorldMapGraph 带 300KB 的 d3），
// 却全部挤进游玩首屏的 chunk。改成点开哪个下哪个：每块编辑器只在真的需要时
// 付出下载与解析代价，进游戏的包只留下外壳。
const CharacterProfilePanel = lazy(() => import('./CharacterProfilePanel'))
const PlotGeneratorPanel = lazy(() => import('./PlotGeneratorPanel'))
const TimeskipModal = lazy(() => import('./TimeskipModal'))
const NpcInspector = lazy(() => import('./NpcInspector'))
const MemoryInspector = lazy(() => import('./MemoryInspector'))
const InventoryPanel = lazy(() => import('./InventoryPanel'))
const JournalPanel = lazy(() => import('./JournalPanel'))
const StoryProgressPanel = lazy(() => import('./StoryProgressPanel'))
const DevtoolsPanel = lazy(() => import('./DevtoolsPanel'))
const WorldStudio = lazy(() => import('./WorldStudio'))
const SettingsPanel = lazy(() => import('./SettingsPanel'))
const NarrativeStudio = lazy(() => import('./NarrativeStudio'))
const ActionPreviewPanel = lazy(() => import('./ActionPreviewPanel'))
// 地图看一眼才用到，ForceGraph2D 连同 d3 有 300KB+，不能压在游玩首屏上。
const WorldMapModal = lazy(() => import('./WorldMapModal'))

const TITLES = {
  character: '角色档案',
  inventory: '背包',
  map: '世界地图',
  journal: '任务日志',
  story: '剧情进度',
  plotgen: '剧情生成',
  timeskip: '时间流逝',
  npc: 'NPC 心智',
  memory: '记忆结晶',
  worldstudio: '世界工坊',
  devtools: 'LLM 调试台',
  settings: '设置',
  narrative: '叙事与选项',
  preview: '行动预演',
}

// 面板 chunk 下载期间的占位：高度撑住，避免点开时抽屉高度跳一下。
const DockFallback = () => (
  <div className="px-5 py-6 text-[11px] text-[#8a857c]">载入面板…</div>
)

/**
 * 右侧工具面板区。所有游戏内工具都在这里就地展开，不再弹全屏模态，
 * 因此边栏点一下就换一个面板，不打断正在读的叙事。
 * 各工具组件原本就是「open 为 false 时 return null」的写法，这里给它们套一层
 * 停靠外壳：面板本身照常按模态样式渲染，只是外层容器改成侧边抽屉。
 */
export default function ToolDock({ tool, onClose, campaignId, context }) {
  const open = !!tool
  // 关闭动画期间保留最后一个工具，避免内容在收起过程中闪一下空白
  const [lastTool, setLastTool] = useState(tool)
  if (tool && tool !== lastTool) setLastTool(tool)
  const active = tool || lastTool

  const closeAll = () => onClose?.()
  // 面板是「open 为 false 就 return null」的模态写法；停靠时它们必须真的处于打开态，
  // 否则停靠区只剩标题栏（右侧栏一片空白）。
  const panelProps = { open: true }

  return (
    <aside
      data-testid="tool-dock"
      className={`flex-none flex flex-col h-full border-l border-white/10 bg-[#efece6] overflow-hidden transition-[width] duration-200 ${
        open
          // 手机上不再从正文里挤 380px，而是盖在正文右侧的抽屉上（左侧留出
          // 收起的边栏宽度）。桌面仍然是固定宽度的并排栏。
          ? 'w-[380px] xl:w-[420px] max-sm:fixed max-sm:inset-y-0 max-sm:right-0 max-sm:z-40 max-sm:w-[min(420px,calc(100vw-60px))] max-sm:shadow-2xl'
          : 'w-0'
      }`}
    >
      {open && (
        <>
          {/* 只留一条关闭条：标题由各面板自己画（它们原本就是模态写法，标题在正文里），
              这里再画一遍就会出现两行一模一样的标题。 */}
          <div className="flex-none flex items-center justify-between px-4 pt-3 pb-1">
            <div className="text-[10px] font-bold uppercase tracking-[0.2em] text-white/45">
              工具面板
            </div>
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={closeAll}
                title="关闭面板"
                aria-label="关闭面板"
                className="p-1.5 rounded-lg text-white/55 hover:text-white hover:bg-white/15 transition-colors"
              >
                <X size={14} />
              </button>
            </div>
          </div>
          <div className="flex-1 min-h-0 overflow-y-auto custom-scrollbar">
            {/* 组件自身仍是模态形态：这里把它压缩成停靠内容 */}
            <div className="tool-dock-host">
              <Suspense fallback={<DockFallback />}>
                {active === 'character' && <CharacterProfilePanel {...panelProps} campaignId={campaignId} onClose={closeAll} />}
                {active === 'inventory' && (
                  <InventoryPanel
                    {...panelProps}
                    campaignId={campaignId}
                    inventory={context.inventory}
                    setInventory={context.setInventory}
                    engineBound={context.engineBound}
                    onEngineAction={context.onEngineAction}
                    busy={context.busy}
                    onClose={closeAll}
                  />
                )}
                {active === 'map' && (
                  <WorldMapModal
                    {...panelProps}
                    campaignId={campaignId}
                    engineState={context.engineState}
                    onEngineAction={context.onEngineAction}
                    busy={context.busy}
                    onClose={closeAll}
                  />
                )}
                {active === 'journal' && (
                  <JournalPanel {...panelProps} entries={context.journal} onRefresh={context.refreshJournal} onClose={closeAll} />
                )}
                {active === 'story' && (
                  <StoryProgressPanel
                    {...panelProps}
                    story={context.campaignStory}
                    engineBound={context.engineBound}
                    onRefresh={context.refreshStory}
                    onClose={closeAll}
                  />
                )}
                {active === 'plotgen' && (
                  <PlotGeneratorPanel {...panelProps} campaignId={campaignId} language={context.language} onClose={closeAll} />
                )}
                {active === 'timeskip' && (
                  <TimeskipModal {...panelProps} campaignId={campaignId} onTimeskip={context.onTimeskip} onClose={closeAll} />
                )}
                {active === 'npc' && <NpcInspector {...panelProps} campaignId={campaignId} onClose={closeAll} />}
                {active === 'memory' && <MemoryInspector {...panelProps} campaignId={campaignId} onClose={closeAll} />}
                {active === 'worldstudio' && (
                  <WorldStudio {...panelProps} scenarioId={context.scenarioId} campaignId={campaignId} onClose={closeAll} />
                )}
                {active === 'devtools' && (
                  <DevtoolsPanel
                    {...panelProps}
                    traces={context.traces}
                    campaignId={campaignId}
                    fetchDomainEvents={context.fetchDomainEvents}
                    fetchRequests={context.fetchRequests}
                    fetchRequestDetail={context.fetchRequestDetail}
                    fetchAgents={context.fetchAgents}
                    fetchAgentCalls={context.fetchAgentCalls}
                    onClear={context.clearTraces}
                    onClose={closeAll}
                  />
                )}
                {active === 'settings' && (
                  <div className="p-3">
                    <SettingsPanel
                      onClose={closeAll}
                      activeScenarioId={context?.activeScenarioId || context?.scenarioId}
                    />
                  </div>
                )}
                {active === 'narrative' && (
                  <NarrativeStudio {...panelProps} campaignId={campaignId} context={context} onClose={closeAll} />
                )}
                {active === 'preview' && <ActionPreviewPanel {...panelProps} campaignId={campaignId} onClose={closeAll} />}
              </Suspense>
            </div>
          </div>
        </>
      )}
    </aside>
  )
}

export { TITLES }
