import { C } from './constants.js'

// 一个大类一个入口，页内再按小节组织；左侧不再列具体设置项。
export default function SettingsNav({ items, activeItem, onSelect }) {
  return (
    <nav aria-label="设置大类" data-testid="settings-nav" className="space-y-1">
      {items.map((item) => (
        <button
          key={item.id}
          type="button"
          title={item.description}
          onClick={() => onSelect(item.id)}
          aria-current={activeItem === item.id ? 'page' : undefined}
          data-testid={`settings-item-${item.id}`}
          className={C.navItem(activeItem === item.id)}
        >
          {item.label}
        </button>
      ))}
    </nav>
  )
}
