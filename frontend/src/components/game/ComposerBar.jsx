import { Square, Undo2 } from 'lucide-react'
import SuggestionList from '../SuggestionList'
import ActionInput from '../ActionInput'

/**
 * Bottom composer: pending rules choice, clickable suggestions, the action
 * input and the stop/rewind controls. It renders what it is given and forwards
 * every intent to the parent's handlers.
 */
export default function ComposerBar({
  engineLane,
  suggestions,
  isStreaming,
  draft,
  hasMessages,
  rewinding,
  onStructuredAction,
  onSend,
  onEdit,
  onSubmit,
  onStop,
  onRewind,
}) {
  return (
    <div className="flex-none bg-[#fbfaf8]/90 backdrop-blur-2xl border-t border-white/5 relative z-20 shadow-[0_-10px_40px_rgba(0,0,0,0.5)]">
      {engineLane.bound && engineLane.state?.pending_choice && (
        <div className="max-w-4xl mx-auto w-full px-4 md:px-6 pt-3">
          <div className="rounded-2xl border border-amber-400/30 bg-amber-400/[0.06] p-4 flex flex-col gap-3">
            <p className="text-sm text-amber-100">
              {engineLane.state.pending_choice.prompt || '请选择：'}
            </p>
            <div className="flex flex-wrap gap-2">
              {(engineLane.state.pending_choice.options || []).map((option) => (
                <button
                  key={option.id}
                  type="button"
                  disabled={isStreaming}
                  onClick={() => onStructuredAction({
                    action: 'choose',
                    targetId: option.id,
                    label: option.label,
                  })}
                  className="px-3 py-1.5 rounded-xl text-xs text-amber-100 bg-amber-500/15 border border-amber-400/30 hover:bg-amber-500/25 disabled:opacity-40"
                >
                  {option.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
      <div className="max-w-4xl mx-auto w-full px-4 md:px-6 pt-3">
        <SuggestionList
          suggestions={suggestions}
          disabled={isStreaming}
          onSend={onSend}
          onEdit={onEdit}
        />
      </div>
      <div className="flex items-end max-w-4xl mx-auto w-full">
        <div className="flex-1">
          <ActionInput
            onSubmit={onSubmit}
            disabled={isStreaming}
            draft={draft}
            rulesLane={engineLane.checked && engineLane.bound}
          />
        </div>
        <div className="pb-4 pr-4 md:pr-6 flex items-center gap-2">
          {isStreaming && (
            <button
              onClick={onStop}
              title="停止接收这一回合的叙述"
              aria-label="停止生成"
              className="p-3 rounded-xl bg-white/5 border border-white/10 text-white/60 hover:text-amber-300 hover:border-amber-300/30 hover:bg-amber-300/10 transition-all"
            >
              <Square size={16} />
            </button>
          )}
          <button
            onClick={onRewind}
            disabled={engineLane.bound || engineLane.reachable === false || isStreaming || rewinding || !hasMessages}
            title={
              engineLane.reachable === false
                ? '引擎状态未知，无法确认回滚是否安全'
                : engineLane.bound ? '规则模式请在世界编辑器的调试面板回滚状态版本' : '撤销上一步'
            }
            aria-label="撤销上一步"
            className="p-3 rounded-xl bg-white/5 border border-white/10 text-white/40 hover:text-rose-400 hover:border-rose-400/30 hover:bg-rose-400/10 transition-all disabled:opacity-20 disabled:cursor-not-allowed disabled:hover:text-white/40 disabled:hover:border-white/10 disabled:hover:bg-white/5"
          >
            <Undo2 size={18} />
          </button>
        </div>
      </div>
    </div>
  )
}
