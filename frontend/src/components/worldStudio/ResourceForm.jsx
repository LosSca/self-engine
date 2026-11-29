import { FieldLabel } from './ui'
import {
  ENTITY_KINDS,
  REPEATS,
  TRIGGERS,
  dangerButton,
  ghostButton,
  inputClass,
  primaryButton,
  splitList,
} from './constants'
import { ConditionRows, EffectRows, ExitRows, ObjectiveRows } from './ResourceRows'

export default function ResourceForm({ editor, world, onChange, onSave, onCancel, saving }) {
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
