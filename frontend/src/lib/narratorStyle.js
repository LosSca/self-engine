// 叙事风格预设：id 是历史存下来的短标记，prompt 是真正要写进系统提示的那句话。
// 设置页和游戏内「叙事与选项」面板都用它，避免两边各维护一份文案。
export const NARRATOR_STYLES = [
  { id: '', label: '跟随世界', prompt: '' },
  { id: 'concise', label: '简洁', prompt: '用短句、信息密度高，少形容词，节奏快。' },
  { id: 'balanced', label: '均衡', prompt: '叙事自然，描写与推进各半。' },
  { id: 'literary', label: '文学', prompt: '用文学化的长句与意象，允许细腻的环境与心理描写。' },
  { id: 'gothic', label: '阴郁', prompt: '阴郁、潮湿、压抑的氛围，感官细节偏冷。' },
  { id: 'wuxia', label: '武侠', prompt: '武侠笔法：动作干脆、场面有江湖气，少解释多呈现。' },
  { id: 'pulp', label: '通俗冒险', prompt: '通俗冒险小说节奏：悬念密集、每段都推进冲突。' },
]

// 老设置里可能存的是 id（如 gothic）；显示与保存统一成可读的风格文本。
// 未知值（用户自己写的风格）原样返回。
export function narratorStyleText(value) {
  if (typeof value !== 'string') return ''
  const preset = NARRATOR_STYLES.find((item) => item.id === value)
  return preset ? preset.prompt : value
}
