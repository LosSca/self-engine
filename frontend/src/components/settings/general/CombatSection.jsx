export default function CombatSection({ combat, setCombat }) {
  return (
    <div className="flex items-center justify-between gap-4 rounded-xl border border-[#e2ded6] bg-white p-5">
      <div>
        <span className="block text-xs font-bold uppercase tracking-[0.16em] text-[#8a857c]">战斗模式</span>
        <p className="text-xs leading-relaxed text-[#8a857c] mt-2">
          无对抗场景可关闭，将跳过战斗相关的模型调用。
        </p>
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={combat}
        onClick={() => setCombat((v) => !v)}
        className={`relative inline-flex shrink-0 items-center w-14 h-8 rounded-full border transition-colors ${
          combat ? 'bg-[#3f3a34] border-[#262421]' : 'bg-[#e8e5de] border-[#d8d4cc]'
        }`}
      >
        <span
          className={`inline-block w-6 h-6 rounded-full transition-transform ${
            combat ? 'translate-x-7 bg-white' : 'translate-x-1 bg-[#8a857c]'
          }`}
        />
      </button>
    </div>
  )
}
