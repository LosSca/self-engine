import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function SearchEngineSection({ searchEngine, setSearchEngine }) {
  return (
    <Section
      label="搜索方式"
      help="所有生成入口默认先检索再生成；保存后下一次生成生效，重启后仍保留。"
    >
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
