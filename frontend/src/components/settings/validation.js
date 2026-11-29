// 设置面板里的数值校验：空串表示「用默认值」，非法值必须停在当前页并
// 明确指出哪个字段有问题，而不是悄悄写一个被截断的数字。
export function parseBoundedNumber(raw, { min, max, integer = false, fallback } = {}) {
  const text = String(raw ?? '').trim()
  if (!text) return { ok: true, value: fallback }
  const value = Number(text)
  if (!Number.isFinite(value)) return { ok: false, error: '必须是数字' }
  if (integer && !Number.isInteger(value)) return { ok: false, error: '必须是整数' }
  if (value < min || value > max) return { ok: false, error: `必须在 ${min} 到 ${max} 之间` }
  return { ok: true, value }
}
