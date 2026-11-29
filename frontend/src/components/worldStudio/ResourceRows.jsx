import { CONDITION_KINDS, EFFECT_KINDS, OBJECTIVE_KINDS, OPS, dangerButton, parseValue, showValue, tinyInput } from './constants'

export function RowShell({ children, onRemove }) {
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

export function ExitRows({ world, value, onChange }) {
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

export function ConditionRows({ value, onChange, world }) {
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

export function EffectRows({ value, onChange, world }) {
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

export function ObjectiveRows({ value, onChange }) {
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
