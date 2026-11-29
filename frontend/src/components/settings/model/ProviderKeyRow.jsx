import { C } from '../constants.js'

export default function ProviderKeyRow({
  row, info, busy, msg, keyValue, urlValue, modelValue,
  onKeyChange, onUrlChange, onModelChange, onSave, onTest, onClear,
}) {
  const configured = !!info?.configured
  const source = info?.source === 'settings' ? '设置页填写' : (info?.source || '')
  const withUrl = row.id === 'local' || row.id === 'custom'
  const typedKey = (keyValue || '').trim()
  const typedUrl = (urlValue || '').trim()
  const typedModel = (modelValue || '').trim()
  const canSave = !!typedKey || (withUrl && !!(typedUrl || typedModel))

  return (
    <div data-testid={`provider-row-${row.id}`} className={`${C.card} rounded-xl border p-4 sm:p-5`}>
      <div className="flex items-start justify-between gap-3 mb-3">
        <div className="min-w-0">
          <div className="text-sm font-semibold truncate">{row.label}</div>
          <div className="text-xs text-[#6f6a62] truncate mt-0.5">
            {configured ? `已配置 · ${info?.preview || ''} · ${source}` : '尚未配置'}
          </div>
        </div>
        <span className={`shrink-0 text-[11px] px-2.5 py-1 rounded-full border ${configured ? 'border-emerald-300 text-emerald-800 bg-emerald-50' : 'border-[#d8d4cc] text-[#8a857c]'}`}>
          {configured ? '可用' : '缺密钥'}
        </span>
      </div>
      <input
        type="password"
        value={keyValue || ''}
        onChange={(e) => onKeyChange(e.target.value)}
        placeholder={configured ? '替换密钥（留空则不改）' : '粘贴 API Key'}
        spellCheck={false}
        autoComplete="off"
        data-testid={`provider-key-${row.id}`}
        className={C.input}
      />
      {withUrl && (
        <input
          type="text"
          value={modelValue || ''}
          onChange={(e) => onModelChange(e.target.value)}
          placeholder="模型名，例如 spark-x2.6"
          spellCheck={false}
          autoComplete="off"
          data-testid={`provider-model-${row.id}`}
          className={`${C.input} mt-2.5`}
        />
      )}
      {withUrl && (
        <input
          type="text"
          value={urlValue || ''}
          onChange={(e) => onUrlChange(e.target.value)}
          placeholder="http://127.0.0.1:8094/v1"
          spellCheck={false}
          autoComplete="off"
          data-testid={`provider-url-${row.id}`}
          className={`${C.input} mt-2.5`}
        />
      )}
      <div className="flex flex-wrap items-center gap-2.5 mt-3">
        <button
          type="button"
          disabled={busy || !canSave}
          onClick={onSave}
          data-testid={`provider-save-${row.id}`}
          className="text-xs px-3.5 py-2 rounded-md bg-[#262421] text-white disabled:opacity-40"
        >
          保存
        </button>
        <button
          type="button"
          disabled={busy || !configured}
          onClick={onTest}
          data-testid={`provider-test-${row.id}`}
          className="text-xs px-3.5 py-2 rounded-md border border-[#d8d4cc] text-[#4a453f] disabled:opacity-40"
        >
          测试连接
        </button>
        <button
          type="button"
          disabled={busy || !configured || info?.source !== 'settings'}
          onClick={onClear}
          data-testid={`provider-clear-${row.id}`}
          className="text-xs px-3.5 py-2 rounded-md text-[#8a857c] disabled:opacity-30"
        >
          清除
        </button>
      </div>
      {msg && msg.text && (
        <p className={`text-xs leading-relaxed mt-2.5 ${msg.kind === 'err' ? 'text-rose-600' : 'text-[#4a6b57]'}`}>
          {msg.text}
        </p>
      )}
    </div>
  )
}