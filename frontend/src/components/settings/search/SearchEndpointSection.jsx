import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function SearchEndpointSection({ searchBaseUrl, setSearchBaseUrl, searchError }) {
  return (
    <Section
      label="自定义端点（可选）"
      help="留空则使用后端 .env / 内置默认。选择「自定义」时必须填写可访问的 http(s) 地址。检索为空或失败时，生成仍按你的原提示继续，并可在结果旁补充关键词重试。"
    >
      <input
        type="url"
        value={searchBaseUrl}
        onChange={(e) => setSearchBaseUrl(e.target.value)}
        maxLength={500}
        placeholder="https://searxng.example.com"
        data-testid="settings-search-base-url"
        className={C.input}
      />
      {searchError && (
        <p className="text-xs text-rose-600 mt-3" data-testid="settings-search-error">{searchError}</p>
      )}
    </Section>
  )
}