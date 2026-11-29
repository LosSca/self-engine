import { PageHeader } from '../ui.jsx'
import ApiTokenSection from '../general/ApiTokenSection.jsx'
import ProviderSection from '../model/ProviderSection.jsx'
import ModelSection from '../model/ModelSection.jsx'
import ProviderKeysSection from '../model/ProviderKeysSection.jsx'

// 「API 配置」只负责连接与模型：生成参数统一放在「叙事与写作」页，
// 避免同一组温度/Token 在两个页面各出现一次。
export default function ApiPage({
  apiToken, setApiToken,
  provider, availableProviders, onProviderChange,
  model, customModel, setCustomModel, setModel,
  currentProviderModels, modelError,
  providerRow, keyDraft, setKeyDraft, urlDraft, setUrlDraft,
  modelDraft, setModelDraft, providerBusy, providerMsg,
  saveKey, probeKey, clearKey,
}) {
  return (
    <div className="space-y-7">
      <PageHeader
        title="API 配置"
        description="后端访问令牌、模型服务商、模型与各服务商密钥都集中在这里；生成参数在「叙事与写作」页。"
      />
      <ApiTokenSection apiToken={apiToken} setApiToken={setApiToken} />
      <ProviderSection
        provider={provider}
        availableProviders={availableProviders}
        onProviderChange={onProviderChange}
      />
      <ModelSection
        provider={provider}
        model={model}
        customModel={customModel}
        setCustomModel={setCustomModel}
        setModel={setModel}
        currentProviderModels={currentProviderModels}
        modelError={modelError}
      />
      <ProviderKeysSection
        providerRow={providerRow}
        keyDraft={keyDraft}
        setKeyDraft={setKeyDraft}
        urlDraft={urlDraft}
        setUrlDraft={setUrlDraft}
        modelDraft={modelDraft}
        setModelDraft={setModelDraft}
        providerBusy={providerBusy}
        providerMsg={providerMsg}
        saveKey={saveKey}
        probeKey={probeKey}
        clearKey={clearKey}
      />
    </div>
  )
}
