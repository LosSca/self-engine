import { C } from '../constants.js'

export default function SearchLimitsSection({ searchMax, setSearchMax, searchTimeout, setSearchTimeout }) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
      <label>
        <span className={C.label}>结果数（1～10）</span>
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
      </label>
      <label>
        <span className={C.label}>超时秒数（1～60）</span>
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
      </label>
    </div>
  )
}