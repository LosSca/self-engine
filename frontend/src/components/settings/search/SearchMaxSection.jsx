import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function SearchMaxSection({ searchMax, setSearchMax, error }) {
  return (
    <Section label="结果数（1～10）">
      <input
        type="number"
        min="1"
        max="10"
        step="1"
        value={searchMax}
        onChange={(e) => setSearchMax(e.target.value)}
        data-testid="settings-search-max"
        className={C.input}
      />
      {error && <p className="text-sm text-rose-600 mt-3" data-testid="settings-search-error">{error}</p>}
    </Section>
  )
}
