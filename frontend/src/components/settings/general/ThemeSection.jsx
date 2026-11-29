import { THEME_LABELS, applyTheme } from '../../../lib/theme'
import { OptionButton, Section } from '../ui.jsx'

export default function ThemeSection({ theme, setTheme }) {
  return (
    <Section label="界面主题" help="切换立刻生效，并写入后端设置，换设备后仍是同一主题。">
      <div className="grid grid-cols-2 gap-2.5">
        {['light', 'dark'].map((t) => (
          <OptionButton key={t} active={theme === t} onClick={() => setTheme(applyTheme(t))}>
            {THEME_LABELS[t]}（{t === 'light' ? '默认' : '夜间'}）
          </OptionButton>
        ))}
      </div>
    </Section>
  )
}