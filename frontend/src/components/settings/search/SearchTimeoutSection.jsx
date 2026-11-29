import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function SearchTimeoutSection({ searchTimeout, setSearchTimeout, error }) {
  return (
    <Section label="超时秒数（1～60）">
      <input
        type="number"
        min="1"
        max="60"
        step="0.5"
        value={searchTimeout}
        onChange={(e) => setSearchTimeout(e.target.value)}
        data-testid="settings-search-timeout"
        className={C.input}
      />
      {error && <p className="text-sm text-rose-600 mt-3" data-testid="settings-search-error">{error}</p>}
    </Section>
  )
}
