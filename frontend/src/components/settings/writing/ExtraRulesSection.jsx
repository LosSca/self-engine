import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function ExtraRulesSection({ extraRules, setExtraRules }) {
  return (
    <Section
      label="额外写作要求（可选）"
      help="排在风格开关之后，用来补充具体写法；最多 4000 字，生成时取前 800 字。世界专属指令仍优先。"
    >
      <textarea
        value={extraRules}
        onChange={(e) => setExtraRules(e.target.value)}
        rows={5}
        maxLength={4000}
        placeholder="例如：多用短句，少用形容词，不要替玩家决定感受。"
        data-testid="writing-extra-rules"
        className={C.input + ' leading-relaxed resize-y min-h-[132px]'}
      />
      <p className={C.help}>{extraRules.length}/4000</p>
    </Section>
  )
}
