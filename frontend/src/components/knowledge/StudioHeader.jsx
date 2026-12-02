import { TabButton } from './ui.jsx'

export default function StudioHeader({ scenarioTitle, onClose, tab, onTabChange, notice, errors }) {
  return (
    <>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 p-6 border-b border-[#e4e0d8]">
        <div className="flex items-start gap-4">
          <img
            src="/self-reference-mark.png"
            alt=""
            aria-hidden="true"
            width="44"
            height="44"
            className="mt-1 opacity-70 shrink-0"
            draggable="false"
          />
          <div>
            <div className="text-[10px] font-mono uppercase tracking-[0.3em] text-[#8a857c] mb-2">
              知识 · 模式 · 预设
            </div>
            <h2 className="text-2xl font-bold text-[#1a1a1a]">{scenarioTitle || '情景配置'}</h2>
            <p className="text-xs text-[#8a857c] mt-2">
              知识只作为叙事背景注入；模式的推进由权威状态与规则决定。
            </p>
          </div>
        </div>
        <button
          onClick={onClose}
          className="px-5 py-2 rounded-xl border border-[#e4e0d8] text-[#5c574f] text-xs hover:border-white/30 hover:text-[#1a1a1a] self-start"
        >
          关闭
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-3 px-6 pt-5">
        <TabButton active={tab === 'knowledge'} onClick={() => onTabChange('knowledge')}>
          知识库
        </TabButton>
        <TabButton active={tab === 'mode'} onClick={() => onTabChange('mode')}>
          运行模式与故事线
        </TabButton>
        <TabButton active={tab === 'presets'} onClick={() => onTabChange('presets')}>
          模型预设
        </TabButton>
      </div>

      {(notice || errors.length > 0) && (
        <div className="px-6 pt-4">
          {notice && (
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-emerald-300 text-xs px-4 py-2">
              {notice}
            </div>
          )}
          {errors.length > 0 && (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 text-rose-300 text-xs px-4 py-3 mt-2">
              <div className="font-bold mb-1">操作未通过校验</div>
              <ul className="list-disc pl-5 space-y-1">
                {errors.map((item, index) => (
                  <li key={index}>{item}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </>
  )
}
