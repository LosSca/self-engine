import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function NarrativeSamplingSection({
  narrTemp, setNarrTemp,
  narrTokens, setNarrTokens,
  topP, setTopP, presence, setPresence, frequency, setFrequency,
}) {
  const fields = [
    { label: '叙事温度（0–2）', value: narrTemp, set: setNarrTemp, placeholder: '跟随世界/预设' },
    { label: '叙事最大 Token', value: narrTokens, set: setNarrTokens, placeholder: '跟随世界/预设' },
    { label: 'top_p', value: topP, set: setTopP, placeholder: '0-1' },
    { label: '存在惩罚', value: presence, set: setPresence, placeholder: '-2~2' },
    { label: '频率惩罚', value: frequency, set: setFrequency, placeholder: '-2~2' },
  ]

  return (
    <Section
      label="生成参数（留空跟随世界/预设）"
      help="这里是设置页唯一的采样参数入口：填了只覆盖叙事这一层，留空就沿用世界或预设；不会改变规则判定。"
    >
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
        {fields.map((field) => (
          <label key={field.label} className="block">
            <span className="block text-xs uppercase tracking-[0.12em] text-[#6f6a62] mb-1.5">
              {field.label}
            </span>
            <input
              type="text"
              inputMode="decimal"
              value={field.value}
              onChange={(e) => field.set(e.target.value)}
              placeholder={field.placeholder}
              className={C.input}
            />
          </label>
        ))}
      </div>
    </Section>
  )
}
