import { C, STYLE_OPTIONS } from '../constants.js'
import { OptionButton, Section } from '../ui.jsx'

const PRESETS = STYLE_OPTIONS.filter((option) => option.id)

export default function NarrativeStyleSection({ narrStyle, setNarrStyle }) {
  return (
    <Section
      label="叙事风格"
      help="点预设会填入对应文本，也可以直接改写；留空则跟随世界。只影响语气与句式，不改变规则判定。"
    >
      <input
        type="text"
        data-testid="settings-style-custom"
        value={narrStyle}
        maxLength={60}
        placeholder="例如：冷峻克制，短句为主，不写内心独白。"
        onChange={(e) => setNarrStyle(e.target.value)}
        className={C.input}
      />
      <div className="grid grid-cols-3 gap-2.5 mt-2.5">
        {PRESETS.map((option) => (
          <OptionButton
            key={option.id}
            active={narrStyle === option.prompt}
            onClick={() => setNarrStyle(option.prompt)}
            data-testid={`settings-style-${option.id}`}
          >
            {option.label}
          </OptionButton>
        ))}
      </div>
      <p className="text-[11px] text-[#9a958c] mt-2 text-right">{narrStyle.length}/60</p>
    </Section>
  )
}
