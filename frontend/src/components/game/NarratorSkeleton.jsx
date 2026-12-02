export default function NarratorSkeleton() {
  return (
    <div className="max-w-3xl pr-4 animate-pulse">
      <div className="flex items-center gap-2 mb-2 ml-1 opacity-60">
        <div className="w-1.5 h-1.5 rounded-full bg-white/[0.03]" />
        <span className="text-[10px] font-bold uppercase tracking-widest font-mono text-white/60">Narrator Core</span>
      </div>
      <div className="space-y-3">
        <div className="h-3 bg-white/[0.03] rounded w-[85%]" />
        <div className="h-3 bg-white/[0.03] rounded w-[70%]" />
        <div className="h-3 bg-white/[0.03] rounded w-[55%]" />
      </div>
    </div>
  )
}
