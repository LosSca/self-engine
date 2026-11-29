import { STYLE_OPTIONS } from '../constants.js'
import { OptionButton, Section } from '../ui.jsx'

export default function NarrativeStyleSection({ narrStyle, setNarrStyle }) {
  return (
    <Section label="叙事风格" help="只是语气与句式提示，和写作指令叠加使用，不会改变规则判定。">
      <div className="grid grid-cols-3 gap-2.5">
        {STYLE_OPTIONS.map((o) => (
          <OptionButton
            key={o.id || 'auto'}
            active={narrStyle === o.id}
            onClick={() => setNarrStyle(o.id)}
            data-testid={`settings-style-${o.id || 'auto'}`}
          >
            {o.label}
          </OptionButton>
        ))}
      </div>
    </Section>
  )
}