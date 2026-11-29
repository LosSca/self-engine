import test from 'node:test'
import assert from 'node:assert/strict'

import { parseBoundedNumber } from '../src/components/settings/validation.js'

test('空值使用调用方给的默认值', () => {
  assert.deepEqual(parseBoundedNumber('', { min: 2, max: 5, integer: true, fallback: 3 }), { ok: true, value: 3 })
  assert.deepEqual(parseBoundedNumber('   ', { min: 0, max: 2, fallback: 0.8 }), { ok: true, value: 0.8 })
})

test('接受范围内的小数与整数', () => {
  assert.deepEqual(parseBoundedNumber('0.65', { min: 0, max: 2 }), { ok: true, value: 0.65 })
  assert.deepEqual(parseBoundedNumber('4', { min: 2, max: 5, integer: true }), { ok: true, value: 4 })
})

test('拒绝越界值并给出范围', () => {
  const result = parseBoundedNumber('99', { min: 1, max: 10 })
  assert.equal(result.ok, false)
  assert.match(result.error, /1 到 10/)
})

test('整数字段拒绝小数', () => {
  const result = parseBoundedNumber('3.5', { min: 2, max: 5, integer: true })
  assert.equal(result.ok, false)
  assert.match(result.error, /整数/)
})

test('非数字文本被拒绝', () => {
  const result = parseBoundedNumber('三', { min: 2, max: 5 })
  assert.equal(result.ok, false)
  assert.match(result.error, /数字/)
})
