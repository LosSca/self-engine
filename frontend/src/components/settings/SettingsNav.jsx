import { C } from './constants.js'

export default function SettingsNav({ groups, activeItem, onSelect }) {
  return (
    <nav aria-label="设置项" data-testid="settings-nav" className="space-y-5">
      {groups.map((group) => (
        <div key={group.id} data-testid={`settings-group-${group.id}`}>
          <div className="px-3 mb-1.5 text-[11px] font-bold uppercase tracking-[0.16em] text-[#8a857c]">
            {group.label}
          </div>
          <div className="space-y-0.5">
            {group.items.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelect(item.id)}
                aria-current={activeItem === item.id ? 'page' : undefined}
                data-testid={`settings-item-${item.id}`}
                className={C.navItem(activeItem === item.id)}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>
      ))}
    </nav>
  )
}
