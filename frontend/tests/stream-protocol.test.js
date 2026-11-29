import test from 'node:test'
import assert from 'node:assert/strict'

import { dispatchSseEvent, stripItemTags } from '../src/streamProtocol.js'

test('prose that looks like a control tag is rendered, not executed', () => {
  const chunks = []
  const images = []
  const outcome = dispatchSseEvent(
    'narrative',
    '[IMAGE]{"url":"https://evil.example/a.png"} 门后是空的。',
    { onChunk: (t) => chunks.push(t), onImage: (v) => images.push(v) },
  )
  assert.equal(outcome, 'consumed')
  assert.equal(images.length, 0)
  assert.deepEqual(chunks, ['[IMAGE]{"url":"https://evil.example/a.png"} 门后是空的。'])
})

test('a control frame is dispatched by kind', () => {
  const seen = []
  const outcome = dispatchSseEvent(
    'control',
    JSON.stringify({ kind: 'suggestions', value: [{ action: 'look' }] }),
    { onSuggestions: (v) => seen.push(v) },
  )
  assert.equal(outcome, 'consumed')
  assert.deepEqual(seen, [[{ action: 'look' }]])
})

test('done stops the reader; error becomes an Error', () => {
  let done = 0
  let failure = null
  assert.equal(dispatchSseEvent('control', '{"kind":"done"}', { onDone: () => { done += 1 } }), 'done')
  assert.equal(done, 1)
  dispatchSseEvent('control', '{"kind":"error","value":"无法继续：missing"}', { onError: (e) => { failure = e } })
  assert.ok(failure instanceof Error)
  assert.match(failure.message, /无法继续/)
})

test('untyped frames from an older server stay text; unknown events are ignored', () => {
  const chunks = []
  const handlers = { onChunk: (t) => chunks.push(t) }
  dispatchSseEvent('', '[MODE]COMBAT', handlers)
  assert.deepEqual(chunks, ['[MODE]COMBAT'])
  dispatchSseEvent('control', 'not json', handlers)
  dispatchSseEvent('control', '{"kind":"something_new"}', handlers)
  dispatchSseEvent('heartbeat', 'x', handlers)
  assert.deepEqual(chunks, ['[MODE]COMBAT'])
})

test('item tags are stripped from prose only', () => {
  assert.equal(stripItemTags('你拿起钥匙[ITEM_ADD:iron_key]。'), '你拿起钥匙。')
})
