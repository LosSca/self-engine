import { LENGTH_OPTIONS, C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function NarrativeLengthSection({ narrLength, setNarrLength }) {
  return (
    <Section label="篇幅">
      <select
        value={narrLength}
        onChange={(e) => setNarrLength(e.target.value)}
        className={C.input}
      >
        {LENGTH_OPTIONS.map((o) => (
          <option key={o.id || 'auto'} value={o.id}>{o.label}</option>
        ))}
      </select>
    </Section>
  )
}
