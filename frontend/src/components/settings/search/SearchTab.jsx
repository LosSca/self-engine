import { Card } from '../ui.jsx'
import SearchEngineSection from './SearchEngineSection.jsx'
import SearchLimitsSection from './SearchLimitsSection.jsx'
import SearchEndpointSection from './SearchEndpointSection.jsx'

export default function SearchTab({
  searchEngine, setSearchEngine, searchMax, setSearchMax,
  searchTimeout, setSearchTimeout, searchBaseUrl, setSearchBaseUrl, searchError,
}) {
  return (
    <Card
      title="联网检索"
      description="所有生成入口（快速生成、世界生成、剧本作者）默认先检索再生成；这里改的是后端实际使用的搜索引擎与上限，保存后立即生效，重启后仍保留。"
    >
      <div className="space-y-4">
        <SearchEngineSection searchEngine={searchEngine} setSearchEngine={setSearchEngine} />
        <SearchLimitsSection
          searchMax={searchMax}
          setSearchMax={setSearchMax}
          searchTimeout={searchTimeout}
          setSearchTimeout={setSearchTimeout}
        />
        <SearchEndpointSection
          searchBaseUrl={searchBaseUrl}
          setSearchBaseUrl={setSearchBaseUrl}
          searchError={searchError}
        />
      </div>
    </Card>
  )
}