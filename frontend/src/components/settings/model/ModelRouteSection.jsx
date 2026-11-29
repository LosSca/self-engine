import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function ModelRouteSection({
  provider, model, customModel, setCustomModel, setModel,
  availableProviders, currentProviderModels, onProviderChange, modelError,
}) {
  return (
    <>
      <Section label="模型服务商">
        <select
          value={provider}
          onChange={(e) => onProviderChange(e.target.value)}
          className={C.input}
        >
          {availableProviders.map((p) => (
            <option key={p.id} value={p.id}>{p.label}</option>
          ))}
        </select>
      </Section>

      <Section label="模型">
        {provider === 'custom' ? (
          <input
            type="text"
            value={customModel}
            onChange={(e) => setCustomModel(e.target.value)}
            placeholder="spark-x2.6 / deepseek-v4.1-flash"
            spellCheck={false}
            className={C.input}
          />
        ) : (
          <select value={model} onChange={(e) => setModel(e.target.value)} className={C.input}>
            {currentProviderModels.map((m) => (
              <option key={m} value={m}>{m}</option>
            ))}
          </select>
        )}
        {provider === 'custom' && (
          <p className={C.help}>
            地址、密钥与默认模型在下方「自定义兼容接口」那一行填（也可以写在 .env：CUSTOM_LLM_BASE_URL /
            CUSTOM_LLM_API_KEY / CUSTOM_LLM_MODEL）。填什么模型就发什么模型名，密钥不会回到浏览器。
          </p>
        )}
        {provider === 'local' && (
          <p className={C.help}>
            需要本地 NInfer 服务：127.0.0.1:8094（运行 start-local.ps1）。地址与密钥来自 .env：LOCAL_LLM_BASE_URL / LOCAL_LLM_API_KEY。
          </p>
        )}
        {modelError && <p className="text-xs leading-relaxed mt-2.5 text-rose-600">{modelError}</p>}
      </Section>
    </>
  )
}