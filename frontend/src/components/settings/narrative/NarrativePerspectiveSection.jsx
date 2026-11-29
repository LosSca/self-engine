import { PERSPECTIVE_OPTIONS, C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function NarrativePerspectiveSection({ narrPerspective, setNarrPerspective }) {
  return (
    <Section label="人称">
      <select
        value={narrPerspective}
        onChange={(e) => setNarrPerspective(e.target.value)}
        className={C.input}
      >
        {PERSPECTIVE_OPTIONS.map((o) => (
          <option key={o.id || 'auto'} value={o.id}>{o.label}</option>
        ))}
      </select>
    </Section>
  )
}
