export const EMPTY_ENTRY = {
  layer: 'global',
  title: '',
  content: '',
  tags: [],
  depth: 5,
  always_on: false,
  mode_scope: 'both',
  enabled: true,
  sort_order: 0,
  audience_npc_ids: [],
}

export const EMPTY_PRESET = {
  name: '',
  role: 'narrator',
  provider: '',
  model: '',
  temperature: 0.8,
  max_tokens: 800,
  top_p: null,
  top_k: null,
  min_p: null,
  repetition_penalty: null,
  presence_penalty: null,
  frequency_penalty: null,
  seed: null,
  stop: [],
  system_prompt: '',
  context_window: 0,
  notes: '',
}

export const SCOPE_LABELS = { both: '两种模式', storyline: '仅故事线', free: '仅自由模式' }
export const ROLE_LABELS = { narrator: '叙事', intent: '意图解析', judge: '判定', dialogue: '对话', summary: '摘要', any: '通用' }

export const CONDITION_KINDS = [
  ['flag', '剧情标记'],
  ['has_item', '持有物品'],
  ['item_count', '物品数量'],
  ['door_open', '门已开启'],
  ['at_location', '位于地点'],
  ['quest_status', '任务状态'],
  ['entity_at', '实体位于地点'],
  ['entity_alive', '实体存活'],
  ['combatant_hp', '实体生命值'],
]

export const CONDITION_OPS = [
  ['eq', '等于'],
  ['ne', '不等于'],
  ['gte', '大于等于'],
  ['lte', '小于等于'],
  ['gt', '大于'],
  ['lt', '小于'],
]

export function splitList(text) {
  return text
    .split(',')
    .map((v) => v.trim())
    .filter(Boolean)
}

export const inputClass =
  'w-full bg-[#f3f1ec] border border-[#e4e0d8] rounded-xl px-3 py-2 text-sm text-[#1a1a1a] placeholder:text-[#a8a29a] focus:outline-none focus:border-white/30'
