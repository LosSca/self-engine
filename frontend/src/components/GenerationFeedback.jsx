import { useState } from 'react'
import { AlertTriangle, CircleAlert, Globe, RotateCcw, Settings } from 'lucide-react'
import { openSettings, searchStatusView } from '../lib/generationStatus'

const TONES = {
  warn: 'border-amber-500/40 bg-amber-500/10 text-amber-800',
  error: 'border-rose-500/40 bg-rose-500/10 text-rose-700',
  ok: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700',
  muted: 'border-[#d8d4cc] bg-[#f6f5f1] text-[#6f6a62]',
}

/**
 * 生成结果提示：模板兜底 / 检索为空 / 检索失败 / 检索成功。
 * 检索为空或失败时给一个补充关键词的输入框和重试按钮；用户不补充也可以继续用
 * 已经生成的结果，不会静默退回模板。
 */
export default function GenerationFeedback({
  result,
  onRetry,
  busy = false,
  tone = 'dark',
  testId = 'generation-feedback',
}) {
  const [extra, setExtra] = useState('')
  const view = searchStatusView(result)
  if (!view) return null

  const dark = tone === 'dark'
  const frame = dark
    ? 'border-white/15 bg-white/5 text-white/75'
    : TONES[view.tone] || TONES.muted
  const sub = dark ? 'text-white/45' : 'text-[#8a857c]'
  const input = dark
    ? 'bg-transparent border-white/20 text-white placeholder-white/30'
    : 'bg-white border-[#d8d4cc] text-[#1a1a1a] placeholder-[#9a958c]'

  return (
    <div
      data-testid={testId}
      className={`w-full max-w-[420px] rounded-lg border px-2.5 py-2 text-[10px] leading-relaxed ${frame}`}
    >
      <div className="flex items-start gap-1.5">
        {view.tone === 'error' ? <CircleAlert size={12} className="mt-0.5 shrink-0" /> : <AlertTriangle size={12} className="mt-0.5 shrink-0" />}
        <span>{view.message}</span>
      </div>

      {view.showConfig && (
        <button
          type="button"
          onClick={openSettings}
          data-testid={testId + '-config'}
          className={`mt-1.5 inline-flex items-center gap-1 underline underline-offset-2 ${sub}`}
        >
          <Settings size={11} /> 打开设置配置模型
        </button>
      )}

      {view.canRetry && onRetry && (
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <input
            type="text"
            value={extra}
            onChange={(e) => setExtra(e.target.value)}
            maxLength={200}
            placeholder="补充检索关键词（可选）"
            aria-label="补充检索关键词"
            data-testid={testId + '-query'}
            className={`min-w-0 flex-1 rounded-md border px-2 py-1 text-[10px] outline-none ${input}`}
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => onRetry?.(extra.trim())}
            data-testid={testId + '-retry'}
            className="inline-flex items-center gap-1 rounded-md border border-current px-2 py-1 font-semibold disabled:opacity-40"
          >
            {busy ? <Globe size={11} className="animate-pulse" /> : <RotateCcw size={11} />}
            {busy ? '重试中…' : '补充并重试'}
          </button>
        </div>
      )}
    </div>
  )
}
