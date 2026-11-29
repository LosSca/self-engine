import { Badge, EmptyHint, SectionNote } from './ui'
import { dangerButton, primaryButton } from './constants'
import { KIND_LABELS } from './model'
import ResourceForm from './ResourceForm'

const RESOURCE_KEY = {
  item: 'items',
  door: 'doors',
  entity: 'entities',
  event: 'events',
  quest: 'quests',
  action: 'custom_actions',
}

export default function ResourceTab({ studio, kind }) {
  const {
    world,
    editor,
    setEditor,
    save,
    saving,
    builtinActions,
    openEditor,
    remove,
    runValidate,
    runSimulate,
  } = studio
  const items = (world && world[RESOURCE_KEY[kind]]) || []

  return (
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
}
