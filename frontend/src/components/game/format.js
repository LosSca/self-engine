/** Compact token count: 133200 -> "133.2k" (FASE 0 devtools readout) */
export function fmtTok(n) {
  const v = Number(n) || 0
  if (v >= 1000) return `${(v / 1000).toFixed(1)}k`
  return String(v)
}

/** Per-call breakdown tooltip for the usage readout */
export function usageTitle(u) {
  if (!u) return ''
  const lines = (u.calls || []).map(
    (c) =>
      `${c.caller}: in ${c.input_tokens} out ${c.output_tokens}` +
      (c.cache_read ? ` cache_r ${c.cache_read}` : '') +
      ` (${c.elapsed_s}s)`
  )
  return [
    `${u.call_count} 次同步调用，共 ${u.total_time_s}s`,
    `输入 ${u.total_input_tokens} · 输出 ${u.total_output_tokens}`,
    `缓存读取 ${u.total_cache_read_tokens} · 缓存写入 ${u.total_cache_creation_tokens}`,
    '',
    ...lines,
  ].join('\n')
}

// Storyline progress is authored data rendered as-is; nothing here decides an outcome.
export function storyNodeTitle(story, nodeId) {
  if (!nodeId || !story || !story.storyline) return ''
  const node = (story.storyline.nodes || []).find((item) => item.id === nodeId)
  return node ? node.title || node.id : nodeId
}

export function storyTitle(story) {
  const armed = (story.armed_packs || []).join('、') || '无'
  const fired = (story.fired_packs || []).join('、') || '无'
  const pending = storyNodeTitle(story, (story.pending || [])[0]) || '无'
  return `当前剧情线：${story.storyline?.name || '未命名'}\n已启用事件包：${armed}\n已触发事件包：${fired}\n下一步：${pending}`
}

/** Split narrative at the paragraph where a character first appears, so their
 *  art sits right above that beat instead of on top of the whole message. */
export function splitAtCharacter(text, name) {
  if (!text || !name) return ['', text]
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const match = new RegExp(`\\b${escaped}\\b`).exec(text)
  if (!match) return ['', text]
  const breakAt = text.lastIndexOf('\n\n', match.index)
  if (breakAt <= 0) return ['', text]
  return [text.slice(0, breakAt), text.slice(breakAt + 2)]
}

/** Markdown body for an auto-generated plot beat (NPC / event / storyline). */
export function formatAutoPlotMessage(plot) {
  const kind = String(plot?.kind || '').toLowerCase()
  const data = plot?.data || {}

  if (kind === 'npc') {
    return [
      '### 自动剧情：新 NPC 登场',
      `**${data.name || '未知'}** (战力 ${data.power_level || 5}/10)`,
      data.appearance || '',
      data.goal ? `目标：${data.goal}` : '',
      data.secret ? `秘密：${data.secret}` : '',
    ].filter(Boolean).join('\n\n')
  }

  if (kind === 'event') {
    const choices = Array.isArray(data.choices)
      ? data.choices.map((choice, index) => `${index + 1}. ${choice}`).join('\n')
      : ''

    return [
      '### 自动剧情：随机事件',
      `**${data.title || '意外事件'}**`,
      data.description || '',
      choices ? `选项：\n${choices}` : '',
    ].filter(Boolean).join('\n\n')
  }

  return [
    '### 自动剧情：剧情线',
    typeof data === 'string' ? data : (data.text || '一条新的剧情支线浮现。'),
  ].join('\n\n')
}
