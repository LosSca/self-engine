import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function NarrativeSamplingSection({
  topP, setTopP, presence, setPresence, frequency, setFrequency,
}) {
  const fields = [
    { label: 'top_p', value: topP, set: setTopP, placeholder: '0-1' },
    { label: '存在惩罚', value: presence, set: setPresence, placeholder: '-2~2' },
    { label: '频率惩罚', value: frequency, set: setFrequency, placeholder: '-2~2' },
  ]

  return (
    <Section
      label="采样参数（留空跟随世界/预设）"
      help="只有填了才会覆盖世界自带的采样值；温度与最大 token 在「API 配置」里。"
    >
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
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
