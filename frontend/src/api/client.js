// 后端地址：开发/浏览器模式下是相对路径 /api（vite proxy 或 scripts/serve-dist.mjs 反代到
// 127.0.0.1:8000）。Tauri 桌面壳里页面来自 tauri://localhost，相对路径会打到壳身上，
// 所以桌面壳会注入 window.__LUNAR_API_BASE__ = 'http://127.0.0.1:<port>'；普通网页不受影响。
export const BASE =
  (typeof window !== 'undefined' && window.__LUNAR_API_BASE__)
    ? String(window.__LUNAR_API_BASE__).replace(/\/+$/, '') + '/api'
    : '/api'

// Derived from BASE, never hardcoded: the desktop shell serves the page from
// tauri://localhost, where a relative /api/v1 request reaches the shell itself
// and every knowledge/world/engine call fails.
export const V1 = `${BASE}/v1`
// The rules engine lane (/api/v1) shares the same root.
export const ENGINE_V1 = V1

/** Throw an Error carrying the server's detail for a non-2xx response. */
export async function jsonOrThrow(r, fallback) {
  if (!r.ok) {
    const err = new Error(fallback)
    err.status = r.status
    try {
      const data = await r.json()
      err.detail = data.detail
      if (data.detail) err.message = typeof data.detail === 'string' ? data.detail : fallback
    } catch {
      // 响应不是 JSON 时保留 fallback 文案
    }
    throw err
  }
  return r.json()
}
