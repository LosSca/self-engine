import { API_KEY_ROWS, C } from '../constants.js'
import ProviderKeyRow from './ProviderKeyRow.jsx'

export default function ProviderKeysSection({
  providerRow, keyDraft, setKeyDraft, urlDraft, setUrlDraft, modelDraft, setModelDraft,
  providerBusy, providerMsg, saveKey, probeKey, clearKey,
}) {
  return (
    <div className="border-t border-[#e2ded6] pt-5">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <span className="text-xs font-bold uppercase tracking-[0.16em] text-[#8a857c]">API 密钥</span>
        <span className="text-xs text-[#6f6a62]">只存在本机后端，不回显明文</span>
      </div>
      <div className="space-y-3">
        {API_KEY_ROWS.map((row) => (
          <ProviderKeyRow
            key={row.id}
            row={row}
            info={providerRow(row.id)}
            busy={providerBusy === row.id}
            msg={providerMsg.id === row.id ? providerMsg : null}
            keyValue={keyDraft[row.id] || ''}
            urlValue={urlDraft[row.id] || ''}
            modelValue={modelDraft[row.id] || ''}
            onKeyChange={(v) => setKeyDraft((d) => ({ ...d, [row.id]: v }))}
            onUrlChange={(v) => setUrlDraft((d) => ({ ...d, [row.id]: v }))}
            onModelChange={(v) => setModelDraft((d) => ({ ...d, [row.id]: v }))}
            onSave={() => saveKey(row.id)}
            onTest={() => probeKey(row.id)}
            onClear={() => clearKey(row.id)}
          />
        ))}
      </div>
      <p className={C.help}>
        填了就用这里的密钥；清空后回落到 .env 里的同名变量。Ollama、讯飞星火这类服务把地址和模型名填上即可，
        不需要密钥的端点留空也行。想用它跑叙事，记得在上面的「模型服务商」里选中对应项并点「保存」。
      </p>
    </div>
  )
}