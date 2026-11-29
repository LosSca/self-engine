import { C } from '../constants.js'
import { Section, ToggleRow } from '../ui.jsx'

const NUMBER_FIELDS = [
  {
    key: 'count', label: '选项条数', placeholder: '3',
    min: 2, max: 5, step: 1, testid: 'sug-count',
  },
  {
    key: 'temperature', label: '选项温度（0–2）', placeholder: '0.8',
    min: 0, max: 2, step: 0.05, testid: 'sug-temperature',
  },
  {
    key: 'maxTokens', label: '选项最大输出 token', placeholder: '400',
    min: 60, max: 2000, step: 50, testid: 'sug-max-tokens',
  },
  {
    key: 'timeout', label: '超时（秒）', placeholder: '12',
    min: 2, max: 120, step: 1, testid: 'sug-timeout',
  },
]

export default function SuggestionSettingsSection({ suggestions, onChange }) {
  return (
    <Section
      label="可点选项的生成参数"
      help="只影响对话末尾的候选动作，不改变规则判定。数字留空并保存会回到默认值。"
    >
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        {NUMBER_FIELDS.map((field) => (
          <label key={field.key} className="block">
            <span className="block text-xs uppercase tracking-[0.12em] text-[#6f6a62] mb-1.5">
              {field.label}
            </span>
            <input
              type="number"
              inputMode="decimal"
              min={field.min}
              max={field.max}
              step={field.step}
              value={suggestions[field.key]}
              onChange={(e) => onChange(field.key, e.target.value)}
              placeholder={field.placeholder}
              data-testid={field.testid}
              className={C.input}
            />
          </label>
        ))}
      </div>

      <label className="block mt-4">
        <span className="block text-xs uppercase tracking-[0.12em] text-[#6f6a62] mb-1.5">
          额外生成要求（可选）
        </span>
        <textarea
          value={suggestions.extraRules}
          onChange={(e) => onChange('extraRules', e.target.value)}
          rows={3}
          maxLength={600}
          placeholder="例如：其中至少一条要和在场的人说话，少给纯观察。"
          data-testid="sug-extra-rules"
          className={C.input + ' leading-relaxed resize-y min-h-[88px]'}
        />
      </label>
      <p className={C.help}>{suggestions.extraRules.length}/600</p>

      <div className="space-y-2.5 mt-4">
        <ToggleRow
          checked={suggestions.allowSpeech}
          onChange={(value) => onChange('allowSpeech', value)}
          testid="sug-allow-speech"
        >
          允许「说话」类选项
        </ToggleRow>
        <ToggleRow
          checked={suggestions.allowInvestigate}
          onChange={(value) => onChange('allowInvestigate', value)}
          testid="sug-allow-investigate"
        >
          允许「检查／调查」类选项
        </ToggleRow>
        <ToggleRow
          checked={suggestions.useStory}
          onChange={(value) => onChange('useStory', value)}
          testid="sug-use-story"
        >
          跟随故事线（保留一条推进主线的选项）
        </ToggleRow>
      </div>
    </Section>
  )
}
