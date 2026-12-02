import { UserRound, PanelRightOpen } from 'lucide-react'
import { fmtTok, usageTitle, storyNodeTitle, storyTitle } from './format.js'

/**
 * In-game header: player portrait, scenario/campaign identity, the lane badge
 * (自由叙事 vs 规则引擎), storyline badge, usage readout and the tool-dock toggles.
 * Every value is a prop; nothing here reads the store or calls the API.
 */
export default function GameHeader({
  activeScenario,
  activeCampaignId,
  activeTool,
  combatMode,
  engineLane,
  campaignStory,
  lastUsage,
  playerCharacter,
  onSelectTool,
}) {
  return (
    <header className="flex-none flex items-center justify-between px-3 sm:px-6 py-3 sm:py-4 bg-[#fbfaf8]/90 backdrop-blur-xl border-b border-white/5 z-10 shadow-lg gap-2">
      <div className="flex items-center gap-4">
        <button
          onClick={() => onSelectTool(activeTool === 'character' ? null : 'character')}
          title="角色档案"
          aria-label="打开角色档案"
          className="w-9 h-9 rounded-full overflow-hidden border border-white/15 bg-white/5 hover:border-white/40 transition-all shrink-0"
        >
          {playerCharacter?.currentLook?.image_url ? (
            <img
              src={playerCharacter.currentLook.image_url}
              alt={playerCharacter?.name || '角色'}
              className="w-full h-full object-cover"
            />
          ) : (
            <UserRound size={16} className="text-white/50 m-auto" />
          )}
        </button>
        <div className={`w-2 h-2 rounded-full animate-pulse ${combatMode ? 'bg-rose-400 shadow-[0_0_8px_rgba(244,63,94,0.8)]' : 'bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.8)]'}`} />
        <div>
          <h1 className="text-white font-bold text-base tracking-wide drop-shadow-[0_0_15px_rgba(255,255,255,0.4)]">
            {activeScenario?.title ?? '未知坐标'}
          </h1>
          <div className="flex items-center gap-2 text-white/40 text-xs font-mono uppercase">
            <span>存档 ID: {activeCampaignId?.slice(0, 8) || '离线'}</span>
            {engineLane.checked && (
              <span
                data-testid="lane-badge"
                className={`normal-case border-l border-white/10 pl-2 ${
                  engineLane.reachable === false
                    ? 'text-amber-400/70'
                    : engineLane.bound ? 'text-emerald-400/70' : 'text-white/25'
                }`}
                title={
                  engineLane.reachable === false
                    ? `引擎状态未知（${engineLane.error || '探测失败'}）：无法确认本战役是否由规则引擎接管`
                    : engineLane.bound
                      ? '规则引擎接管：结果由确定性规则判定，叙事只负责描述'
                      : '自由叙事模式：本战役尚未绑定世界，结果由 LLM 驱动'
                }
              >
                {engineLane.reachable === false
                  ? '引擎状态未知'
                  : engineLane.bound
                    ? `规则引擎 v${engineLane.state?.version ?? engineLane.version ?? 0}`
                    : '自由叙事'}
              </span>
            )}
            {engineLane.bound && campaignStory && campaignStory.mode === 'storyline' && (
              <button
                onClick={() => onSelectTool('story')}
                data-testid="story-badge"
                className="normal-case border-l border-white/10 pl-2 text-cyan-300/70 hover:text-cyan-200 cursor-pointer"
                title={storyTitle(campaignStory)}
              >
                {`剧情 ${storyNodeTitle(campaignStory, campaignStory.active) || '未进入'}`}
                {campaignStory.armed_packs && campaignStory.armed_packs.length > 0
                  ? ` · 事件包 ${campaignStory.armed_packs.length}`
                  : ''}
              </button>
            )}
            {engineLane.bound && (
              <button
                onClick={() => onSelectTool('preview')}
                className="normal-case border-l border-white/10 pl-2 text-white/40 hover:text-cyan-300"
                title="预演一次行动：规则判定，不提交存档"
              >
                预演
              </button>
            )}
            {lastUsage && (
              <span
                className="text-white/30 normal-case cursor-help border-l border-white/10 pl-2"
                title={usageTitle(lastUsage)}
              >
                ⛽ {fmtTok(lastUsage.total_input_tokens)}↓ {fmtTok(lastUsage.total_output_tokens)}↑
                {lastUsage.total_cache_read_tokens > 0 && (
                  <span className="text-emerald-400/50"> {fmtTok(lastUsage.total_cache_read_tokens)}⚡</span>
                )}
                <span className="text-white/20"> · {lastUsage.call_count} 次调用</span>
              </span>
            )}
          </div>
        </div>
      </div>
      <div className="flex items-center gap-2 flex-wrap justify-end">
        <button
          type="button"
          onClick={() => onSelectTool(activeTool === 'character' ? null : 'character')}
          title="角色档案"
          aria-label="打开角色档案"
          className="flex items-center gap-2 px-3 py-2 rounded-xl bg-white/5 border border-white/5 text-white/50 hover:text-white hover:border-white/25 transition-all text-[10px] font-bold tracking-[0.15em] uppercase"
        >
          角色档案
        </button>
        <button
          type="button"
          onClick={() => onSelectTool(activeTool ? null : 'settings')}
          title={activeTool ? '收起工具面板' : '展开工具面板'}
          aria-label={activeTool ? '收起工具面板' : '展开工具面板'}
          data-testid="tool-dock-toggle"
          className="p-2 rounded-xl bg-white/5 border border-white/5 text-white/50 hover:text-white hover:border-white/25 transition-all"
        >
          <PanelRightOpen size={14} />
        </button>
      </div>
    </header>
  )
}
