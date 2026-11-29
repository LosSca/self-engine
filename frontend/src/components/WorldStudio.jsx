import { useCallback, useEffect, useState } from 'react'
import {
  createWorld,
  deleteWorldDoor,
  deleteWorldEntity,
  deleteWorldEvent,
  deleteWorldItem,
  deleteWorldLocation,
  deleteWorldQuest,
  deleteWorldCustomAction,
  saveWorldCustomAction,
  fetchActionTypes,
  fetchCampaignDiagnostics,
  fetchCampaigns,
  fetchEventExecutions,
  fetchQuestProgress,
  progressQuestObjective,
  fetchCampaignStory,
  fetchWorld,
  fetchWorldMap,
  fetchWorlds,
  saveWorldDoor,
  saveWorldEntity,
  saveWorldEvent,
  saveWorldItem,
  saveWorldLocation,
  saveWorldQuest,
  simulateWorldEvent,
  validateWorldEvent,
  bindCampaignWorld,
  fetchCampaignEngineState,
  fetchCampaignSnapshots,
  fetchCampaignStateDiff,
  rollbackCampaign,
  fetchActionDetail,
  exportCampaign,
  importCampaign,
  generateWorldFromPrompt,
  authorScenario,
  extractKnowledge,
  proposeWorldEvolution,
  fetchEvolutionProposals,
  approveEvolutionProposal,
  rejectEvolutionProposal,
  planRoom,
  explainAction,
  proposeWorldEdits,
  commitWorldEdits,
  fetchWorks,
  enterWork,
} from '../api'
import WorldMapGraph from './WorldMapGraph'
import GenerationFeedback from './GenerationFeedback'
import { WORLD_TEMPLATES } from '../data/worldTemplates'

const CONDITION_KINDS = [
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

const OPS = [
  ['eq', '等于'],
  ['ne', '不等于'],
  ['gte', '大于等于'],
  ['lte', '小于等于'],
  ['gt', '大于'],
  ['lt', '小于'],
]

const EFFECT_KINDS = [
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

const OBJECTIVE_KINDS = [
  ['obtain_item', '获得物品'],
  ['open_door', '打开门'],
  ['reach_location', '抵达地点'],
  ['flag', '剧情标记'],
]

const ENTITY_KINDS = [
  ['npc', 'NPC'],
  ['creature', '生物'],
  ['object', '可交互物件'],
]

const TRIGGERS = [
  ['action', '行动触发'],
  ['state_change', '状态变化触发'],
]

const REPEATS = [
  ['once', '只执行一次'],
  ['always', '每次满足都执行'],
]

const TABS = [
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

const inputClass =
  'w-full bg-[#f3f1ec] border border-[#e4e0d8] rounded-xl px-3 py-2 text-sm text-[#1a1a1a] placeholder:text-[#a8a29a] focus:outline-none focus:border-white/30'
const tinyInput =
  'bg-[#f3f1ec] border border-[#e4e0d8] rounded-lg px-2 py-1 text-xs text-[#1a1a1a] placeholder:text-[#a8a29a] focus:outline-none focus:border-white/30'
const primaryButton =
  'px-5 py-2 rounded-xl bg-white text-black text-xs font-bold tracking-[0.15em] hover:bg-gray-200 disabled:opacity-50'
const ghostButton =
  'px-4 py-2 rounded-xl border border-[#e4e0d8] text-[#5c574f] text-xs hover:border-white/30 hover:text-[#1a1a1a]'
const dangerButton = 'text-[10px] text-[#8a857c] hover:text-rose-400 tracking-[0.15em] uppercase'

function splitList(text) {
  return String(text)
    .split(',')
    .map((value) => value.trim())
    .filter(Boolean)
}

function parseValue(text) {
  const trimmed = String(text).trim()
  if (trimmed === 'true') return true
  if (trimmed === 'false') return false
  if (trimmed !== '' && !Number.isNaN(Number(trimmed))) return Number(trimmed)
  return trimmed
}

function showValue(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'string') return value
  return JSON.stringify(value)
}

function FieldLabel({ children }) {
  return (
    <span className="block text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c] mb-2">
      {children}
    </span>
  )
}

function TabButton({ active, children, onClick }) {
  return (
    <button
      onClick={onClick}
      className={
        'px-4 py-2 rounded-xl text-xs font-bold tracking-[0.15em] transition-all border ' +
        (active
          ? 'bg-white text-black border-white'
          : 'bg-[#f3f1ec] text-[#5c574f] border-[#eae6de] hover:border-[#dcd8d0] hover:text-[#1a1a1a]')
      }
    >
      {children}
    </button>
  )
}

function SectionNote({ children }) {
  return <p className="text-xs text-[#8a857c] leading-relaxed max-w-3xl">{children}</p>
}

function EmptyHint({ children }) {
  return (
    <div className="rounded-2xl border border-dashed border-[#e4e0d8] py-10 text-center text-[#8a857c] text-xs">
      {children}
    </div>
  )
}

function Badge({ children, tone = 'muted' }) {
  const tones = {
    muted: 'border-[#e4e0d8] text-[#8a857c]',
    accent: 'border-white/30 text-[#3a3630]',
    warn: 'border-amber-400/40 text-amber-300',
    bad: 'border-rose-400/40 text-rose-300',
    good: 'border-emerald-400/40 text-emerald-300',
  }
  return (
    <span
      className={
        'text-[10px] font-mono px-2 py-0.5 rounded-full border whitespace-nowrap ' +
        (tones[tone] || tones.muted)
      }
    >
      {children}
    </span>
  )
}

function demoWorldTemplate(scenarioId, worldId) {
  return {
    world_id: worldId,
    scenario_id: scenarioId || '',
    name: '村庄与上锁的仓库',
    description: '一个最小可玩世界：村庄广场、森林边缘、上锁的仓库，以及打开仓库所需的钥匙。',
    start_location_id: 'village_square',
    locations: [
      {
        id: 'village_square',
        name: '村庄广场',
        description: '夯土广场被低矮的石屋围住，东边的仓库门紧锁着。',
        tags: ['村镇'],
        exits: [
          { target_id: 'forest_edge', label: '北', door_id: null, requires_item_id: null },
          { target_id: 'warehouse', label: '东', door_id: 'warehouse_door', requires_item_id: null },
        ],
        door_ids: ['warehouse_door'],
        item_ids: ['iron_key'],
        npc_ids: ['elder_mara'],
      },
      {
        id: 'forest_edge',
        name: '森林边缘',
        description: '松树沿着北面的土路挤成一片，田地到这里就到头了。',
        tags: ['野外'],
        exits: [{ target_id: 'village_square', label: '南', door_id: null, requires_item_id: null }],
        door_ids: [],
        item_ids: [],
        npc_ids: [],
      },
      {
        id: 'warehouse',
        name: '仓库',
        description: '成袋的谷物堆到房梁，灰尘的味道在光柱里浮动。',
        tags: ['室内'],
        exits: [
          { target_id: 'village_square', label: '西', door_id: 'warehouse_door', requires_item_id: null },
        ],
        door_ids: [],
        item_ids: ['silver_charm'],
        npc_ids: [],
      },
    ],
    items: [
      { id: 'iron_key', name: '铁钥匙', description: '一把沉重的铁钥匙，柄上刻着磨损的绳结纹。', tags: ['钥匙'], stackable: false },
      { id: 'silver_charm', name: '银吊坠', description: '一枚小小的银片，摸上去冰凉。', tags: ['宝物'], stackable: false },
      { id: 'blessing_token', name: '祝福木牌', description: '村长付给老实人的报酬。', tags: ['奖励'], stackable: true },
    ],
    doors: [
      {
        id: 'warehouse_door',
        name: '仓库门',
        location_id: 'village_square',
        locked: true,
        opened: false,
        key_item_id: 'iron_key',
        consumes_key: false,
      },
    ],
    entities: [
      {
        id: 'elder_mara',
        name: '村长玛拉',
        description: '把每一袋谷物都数两遍的老妇人。',
        tags: ['村长'],
        location_id: 'village_square',
        kind: 'npc',
        dialogue: ['天黑之前把谷物数清楚，旅人。', '东边那扇门，钥匙在我手里放得太久了。'],
        hostile: false,
        attributes: {},
      },
    ],
    quests: [
      {
        id: 'open_the_warehouse',
        title: '打开仓库',
        description: '村长希望在天黑前清点完谷物。',
        enabled: true,
        objectives: [
          { id: 'find_key', kind: 'obtain_item', target: 'iron_key', required_count: 1, description: '找到铁钥匙' },
          { id: 'open_door', kind: 'open_door', target: 'warehouse_door', required_count: 1, description: '打开仓库门' },
        ],
        rewards: [{ kind: 'give_item', target: 'blessing_token', value: null, amount: 1 }],
      },
    ],
    events: [
      {
        id: 'keeper_alert',
        name: '村长抬起头',
        description: '仓库门终于被推开时，村长转过身来。',
        enabled: true,
        trigger: 'action',
        trigger_action: 'open',
        trigger_target: 'warehouse_door',
        conditions: [{ kind: 'door_open', target: 'warehouse_door', op: 'eq', value: true }],
        effects: [{ kind: 'set_flag', target: 'warehouse_opened', value: true, amount: 1 }],
        priority: 10,
        repeat: 'once',
      },
    ],
  }
}
function RowShell({ children, onRemove }) {
  return (
    <div className="flex flex-wrap items-end gap-2 rounded-xl border border-[#e4e0d8] bg-[#fbfaf7] p-2">
      {children}
      {onRemove && (
        <button onClick={onRemove} className={dangerButton + ' pb-2'}>
          移除
        </button>
      )}
    </div>
  )
}

function ExitRows({ world, value, onChange }) {
  const update = (index, patch) =>
    onChange(value.map((row, i) => (i === index ? { ...row, ...patch } : row)))
  return (
    <div className="flex flex-col gap-2">
      {value.map((row, index) => (
        <RowShell key={index} onRemove={() => onChange(value.filter((_, i) => i !== index))}>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] text-[#8a857c]">去往地点</span>
            <select className={tinyInput} value={row.target_id || ''} onChange={(e) => update(index, { target_id: e.target.value })}>
              <option value="">选择地点</option>
              {(world?.locations || []).map((location) => (
                <option key={location.id} value={location.id}>
                  {location.name}（{location.id}）
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] text-[#8a857c]">方位</span>
            <input className={tinyInput + ' w-20'} value={row.label || ''} onChange={(e) => update(index, { label: e.target.value })} placeholder="北" />
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] text-[#8a857c]">经过的门</span>
            <select className={tinyInput} value={row.door_id || ''} onChange={(e) => update(index, { door_id: e.target.value || null })}>
              <option value="">无</option>
              {world.doors.map((door) => (
                <option key={door.id} value={door.id}>
                  {door.name}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-col gap-1">
            <span className="text-[10px] text-[#8a857c]">需要物品</span>
            <select className={tinyInput} value={row.requires_item_id || ''} onChange={(e) => update(index, { requires_item_id: e.target.value || null })}>
              <option value="">无</option>
              {(world?.items || []).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </label>
        </RowShell>
      ))}
      <button
        onClick={() => onChange([...value, { target_id: '', label: '', door_id: null, requires_item_id: null }])}
        className="self-start text-[10px] text-[#8a857c] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
      >
        + 添加出口
      </button>
    </div>
  )
}

// Which catalogue a condition's target picks from, and whether it also needs a value.
const CONDITION_TARGETS = {
  flag: { source: 'flags', placeholder: '标记名，如 door_seen' },
  has_item: { source: 'items', placeholder: '物品 ID' },
  item_count: { source: 'items', placeholder: '物品 ID' },
  door_open: { source: 'doors', placeholder: '门 ID' },
  at_location: { source: 'locations', placeholder: '地点 ID' },
  quest_status: { source: 'quests', placeholder: '任务 ID', value: '任务状态 inactive/active/completed/failed' },
  entity_at: { source: 'entities', placeholder: '实体 ID', value: '地点 ID' },
  entity_alive: { source: 'entities', placeholder: '实体 ID' },
  entity_item_count: { source: 'entities', placeholder: '实体 ID', value: '物品 ID', count: true },
  entity_relation: { source: 'entities', placeholder: '实体 ID', value: '其他角色 ID（player）', count: true },
  entity_alert: { source: 'entities', placeholder: '实体 ID', count: true },
  skill: { source: 'none', placeholder: '技能名', count: true },
  combatant_hp: { source: 'entities', placeholder: '实体 ID', value: '生命值下限' },
}

function ConditionRows({ value, onChange, world }) {
  const update = (index, patch) =>
    onChange(value.map((row, i) => (i === index ? { ...row, ...patch } : row)))
  const options = (source) => {
    if (!world) return []
    if (source === 'items') return (world?.items || []).map((entry) => [entry.id, entry.name])
    if (source === 'doors') return world.doors.map((entry) => [entry.id, entry.name])
    if (source === 'locations') return (world?.locations || []).map((entry) => [entry.id, entry.name])
    if (source === 'quests') return world.quests.map((entry) => [entry.id, entry.title])
    if (source === 'entities') return (world?.entities || []).map((entry) => [entry.id, entry.name])
    return []
  }
  return (
    <div className="flex flex-col gap-2">
      {value.map((row, index) => {
        const meta = CONDITION_TARGETS[row.kind] || {}
        const choices = options(meta.source)
        const needsValue = Boolean(meta.value) || row.kind === 'flag'
        return (
        <RowShell key={index} onRemove={() => onChange(value.filter((_, i) => i !== index))}>
          <select className={tinyInput} value={row.kind} onChange={(e) => update(index, { kind: e.target.value })}>
            {CONDITION_KINDS.map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
          {choices.length > 0 ? (
            <select
              className={tinyInput + ' w-40'}
              value={row.target || ''}
              onChange={(e) => update(index, { target: e.target.value })}
            >
              <option value="">{meta.placeholder || '选择目标'}</option>
              {choices.map(([id, label]) => (
                <option key={id} value={id}>
                  {label} ({id})
                </option>
              ))}
            </select>
          ) : (
            <input
              className={tinyInput + ' w-40'}
              value={row.target || ''}
              onChange={(e) => update(index, { target: e.target.value })}
              placeholder={meta.placeholder || '目标 ID（物品/门/地点/任务/标记）'}
            />
          )}
          <select className={tinyInput} value={row.op || 'eq'} onChange={(e) => update(index, { op: e.target.value })}>
            {OPS.map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
          <input
            className={tinyInput + ' w-28'}
            value={showValue(row.value)}
            onChange={(e) => update(index, { value: parseValue(e.target.value) })}
            placeholder={needsValue ? meta.value || '值' : 'true / 1 / active'}
          />
          {meta.count && (
            <input
              className={tinyInput + ' w-20'}
              type="number"
              value={row.count === undefined || row.count === null ? 1 : row.count}
              onChange={(e) => update(index, { count: Number(e.target.value) })}
              placeholder="阈值"
            />
          )}
        </RowShell>
        )
      })}
      <button
        onClick={() => onChange([...value, { kind: 'flag', target: '', op: 'eq', value: true }])}
        className="self-start text-[10px] text-[#8a857c] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
      >
        + 添加条件
      </button>
    </div>
  )
}

// What an effect points at, and whether its value is an id, a number or free text.
const EFFECT_TARGETS = {
  set_flag: { source: 'flags', placeholder: '标记名' },
  give_item: { source: 'items', placeholder: '物品 ID' },
  remove_item: { source: 'items', placeholder: '物品 ID' },
  move_player: { source: 'locations', placeholder: '地点 ID' },
  move_entity: { source: 'entities', placeholder: '实体 ID', value: { source: 'locations', hint: '目标地点 ID' } },
  open_door: { source: 'doors', placeholder: '门 ID' },
  close_door: { source: 'doors', placeholder: '门 ID' },
  quest_progress: { source: 'quests', placeholder: '任务 ID', value: { hint: '目标阶段 ID' } },
  quest_complete: { source: 'quests', placeholder: '任务 ID' },
  combat_hp: { source: 'entities', placeholder: '实体 ID', value: { hint: '剩余生命值' } },
  player_damage: { source: 'player', placeholder: 'player' },
  give_entity: { source: 'entities', placeholder: '实体 ID', value: { source: 'items', hint: '物品 ID' } },
  take_entity: { source: 'entities', placeholder: '实体 ID', value: { source: 'items', hint: '物品 ID' } },
  adjust_relation: { source: 'entities', placeholder: '实体 ID', value: { hint: '其他角色 ID（player）' } },
  adjust_alert: { source: 'entities', placeholder: '实体 ID' },
  skill_change: { source: 'none', placeholder: '技能名' },
  emit: { source: 'none', placeholder: '信号名' },
}

function EffectRows({ value, onChange, world }) {
  const update = (index, patch) =>
    onChange(value.map((row, i) => (i === index ? { ...row, ...patch } : row)))
  const options = (source) => {
    if (!world) return []
    if (source === 'items') return (world?.items || []).map((entry) => [entry.id, entry.name])
    if (source === 'doors') return world.doors.map((entry) => [entry.id, entry.name])
    if (source === 'locations') return (world?.locations || []).map((entry) => [entry.id, entry.name])
    if (source === 'quests') return world.quests.map((entry) => [entry.id, entry.title])
    if (source === 'entities') return (world?.entities || []).map((entry) => [entry.id, entry.name])
    return []
  }
  return (
    <div className="flex flex-col gap-2">
      {value.map((row, index) => {
        const meta = EFFECT_TARGETS[row.kind] || {}
        const choices = options(meta.source)
        const valueOptions = options(meta.value && meta.value.source)
        const valueHint = (meta.value && (meta.value.hint || '值')) || '值（可空）'
        return (
        <RowShell key={index} onRemove={() => onChange(value.filter((_, i) => i !== index))}>
          <select className={tinyInput} value={row.kind} onChange={(e) => update(index, { kind: e.target.value })}>
            {EFFECT_KINDS.map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
          {choices.length > 0 ? (
            <select
              className={tinyInput + ' w-44'}
              value={row.target || ''}
              onChange={(e) => update(index, { target: e.target.value })}
            >
              <option value="">{meta.placeholder || '选择目标'}</option>
              {choices.map(([id, label]) => (
                <option key={id} value={id}>
                  {label} ({id})
                </option>
              ))}
            </select>
          ) : (
            <input
              className={tinyInput + ' w-44'}
              value={row.target || ''}
              onChange={(e) => update(index, { target: e.target.value })}
              placeholder={meta.placeholder || '目标 ID'}
            />
          )}
          {valueOptions.length > 0 ? (
            <select
              className={tinyInput + ' w-28'}
              value={row.value === undefined || row.value === null ? '' : String(row.value)}
              onChange={(e) => update(index, { value: e.target.value || null })}
            >
              <option value="">{valueHint}</option>
              {valueOptions.map(([id, label]) => (
                <option key={id} value={id}>
                  {label} ({id})
                </option>
              ))}
            </select>
          ) : (
            <input
              className={tinyInput + ' w-24'}
              value={showValue(row.value)}
              onChange={(e) => update(index, { value: parseValue(e.target.value) })}
              placeholder={valueHint}
            />
          )}
          <input
            className={tinyInput + ' w-20'}
            type="number"
            value={row.amount === undefined || row.amount === null ? 1 : row.amount}
            onChange={(e) => update(index, { amount: Number(e.target.value) })}
            placeholder="数量"
          />
        </RowShell>
        )
      })}
      <button
        onClick={() => onChange([...value, { kind: 'set_flag', target: '', value: true, amount: 1 }])}
        className="self-start text-[10px] text-[#8a857c] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
      >
        + 添加效果
      </button>
    </div>
  )
}

function ObjectiveRows({ value, onChange }) {
  const update = (index, patch) =>
    onChange(value.map((row, i) => (i === index ? { ...row, ...patch } : row)))
  return (
    <div className="flex flex-col gap-2">
      {value.map((row, index) => (
        <RowShell key={index} onRemove={() => onChange(value.filter((_, i) => i !== index))}>
          <input className={tinyInput + ' w-28'} value={row.id} onChange={(e) => update(index, { id: e.target.value })} placeholder="目标 ID" />
          <select className={tinyInput} value={row.kind} onChange={(e) => update(index, { kind: e.target.value })}>
            {OBJECTIVE_KINDS.map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
          <input className={tinyInput + ' w-36'} value={row.target || ''} onChange={(e) => update(index, { target: e.target.value })} placeholder="目标物 / 门 / 地点" />
          <input
            className={tinyInput + ' w-20'}
            type="number"
            min="1"
            value={row.required_count}
            onChange={(e) => update(index, { required_count: Math.max(1, Number(e.target.value)) })}
          />
          <input className={tinyInput + ' w-40'} value={row.description || ''} onChange={(e) => update(index, { description: e.target.value })} placeholder="说明" />
        </RowShell>
      ))}
      <button
        onClick={() => onChange([...value, { id: '', kind: 'obtain_item', target: '', required_count: 1, description: '' }])}
        className="self-start text-[10px] text-[#8a857c] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
      >
        + 添加目标
      </button>
    </div>
  )
}

function ResourceForm({ editor, world, onChange, onSave, onCancel, saving }) {
  const value = editor.value
  const update = (patch) => onChange({ ...editor, value: { ...value, ...patch } })
  const updateBranch = (index, patch) => {
    const branches = (value.branches || []).map((branch, i) =>
      i === index ? { ...branch, ...patch } : branch
    )
    update({ branches })
  }
  const kind = editor.kind

  return (
    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-5 flex flex-col gap-4">
      {kind === 'location' && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label>
              <FieldLabel>地点 ID</FieldLabel>
              <input className={inputClass} value={value.id} onChange={(e) => update({ id: e.target.value })} placeholder="village_square" />
            </label>
            <label>
              <FieldLabel>名称</FieldLabel>
              <input className={inputClass} value={value.name} onChange={(e) => update({ name: e.target.value })} />
            </label>
          </div>
          <label>
            <FieldLabel>描述（叙事只能读到这段文字，不能改写它）</FieldLabel>
            <textarea className={inputClass + ' min-h-[90px] leading-relaxed'} value={value.description || ''} onChange={(e) => update({ description: e.target.value })} />
          </label>
          <label>
            <FieldLabel>标签（逗号分隔）</FieldLabel>
            <input className={inputClass} value={(value.tags || []).join(', ')} onChange={(e) => update({ tags: splitList(e.target.value) })} />
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <label>
              <FieldLabel>区域（留空 = 未分组）</FieldLabel>
              <input
                className={inputClass}
                value={value.region || ''}
                onChange={(e) => update({ region: e.target.value })}
                placeholder="village / forest"
                list="world-regions"
              />
              <datalist id="world-regions">
                {Array.from(new Set((world.locations || []).map((item) => item.region).filter(Boolean))).map((region) => (
                  <option key={region} value={region} />
                ))}
              </datalist>
            </label>
            <label>
              <FieldLabel>坐标 X（网格，留空自动布局）</FieldLabel>
              <input
                className={inputClass}
                type="number"
                min="0"
                value={value.x ?? ''}
                onChange={(e) => update({ x: e.target.value === '' ? null : Number(e.target.value) })}
              />
            </label>
            <label>
              <FieldLabel>坐标 Y（与 X 成对）</FieldLabel>
              <input
                className={inputClass}
                type="number"
                min="0"
                value={value.y ?? ''}
                onChange={(e) => update({ y: e.target.value === '' ? null : Number(e.target.value) })}
              />
            </label>
          </div>
          <div>
            <FieldLabel>出口与可达关系</FieldLabel>
            <ExitRows world={world} value={value.exits || []} onChange={(exits) => update({ exits })} />
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <label>
              <FieldLabel>地上的物品</FieldLabel>
              <select
                multiple
                className={inputClass + ' h-28'}
                value={value.item_ids || []}
                onChange={(e) => update({ item_ids: Array.from(e.target.selectedOptions).map((option) => option.value) })}
              >
                {(world?.items || []).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <FieldLabel>在场的实体</FieldLabel>
              <select
                multiple
                className={inputClass + ' h-28'}
                value={value.npc_ids || []}
                onChange={(e) => update({ npc_ids: Array.from(e.target.selectedOptions).map((option) => option.value) })}
              >
                {(world?.entities || []).map((entity) => (
                  <option key={entity.id} value={entity.id}>
                    {entity.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <FieldLabel>门（用于渲染与校验）</FieldLabel>
              <select
                multiple
                className={inputClass + ' h-28'}
                value={value.door_ids || []}
                onChange={(e) => update({ door_ids: Array.from(e.target.selectedOptions).map((option) => option.value) })}
              >
                {world.doors.map((door) => (
                  <option key={door.id} value={door.id}>
                    {door.name}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </>
      )}

      {kind === 'item' && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label>
              <FieldLabel>物品 ID</FieldLabel>
              <input className={inputClass} value={value.id} onChange={(e) => update({ id: e.target.value })} placeholder="iron_key" />
            </label>
            <label>
              <FieldLabel>名称</FieldLabel>
              <input className={inputClass} value={value.name} onChange={(e) => update({ name: e.target.value })} />
            </label>
          </div>
          <label>
            <FieldLabel>描述</FieldLabel>
            <textarea className={inputClass + ' min-h-[70px]'} value={value.description || ''} onChange={(e) => update({ description: e.target.value })} />
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label>
              <FieldLabel>标签（逗号分隔）</FieldLabel>
              <input className={inputClass} value={(value.tags || []).join(', ')} onChange={(e) => update({ tags: splitList(e.target.value) })} />
            </label>
            <label className="flex items-center gap-2 text-xs text-[#5c574f] mt-6">
              <input type="checkbox" checked={Boolean(value.stackable)} onChange={(e) => update({ stackable: e.target.checked })} />
              可堆叠
            </label>
          </div>
          <div>
            <FieldLabel>拾取条件（全部满足才能拿起）</FieldLabel>
            <ConditionRows value={value.pickup_requires || []} onChange={(pickup_requires) => update({ pickup_requires })} world={world} />
          </div>
          <div>
            <FieldLabel>使用效果（留空则沿用内置行为：作为钥匙开门）</FieldLabel>
            <EffectRows value={value.use_effects || []} onChange={(use_effects) => update({ use_effects })} world={world} />
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <label>
              <FieldLabel>装备槽（留空 = 不可装备）</FieldLabel>
              <select className={inputClass} value={value.slot || ''} onChange={(e) => update({ slot: e.target.value })}>
                <option value="">不可装备</option>
                <option value="weapon">武器</option>
                <option value="armor">护甲</option>
                <option value="accessory">饰品</option>
              </select>
            </label>
            <label>
              <FieldLabel>攻击加成</FieldLabel>
              <input
                className={inputClass}
                type="number"
                value={(value.bonus || {}).attack || 0}
                onChange={(e) => update({ bonus: { ...(value.bonus || {}), attack: Number(e.target.value) } })}
              />
            </label>
            <label>
              <FieldLabel>防御加成</FieldLabel>
              <input
                className={inputClass}
                type="number"
                value={(value.bonus || {}).defense || 0}
                onChange={(e) => update({ bonus: { ...(value.bonus || {}), defense: Number(e.target.value) } })}
              />
            </label>
            <label>
              <FieldLabel>交易价值（供自定义买卖使用）</FieldLabel>
              <input
                className={inputClass}
                type="number"
                min="0"
                value={value.price || 0}
                onChange={(e) => update({ price: Number(e.target.value) })}
              />
            </label>
          </div>
          <label className="flex items-center gap-2 text-xs text-[#5c574f]">
            <input type="checkbox" checked={Boolean(value.consumable)} onChange={(e) => update({ consumable: e.target.checked })} />
            使用后消耗一个
          </label>
        </>
      )}

      {kind === 'door' && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label>
              <FieldLabel>门 ID</FieldLabel>
              <input className={inputClass} value={value.id} onChange={(e) => update({ id: e.target.value })} placeholder="warehouse_door" />
            </label>
            <label>
              <FieldLabel>名称</FieldLabel>
              <input className={inputClass} value={value.name} onChange={(e) => update({ name: e.target.value })} />
            </label>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <label>
              <FieldLabel>所在地点</FieldLabel>
              <select className={inputClass} value={value.location_id || ''} onChange={(e) => update({ location_id: e.target.value })}>
                <option value="">选择地点</option>
                {(world?.locations || []).map((location) => (
                  <option key={location.id} value={location.id}>
                    {location.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <FieldLabel>钥匙物品</FieldLabel>
              <select className={inputClass} value={value.key_item_id || ''} onChange={(e) => update({ key_item_id: e.target.value || null })}>
                <option value="">无需钥匙</option>
                {(world?.items || []).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-2 text-xs text-[#5c574f] mt-6">
              <input type="checkbox" checked={Boolean(value.locked)} onChange={(e) => update({ locked: e.target.checked })} />
              上锁
            </label>
            <label className="flex items-center gap-2 text-xs text-[#5c574f] mt-6">
              <input type="checkbox" checked={Boolean(value.consumes_key)} onChange={(e) => update({ consumes_key: e.target.checked })} />
              消耗钥匙
            </label>
          </div>
        </>
      )}

      {kind === 'entity' && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <label>
              <FieldLabel>实体 ID</FieldLabel>
              <input className={inputClass} value={value.id} onChange={(e) => update({ id: e.target.value })} placeholder="elder_mara" />
            </label>
            <label>
              <FieldLabel>名称</FieldLabel>
              <input className={inputClass} value={value.name} onChange={(e) => update({ name: e.target.value })} />
            </label>
            <label>
              <FieldLabel>类型</FieldLabel>
              <select className={inputClass} value={value.kind || 'npc'} onChange={(e) => update({ kind: e.target.value })}>
                {ENTITY_KINDS.map(([id, label]) => (
                  <option key={id} value={id}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label>
            <FieldLabel>描述</FieldLabel>
            <textarea className={inputClass + ' min-h-[70px]'} value={value.description || ''} onChange={(e) => update({ description: e.target.value })} />
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label>
              <FieldLabel>所在地点</FieldLabel>
              <select className={inputClass} value={value.location_id || ''} onChange={(e) => update({ location_id: e.target.value })}>
                <option value="">选择地点</option>
                {(world?.locations || []).map((location) => (
                  <option key={location.id} value={location.id}>
                    {location.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <FieldLabel>标签（逗号分隔）</FieldLabel>
              <input className={inputClass} value={(value.tags || []).join(', ')} onChange={(e) => update({ tags: splitList(e.target.value) })} />
            </label>
          </div>
          <label>
            <FieldLabel>阵营（自由文本，用于叙事与条件）</FieldLabel>
            <input
              className={inputClass}
              value={value.faction || ''}
              onChange={(e) => update({ faction: e.target.value })}
              placeholder="village_guard / bandits"
            />
          </label>
          <label>
            <FieldLabel>台词（每行一句；只进入叙事上下文，不改变状态）</FieldLabel>
            <textarea
              className={inputClass + ' min-h-[80px]'}
              value={(value.dialogue || []).join('\n')}
              onChange={(e) => update({ dialogue: e.target.value.split('\n').filter((line) => line.trim()) })}
            />
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label>
              <FieldLabel>商店商品（item id，逗号分隔；留空 = 非商人）</FieldLabel>
              <input
                className={inputClass}
                value={(value.shop_items || []).join(', ')}
                onChange={(e) => update({ shop_items: splitList(e.target.value) })}
                placeholder="potion, sword"
              />
            </label>
            <label>
              <FieldLabel>携带 / 容器物品（item id，逗号分隔；重复表示数量）</FieldLabel>
              <input
                className={inputClass}
                value={(value.items || []).join(', ')}
                onChange={(e) => update({ items: splitList(e.target.value) })}
                placeholder="iron_key, potion"
              />
            </label>
            <label className="flex items-center gap-2 text-xs text-[#5c574f] mt-6">
              <input type="checkbox" checked={Boolean(value.hostile)} onChange={(e) => update({ hostile: e.target.checked })} />
              敌对
            </label>
          </div>
        </>
      )}

      {kind === 'event' && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label>
              <FieldLabel>事件 ID</FieldLabel>
              <input className={inputClass} value={value.id} onChange={(e) => update({ id: e.target.value })} placeholder="keeper_alert" />
            </label>
            <label>
              <FieldLabel>名称</FieldLabel>
              <input className={inputClass} value={value.name} onChange={(e) => update({ name: e.target.value })} />
            </label>
          </div>
          <label>
            <FieldLabel>描述</FieldLabel>
            <textarea className={inputClass + ' min-h-[70px]'} value={value.description || ''} onChange={(e) => update({ description: e.target.value })} />
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
            <label>
              <FieldLabel>触发方式</FieldLabel>
              <select className={inputClass} value={value.trigger || 'action'} onChange={(e) => update({ trigger: e.target.value })}>
                {TRIGGERS.map(([id, label]) => (
                  <option key={id} value={id}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <FieldLabel>触发行动</FieldLabel>
              <input className={inputClass} value={value.trigger_action || ''} onChange={(e) => update({ trigger_action: e.target.value || null })} placeholder="take / open / move" />
            </label>
            <label>
              <FieldLabel>触发目标</FieldLabel>
              <input className={inputClass} value={value.trigger_target || ''} onChange={(e) => update({ trigger_target: e.target.value || null })} placeholder="iron_key" />
            </label>
            <label>
              <FieldLabel>优先级</FieldLabel>
              <input className={inputClass} type="number" value={value.priority === undefined ? 0 : value.priority} onChange={(e) => update({ priority: Number(e.target.value) })} />
            </label>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label>
              <FieldLabel>重复策略</FieldLabel>
              <select className={inputClass} value={value.repeat || 'once'} onChange={(e) => update({ repeat: e.target.value })}>
                {REPEATS.map(([id, label]) => (
                  <option key={id} value={id}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
            <label className="flex items-center gap-2 text-xs text-[#5c574f] mt-6">
              <input type="checkbox" checked={Boolean(value.enabled)} onChange={(e) => update({ enabled: e.target.checked })} />
              启用
            </label>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label>
              <FieldLabel>冷却回合（0 = 无冷却）</FieldLabel>
              <input
                className={inputClass}
                type="number"
                min="0"
                value={value.cooldown_turns || 0}
                onChange={(e) => update({ cooldown_turns: Number(e.target.value) })}
              />
            </label>
            <label>
              <FieldLabel>最多触发次数（留空 = 不限）</FieldLabel>
              <input
                className={inputClass}
                type="number"
                min="1"
                value={value.max_fires ?? ''}
                onChange={(e) => update({ max_fires: e.target.value === '' ? null : Number(e.target.value) })}
                placeholder="留空"
              />
            </label>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label>
              <FieldLabel>成功后续事件（逗号分隔，无视自身触发条件）</FieldLabel>
              <input
                className={inputClass}
                value={(value.followup_events || []).join(', ')}
                onChange={(e) => update({ followup_events: splitList(e.target.value) })}
                placeholder="next_beat, ambush"
              />
            </label>
            <label>
              <FieldLabel>失败后续事件（效果失败时运行，父事件不落地）</FieldLabel>
              <input
                className={inputClass}
                value={(value.failure_events || []).join(', ')}
                onChange={(e) => update({ failure_events: splitList(e.target.value) })}
                placeholder="recovery_beat"
              />
            </label>
          </div>
          <div>
            <FieldLabel>触发条件（全部满足）</FieldLabel>
            <ConditionRows value={value.conditions || []} onChange={(conditions) => update({ conditions })} world={world} />
          </div>
          <div>
            <FieldLabel>状态效果（由规则引擎校验后执行）</FieldLabel>
            <EffectRows value={value.effects || []} onChange={(effects) => update({ effects })} world={world} />
          </div>
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <FieldLabel>结果分支（从上到下，首个匹配的分支追加到基础效果）</FieldLabel>
              <button
                onClick={() => update({
                  branches: [
                    ...(value.branches || []),
                    { label: '', conditions: [], effects: [], followup_events: [] },
                  ],
                })}
                className="text-[10px] text-[#5c574f] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
              >
                + 添加分支
              </button>
            </div>
            {(value.branches || []).length === 0 && (
              <p className="text-xs text-[#8a857c]">没有分支时只执行基础效果。</p>
            )}
            {(value.branches || []).map((branch, index) => (
              <div key={index} className="rounded-xl border border-[#e4e0d8] p-3 flex flex-col gap-3 mb-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[10px] font-mono text-[#8a857c]">分支 {index + 1}</span>
                  <div className="flex-1" />
                  <button
                    onClick={() => update({
                      branches: (value.branches || []).filter((_, i) => i !== index),
                    })}
                    className={dangerButton}
                  >
                    移除
                  </button>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <label>
                    <FieldLabel>分支标签（调试显示）</FieldLabel>
                    <input
                      className={inputClass}
                      value={branch.label || ''}
                      onChange={(e) => updateBranch(index, { label: e.target.value })}
                      placeholder="calm / angry"
                    />
                  </label>
                  <label>
                    <FieldLabel>分支后续事件（逗号分隔）</FieldLabel>
                    <input
                      className={inputClass}
                      value={(branch.followup_events || []).join(', ')}
                      onChange={(e) => updateBranch(index, { followup_events: splitList(e.target.value) })}
                      placeholder="aftermath"
                    />
                  </label>
                </div>
                <div>
                  <FieldLabel>分支条件（全部满足；留空 = 兜底，必须放在最后）</FieldLabel>
                  <ConditionRows
                    value={branch.conditions || []}
                    onChange={(conditions) => updateBranch(index, { conditions })}
                    world={world}
                  />
                </div>
                <div>
                  <FieldLabel>分支效果（追加到基础效果）</FieldLabel>
                  <EffectRows
                    value={branch.effects || []}
                    onChange={(effects) => updateBranch(index, { effects })}
                    world={world}
                  />
                </div>
              </div>
            ))}
          </div>
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <FieldLabel>触发时提供的玩家选项（至少两个；留空表示无选择）</FieldLabel>
              <button
                onClick={() => update({
                  choices: [
                    ...(value.choices || []),
                    { id: '', label: '', effects: [] },
                  ],
                })}
                className="text-[10px] text-[#5c574f] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
              >
                + 添加选项
              </button>
            </div>
            {(value.choices || []).map((option, index) => (
              <div key={index} className="rounded-xl border border-[#e4e0d8] p-3 flex flex-col gap-3 mb-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[10px] font-mono text-[#8a857c]">选项 {index + 1}</span>
                  <div className="flex-1" />
                  <button
                    onClick={() => update({
                      choices: (value.choices || []).filter((_, i) => i !== index),
                    })}
                    className={dangerButton}
                  >
                    移除
                  </button>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <label>
                    <FieldLabel>选项 ID</FieldLabel>
                    <input
                      className={inputClass}
                      value={option.id || ''}
                      onChange={(e) => update({
                        choices: (value.choices || []).map((row, i) =>
                          i === index ? { ...row, id: e.target.value } : row
                        ),
                      })}
                      placeholder="accept"
                    />
                  </label>
                  <label>
                    <FieldLabel>选项文本</FieldLabel>
                    <input
                      className={inputClass}
                      value={option.label || ''}
                      onChange={(e) => update({
                        choices: (value.choices || []).map((row, i) =>
                          i === index ? { ...row, label: e.target.value } : row
                        ),
                      })}
                      placeholder="接受委托"
                    />
                  </label>
                </div>
                <div>
                  <FieldLabel>选项效果</FieldLabel>
                  <EffectRows
                    value={option.effects || []}
                    onChange={(effects) => update({
                      choices: (value.choices || []).map((row, i) =>
                        i === index ? { ...row, effects } : row
                      ),
                    })}
                    world={world}
                  />
                </div>
              </div>
            ))}
          </div>
        </>
      )}

      {kind === 'quest' && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label>
              <FieldLabel>任务 ID</FieldLabel>
              <input className={inputClass} value={value.id} onChange={(e) => update({ id: e.target.value })} placeholder="open_the_warehouse" />
            </label>
            <label>
              <FieldLabel>标题</FieldLabel>
              <input className={inputClass} value={value.title} onChange={(e) => update({ title: e.target.value })} />
            </label>
          </div>
          <label>
            <FieldLabel>描述</FieldLabel>
            <textarea className={inputClass + ' min-h-[70px]'} value={value.description || ''} onChange={(e) => update({ description: e.target.value })} />
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <label className="flex items-center gap-2 text-xs text-[#5c574f]">
              <input type="checkbox" checked={Boolean(value.enabled)} onChange={(e) => update({ enabled: e.target.checked })} />
              启用
            </label>
            <label className="flex items-center gap-2 text-xs text-[#5c574f]">
              <input type="checkbox" checked={value.auto_accept !== false} onChange={(e) => update({ auto_accept: e.target.checked })} />
              满足条件时自动接受
            </label>
          </div>
          <div>
            <FieldLabel>前置任务（全部完成后才会激活）</FieldLabel>
            <div className="flex flex-wrap gap-2">
              {(world?.quests || [])
                .filter((other) => other.id !== value.id)
                .map((other) => {
                  const picked = (value.prerequisites || []).includes(other.id)
                  return (
                    <button
                      key={other.id}
                      type="button"
                      onClick={() => {
                        const current = value.prerequisites || []
                        update({
                          prerequisites: picked ? current.filter((id) => id !== other.id) : [...current, other.id],
                        })
                      }}
                      className={
                        'text-[10px] font-mono rounded-full px-2 py-1 border transition ' +
                        (picked
                          ? 'border-white/40 text-[#1a1a1a] bg-[#efede8]'
                          : 'border-[#e4e0d8] text-[#8a857c] hover:text-[#3a3630]')
                      }
                    >
                      {other.title || other.id}
                    </button>
                  )
                })}
              {(world?.quests || []).filter((other) => other.id !== value.id).length === 0 && (
                <span className="text-[10px] text-[#8a857c]">（没有其他任务可选）</span>
              )}
            </div>
          </div>
          <div>
            <FieldLabel>接受条件（全部满足才会激活）</FieldLabel>
            <ConditionRows value={value.accept_requires || []} onChange={(accept_requires) => update({ accept_requires })} world={world} />
          </div>
          <div>
            <FieldLabel>失败条件（任一满足即失败）</FieldLabel>
            <ConditionRows value={value.fail_conditions || []} onChange={(fail_conditions) => update({ fail_conditions })} world={world} />
          </div>
          <div>
            <FieldLabel>任务目标</FieldLabel>
            <ObjectiveRows value={value.objectives || []} onChange={(objectives) => update({ objectives })} />
          </div>
          <div>
            <FieldLabel>完成奖励</FieldLabel>
            <EffectRows value={value.rewards || []} onChange={(rewards) => update({ rewards })} world={world} />
          </div>
        </>
      )}

      {kind === 'action' && (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <label>
              <FieldLabel>行动 ID</FieldLabel>
              <input className={inputClass} value={value.id} onChange={(e) => update({ id: e.target.value })} placeholder="pray" />
            </label>
            <label>
              <FieldLabel>显示名称</FieldLabel>
              <input className={inputClass} value={value.label || ''} onChange={(e) => update({ label: e.target.value })} placeholder="祈祷" />
            </label>
            <label>
              <FieldLabel>目标要求</FieldLabel>
              <select className={inputClass} value={value.target || 'none'} onChange={(e) => update({ target: e.target.value })}>
                <option value="none">不需要目标</option>
                <option value="optional">目标可选</option>
                <option value="required">必须指定目标</option>
              </select>
            </label>
          </div>
          <label>
            <FieldLabel>描述（规则通过后作为行动结果说明）</FieldLabel>
            <textarea className={inputClass + ' min-h-[70px]'} value={value.description || ''} onChange={(e) => update({ description: e.target.value })} />
          </label>
          <label>
            <FieldLabel>触发词（逗号分隔，不能与内置动词重复）</FieldLabel>
            <input
              className={inputClass}
              value={(value.verbs || []).join(', ')}
              onChange={(e) => update({ verbs: splitList(e.target.value) })}
              placeholder="祈祷, pray"
            />
          </label>
          <div>
            <FieldLabel>前置条件（全部满足才允许执行）</FieldLabel>
            <ConditionRows value={value.requires || []} onChange={(requires) => update({ requires })} world={world} />
          </div>
          <div>
            <FieldLabel>行动效果（通过校验后由规则引擎执行）</FieldLabel>
            <EffectRows value={value.effects || []} onChange={(effects) => update({ effects })} />
          </div>
        </>
      )}

      <div className="flex items-center gap-3">
        <button onClick={onSave} disabled={saving} className={primaryButton}>
          {saving ? '保存中…' : editor.isNew ? '创建' : '保存修改'}
        </button>
        <button onClick={onCancel} className={ghostButton}>
          取消
        </button>
        <span className="text-[10px] text-[#8a857c]">
          保存时服务端会做结构与引用校验，校验不通过不会写入。
        </span>
      </div>
    </div>
  )
}

const SAVERS = {
  location: saveWorldLocation,
  action: saveWorldCustomAction,
  item: saveWorldItem,
  door: saveWorldDoor,
  entity: saveWorldEntity,
  event: saveWorldEvent,
  quest: saveWorldQuest,
}

const DELETERS = {
  location: deleteWorldLocation,
  action: deleteWorldCustomAction,
  item: deleteWorldItem,
  door: deleteWorldDoor,
  entity: deleteWorldEntity,
  event: deleteWorldEvent,
  quest: deleteWorldQuest,
}

const EMPTY_FOR = {
  location: { id: '', name: '', description: '', tags: [], region: '', x: null, y: null, exits: [], door_ids: [], item_ids: [], npc_ids: [] },
  item: { id: '', name: '', description: '', tags: [], stackable: true, pickup_requires: [], use_effects: [], consumable: false, slot: '', bonus: {}, price: 0 },
  door: { id: '', name: '', location_id: '', locked: true, opened: false, key_item_id: null, consumes_key: false },
  entity: {
    id: '',
    name: '',
    description: '',
    tags: [],
    location_id: '',
    kind: 'npc',
    dialogue: [],
    hostile: false,
    attributes: {},
    items: [],
    shop_items: [],
    faction: '',
  },
  event: {
    id: '',
    name: '',
    description: '',
    enabled: true,
    trigger: 'action',
    trigger_action: null,
    trigger_target: null,
    conditions: [],
    effects: [],
    priority: 0,
    repeat: 'once',
    followup_events: [],
    failure_events: [],
    cooldown_turns: 0,
    max_fires: null,
    branches: [],
    choices: [],
  },
  quest: {
    id: '',
    title: '',
    description: '',
    enabled: true,
    objectives: [],
    rewards: [],
    prerequisites: [],
    accept_requires: [],
    fail_conditions: [],
    auto_accept: true,
  },
  action: {
    id: '',
    label: '',
    description: '',
    verbs: [],
    target: 'none',
    requires: [],
    effects: [],
  },
}

const KIND_LABELS = {
  location: '地点',
  action: '行动',
  item: '物品',
  door: '门',
  entity: '实体',
  event: '事件',
  quest: '任务',
}

const TAB_KIND = {
  items: 'item',
  doors: 'door',
  entities: 'entity',
  events: 'event',
  quests: 'quest',
  actions: 'action',
}

const EVOLUTION_STATUS = {
  pending: ['待定', 'warn'],
  committed: ['已采纳', 'good'],
  auto: ['自动采纳', 'good'],
  rejected: ['已驳回', 'bad'],
}

function EvolutionStudio({ worldId, campaignId, world, onCommitted }) {
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [rows, setRows] = useState([])
  const [report, setReport] = useState(null)

  const load = useCallback(async () => {
    if (!worldId) {
      setRows([])
      return
    }
    try {
      const list = await fetchEvolutionProposals(worldId, { limit: 100 })
      setRows(Array.isArray(list) ? list : [])
      setError('')
    } catch (err) {
      setError(err?.message || '读取提案失败')
    }
  }, [worldId])

  useEffect(() => {
    load()
  }, [load])

  const propose = async (commit) => {
    if (!draft.trim()) return
    setBusy(true)
    setError('')
    try {
      const payload = await proposeWorldEvolution(worldId, {
        statements: [{ text: draft.trim(), kind: '', confidence: 0.6 }],
        campaignId: campaignId || '',
        commit,
      })
      setReport(payload)
      if (commit && onCommitted) onCommitted()
      await load()
    } catch (err) {
      setError(err?.message || '提案失败')
    } finally {
      setBusy(false)
    }
  }

  const act = async (fn, id) => {
    setBusy(true)
    setError('')
    try {
      await fn(worldId, id)
      if (onCommitted) onCommitted()
      await load()
    } catch (err) {
      setError(err?.message || '操作失败')
    } finally {
      setBusy(false)
    }
  }

  const pendingCount = rows.filter((row) => row.status === 'pending').length

  return (
    <div className="flex flex-col gap-5">
      <SectionNote>
        世界演化把「玩家或模型声称的事实」变成可审核的提案。提案只有在世界文档校验通过、并且有人在这里采纳之后才会写入；
        传闻与个人猜测永远不进正史。判定全部来自确定性代码，模型只负责把一句话说成提案。
      </SectionNote>

      {!worldId && <p className="text-xs text-[#8a857c]">先选择一个世界。</p>}

      {worldId && (
        <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-bold text-[#1a1a1a]">提交一条声称</span>
            {pendingCount > 0 && <Badge tone="warn">{pendingCount} 条待定</Badge>}
            {world?.world_id && <Badge tone="muted">{world.world_id}</Badge>}
          </div>
          <textarea
            className={inputClass}
            rows={2}
            placeholder="例如：Old Chapel 仍然立在十字路口北侧。"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
          <div className="flex flex-wrap items-center gap-3">
            <button className={ghostButton} onClick={() => propose(false)} disabled={busy || !draft.trim()}>
              {busy ? '推演中…' : '只生成提案（不写世界）'}
            </button>
            <button className={primaryButton} onClick={() => propose(true)} disabled={busy || !draft.trim()}>
              提案并尝试自动采纳
            </button>
            <span className="text-[10px] text-[#8a857c]">自动采纳只接受高置信度且校验通过的正史类事实</span>
          </div>
          {error && <p className="text-xs text-red-300">{error}</p>}
        </div>
      )}

      {report && (
        <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-bold text-[#1a1a1a]">本次推演结果</span>
            <Badge tone="good">采纳 {(report.committed || []).length}</Badge>
            <Badge tone="warn">待定 {(report.pending || []).length}</Badge>
            <Badge tone="bad">驳回 {(report.rejected || []).length}</Badge>
            {report.degraded && <Badge tone="bad">模型降级</Badge>}
          </div>
          {(report.conflicts || []).length > 0 && (
            <ul className="text-[11px] text-amber-300/80 list-disc list-inside">
              {(report.conflicts || []).map((line, i) => <li key={`cf-${i}`}>{line}</li>)}
            </ul>
          )}
          {(report.warnings || []).length > 0 && (
            <ul className="text-[11px] text-[#5c574f] list-disc list-inside">
              {(report.warnings || []).map((line, i) => <li key={`rw-${i}`}>{line}</li>)}
            </ul>
          )}
          {report.error && <p className="text-xs text-red-300">{report.error}</p>}
        </div>
      )}

      {worldId && (
        <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
          <div className="flex items-center justify-between mb-3">
            <span className="text-sm font-bold text-[#1a1a1a]">提案记录</span>
            <button className={ghostButton} onClick={load} disabled={busy}>
              刷新
            </button>
          </div>
          {rows.length === 0 ? (
            <p className="text-xs text-[#8a857c]">还没有提案。这个世界的断言历史会出现在这里，包括被驳回的。</p>
          ) : (
            <div className="flex flex-col gap-2">
              {rows.map((row) => {
                const [label, tone] = EVOLUTION_STATUS[row.status] || [row.status, 'muted']
                return (
                  <div key={row.id} className="rounded-xl border border-[#e4e0d8] bg-[#fbfaf7] px-3 py-2 flex flex-col gap-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={tone}>{label}</Badge>
                      <span className="text-[10px] font-mono text-[#8a857c]">{row.kind}</span>
                      {row.canonical && <Badge tone="accent">正史</Badge>}
                      {row.personal && <Badge tone="muted">个人</Badge>}
                      <span className="text-[10px] font-mono text-[#a8a29a] ml-auto">
                        {(Number(row.confidence) || 0).toFixed(2)}
                      </span>
                    </div>
                    <div className="text-xs text-[#1a1a1a]/75">{row.statement}</div>
                    {row.error && <div className="text-[10px] text-rose-300/80">{row.error}</div>}
                    {(row.warnings || []).length > 0 && (
                      <ul className="text-[10px] text-amber-300/70 list-disc list-inside">
                        {row.warnings.map((line, i) => <li key={`w-${i}`}>{line}</li>)}
                      </ul>
                    )}
                    {row.status === 'pending' && (
                      <div className="flex flex-wrap items-center gap-2 mt-1">
                        <button
                          className={primaryButton}
                          onClick={() => act(approveEvolutionProposal, row.id)}
                          disabled={busy}
                        >
                          采纳
                        </button>
                        <button
                          className={ghostButton}
                          onClick={() => act((w, id) => rejectEvolutionProposal(w, id, '作者驳回'), row.id)}
                          disabled={busy}
                        >
                          驳回
                        </button>
                        <span className="text-[10px] text-[#8a857c]">采纳前会重新校验整份世界文档</span>
                      </div>
                    )}
                  </div>
                )
              })}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default function WorldStudio({ open, onClose, scenarioId, campaignId }) {
  // 后端的世界定义里，locations/items/entities 都可能是 null（旧存档或部分写入），
  // 直接 .map 会抛 "Cannot read properties of null"，整页被 ErrorBoundary 接住。
  const [worlds, setWorlds] = useState([])
  const [worldId, setWorldId] = useState('')
  const [world, setWorld] = useState(null)
  const [mapData, setMapData] = useState(null)
  const [tab, setTab] = useState('map')
  const [errors, setErrors] = useState([])
  const [notice, setNotice] = useState('')
  const [editor, setEditor] = useState(null)
  const [saving, setSaving] = useState(false)
  const [sim, setSim] = useState(null)
  const [debug, setDebug] = useState({ progress: null, story: null, executions: [], diagnostics: null, state: null, snapshots: [] })
  const [diff, setDiff] = useState(null)
  const [busyVersion, setBusyVersion] = useState(null)
  const [debugBusy, setDebugBusy] = useState(false)
  const [debugNonce, setDebugNonce] = useState(0)
  const [binding, setBinding] = useState(false)
  const [archiveBusy, setArchiveBusy] = useState(false)
  const [archiveMessage, setArchiveMessage] = useState('')
  const [templateKey, setTemplateKey] = useState('demo')
  const [aiWorldPrompt, setAiWorldPrompt] = useState('')
  const [aiWorldBusy, setAiWorldBusy] = useState(false)
  const [aiWorldSearch, setAiWorldSearch] = useState(true)
  const [aiWorldResult, setAiWorldResult] = useState(null)
  const [builtinActions, setBuiltinActions] = useState([])
  const [works, setWorks] = useState([])
  const [worksBusy, setWorksBusy] = useState(false)
  const [selectedWork, setSelectedWork] = useState('')
  const [selectedCharacter, setSelectedCharacter] = useState('')
  const [authorPrompt, setAuthorPrompt] = useState('')
  const [authorBusy, setAuthorBusy] = useState(false)
  const [authorDryRun, setAuthorDryRun] = useState(true)
  const [authorSearch, setAuthorSearch] = useState(true)
  const [authorResult, setAuthorResult] = useState(null)
  const [memoryTarget, setMemoryTarget] = useState('')
  const [memoryBusy, setMemoryBusy] = useState(false)
  const [memoryDryRun, setMemoryDryRun] = useState(true)
  const [memoryResult, setMemoryResult] = useState(null)
  const [plan, setPlan] = useState(null)
  const [planBusy, setPlanBusy] = useState(false)
  const [planError, setPlanError] = useState('')
  const [explain, setExplain] = useState(null)
  const [chatLog, setChatLog] = useState([])
  const [chatDraft, setChatDraft] = useState('')
  const [chatProposal, setChatProposal] = useState(null)
  const [chatBusy, setChatBusy] = useState(false)
  const [chatError, setChatError] = useState('')

  const report = useCallback((err) => {
    if (Array.isArray(err && err.detail)) setErrors(err.detail)
    else if (typeof (err && err.detail) === 'string') setErrors([err.detail])
    else setErrors([(err && err.message) || '操作失败'])
    setNotice('')
  }, [])

  const loadWorld = useCallback(async (id) => {
    if (!id) {
      setWorld(null)
      setMapData(null)
      return
    }
    const [definition, map] = await Promise.all([fetchWorld(id), fetchWorldMap(id)])
    setWorld(definition)
    setMapData(map)
  }, [])

  const fetchActionCatalogue = useCallback(async () => {
    try {
      setBuiltinActions((await fetchActionTypes()) || [])
    } catch {
      // The catalogue is a convenience reference; failing to load it must not
      // block editing the world itself.
      setBuiltinActions([])
    }
  }, [])

  useEffect(() => {
    if (!open || tab !== 'actions' || builtinActions.length > 0) return undefined
    fetchActionCatalogue()
    return undefined
  }, [open, tab, builtinActions.length, fetchActionCatalogue])

  useEffect(() => {
    if (!open || tab !== 'works' || works.length > 0) return undefined
    let cancelled = false
    ;(async () => {
      try {
        const list = await fetchWorks()
        if (cancelled) return
        setWorks(list || [])
        if (!selectedWork && list && list[0]) setSelectedWork(list[0].title)
      } catch (err) {
        if (!cancelled) report(err)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [open, tab, works.length, selectedWork, report])

  useEffect(() => {
    if (!open) return undefined
    let cancelled = false
    setErrors([])
    setNotice('')
    setEditor(null)
    setSim(null)
    setTab('map')
    ;(async () => {
      try {
        const list = await fetchWorlds(scenarioId || undefined)
        if (cancelled) return
        setWorlds(list || [])
        if (list && list.length > 0) {
          const chosen = list.find((item) => item.scenario_id === scenarioId) || list[0]
          setWorldId(chosen.world_id)
          await loadWorld(chosen.world_id)
        } else {
          setWorldId('')
          setWorld(null)
          setMapData(null)
        }
      } catch (err) {
        if (!cancelled) report(err)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [open, scenarioId, loadWorld, report])

  // A world can be played without the current session: any campaign bound to
  // it is a valid playthrough to preview. The active campaign wins.
  const [campaigns, setCampaigns] = useState([])
  const [playCampaignId, setPlayCampaignId] = useState('')

  useEffect(() => {
    if (!open || !scenarioId) return undefined
    let cancelled = false
    fetchCampaigns(scenarioId)
      .then((list) => {
        if (!cancelled) setCampaigns(list || [])
      })
      .catch(() => {
        if (!cancelled) setCampaigns([])
      })
    return () => {
      cancelled = true
    }
  }, [open, scenarioId])

  const playthroughs = []
  for (const campaign of campaigns) {
    const id = campaign.id || campaign.campaign_id
    if (id) playthroughs.push({ id, label: campaign.player_name || id })
  }
  if (campaignId && !playthroughs.some((item) => item.id === campaignId)) {
    playthroughs.unshift({ id: campaignId, label: '当前冒险' })
  }
  const previewCampaignId = playCampaignId || campaignId || (playthroughs[0] ? playthroughs[0].id : '')

  useEffect(() => {
    if (!open || tab !== 'debug' || !campaignId) return undefined
    let cancelled = false
    ;(async () => {
      setDebugBusy(true)
      try {
        const [progress, story, executions, diagnostics, state, snapshots] = await Promise.all([
          fetchQuestProgress(campaignId).catch(() => null),
          fetchCampaignStory(campaignId).catch(() => null),
          fetchEventExecutions(campaignId, { limit: 50 }).catch(() => []),
          fetchCampaignDiagnostics(campaignId).catch(() => null),
          fetchCampaignEngineState(campaignId).catch(() => null),
          fetchCampaignSnapshots(campaignId, 30).catch(() => []),
        ])
        if (!cancelled)
          setDebug({ progress, story, executions: executions || [], diagnostics, state, snapshots: snapshots || [] })
      } finally {
        if (!cancelled) setDebugBusy(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [open, tab, campaignId, debugNonce])

  /**
   * Manual progress is an authoring/debug action, not a player action: it goes
   * through the same commit path as an action (validated effect, new state
   * version, domain event) so the campaign's history stays coherent. The
   * backend refuses it outside the debug/dev environment.
   */
  const loadPlan = async () => {
    if (!worldId) return
    setPlanBusy(true)
    setPlanError('')
    setExplain(null)
    try {
      const data = await planRoom(worldId, campaignId || '')
      setPlan(data)
    } catch (err) {
      setPlanError(err.message || '规划失败')
      setPlan(null)
    } finally {
      setPlanBusy(false)
    }
  }

  const explainRow = async (action, target) => {
    if (!worldId) return
    setPlanError('')
    try {
      const data = await explainAction(worldId, action, target, campaignId || '')
      setExplain(data)
    } catch (err) {
      setPlanError(err.message || '解释失败')
    }
  }

  const sendChat = async () => {
    const message = chatDraft.trim()
    if (!message || !worldId) return
    setChatBusy(true)
    setChatError('')
    const history = chatLog.map((turn) => ({ role: turn.role, text: turn.text }))
    try {
      const data = await proposeWorldEdits(worldId, message, { history })
      setChatLog((log) => [
        ...log,
        { role: 'user', text: message },
        { role: 'assistant', text: data.reply || '（没有说明）', warnings: data.warnings || [] },
      ])
      setChatDraft('')
      setChatProposal(data)
    } catch (err) {
      setChatError(err.message || '生成失败')
    } finally {
      setChatBusy(false)
    }
  }

  const commitChatProposal = async () => {
    if (!chatProposal || !worldId) return
    setChatBusy(true)
    setChatError('')
    try {
      const result = await commitWorldEdits(worldId, chatProposal)
      if (result.world_saved) {
        setChatLog((log) => [...log, { role: 'assistant', text: '已写入世界：' + chatProposal.ops.map((op) => op.summary).join('、') }])
        await selectWorld(worldId)
      } else {
        setChatLog((log) => [...log, { role: 'assistant', text: '没有写入：' + (result.warnings || []).join('、') }])
      }
      setChatProposal(null)
    } catch (err) {
      setChatError(err.message || '保存失败')
    } finally {
      setChatBusy(false)
    }
  }

  const progressObjective = async (questId, objectiveId) => {
    if (!campaignId) return
    setNotice('')
    setErrors([])
    try {
      await progressQuestObjective(campaignId, questId, objectiveId, 1)
      const progress = await fetchQuestProgress(campaignId).catch(() => null)
      setDebug((prev) => ({ ...prev, progress }))
      setDebugNonce((value) => value + 1)
    } catch (err) {
      report(err)
    }
  }

  const selectWorld = async (id) => {
    setPlayCampaignId('')
    setErrors([])
    setNotice('')
    setEditor(null)
    setSim(null)
    setWorldId(id)
    try {
      await loadWorld(id)
    } catch (err) {
      report(err)
    }
  }

  const generateAiWorld = async (searchQuery = '') => {
    if (!aiWorldPrompt.trim() || aiWorldBusy) return
    setAiWorldBusy(true)
    setErrors([])
    setNotice('')
    setAiWorldResult(null)
    try {
      const result = await generateWorldFromPrompt({
        scenarioId: scenarioId || '',
        prompt: aiWorldPrompt,
        search: aiWorldSearch,
        searchQuery,
      })
      setAiWorldResult(result)
      const list = await fetchWorlds(scenarioId || undefined)
      setWorlds(list || [])
      setWorldId(result.world_id)
      await loadWorld(result.world_id)
      setAiWorldPrompt('')
      setNotice(`已生成世界：${result.name}（${result.counts?.locations ?? 0} 地点）`)
    } catch (err) {
      report(err)
    } finally {
      setAiWorldBusy(false)
    }
  }

  const loadWorks = async () => {
    setWorksBusy(true)
    setErrors([])
    try {
      const list = await fetchWorks()
      setWorks(list || [])
      if (!selectedWork || !(list || []).some((item) => item.title === selectedWork)) {
        setSelectedWork((list && list[0] && list[0].title) || '')
      }
    } catch (err) {
      report(err)
    } finally {
      setWorksBusy(false)
    }
  }

  const currentWork = (works || []).find((item) => item.title === selectedWork) || null

  const enterCurrentWork = async () => {
    if (!currentWork || worksBusy) return
    const character = currentWork.characters.find((item) => item.name === selectedCharacter) || currentWork.characters[0]
    if (!character) return
    setWorksBusy(true)
    setErrors([])
    setNotice('')
    try {
      const result = await enterWork({
        workTitle: currentWork.title,
        characterName: character.name,
        scenarioId: scenarioId || '',
        campaignId: campaignId || '',
      })
      const list = await fetchWorlds(scenarioId || undefined)
      setWorlds(list || [])
      setWorldId(result.world_id)
      await loadWorld(result.world_id)
      const pickNote = result.character_pick ? `，角色已记录为 ${result.character_pick.name}` : ''
      setNotice(`已穿越到《${result.work.title}》：${result.world_name}（${result.locations} 地点）${pickNote}`)
    } catch (err) {
      report(err)
    } finally {
      setWorksBusy(false)
    }
  }

  const authorCurrentScenario = async (searchQuery = '') => {
    if (!authorPrompt.trim() || authorBusy) return
    setAuthorBusy(true)
    setErrors([])
    setNotice('')
    setAuthorResult(null)
    try {
      const result = await authorScenario({
        prompt: authorPrompt,
        scenarioId: scenarioId || '',
        save: !authorDryRun,
        search: authorSearch,
        searchQuery,
      })
      setAuthorResult(result)
      if (result.status === 'saved') {
        const list = await fetchWorlds(scenarioId || undefined)
        setWorlds(list || [])
        setNotice(`剧本已保存：${result.scenario_title}`)
      }
    } catch (err) {
      report(err)
    } finally {
      setAuthorBusy(false)
    }
  }

  const extractMemories = async () => {
    if (!scenarioId || !memoryTarget || memoryBusy) return
    setMemoryBusy(true)
    setErrors([])
    setNotice("")
    setMemoryResult(null)
    try {
      const result = await extractKnowledge(scenarioId, {
        campaignId: memoryTarget,
        apply: !memoryDryRun,
      })
      setMemoryResult(result)
      if (result.applied) setNotice("已写入 " + (result.created_ids || []).length + " 条知识")
    } catch (err) {
      report(err)
    } finally {
      setMemoryBusy(false)
    }
  }

  const createTemplateWorld = async () => {
    setErrors([])
    setNotice('')
    const stem = (scenarioId || 'world').replace(/[^a-zA-Z0-9]/g, '').slice(0, 12) || 'world'
    const suffix = templateKey === 'demo' ? '' : '_' + templateKey.replace(/[^a-z0-9]/g, '')
    let id = 'world_' + stem + suffix
    if (worlds.some((item) => item.world_id === id)) {
      id = id + '_' + Date.now().toString(36).slice(-4)
    }
    const template = WORLD_TEMPLATES.find((item) => item.key === templateKey)
    const definition = template
      ? template.build(scenarioId || '', id)
      : demoWorldTemplate(scenarioId || '', id)
    try {
      await createWorld(definition)
      const list = await fetchWorlds(scenarioId || undefined)
      setWorlds(list || [])
      setWorldId(id)
      await loadWorld(id)
      setNotice('已创建世界：' + definition.name)
    } catch (err) {
      report(err)
    }
  }

  const saveLocationPosition = async (locationId, position) => {
    if (!worldId || !world) return
    const source = (world.locations || []).find((item) => item.id === locationId)
    if (!source) return
    // Only an actual move is worth a write: dragging a node a few pixels must not
    // churn the world document or the notice line.
    if (source.x === position.x && source.y === position.y) return
    setErrors([])
    setNotice('')
    try {
      const updated = await saveWorldLocation(worldId, locationId, { ...source, ...position })
      setWorld(updated)
      setMapData(await fetchWorldMap(worldId))
      setNotice(`已写入坐标：${locationId} (${position.x}, ${position.y})`)
    } catch (err) {
      report(err)
    }
  }

  const removeExit = async (sourceId, targetId) => {
    if (!worldId || !world) return
    const source = (world.locations || []).find((item) => item.id === sourceId)
    if (!source) return
    const exits = (source.exits || []).filter((exit) => exit.target_id !== targetId)
    setErrors([])
    setNotice('')
    try {
      const updated = await saveWorldLocation(worldId, sourceId, { ...source, exits })
      setWorld(updated)
      setMapData(await fetchWorldMap(worldId))
      setNotice('已删除出口 ' + sourceId + ' → ' + targetId)
    } catch (err) {
      report(err)
    }
  }

  const openEditor = (kind, value) => {
    setErrors([])
    setNotice('')
    setEditor({
      kind,
      value: value ? JSON.parse(JSON.stringify(value)) : { ...EMPTY_FOR[kind] },
      isNew: !value,
    })
  }

  const editLocationById = (locationId) => {
    const location = ((world && world.locations) || []).find((item) => item.id === locationId)
    if (location) openEditor('location', location)
  }

  const save = async () => {
    if (!editor || !worldId) return
    const { kind, value } = editor
    if (!value.id) {
      setErrors(['ID 不能为空'])
      return
    }
    setSaving(true)
    setErrors([])
    setNotice('')
    try {
      const updated = await SAVERS[kind](worldId, value.id, value)
      setWorld(updated)
      setEditor(null)
      setNotice('已保存 ' + (value.name || value.title || value.label || value.id))
      setMapData(await fetchWorldMap(worldId))
      setWorlds((prev) =>
        prev.map((item) =>
          item.world_id === updated.world_id
            ? { ...item, name: updated.name, scenario_id: updated.scenario_id }
            : item
        )
      )
    } catch (err) {
      report(err)
    } finally {
      setSaving(false)
    }
  }

  const remove = async (kind, value) => {
    if (!worldId) return
    const label = value.name || value.title || value.label || value.id
    if (!window.confirm('删除「' + label + '」？引用它的出口与列表项也会被清理。')) return
    setErrors([])
    setNotice('')
    try {
      const updated = await DELETERS[kind](worldId, value.id)
      setWorld(updated)
      setEditor(null)
      setNotice('已删除「' + label + '」')
      setMapData(await fetchWorldMap(worldId))
    } catch (err) {
      report(err)
    }
  }

  const runValidate = async (eventId) => {
    setErrors([])
    setNotice('')
    try {
      const result = await validateWorldEvent(worldId, eventId)
      if (result.valid) setNotice('事件「' + eventId + '」校验通过')
      else setErrors(result.errors || [])
    } catch (err) {
      report(err)
    }
  }

  const runSimulate = async (eventId) => {
    setErrors([])
    setNotice('')
    try {
      const result = await simulateWorldEvent(worldId, eventId, campaignId || undefined)
      setSim({ eventId, result })
      setNotice('事件「' + eventId + '」模拟完成；模拟不会写入真实状态')
    } catch (err) {
      report(err)
    }
  }

  const compareWithPrevious = async (version) => {
    if (!campaignId) return
    setErrors([])
    setBusyVersion(version)
    try {
      const result = await fetchCampaignStateDiff(campaignId, version - 1, version)
      setDiff({ from: version - 1, to: version, changed: result.changed || {} })
    } catch (err) {
      report(err)
      setDiff(null)
    } finally {
      setBusyVersion(null)
    }
  }

  const rollbackTo = async (version) => {
    if (!campaignId) return
    if (!window.confirm('把当前冒险回滚到版本 ' + version + '？回滚会生成一个新的版本，历史记录不会删除。')) return
    setErrors([])
    setBusyVersion(version)
    try {
      const result = await rollbackCampaign(campaignId, version, 'via world studio debug')
      setNotice('已回滚到版本 ' + version + '，当前版本 ' + (result.state?.version ?? result.restored_version ?? ''))
      setDebugNonce((n) => n + 1)
    } catch (err) {
      report(err)
    } finally {
      setBusyVersion(null)
    }
  }

  const inspectAction = async (requestId) => {
    if (!requestId) return
    setErrors([])
    try {
      const result = await fetchActionDetail(requestId)
      setDiff({ action: requestId, detail: result })
    } catch (err) {
      report(err)
      setDiff(null)
    }
  }

  const bindWorld = async () => {
    if (!campaignId || !worldId) return
    setErrors([])
    setNotice('')
    setBinding(true)
    try {
      await bindCampaignWorld(campaignId, worldId)
      setNotice('已把世界「' + (world?.name || worldId) + '」绑定到当前冒险')
      setDebugNonce((n) => n + 1)
    } catch (err) {
      report(err)
    } finally {
      setBinding(false)
    }
  }

  if (!open) return null

  const activeKind = TAB_KIND[tab] || null

  const renderList = (kind, items) => (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SectionNote>
          {kind === 'item' &&
            '物品在这里定义名称、拾取条件与使用效果；数量与持有关系属于权威状态，由规则引擎改变。'}
          {kind === 'door' && '门是独立配置：上锁、钥匙和是否消耗钥匙都在这里决定，开门仍要经过规则判定。'}
          {kind === 'entity' && '实体只保存固定配置；它当前在哪个地点、携带什么属于运行时状态。'}
          {kind === 'event' && '事件由条件与效果组成，保存时服务端会做结构校验，执行前再校验一次；未知条件或效果会安全失败。'}
          {kind === 'quest' &&
            '任务的目标、前置、接受与失败条件都是配置；进度由规则与事件驱动，模型只负责描述任务，不负责判定完成。'}
          {kind === 'action' &&
            '自定义行动只是配置：条件与效果都由规则引擎判定，绝不执行任意代码。条件不满足时会安全拒绝。'}
        </SectionNote>
        <button onClick={() => openEditor(kind, null)} className={primaryButton}>
          新建{KIND_LABELS[kind]}
        </button>
      </div>

      {editor && editor.kind === kind && (
        <ResourceForm
          editor={editor}
          world={world}
          onChange={setEditor}
          onSave={save}
          onCancel={() => setEditor(null)}
          saving={saving}
        />
      )}

      {kind === 'action' && builtinActions.length > 0 && (
        <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
          <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c] mb-2">
            内置行动（由引擎提供，无需配置）
          </div>
          <div className="flex flex-wrap gap-2">
            {builtinActions.map((spec) => (
              <span key={spec.name} className="text-[10px] font-mono text-[#8a857c] border border-[#e4e0d8] rounded-full px-2 py-0.5">
                {spec.label} · {spec.name} · 目标 {spec.target}
              </span>
            ))}
          </div>
        </div>
      )}

      {items.length === 0 && <EmptyHint>还没有配置{KIND_LABELS[kind]}。</EmptyHint>}

      {items.map((item) => (
        <div
          key={item.id}
          className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-wrap items-start gap-3"
        >
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-bold text-[#1a1a1a]">
                {item.name || item.title || item.label || item.id}
              </span>
              <Badge>{item.id}</Badge>
              {item.enabled === false && <Badge tone="warn">已停用</Badge>}
              {kind === 'door' && item.locked && <Badge tone="warn">上锁</Badge>}
              {kind === 'quest' && <Badge>{(item.objectives || []).length} 个目标</Badge>}
              {kind === 'event' && <Badge>{item.repeat === 'once' ? '只执行一次' : '可重复'}</Badge>}
            </div>
            <p className="text-xs text-[#8a857c] mt-2 leading-relaxed">{item.description || '（无描述）'}</p>
            {kind === 'action' && (
              <div className="text-[10px] font-mono text-[#8a857c] mt-2">
                触发词 {(item.verbs || []).join(' / ') || '（无）'} · 目标 {item.target} · 条件{' '}
                {(item.requires || []).length} · 效果 {(item.effects || []).length}
              </div>
            )}
            {kind === 'item' && (
              <div className="text-[10px] font-mono text-[#8a857c] mt-2">
                拾取条件 {(item.pickup_requires || []).length} · 使用效果 {(item.use_effects || []).length}
                {item.consumable ? ' · 使用后消耗' : ''}
              </div>
            )}
            {kind === 'entity' && (
              <div className="text-[10px] font-mono text-[#8a857c] mt-2">
                地点 {item.location_id || '—'} · {item.kind}
                {(item.items || []).length > 0 && ` · 携带 ${item.items.length} 件物品`}
                {(item.shop_items || []).length > 0 && ` · 商店 ${item.shop_items.length} 件`}
                {item.faction ? ` · 阵营 ${item.faction}` : ''}
                {item.hostile ? ' · 敌对' : ''}
              </div>
            )}
            {kind === 'quest' && (
              <div className="text-[10px] font-mono text-[#8a857c] mt-2">
                前置 {(item.prerequisites || []).length} · 接受条件 {(item.accept_requires || []).length} ·
                失败条件 {(item.fail_conditions || []).length} · 奖励 {(item.rewards || []).length}
                {item.auto_accept === false ? ' · 需手动接受' : ''}
              </div>
            )}
            {kind === 'event' && (
              <div className="text-[10px] font-mono text-[#8a857c] mt-2">
                触发 {item.trigger} / {item.trigger_action || '*'} / {item.trigger_target || '*'} · 条件{' '}
                {(item.conditions || []).length} · 效果 {(item.effects || []).length} · 优先级 {item.priority}
                {(item.followup_events || []).length > 0 && ' · 成功→' + item.followup_events.join(', ')}
                {(item.failure_events || []).length > 0 && ' · 失败→' + item.failure_events.join(', ')}
                {item.cooldown_turns ? ` · 冷却 ${item.cooldown_turns} 回合` : ''}
                {item.max_fires ? ` · 至多 ${item.max_fires} 次` : ''}
                {(item.branches || []).length > 0 ? ` · ${item.branches.length} 个结果分支` : ''}
              </div>
            )}
          </div>
          <div className="flex items-center gap-3">
            {kind === 'event' && (
              <>
                <button
                  onClick={() => runValidate(item.id)}
                  className="text-[10px] text-[#5c574f] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
                >
                  校验
                </button>
                <button
                  onClick={() => runSimulate(item.id)}
                  className="text-[10px] text-[#5c574f] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
                >
                  模拟
                </button>
              </>
            )}
            <button
              onClick={() => openEditor(kind, item)}
              className="text-[10px] text-[#5c574f] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
            >
              编辑
            </button>
            <button onClick={() => remove(kind, item)} className={dangerButton}>
              删除
            </button>
          </div>
        </div>
      ))}
    </div>
  )

  const catalog = {
    item: (world && world.items) || [],
    door: (world && world.doors) || [],
    entity: (world && world.entities) || [],
    event: (world && world.events) || [],
    quest: (world && world.quests) || [],
    action: (world && world.custom_actions) || [],
  }

  return (
    <div className="fixed inset-0 z-50 bg-[#f6f5f1]/80 flex items-start justify-center overflow-y-auto p-4 sm:p-8">
      <div className="w-full max-w-5xl bg-[#f6f5f1] border border-[#e4e0d8] rounded-[2rem] shadow-2xl">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 p-6 border-b border-[#e4e0d8]">
          <div className="flex items-start gap-4">
            <img
              src="/self-reference-mark.png"
              alt=""
              aria-hidden="true"
              width="44"
              height="44"
              className="mt-1 opacity-70 shrink-0"
              draggable="false"
            />
            <div>
              <div className="text-[10px] font-mono uppercase tracking-[0.3em] text-[#8a857c] mb-2">
                世界 · 实体 · 事件 · 任务
              </div>
              <h2 className="text-2xl font-bold text-[#1a1a1a]">{(world && world.name) || '世界工坊'}</h2>
              <p className="text-xs text-[#8a857c] mt-2">
                这里配置的世界是规则的事实来源；叙事只能描述已经提交的状态变化。
              </p>
            </div>
          </div>
          <button onClick={onClose} className={ghostButton + ' self-start'}>
            关闭
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3 px-6 pt-5">
          <select
            className={tinyInput + ' max-w-[16rem]'}
            value={worldId}
            onChange={(e) => selectWorld(e.target.value)}
          >
            {worlds.length === 0 && <option value="">还没有世界</option>}
            {worlds.map((item) => (
              <option key={item.world_id} value={item.world_id}>
                {item.name}（{item.world_id}）
              </option>
            ))}
          </select>
          <select
            className={inputClass + ' max-w-[15rem]'}
            value={templateKey}
            onChange={(e) => setTemplateKey(e.target.value)}
            aria-label="世界模板"
          >
            <option value="demo">村庄与上锁的仓库</option>
            {WORLD_TEMPLATES.map((template) => (
              <option key={template.key} value={template.key}>{template.name}</option>
            ))}
          </select>
          <button onClick={createTemplateWorld} className={ghostButton}>
            从模板创建工作世界
          </button>
          <div className="flex-1" />
          <button
            onClick={async () => {
              setErrors([])
              try {
                setWorlds((await fetchWorlds(scenarioId || undefined)) || [])
                if (worldId) await loadWorld(worldId)
                setNotice('已刷新')
              } catch (err) {
                report(err)
              }
            }}
            className="text-[10px] text-[#8a857c] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
          >
            刷新
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-3 px-6 pt-4">
          {TABS.map(([id, label]) => (
            <TabButton key={id} active={tab === id} onClick={() => setTab(id)}>
              {label}
            </TabButton>
          ))}
        </div>

        {(notice || errors.length > 0) && (
          <div className="px-6 pt-4">
            {notice && (
              <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 text-emerald-300 text-xs px-4 py-2">
                {notice}
              </div>
            )}
            {errors.length > 0 && (
              <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 text-rose-300 text-xs px-4 py-3 mt-2">
                <div className="font-bold mb-1">配置未通过校验</div>
                <ul className="list-disc pl-5 space-y-1">
                  {errors.map((item, index) => (
                    <li key={index}>{typeof item === 'string' ? item : JSON.stringify(item)}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        <div className="p-6">
          {!world && (
            <div className="flex flex-col items-start gap-4">
              <EmptyHint>
                这个剧本还没有绑定世界。可以从模板创建一个最小可玩世界（村庄、森林、上锁的仓库和一把钥匙），再改成你自己的设定。
              </EmptyHint>
              <div className="flex flex-wrap items-center gap-3">
                <select
                  className={inputClass + ' max-w-[15rem]'}
                  value={templateKey}
                  onChange={(e) => setTemplateKey(e.target.value)}
                  aria-label="世界模板"
                >
                  <option value="demo">村庄与上锁的仓库</option>
                  {WORLD_TEMPLATES.map((template) => (
                    <option key={template.key} value={template.key}>{template.name}</option>
                  ))}
                </select>
                <button onClick={createTemplateWorld} className={primaryButton}>
                  从模板创建工作世界
                </button>
              </div>
              <div className="rounded-2xl border border-cyan-400/20 bg-cyan-400/[0.04] p-4 flex flex-col gap-3 w-full max-w-2xl">
                <span className="text-sm font-bold text-cyan-100">或者用 AI 生成一个世界</span>
                <textarea
                  className={inputClass + ' min-h-[70px]'}
                  value={aiWorldPrompt}
                  onChange={(e) => setAiWorldPrompt(e.target.value)}
                  placeholder="描述地点、人物、冲突与目标，越具体越好。"
                />
                <div className="flex flex-wrap items-center gap-3">
                  <button
                    onClick={() => generateAiWorld()}
                    disabled={aiWorldBusy || !aiWorldPrompt.trim()}
                    className="px-4 py-2 rounded-xl bg-[#0e7c8c] text-white text-xs font-bold hover:bg-[#0b6b79] disabled:opacity-40"
                  >
                    {aiWorldBusy ? '生成中…' : 'AI 生成并保存世界'}
                  </button>
                  <label className="flex items-center gap-2 text-[11px] text-[#5c574f]">
                    <input
                      type="checkbox"
                      checked={aiWorldSearch}
                      onChange={(e) => setAiWorldSearch(e.target.checked)}
                    />
                    联网检索
                  </label>
                </div>
                <GenerationFeedback
                  result={aiWorldResult}
                  onRetry={(query) => generateAiWorld(query)}
                  busy={aiWorldBusy}
                  tone="dark"
                  testId="ai-world-feedback"
                />
              </div>
            </div>
          )}

          {world && tab === 'map' && (
            <div className="flex flex-col gap-4">
              <div className="rounded-2xl border border-cyan-400/20 bg-cyan-400/[0.04] p-4 flex flex-col gap-3">
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-sm font-bold text-cyan-100">AI 生成完整世界</span>
                  <span className="text-[10px] text-[#1a1a1a]/35">生成后直接保存为新世界，可继续在地图上编辑</span>
                </div>
                <textarea
                  className={inputClass + ' min-h-[72px]'}
                  value={aiWorldPrompt}
                  onChange={(e) => setAiWorldPrompt(e.target.value)}
                  placeholder="例如：一座被潮汐封锁的渔村，中央灯塔、地下盐窖和一位隐瞒海难的船主。"
                />
                <div className="flex flex-wrap items-center gap-3">
                  <button
                    onClick={() => generateAiWorld()}
                    disabled={aiWorldBusy || !aiWorldPrompt.trim()}
                    className="px-4 py-2 rounded-xl bg-[#0e7c8c] text-white text-xs font-bold hover:bg-[#0b6b79] disabled:opacity-40"
                  >
                    {aiWorldBusy ? '生成中…' : 'AI 生成并保存世界'}
                  </button>
                  <label className="flex items-center gap-2 text-[11px] text-[#5c574f]">
                    <input
                      type="checkbox"
                      checked={aiWorldSearch}
                      onChange={(e) => setAiWorldSearch(e.target.checked)}
                    />
                    联网检索
                  </label>
                </div>
                <GenerationFeedback
                  result={aiWorldResult}
                  onRetry={(query) => generateAiWorld(query)}
                  busy={aiWorldBusy}
                  tone="dark"
                  testId="ai-world-feedback"
                />
              </div>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <SectionNote>
                  起点：{(mapData && mapData.start_location_id) || world.start_location_id}。出口、门与物品都已经由世界定义解析出来；点击编辑可以增删地点与连线。
                </SectionNote>
                <button onClick={() => openEditor('location', null)} className={primaryButton}>
                  新建地点
                </button>
              </div>

              {editor && editor.kind === 'location' && (
                <ResourceForm
                  editor={editor}
                  world={world}
                  onChange={setEditor}
                  onSave={save}
                  onCancel={() => setEditor(null)}
                  saving={saving}
                />
              )}

              <div className="flex flex-wrap items-center gap-3">
                <span className="text-[11px] uppercase tracking-[0.2em] text-[#8a857c]">游玩进度</span>
                <select
                  value={previewCampaignId}
                  onChange={(event) => setPlayCampaignId(event.target.value)}
                  className={inputClass + ' max-w-xs'}
                >
                  {playthroughs.length === 0 && <option value="">（这个场景还没有冒险）</option>}
                  {playthroughs.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
                <span className="text-[11px] text-[#8a857c]">地图上的玩家标记来自这份存档的权威状态；不会改变它。</span>
              </div>

              {(world?.locations || []).length > 0 && (
                <WorldMapGraph
                  worldId={worldId}
                  mapData={mapData}
                  onEditLocation={editLocationById}
                  onDeleteExit={removeExit}
                  onSavePosition={saveLocationPosition}
                  campaignId={previewCampaignId}
                />
              )}

              {(world?.locations || []).length === 0 && <EmptyHint>还没有地点。</EmptyHint>}

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {((mapData && mapData.locations) || []).map((location) => (
                  <div
                    key={location.id}
                    className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-bold text-[#1a1a1a]">{location.name}</span>
                      <Badge>{location.id}</Badge>
                      {location.region && <Badge>{location.region}</Badge>}
                      {typeof location.x === 'number' && typeof location.y === 'number' && (
                        <Badge tone="muted">({location.x}, {location.y})</Badge>
                      )}
                      {location.is_start && <Badge tone="accent">起点</Badge>}
                    </div>
                    <p className="text-xs text-[#8a857c] leading-relaxed">{location.description || '（无描述）'}</p>
                    <div className="text-[10px] font-mono text-[#8a857c] flex flex-col gap-1">
                      <div>
                        出口：
                        {location.exits.length === 0
                          ? '无'
                          : location.exits
                              .map(
                                (exitDef) =>
                                  (exitDef.label || '?') +
                                  '→' +
                                  exitDef.target_id +
                                  (exitDef.door
                                    ? '（门：' + exitDef.door.name + (exitDef.door.locked ? '·上锁' : '') + '）'
                                    : '')
                              )
                              .join('，')}
                      </div>
                      <div>
                        物品：
                        {location.items.length === 0
                          ? '无'
                          : location.items.map((item) => item.name + (item.known ? '' : '（悬空）')).join('，')}
                      </div>
                      <div>
                        实体：
                        {location.npcs.length === 0
                          ? '无'
                          : location.npcs.map((npc) => npc.name + (npc.known ? '' : '（悬空）')).join('，')}
                      </div>
                    </div>
                    <div className="flex items-center gap-3">
                      <button
                        onClick={() =>
                          openEditor(
                            'location',
                            (world.locations || []).find((item) => item.id === location.id) || null
                          )
                        }
                        className="text-[10px] text-[#5c574f] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
                      >
                        编辑
                      </button>
                      <button
                        onClick={() =>
                          remove(
                            'location',
                            (world.locations || []).find((item) => item.id === location.id) || {
                              id: location.id,
                              name: location.name,
                            }
                          )
                        }
                        className={dangerButton}
                      >
                        删除
                      </button>
                    </div>
                  </div>
                ))}
              </div>

              {sim && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                  <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c] mb-2">
                    最近一次事件模拟：{sim.eventId}
                  </div>
                  <pre className="text-[11px] text-[#5c574f] whitespace-pre-wrap break-all max-h-64 overflow-auto">
                    {JSON.stringify(sim.result, null, 2)}
                  </pre>
                </div>
              )}
            </div>
          )}

          {world && activeKind && renderList(activeKind, catalog[activeKind])}

          {tab === 'works' && (
            <div className="flex flex-col gap-5">
              <SectionNote>
                从作品库里挑一部作品和一位角色，生成一个连通的初始世界并保存。作品档案决定地点与角色，模型只在作品不在库里时兜底。
              </SectionNote>

              <div className="flex flex-wrap items-end gap-3">
                <label className="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c]">
                  作品
                  <select
                    className={inputClass + ' min-w-[14rem]'}
                    value={selectedWork}
                    onChange={(e) => {
                      setSelectedWork(e.target.value)
                      setSelectedCharacter('')
                    }}
                    aria-label="作品"
                  >
                    {(works || []).map((item) => (
                      <option key={item.title} value={item.title}>
                        {item.title}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c]">
                  角色
                  <select
                    className={inputClass + ' min-w-[14rem]'}
                    value={selectedCharacter || (currentWork && currentWork.characters[0] ? currentWork.characters[0].name : '')}
                    onChange={(e) => setSelectedCharacter(e.target.value)}
                    aria-label="角色"
                  >
                    {((currentWork && currentWork.characters) || []).map((item) => (
                      <option key={item.name} value={item.name}>
                        {item.name}（{item.role || '角色'}）
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  onClick={enterCurrentWork}
                  disabled={worksBusy || !currentWork}
                  className={primaryButton}
                >
                  {worksBusy ? '生成中…' : '生成世界并进入'}
                </button>
                <button onClick={loadWorks} className="text-[10px] text-[#8a857c] hover:text-[#1a1a1a] tracking-[0.15em] uppercase">
                  刷新作品库
                </button>
              </div>

              {currentWork && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-2">
                  <div className="text-sm font-bold text-[#1a1a1a]">
                    {currentWork.title}
                    <span className="ml-2 text-[10px] font-mono uppercase tracking-[0.2em] text-[#1a1a1a]/35">
                      {currentWork.medium} · {currentWork.source}
                    </span>
                  </div>
                  {currentWork.summary && <p className="text-xs text-[#5c574f] leading-relaxed">{currentWork.summary}</p>}
                  {currentWork.tone && <p className="text-[11px] text-[#8a857c]">基调：{currentWork.tone}</p>}
                  <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c] mt-1">地点</div>
                  <div className="flex flex-wrap gap-2">
                    {(currentWork.locations || []).map((name) => (
                      <Badge key={name} tone="accent">{name}</Badge>
                    ))}
                  </div>
                  <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c] mt-1">角色</div>
                  <ul className="flex flex-col gap-1">
                    {(currentWork.characters || []).map((item) => (
                      <li key={item.name} className="text-xs text-[#5c574f]">
                        <span className="text-[#1a1a1a] font-bold">{item.name}</span>
                        {item.role ? <span className="text-[#8a857c]"> · {item.role}</span> : null}
                        {item.description ? <div className="text-[11px] text-[#8a857c]">{item.description}</div> : null}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}

          {tab === 'author' && (
            <div className="flex flex-col gap-5">
              <SectionNote>
                一句话描述想要的剧本，模型会一次返回世界、知识与剧情线三件东西。每件都会重新过一遍结构校验：不合法的部分被丢掉并列进警告，合法的部分照常保存。默认只做试运行，不写入任何数据。
              </SectionNote>

              <textarea
                className={inputClass + ' min-h-[6rem]'}
                placeholder="例如：一座被雾笼罩的港口小城，守夜人守着打不开的仓库。"
                value={authorPrompt}
                onChange={(e) => setAuthorPrompt(e.target.value)}
                aria-label="剧本提示词"
              />

              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-2 text-[11px] text-[#5c574f]">
                  <input
                    type="checkbox"
                    checked={authorDryRun}
                    onChange={(e) => setAuthorDryRun(e.target.checked)}
                  />
                  只试运行，不保存
                </label>
                <label className="flex items-center gap-2 text-[11px] text-[#5c574f]">
                  <input
                    type="checkbox"
                    checked={authorSearch}
                    onChange={(e) => setAuthorSearch(e.target.checked)}
                  />
                  联网检索
                </label>
                <button
                  className={primaryButton}
                  disabled={authorBusy || !authorPrompt.trim() || !scenarioId}
                  onClick={() => authorCurrentScenario()}
                >
                  {authorBusy ? '生成中…' : authorDryRun ? '试运行' : '生成并保存'}
                </button>
                {!scenarioId && (
                  <span className="text-[11px] text-amber-300/70">先选一个场景，剧本才会保存到它名下。</span>
                )}
              </div>

              <GenerationFeedback
                result={authorResult}
                onRetry={(query) => authorCurrentScenario(query)}
                busy={authorBusy}
                tone="light"
                testId="author-feedback"
              />

              {authorResult && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3">
                  <div className="text-sm font-bold text-[#1a1a1a]">
                    {authorResult.status === 'saved' ? '已保存' : '试运行结果'}
                    <span className="ml-2 text-[10px] font-mono uppercase tracking-[0.2em] text-[#1a1a1a]/35">
                      {authorResult.scenario_title}
                    </span>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {Object.entries(authorResult.counts || {}).map(([key, value]) => (
                      <Badge key={key} tone="accent">
                        {key} {value}
                      </Badge>
                    ))}
                  </div>
                  {(authorResult.warnings || []).length > 0 && (
                    <div>
                      <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-amber-300/60 mb-1">
                        被拒绝的部分
                      </div>
                      <ul className="flex flex-col gap-1">
                        {authorResult.warnings.map((item, index) => (
                          <li key={index} className="text-[11px] text-amber-200/70 leading-relaxed">
                            {item}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {authorResult.world_id && authorResult.world_saved && (
                    <button
                      className={ghostButton}
                      onClick={() => selectWorld(authorResult.world_id).then(() => setTab('map'))}
                    >
                      打开这个世界
                    </button>
                  )}
                </div>
              )}
            </div>
          )}
          {tab === 'memory' && (
            <div className="flex flex-col gap-5">
              <SectionNote>
                从这段冒险已经写下的叙事里提炼知识条目。系统只读取已提交的叙述文本，用确定性规则挑句子（提问不算事实，谈玩家本人的归入人物，其余归入事件），并跳过场景里已有的条目。默认只预览不写入；写入的只是知识库内容，规则与状态都不会被改动。
              </SectionNote>

              <div className="flex flex-wrap items-center gap-3">
                <select
                  className={inputClass + " max-w-[18rem]"}
                  value={memoryTarget}
                  onChange={(e) => setMemoryTarget(e.target.value)}
                  aria-label="提取来源冒险"
                >
                  <option value="">选择冒险</option>
                  {playthroughs.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
                <label className="flex items-center gap-2 text-[11px] text-[#5c574f]">
                  <input
                    type="checkbox"
                    checked={memoryDryRun}
                    onChange={(e) => setMemoryDryRun(e.target.checked)}
                  />
                  只预览，不写入
                </label>
                <button
                  className={primaryButton}
                  disabled={memoryBusy || !scenarioId || !memoryTarget}
                  onClick={extractMemories}
                >
                  {memoryBusy ? "提取中…" : memoryDryRun ? "预览" : "提取并写入"}
                </button>
                {!memoryTarget && (
                  <span className="text-[11px] text-amber-300/70">先选一段冒险，提取才有文本可读。</span>
                )}
                {!scenarioId && (
                  <span className="text-[11px] text-amber-300/70">先选一个场景。</span>
                )}
              </div>

              {memoryResult && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="accent">回合 {memoryResult.turns_read}</Badge>
                    <Badge tone="accent">提案 {(memoryResult.proposals || []).length}</Badge>
                    <Badge tone="accent">待写入 {(memoryResult.entries || []).length}</Badge>
                    <Badge tone={memoryResult.applied ? "good" : "muted"}>
                      {memoryResult.applied ? "已写入 " + (memoryResult.created_ids || []).length : "仅预览"}
                    </Badge>
                  </div>
                  {(memoryResult.warnings || []).length > 0 && (
                    <ul className="flex flex-col gap-1">
                      {memoryResult.warnings.map((item, index) => (
                        <li key={index} className="text-[11px] text-amber-200/70 leading-relaxed">
                          {item}
                        </li>
                      ))}
                    </ul>
                  )}
                  <ul className="flex flex-col gap-2">
                    {(memoryResult.entries || []).map((entry, index) => (
                      <li key={index} className="text-xs text-[#5c574f]">
                        <span className="font-mono uppercase tracking-[0.2em] text-[#1a1a1a]/35 text-[10px]">
                          {entry.layer}
                        </span>
                        <div className="text-[#1a1a1a]">{entry.title}</div>
                        <div className="text-[11px] text-[#8a857c]">{entry.content}</div>
                      </li>
                    ))}
                  </ul>
                  {(memoryResult.entries || []).length === 0 && (
                    <div className="text-[11px] text-[#1a1a1a]/35">没有新内容：这段冒险的叙述都已收录，或还没有可提炼的句子。</div>
                  )}
                </div>
              )}
            </div>
          )}
          {tab === 'chat' && (
            <div className="flex flex-col gap-5">
              <SectionNote>
                用一句话不断补全这个世界：说「加一条通往河边的小路」「这扇门需要黄铜钥匙」，系统会把它变成具体的编辑操作。模型只能提出操作，所有改动都先在副本上校验，确认无误才写入世界文档；游戏状态、任务进度、存档一律不动。
              </SectionNote>

              {!worldId && <p className="text-xs text-[#8a857c]">先选择一个世界。</p>}

              {worldId && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3">
                  {chatLog.length === 0 ? (
                    <p className="text-xs text-[#8a857c]">还没有对话。试试：「在广场东边加一条通往河边的小路，并写一条关于这条河的设定」。</p>
                  ) : (
                    <div className="flex flex-col gap-2">
                      {chatLog.map((turn, index) => (
                        <div
                          key={`turn-${index}`}
                          className={`rounded-xl px-3 py-2 text-xs ${turn.role === 'user' ? 'bg-[#efede8] text-[#1a1a1a]' : 'bg-[#fbfaf7] text-[#3a3630] border border-[#e4e0d8]'}`}
                        >
                          <div className="text-[10px] text-[#8a857c] mb-1">{turn.role === 'user' ? '你' : '助手'}</div>
                          <div>{turn.text}</div>
                          {(turn.warnings || []).length > 0 && (
                            <ul className="mt-1 text-[10px] text-amber-300/70 list-disc list-inside">
                              {(turn.warnings || []).map((line, i) => <li key={`w-${i}`}>{line}</li>)}
                            </ul>
                          )}
                        </div>
                      ))}
                    </div>
                  )}

                  <textarea
                    className={inputClass}
                    rows={2}
                    placeholder="描述你想补全的内容…"
                    value={chatDraft}
                    onChange={(e) => setChatDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' && !e.shiftKey) {
                        e.preventDefault()
                        sendChat()
                      }
                    }}
                  />
                  <div className="flex flex-wrap items-center gap-3">
                    <button className={primaryButton} onClick={sendChat} disabled={chatBusy || !chatDraft.trim()}>
                      {chatBusy ? '生成中…' : '发送'}
                    </button>
                    {chatLog.length > 0 && (
                      <button
                        className={ghostButton}
                        onClick={() => {
                          setChatLog([])
                          setChatProposal(null)
                          setChatError('')
                        }}
                      >
                        清空对话
                      </button>
                    )}
                  </div>
                  {chatError && <p className="text-xs text-red-300">{chatError}</p>}
                </div>
              )}

              {chatProposal && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-bold text-[#1a1a1a]">待确认的改动</span>
                    <Badge tone={chatProposal.empty ? 'muted' : 'good'}>
                      {(chatProposal.ops || []).length} 个操作
                    </Badge>
                    {(chatProposal.knowledge_titles || []).length > 0 && (
                      <Badge tone="accent">{chatProposal.knowledge_titles.length} 条知识</Badge>
                    )}
                  </div>

                  {(chatProposal.changes || []).length > 0 && (
                    <div className="flex flex-wrap gap-2">
                      {(chatProposal.changes || []).map((row) => (
                        <span key={row.label} className="text-xs text-[#5c574f]">
                          {row.label} {row.before} → {row.after}
                        </span>
                      ))}
                    </div>
                  )}

                  {(chatProposal.ops || []).length > 0 ? (
                    <ul className="text-xs text-[#3a3630] list-disc list-inside">
                      {(chatProposal.ops || []).map((op, index) => (
                        <li key={`op-${index}`}><span className="text-[#8a857c]">{op.kind}</span> {op.summary}</li>
                      ))}
                    </ul>
                  ) : (
                    <p className="text-xs text-[#8a857c]">模型没有给出可执行的改动。</p>
                  )}

                  {(chatProposal.warnings || []).length > 0 && (
                    <div>
                      <div className="text-[10px] text-[#8a857c] mb-1">被拒绝或跳过的部分</div>
                      <ul className="text-[10px] text-amber-300/70 list-disc list-inside">
                        {(chatProposal.warnings || []).map((line, i) => <li key={`pw-${i}`}>{line}</li>)}
                      </ul>
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      className={primaryButton}
                      onClick={commitChatProposal}
                      disabled={chatBusy || (chatProposal.ops || []).length === 0}
                    >
                      {chatBusy ? '写入中…' : '确认写入'}
                    </button>
                    <button className={ghostButton} onClick={() => setChatProposal(null)} disabled={chatBusy}>
                      丢弃
                    </button>
                    <span className="text-[10px] text-[#8a857c]">只写世界文档与知识库，不改游戏状态</span>
                  </div>
                </div>
              )}
            </div>
          )}
          {tab === 'evolution' && (
            <EvolutionStudio
              worldId={worldId}
              campaignId={campaignId}
              world={world}
              onCommitted={() => loadWorld(worldId)}
            />
          )}
          {world && tab === 'debug' && (
            <div className="flex flex-col gap-5">
              <SectionNote>
                调试面板读取的是已经提交的权威状态与事件记录；这里不能直接改状态。
                {!campaignId && ' 当前没有进行中的冒险，任务进度与事件历史为空。'}
              </SectionNote>

              <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                <div className="flex flex-wrap items-center gap-3 mb-2">
                  <span className="text-sm font-bold text-[#1a1a1a]">交互预演</span>
                  {plan && <Badge tone="muted">@ {(plan.allowed || []).length ? plan.allowed[0].label || plan.location_id : plan.location_id}</Badge>}
                  {plan && <Badge tone="good">{(plan.allowed || []).length} 可行</Badge>}
                  {plan && <Badge tone="warn">{(plan.blocked || []).length} 被拒</Badge>}
                  <button className={ghostButton} onClick={loadPlan} disabled={planBusy}>
                    {planBusy ? '推演中…' : plan ? '重新推演' : '推演当前地点'}
                  </button>
                </div>
                <p className="text-xs text-[#8a857c] mb-3">
                  对当前地点的每个候选行动，用真实规则引擎在状态副本上判定一次，说明能做什么、为什么不能做、以及缺什么。只读，不写任何状态。
                </p>
                {planError && <p className="text-xs text-red-300">{planError}</p>}
                {plan && (
                  <div className="flex flex-col gap-3">
                    <div className="flex flex-col gap-1">
                      {(plan.allowed || []).map((row) => (
                        <div key={`ok-${row.action}-${row.target}`} className="flex flex-wrap items-center gap-2 text-xs">
                          <Badge tone="good">{row.action}</Badge>
                          <span className="text-[#262421]">{row.label || row.target}</span>
                          <span className="text-[#8a857c]">{row.message}</span>
                        </div>
                      ))}
                    </div>
                    {(plan.blocked || []).length > 0 && (
                      <div className="flex flex-col gap-1 border-t border-[#e4e0d8] pt-2">
                        {(plan.blocked || []).map((row) => (
                          <div key={`no-${row.action}-${row.target}`} className="flex flex-wrap items-center gap-2 text-xs">
                            <Badge tone="warn">{row.action}</Badge>
                            <span className="text-[#5c574f]">{row.label || row.target}</span>
                            <span className="text-[#8a857c]">{row.code}</span>
                            <button className={tinyInput} onClick={() => explainRow(row.action, row.target)}>
                              为什么
                            </button>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
                {explain && (
                  <div className="mt-3 rounded-xl border border-[#e4e0d8] p-3 text-xs">
                    <div className="flex flex-wrap items-center gap-2 mb-1">
                      <span className="text-[#5c574f]">{explain.action} {explain.target}</span>
                      <Badge tone={explain.ok ? 'good' : 'warn'}>{explain.code}</Badge>
                    </div>
                    <p className="text-[#5c574f]">{explain.message}</p>
                    {(explain.requirements || []).map((req) => (
                      <div key={`${req.kind}-${req.target}`} className="mt-2 text-[#3a3630]">
                        需要 {req.label || req.target}（{req.kind}
                        {req.distance >= 0 ? `，距离 ${req.distance} 步` : ''}）
                        {(req.steps || []).length > 0 && (
                          <span className="text-[#8a857c]">：{req.steps.join(' → ')}</span>
                        )}
                      </div>
                    ))}
                    {(explain.unplannable || []).length > 0 && (
                      <p className="mt-2 text-[#8a857c]">
                        无法自动规划：{explain.unplannable.map((u) => (u.label || u.target)).join('、')}
                      </p>
                    )}
                  </div>
                )}
              </div>
              {campaignId && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                  <div className="flex flex-wrap items-center gap-3 mb-2">
                    <span className="text-sm font-bold text-[#1a1a1a]">冒险绑定</span>
                    {debug.state ? (
                      debug.state.world_id === worldId ? (
                        <Badge tone="good">已绑定此世界</Badge>
                      ) : (
                        <Badge tone="warn">绑定了 {debug.state.world_id}</Badge>
                      )
                    ) : (
                      <Badge tone="muted">未绑定世界</Badge>
                    )}
                    <Badge>版本 {debug.state ? debug.state.version : '—'}</Badge>
                    {debug.state && <Badge>回合 {debug.state.turn}</Badge>}
                  </div>
                  <p className="text-xs text-[#8a857c] mb-3">
                    绑定后游戏内的行动会走确定性链路：规则判定 → 事务提交 → 事件与任务 → 叙事。
                  </p>
                  <button
                    onClick={bindWorld}
                    disabled={binding || !worldId || (debug.state && debug.state.world_id === worldId)}
                    className={primaryButton}
                  >
                    {binding ? '绑定中…' : '把这个世界绑定到当前冒险'}
                  </button>
                </div>
              )}

              {campaignId && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                  <div className="flex flex-wrap items-center gap-3 mb-2">
                    <span className="text-sm font-bold text-[#1a1a1a]">状态版本与回滚</span>
                    <Badge>{(debug.snapshots || []).length} 个快照</Badge>
                    <Badge>当前 {debug.state ? debug.state.version : '—'}</Badge>
                  </div>
                  {(debug.snapshots || []).length === 0 ? (
                    <p className="text-xs text-[#8a857c]">还没有提交过任何版本。</p>
                  ) : (
                    <div className="flex flex-col gap-2">
                      {(debug.snapshots || []).map((snapshot) => (
                        <div
                          key={snapshot.version}
                          className="flex flex-wrap items-center gap-2 rounded-xl border border-[#e4e0d8] px-3 py-2"
                        >
                          <Badge tone={debug.state && snapshot.version === debug.state.version ? 'good' : 'muted'}>
                            v{snapshot.version}
                          </Badge>
                          {snapshot.request_id && (
                            <button
                              onClick={() => inspectAction(snapshot.request_id)}
                              className="text-[11px] font-mono text-cyan-300/80 hover:text-cyan-200 underline underline-offset-4"
                              title="查看这次行动的判定与结果"
                            >
                              {snapshot.request_id}
                            </button>
                          )}
                          <span className="text-[10px] text-[#8a857c] font-mono">
                            {snapshot.created_at}
                          </span>
                          <div className="flex items-center gap-2 ml-auto">
                            <button
                              onClick={() => compareWithPrevious(snapshot.version)}
                              disabled={snapshot.version === 0 || busyVersion === snapshot.version}
                              className={ghostButton}
                            >
                              对比上一版
                            </button>
                            <button
                              onClick={() => rollbackTo(snapshot.version)}
                              disabled={busyVersion === snapshot.version || (debug.state && snapshot.version === debug.state.version)}
                              className={ghostButton}
                            >
                              回滚到此版本
                            </button>
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {diff && (
                <div className="rounded-2xl border border-cyan-400/20 bg-cyan-400/[0.04] p-4">
                  <div className="flex flex-wrap items-center gap-3 mb-2">
                    <span className="text-sm font-bold text-[#1a1a1a]">
                      {diff.action ? '行动详情 ' + diff.action : '差异 v' + diff.from + ' → v' + diff.to}
                    </span>
                    <button onClick={() => setDiff(null)} className={ghostButton}>
                      关闭
                    </button>
                  </div>
                  <pre className="text-[11px] leading-relaxed text-[#5c574f] whitespace-pre-wrap break-words max-h-64 overflow-auto">
                    {JSON.stringify(diff.action ? diff.detail : diff.changed, null, 2)}
                  </pre>
                </div>
              )}

              {debug.diagnostics && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                  <div className="flex flex-wrap items-center gap-3 mb-2">
                    <span className="text-sm font-bold text-[#1a1a1a]">状态诊断</span>
                    <Badge tone={debug.diagnostics.ok ? 'good' : 'bad'}>
                      {debug.diagnostics.ok ? '一致' : '存在问题'}
                    </Badge>
                    <Badge tone={debug.diagnostics.errors ? 'bad' : 'muted'}>
                      错误 {debug.diagnostics.errors}
                    </Badge>
                    <Badge tone={debug.diagnostics.warnings ? 'warn' : 'muted'}>
                      警告 {debug.diagnostics.warnings}
                    </Badge>
                    <Badge>版本 {debug.diagnostics.version}</Badge>
                  </div>
                  {(debug.diagnostics.issues || []).length === 0 ? (
                    <p className="text-xs text-[#8a857c]">没有发现问题。</p>
                  ) : (
                    <ul className="text-xs text-[#5c574f] list-disc pl-5 space-y-1">
                      {(debug.diagnostics.issues || []).map((issue, index) => (
                        <li key={index}>
                          [{issue.severity}] {issue.code}：{issue.message}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}

              {campaignId && debug.state && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                  <div className="flex flex-wrap items-center gap-3 mb-3">
                    <span className="text-sm font-bold text-[#1a1a1a]">角色技能与实体关系</span>
                  </div>
                  <div className="flex flex-wrap gap-2 mb-3 text-xs text-[#5c574f]">
                    <Badge tone="accent">货币 {debug.state.currency ?? 0}</Badge>
                    <Badge>经验 {debug.state.xp ?? 0}</Badge>
                    <Badge>等级 {debug.state.level ?? 1}</Badge>
                    {Object.entries(debug.state.equipment || {}).map(([slot, item]) => (
                      <Badge key={slot}>{slot}: {item}</Badge>
                    ))}
                  </div>
                  <div className="flex flex-wrap gap-2 mb-3 text-xs text-[#5c574f]">
                    <span className="text-[#8a857c]">技能</span>
                    {Object.keys(debug.state.skills || {}).length === 0 && (
                      <span className="text-[#8a857c]">尚未获得技能</span>
                    )}
                    {Object.entries(debug.state.skills || {}).map(([name, value]) => (
                      <Badge key={name}>{name} {value}</Badge>
                    ))}
                  </div>
                  {Object.keys(debug.state.entities || {}).length === 0 ? (
                    <p className="text-xs text-[#8a857c]">尚无已实体化的实体状态。</p>
                  ) : (
                    <div className="flex flex-col gap-2">
                      {Object.values(debug.state.entities).map((entity) => (
                        <div key={entity.entity_id} className="flex flex-wrap items-center gap-2 text-xs text-[#5c574f]">
                          <span className="font-mono text-[#3a3630]">{entity.entity_id}</span>
                          <Badge>地点 {entity.location_id || '—'}</Badge>
                          <Badge tone={entity.alert > 0 ? 'warn' : 'muted'}>警戒 {entity.alert || 0}</Badge>
                          {Object.entries(entity.relations || {}).map(([other, value]) => (
                            <Badge key={other} tone={value < 0 ? 'bad' : 'good'}>对 {other} {value > 0 ? '+' : ''}{value}</Badge>
                          ))}
                          {Object.entries(entity.inventory || {}).map(([item, qty]) => (
                            <Badge key={item}>持有 {item} ×{qty}</Badge>
                          ))}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {campaignId && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                  <div className="flex flex-wrap items-center gap-3 mb-2">
                    <span className="text-sm font-bold text-[#1a1a1a]">存档导入导出</span>
                    <Badge>权威状态 + 领域事件</Badge>
                  </div>
                  <p className="text-xs text-[#8a857c] mb-3">
                    导出用于备份或迁移；导入会覆盖当前战役，需显式确认。
                  </p>
                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      disabled={archiveBusy}
                      className={ghostButton}
                      onClick={async () => {
                        setArchiveBusy(true)
                        setArchiveMessage('')
                        try {
                          const payload = await exportCampaign(campaignId)
                          const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
                          const url = URL.createObjectURL(blob)
                          const link = document.createElement('a')
                          link.href = url
                          link.download = `campaign-${campaignId}.json`
                          link.click()
                          URL.revokeObjectURL(url)
                          setArchiveMessage('已导出')
                        } catch (err) {
                          report(err)
                        } finally {
                          setArchiveBusy(false)
                        }
                      }}
                    >
                      导出存档
                    </button>
                    <label className={ghostButton + ' cursor-pointer'}>
                      导入存档
                      <input
                        type="file"
                        accept="application/json"
                        className="hidden"
                        disabled={archiveBusy}
                        onChange={async (event) => {
                          const file = event.target.files && event.target.files[0]
                          event.target.value = ''
                          if (!file) return
                          if (!window.confirm('导入会覆盖当前战役，继续？')) return
                          setArchiveBusy(true)
                          setArchiveMessage('')
                          try {
                            const text = await file.text()
                            const parsed = JSON.parse(text)
                            const state = parsed.state || parsed
                            await importCampaign(
                              campaignId, state, true, parsed.events || [],
                            )
                            setArchiveMessage('已导入，请刷新状态')
                            setDebugNonce((value) => value + 1)
                          } catch (err) {
                            report(err)
                          } finally {
                            setArchiveBusy(false)
                          }
                        }}
                      />
                    </label>
                    {archiveMessage && <span className="text-xs text-emerald-300">{archiveMessage}</span>}
                  </div>
                </div>
              )}

              {campaignId && debug.state && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                  <div className="flex flex-wrap items-center gap-3 mb-3">
                    <span className="text-sm font-bold text-[#1a1a1a]">剧情进度与阻塞原因</span>
                    <button onClick={() => setDebugNonce((value) => value + 1)} disabled={debugBusy} className={ghostButton}>
                      {debugBusy ? '读取中…' : '刷新进度'}
                    </button>
                  </div>
                  {!debug.story ? (
                    <p className="text-xs text-amber-300">{debugBusy ? '正在读取剧情进度…' : '剧情进度读取失败，请重试。'}</p>
                  ) : debug.story.mode === 'free' ? (
                    <p className="text-xs text-[#8a857c]">自由模式不推进剧情节点，已有历史仍保留在存档中。</p>
                  ) : (
                    <div className="flex flex-col gap-3">
                      <p className="text-xs text-[#8a857c]">只有已写入存档的节点显示为「已进入」；条件满足的节点在下一次有效行动时推进。</p>
                      {(debug.story.storyline.lines || []).map((line) => (
                        <div key={line.id} className="flex flex-wrap items-center gap-2 text-xs text-[#5c574f]">
                          <span>{line.title}</span>
                          <Badge>{({ main: '主线', branch: '分支', side: '独立剧情' })[line.kind]}</Badge>
                          <Badge tone={line.enabled ? 'good' : 'warn'}>{line.enabled ? '启用' : '已停用'}</Badge>
                          {line.description && <span className="text-[#8a857c]">{line.description}</span>}
                        </div>
                      ))}
                      {(debug.story.storyline.nodes || []).map((node) => {
                        const entered = (debug.state.story_nodes || []).includes(node.id)
                        const ready = !entered && debug.story.entered.includes(node.id)
                        const line = (debug.story.storyline.lines || []).find((item) => item.id === node.line)
                        return (
                          <div key={node.id} className="rounded-xl border border-[#e4e0d8] p-3 text-xs">
                            <div className="flex flex-wrap items-center gap-2 text-[#3a3630]">
                              <span>{node.title}</span>
                              <span className="text-[#8a857c] font-mono">{node.id}</span>
                              <Badge>{({ main: '主线', branch: '分支', side: '独立剧情' })[node.kind]}</Badge>
                              <Badge tone={entered ? 'good' : 'muted'}>{entered ? '已进入' : ready ? '条件已满足' : debug.story.locked.includes(node.id) ? '前置未完成' : '等待触发'}</Badge>
                              <span className="text-[#8a857c]">{line ? line.title : '未分组'}</span>
                              {line && !line.enabled && <Badge tone="warn">剧情线已停用</Badge>}
                            </div>
                            {node.summary && <p className="mt-2 text-[#8a857c]">{node.summary}</p>}
                            {!entered && debug.story.reasons[node.id] && <p className="mt-2 text-amber-300">{debug.story.reasons[node.id]}</p>}
                          </div>
                        )
                      })}
                    </div>
                  )}
                </div>
              )}

              {debug.progress && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                  <div className="flex flex-wrap items-center gap-3 mb-3">
                    <span className="text-sm font-bold text-[#1a1a1a]">任务进度</span>
                    <Badge>版本 {debug.progress.version}</Badge>
                    {debugBusy && <Badge tone="warn">读取中…</Badge>}
                  </div>
                  {(debug.progress.quests || []).length === 0 && (
                    <p className="text-xs text-[#8a857c]">这个世界还没有配置任务。</p>
                  )}
                  <div className="flex flex-col gap-3">
                    {(debug.progress.quests || []).map((quest) => (
                      <div key={quest.quest_id} className="rounded-xl border border-[#e4e0d8] p-3">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-bold text-[#1a1a1a]">{quest.title}</span>
                          <Badge
                            tone={
                              quest.status === 'completed'
                                ? 'good'
                                : quest.status === 'failed'
                                ? 'bad'
                                : quest.status === 'active'
                                ? 'accent'
                                : 'muted'
                            }
                          >
                            {quest.status}
                          </Badge>
                          <span className="text-[10px] font-mono text-[#8a857c]">
                            {quest.completed_objectives}/{quest.total_objectives}
                          </span>
                        </div>
                        <ul className="mt-2 text-[11px] text-[#5c574f] space-y-1">
                          {quest.objectives.map((objective) => (
                            <li key={objective.id} className="flex flex-wrap items-center gap-2">
                              <span>
                                {objective.done ? '✓' : '·'} {objective.description || objective.id}（
                                {objective.count}/{objective.required_count}，{objective.kind} → {objective.target}）
                              </span>
                              {!objective.done && quest.status === 'active' && (
                                <button
                                  className="text-[10px] text-[#8a857c] hover:text-[#1a1a1a] tracking-[0.15em] uppercase"
                                  onClick={() => progressObjective(quest.quest_id, objective.id)}
                                >
                                  手动推进
                                </button>
                              )}
                            </li>
                          ))}
                        </ul>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                <div className="flex flex-wrap items-center gap-3 mb-3">
                  <span className="text-sm font-bold text-[#1a1a1a]">事件执行历史</span>
                  <Badge>{(debug.executions || []).length} 条</Badge>
                </div>
                {(debug.executions || []).length === 0 ? (
                  <p className="text-xs text-[#8a857c]">还没有事件被执行过。</p>
                ) : (
                  <div className="flex flex-col gap-2 max-h-80 overflow-auto">
                    {debug.executions.map((execution, index) => (
                      <div
                        key={index}
                        className="rounded-xl border border-[#e4e0d8] px-3 py-2 text-[11px] text-[#5c574f]"
                        style={{ marginLeft: Math.min(Number(execution.depth) || 0, 6) * 18 }}
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          {(execution.depth || 0) > 0 && (
                            <span className="font-mono text-[#8a857c]">↳ {execution.parent_event_id || 'parent'}</span>
                          )}
                          <Badge
                            tone={
                              execution.status === 'fired'
                                ? 'good'
                                : execution.status === 'failed'
                                ? 'bad'
                                : 'warn'
                            }
                          >
                            {execution.status}
                          </Badge>
                          <span className="font-bold text-[#262421]">{execution.name || execution.event_id}</span>
                          {execution.branch && <Badge>{execution.branch}</Badge>}
                          <span className="font-mono text-[#8a857c]">v{execution.state_version}</span>
                        </div>
                        {execution.reason && <div className="text-rose-300/80 mt-1">{execution.reason}</div>}
                        {(execution.effects || []).length > 0 && (
                          <div className="font-mono text-[#8a857c] mt-1">
                            {execution.effects
                              .map(
                                (effect) =>
                                  effect.kind + ':' + (effect.target || '') + (effect.amount ? '=' + effect.amount : '')
                              )
                              .join('，')}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {sim && (
                <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4">
                  <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c] mb-2">
                    最近一次事件模拟：{sim.eventId}
                  </div>
                  <pre className="text-[11px] text-[#5c574f] whitespace-pre-wrap break-all max-h-64 overflow-auto">
                    {JSON.stringify(sim.result, null, 2)}
                  </pre>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
