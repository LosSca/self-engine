import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function NarrativeHintSection({ narrHint, setNarrHint }) {
  return (
    <Section label="语气参考（可选）">
      <input
        type="text"
        value={narrHint}
        maxLength={200}
        onChange={(e) => setNarrHint(e.target.value)}
        placeholder="例如：像说书人，句子短促，少用成语"
        className={C.input}
      />
    </Section>
  )
}