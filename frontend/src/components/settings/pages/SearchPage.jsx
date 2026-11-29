import { PageHeader } from '../ui.jsx'
import SearchEngineSection from '../search/SearchEngineSection.jsx'
import SearchMaxSection from '../search/SearchMaxSection.jsx'
import SearchTimeoutSection from '../search/SearchTimeoutSection.jsx'
import SearchEndpointSection from '../search/SearchEndpointSection.jsx'

export default function SearchPage({
  searchEngine, setSearchEngine,
  searchMax, setSearchMax,
  searchTimeout, setSearchTimeout,
  searchBaseUrl, setSearchBaseUrl,
  maxError, timeoutError, baseUrlError,
}) {
  return (
    <div className="space-y-7">
      <PageHeader
        title="联网搜索"
        description="所有生成入口默认先检索再生成；这里的改动保存后，下一次生成生效。"
      />
      <SearchEngineSection searchEngine={searchEngine} setSearchEngine={setSearchEngine} />
      <div className="grid gap-6 sm:grid-cols-2">
        <SearchMaxSection searchMax={searchMax} setSearchMax={setSearchMax} error={maxError} />
        <SearchTimeoutSection
          searchTimeout={searchTimeout}
          setSearchTimeout={setSearchTimeout}
          error={timeoutError}
        />
      </div>
      <SearchEndpointSection
        searchBaseUrl={searchBaseUrl}
        setSearchBaseUrl={setSearchBaseUrl}
        searchError={baseUrlError}
      />
    </div>
  )
}
