// Shared presentational primitives for the World Studio tabs.

export function FieldLabel({ children }) {
  return (
    <span className="block text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c] mb-2">
      {children}
    </span>
  )
}

export function TabButton({ active, children, onClick }) {
  return (
    <button
      onClick={onClick}
      className={
        'px-4 py-2 rounded-xl text-xs font-bold tracking-[0.15em] transition-all border ' +
        (active
          ? 'bg-white text-black border-white'
          : 'bg-[#f3f1ec] text-[#5c574f] border-[#eae6de] hover:border-[#dcd8d0] hover:text-[#1a1a1a]')
      }
    >
      {children}
    </button>
  )
}

export function SectionNote({ children }) {
  return <p className="text-xs text-[#8a857c] leading-relaxed max-w-3xl">{children}</p>
}

export function EmptyHint({ children }) {
  return (
    <div className="rounded-2xl border border-dashed border-[#e4e0d8] py-10 text-center text-[#8a857c] text-xs">
      {children}
    </div>
  )
}

export function Badge({ children, tone = 'muted' }) {
  const tones = {
    muted: 'border-[#e4e0d8] text-[#8a857c]',
    accent: 'border-white/30 text-[#3a3630]',
    warn: 'border-amber-400/40 text-amber-300',
    bad: 'border-rose-400/40 text-rose-300',
    good: 'border-emerald-400/40 text-emerald-300',
  }
  return (
    <span
      className={
        'text-[10px] font-mono px-2 py-0.5 rounded-full border whitespace-nowrap ' +
        (tones[tone] || tones.muted)
      }
    >
      {children}
    </span>
  )
}
