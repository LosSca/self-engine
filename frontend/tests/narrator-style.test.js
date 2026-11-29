import test from 'node:test'
import assert from 'node:assert/strict'

import { NARRATOR_STYLES, narratorStyleText } from '../src/lib/narratorStyle.js'

test('旧预设 id 会转换成可编辑的风格文本', () => {
  const gothic = NARRATOR_STYLES.find((item) => item.id === 'gothic')
  assert.equal(narratorStyleText('gothic'), gothic.prompt)
  assert.equal(narratorStyleText(''), '')
})

test('自定义文本原样保留', () => {
  assert.equal(narratorStyleText('像老式广播剧，短句。'), '像老式广播剧，短句。')
})

test('每个预设文本都能通过 prefs 的 60 字上限', () => {
  for (const item of NARRATOR_STYLES) {
    assert.ok(item.prompt.length <= 60, `${item.label} 超长`)
  }
})
