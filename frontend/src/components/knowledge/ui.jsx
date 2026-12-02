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

export function FieldLabel({ children }) {
  return (
    <span className="block text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c] mb-2">
      {children}
    </span>
  )
}
