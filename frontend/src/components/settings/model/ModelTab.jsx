import ModelRouteSection from './ModelRouteSection.jsx'
import ProviderKeysSection from './ProviderKeysSection.jsx'
import TemperatureSection from './TemperatureSection.jsx'
import MaxTokensSection from './MaxTokensSection.jsx'

export default function ModelTab({
  provider, model, customModel, setCustomModel, setModel,
  availableProviders, currentProviderModels, handleProviderChange, modelError,
  providerRow, keyDraft, setKeyDraft, urlDraft, setUrlDraft, modelDraft, setModelDraft,
  providerBusy, providerMsg, saveKey, probeKey, clearKey,
  temp, setTemp, tokens, setTokens,
}) {
  return (
    <>
      <ModelRouteSection
        provider={provider}
        model={model}
        customModel={customModel}
        setCustomModel={setCustomModel}
        setModel={setModel}
        availableProviders={availableProviders}
        currentProviderModels={currentProviderModels}
        onProviderChange={handleProviderChange}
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
      <TemperatureSection temp={temp} setTemp={setTemp} />
      <MaxTokensSection tokens={tokens} setTokens={setTokens} />
    </>
  )
}