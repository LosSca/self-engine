import {
  deleteWorldCustomAction,
  deleteWorldDoor,
  deleteWorldEntity,
  deleteWorldEvent,
  deleteWorldItem,
  deleteWorldLocation,
  deleteWorldQuest,
  saveWorldCustomAction,
  saveWorldDoor,
  saveWorldEntity,
  saveWorldEvent,
  saveWorldItem,
  saveWorldLocation,
  saveWorldQuest,
} from '../../api'

export function demoWorldTemplate(scenarioId, worldId) {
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

export const SAVERS = {
  location: saveWorldLocation,
  action: saveWorldCustomAction,
  item: saveWorldItem,
  door: saveWorldDoor,
  entity: saveWorldEntity,
  event: saveWorldEvent,
  quest: saveWorldQuest,
}

export const DELETERS = {
  location: deleteWorldLocation,
  action: deleteWorldCustomAction,
  item: deleteWorldItem,
  door: deleteWorldDoor,
  entity: deleteWorldEntity,
  event: deleteWorldEvent,
  quest: deleteWorldQuest,
}

export const EMPTY_FOR = {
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

export const KIND_LABELS = {
  location: '地点',
  action: '行动',
  item: '物品',
  door: '门',
  entity: '实体',
  event: '事件',
  quest: '任务',
}

export const TAB_KIND = {
  items: 'item',
  doors: 'door',
  entities: 'entity',
  events: 'event',
  quests: 'quest',
  actions: 'action',
}

export const EVOLUTION_STATUS = {
  pending: ['待定', 'warn'],
  committed: ['已采纳', 'good'],
  auto: ['自动采纳', 'good'],
  rejected: ['已驳回', 'bad'],
}
