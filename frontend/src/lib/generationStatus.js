/**
 * 生成结果的统一文案。
 *
 * 后端把「模型/模板」「检索是否成功」拆成独立字段，界面不再靠猜：
 * - provider === 'template'：没有可用模型，必须明确标注模板兜底；
 * - search.status 为 empty/error：仍已按用户原提示生成，提示可以补充关键词重试；
 * - ok：只报参考了多少条来源；skipped：本次单次关闭。
 */

export function searchStatusView(result) {
  const provider = result?.provider || ''
  const fallback = result?.fallback_reason || ''
  const search = result?.search || null
  const status = search?.status || ''

  if (provider === 'template') {
    return {
      kind: 'template',
      tone: 'warn',
      message: fallback === 'no_model'
        ? '模板兜底：还没有配置可用模型，这段文字由内置模板生成，不是模型或联网生成。'
        : '模板兜底：本次没有拿到模型回复，这段文字由内置模板生成。',
      canRetry: false,
      showConfig: true,
    }
  }
  if (status === 'empty') {
    return {
      kind: 'search-empty',
      tone: 'warn',
      message: search?.message || '本次未检索到可用资料，已按你的原提示生成。可以补充更具体的关键词后重试。',
      canRetry: true,
      showConfig: false,
    }
  }
  if (status === 'error') {
    return {
      kind: 'search-error',
      tone: 'error',
      message: search?.message || '联网检索失败，已按你的原提示生成。可以补充关键词后重试，或在设置中更换搜索方式。',
      canRetry: true,
      showConfig: false,
    }
  }
  if (status === 'ok') {
    const count = Number.isFinite(search?.count) ? search.count : 0
    return {
      kind: 'search-ok',
      tone: 'ok',
      message: search?.message || `已参考 ${count} 条检索结果。`,
      canRetry: false,
      showConfig: false,
    }
  }
  if (status === 'skipped') {
    return {
      kind: 'search-skipped',
      tone: 'muted',
      message: search?.message || '本次已关闭联网检索，按原提示生成。',
      canRetry: false,
      showConfig: false,
    }
  }
  return null
}

/** 从任意入口打开全局设置面板。面板挂在 AppShell 上，用事件解耦。 */
export function openSettings() {
  if (typeof window === 'undefined') return
  window.dispatchEvent(new Event('lunar:open-settings'))
}

export const SEARCH_ENGINE_OPTIONS = [
  { value: 'auto', label: '自动（DuckDuckGo → Bing）' },
  { value: 'duckduckgo', label: 'DuckDuckGo' },
  { value: 'bing', label: 'Bing' },
  { value: 'custom', label: '自定义 SearxNG / 兼容端点' },
]
