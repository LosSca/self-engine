import { PageHeader } from '../ui.jsx'
import ApiTokenSection from '../general/ApiTokenSection.jsx'
import ProviderSection from '../model/ProviderSection.jsx'
import ModelSection from '../model/ModelSection.jsx'
import ProviderKeysSection from '../model/ProviderKeysSection.jsx'
import TemperatureSection from '../model/TemperatureSection.jsx'
import MaxTokensSection from '../model/MaxTokensSection.jsx'

// 一个「API 配置」入口收拢后端令牌、模型路由、服务商密钥与生成参数。
export default function ApiPage({
  apiToken, setApiToken,
  provider, availableProviders, onProviderChange,
  model, customModel, setCustomModel, setModel,
  currentProviderModels, modelError,
  temp, setTemp, tokens, setTokens,
  providerRow, keyDraft, setKeyDraft, urlDraft, setUrlDraft,
  modelDraft, setModelDraft, providerBusy, providerMsg,
  saveKey, probeKey, clearKey,
}) {
  return (
    <div className="space-y-7">
      <PageHeader
        title="API 配置"
        description="后端访问令牌、模型服务商、模型、各服务商密钥与生成参数都集中在这里。"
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
      <div className="pt-6 border-t border-[#e2ded6] grid gap-6 sm:grid-cols-2">
        <TemperatureSection temp={temp} setTemp={setTemp} />
        <MaxTokensSection tokens={tokens} setTokens={setTokens} />
      </div>
    </div>
  )
}
