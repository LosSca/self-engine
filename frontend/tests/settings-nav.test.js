import test from 'node:test'
import assert from 'node:assert/strict'

import { NAV_ITEMS } from '../src/components/settings/constants.js'

const EXPECTED_ITEMS = ['general', 'api', 'search', 'narrative', 'writing']
const EXPECTED_SECTIONS = [
  'theme', 'content-policy', 'combat',
  'api-token', 'provider', 'model', 'provider-keys', 'temperature', 'max-tokens',
  'search-engine', 'search-max', 'search-timeout', 'search-base-url',
  'narrative-style', 'narrative-perspective', 'narrative-length', 'narrative-hint',
  'narrative-rules', 'narrative-ooc', 'narrative-sampling', 'suggestion-settings',
  'writing-global', 'writing-world', 'writing-extra-rules',
]

test('设置导航按大类合并为五个入口', () => {
  assert.deepEqual(NAV_ITEMS.map((item) => item.id), EXPECTED_ITEMS)
  assert.deepEqual(NAV_ITEMS.map((item) => item.label), [
    '通用', 'API 配置', '联网搜索', '叙事', '写作',
  ])
  for (const item of NAV_ITEMS) {
    assert.ok(item.description.trim(), item.id + ' 缺少说明')
  }
})

test('五个大类覆盖全部设置项，且同一项只出现在一个入口', () => {
  const sections = NAV_ITEMS.flatMap((item) => item.sections)
  assert.deepEqual(sections, EXPECTED_SECTIONS)
  assert.equal(new Set(sections).size, sections.length)
  assert.equal(sections.length, 24)
})

test('大类 ID 与标题不重复', () => {
  assert.equal(new Set(NAV_ITEMS.map((item) => item.id)).size, NAV_ITEMS.length)
  assert.equal(new Set(NAV_ITEMS.map((item) => item.label)).size, NAV_ITEMS.length)
})
