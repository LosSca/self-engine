import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function ProviderSection({ provider, availableProviders, onProviderChange }) {
  return (
    <Section label="模型服务商">
      <select
        value={provider}
        onChange={(e) => onProviderChange(e.target.value)}
        className={C.input}
      >
        {availableProviders.map((p) => (
          <option key={p.id} value={p.id}>{p.label}</option>
        ))}
      </select>
    </Section>
  )
}
