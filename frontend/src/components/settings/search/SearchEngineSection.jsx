import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function SearchEngineSection({ searchEngine, setSearchEngine }) {
  return (
    <Section label="搜索方式">
      <select
        value={searchEngine}
        onChange={(e) => setSearchEngine(e.target.value)}
        data-testid="settings-search-engine"
        className={C.input}
      >
        <option value="auto">自动（DuckDuckGo → Bing）</option>
        <option value="duckduckgo">DuckDuckGo</option>
        <option value="bing">Bing</option>
        <option value="custom">自定义 SearxNG / 兼容端点</option>
      </select>
    </Section>
  )
}