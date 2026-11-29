// Shared constants, class names and pure helpers for the World Studio tabs.

export const CONDITION_KINDS = [
  ['flag', '剧情标记'],
  ['has_item', '持有物品'],
  ['item_count', '物品数量'],
  ['door_open', '门已开启'],
  ['at_location', '位于地点'],
  ['quest_status', '任务状态'],
  ['entity_at', '实体位于地点'],
  ['entity_alive', '实体存活'],
  ['entity_item_count', '实体持有物品数'],
  ['entity_relation', '实体关系'],
  ['entity_alert', '实体警戒'],
  ['skill', '角色技能'],
  ['combatant_hp', '实体生命值'],
]

export const OPS = [
  ['eq', '等于'],
  ['ne', '不等于'],
  ['gte', '大于等于'],
  ['lte', '小于等于'],
  ['gt', '大于'],
  ['lt', '小于'],
]

export const EFFECT_KINDS = [
  ['set_flag', '设置标记'],
  ['give_item', '给予物品'],
  ['remove_item', '移除物品'],
  ['move_player', '移动玩家'],
  ['move_entity', '移动实体'],
  ['open_door', '开门'],
  ['close_door', '关门'],
  ['quest_progress', '推进任务'],
  ['quest_complete', '完成任务'],
  ['combat_hp', '设置实体生命值'],
  ['player_damage', '玩家受伤'],
  ['give_entity', '把物品放入实体'],
  ['take_entity', '从实体取出物品'],
  ['adjust_relation', '调整实体关系'],
  ['adjust_alert', '调整实体警戒'],
  ['skill_change', '改变角色技能'],
  ['emit', '发出信号'],
]

export const OBJECTIVE_KINDS = [
  ['obtain_item', '获得物品'],
  ['open_door', '打开门'],
  ['reach_location', '抵达地点'],
  ['flag', '剧情标记'],
]

export const ENTITY_KINDS = [
  ['npc', 'NPC'],
  ['creature', '生物'],
  ['object', '可交互物件'],
]

export const TRIGGERS = [
  ['action', '行动触发'],
  ['state_change', '状态变化触发'],
]

export const REPEATS = [
  ['once', '只执行一次'],
  ['always', '每次满足都执行'],
]

export const TABS = [
  ['map', '世界地图'],
  ['author', '剧本生成'],
  ['items', '物品'],
  ['doors', '门'],
  ['entities', '实体'],
  ['events', '事件'],
  ['quests', '任务'],
  ['actions', '行动'],
  ['debug', '调试'],
  ['works', '作品穿越'],
  ['memory', '记忆提炼'],
  ['chat', '对话补全'],
  ['evolution', '世界演化'],
]

export const inputClass =
  'w-full bg-[#f3f1ec] border border-[#e4e0d8] rounded-xl px-3 py-2 text-sm text-[#1a1a1a] placeholder:text-[#a8a29a] focus:outline-none focus:border-white/30'
export const tinyInput =
  'bg-[#f3f1ec] border border-[#e4e0d8] rounded-lg px-2 py-1 text-xs text-[#1a1a1a] placeholder:text-[#a8a29a] focus:outline-none focus:border-white/30'
export const primaryButton =
  'px-5 py-2 rounded-xl bg-white text-black text-xs font-bold tracking-[0.15em] hover:bg-gray-200 disabled:opacity-50'
export const ghostButton =
  'px-4 py-2 rounded-xl border border-[#e4e0d8] text-[#5c574f] text-xs hover:border-white/30 hover:text-[#1a1a1a]'
export const dangerButton = 'text-[10px] text-[#8a857c] hover:text-rose-400 tracking-[0.15em] uppercase'

export function splitList(text) {
  return String(text)
    .split(',')
    .map((value) => value.trim())
    .filter(Boolean)
}

export function parseValue(text) {
  const trimmed = String(text).trim()
  if (trimmed === 'true') return true
  if (trimmed === 'false') return false
  if (trimmed !== '' && !Number.isNaN(Number(trimmed))) return Number(trimmed)
  return trimmed
}

export function showValue(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') return value
  return JSON.stringify(value)
}
