import test from 'node:test'
import assert from 'node:assert/strict'

import { NAV_GROUPS } from '../src/components/settings/constants.js'

const EXPECTED_GROUPS = ['general', 'model', 'search', 'narrative', 'writing']
const EXPECTED_ITEMS = [
  'theme', 'content-policy', 'api-token', 'combat',
  'provider', 'model', 'provider-keys', 'temperature', 'max-tokens',
  'search-engine', 'search-max', 'search-timeout', 'search-base-url',
  'narrative-style', 'narrative-perspective', 'narrative-length', 'narrative-hint',
  'narrative-rules', 'narrative-ooc', 'narrative-sampling',
  'writing-global', 'writing-world',
]

test('设置导航按五组顺序列出 22 个独立项', () => {
  assert.deepEqual(NAV_GROUPS.map((group) => group.id), EXPECTED_GROUPS)
  assert.deepEqual(NAV_GROUPS.map((group) => group.items.length), [4, 5, 4, 7, 2])
  assert.deepEqual(NAV_GROUPS.flatMap((group) => group.items.map((item) => item.id)), EXPECTED_ITEMS)
})

test('设置项 ID 与标题不重复，战斗模式只在有战役时出现', () => {
  const items = NAV_GROUPS.flatMap((group) => group.items)
  assert.equal(new Set(items.map((item) => item.id)).size, items.length)
  for (const item of items) {
    assert.ok(item.label.trim(), item.id + ' 缺少标题')
    assert.ok(!item.label.includes('\n'), item.id + ' 标题含换行')
  }
  const combat = items.filter((item) => item.id === 'combat')
  assert.equal(combat.length, 1)
  assert.equal(combat[0].requiresCampaign, true)
  assert.equal(items.filter((item) => item.requiresCampaign).length, 1)
})
