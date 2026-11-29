import { TABS } from './constants.js'

export default function SettingsTabNav({ tab, onChange }) {
  return (
    <div className="flex flex-wrap gap-1.5 px-5 sm:px-8 pt-4 pb-3 border-b border-[#e2ded6]">
      {TABS.map((t) => (
        <button
          key={t.id}
          type="button"
          onClick={() => onChange(t.id)}
          data-testid={`settings-tab-${t.id}`}
          className={`px-4 py-2.5 text-sm rounded-lg transition-colors ${
            tab === t.id
              ? 'bg-[#e8e5de] text-[#1a1a1a] font-semibold'
              : 'text-[#8a857c] hover:text-[#1a1a1a]'
          }`}
        >
          {t.label}
        </button>
      ))}
    </div>
  )
}