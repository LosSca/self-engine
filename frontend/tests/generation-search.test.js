import test from 'node:test'
import assert from 'node:assert/strict'

import {
  generateDraft, expandDraft, generateWorldFromPrompt, authorScenario,
} from '../src/api.js'
import { searchStatusView } from '../src/lib/generationStatus.js'

function stubFetch(payload = {}) {
  const calls = []
  const original = globalThis.fetch
  globalThis.fetch = async (url, init = {}) => {
    calls.push({ url: String(url), body: init.body ? JSON.parse(init.body) : null })
    return new Response(JSON.stringify(payload), {
      status: 200, headers: { 'content-type': 'application/json' },
    })
  }
  return { calls, restore: () => { globalThis.fetch = original } }
}

test('draft generation searches by default and forwards a supplemental query', async () => {
  const { calls, restore } = stubFetch({
    text: '草稿', provider: 'llm', fallback_reason: '',
    search: { requested: true, status: 'ok', count: 2, message: '已参考 2 条检索结果。' },
  })
  try {
    const res = await generateDraft({ kind: 'character', topic: '贝奥武夫' })
    assert.equal(calls[0].body.search, true)
    assert.equal(calls[0].body.search_query, '')
    assert.equal(res.search.status, 'ok')

    await generateDraft({ kind: 'character', topic: '贝奥武夫', searchQuery: '史诗 英雄' })
    assert.equal(calls[1].body.search_query, '史诗 英雄')
  } finally { restore() }
})

test('search can be turned off for one request without changing the default', async () => {
  const { calls, restore } = stubFetch({ text: '草稿', provider: 'llm', search: { status: 'skipped' } })
  try {
    await generateDraft({ kind: 'world', topic: '港口', search: false })
    assert.equal(calls[0].body.search, false)
    await generateDraft({ kind: 'world', topic: '港口' })
    assert.equal(calls[1].body.search, true)
  } finally { restore() }
})

test('expansion, world generation and scenario authoring all search by default', async () => {
  const { calls, restore } = stubFetch({
    text: '续写', provider: 'llm', search: { status: 'ok', count: 1 },
  })
  try {
    await expandDraft({ kind: 'world', text: '已有文字', topic: '灯塔' })
    assert.equal(calls[0].body.search, true)
    assert.equal(calls[0].body.search_query, '')

    await generateWorldFromPrompt({ prompt: '潮汐渔村' })
    assert.equal(calls[1].body.search, true)
    assert.equal(calls[1].body.search_query, '')

    await authorScenario({ prompt: '雾港', searchQuery: '港口 守夜人' })
    assert.equal(calls[2].body.search, true)
    assert.equal(calls[2].body.search_query, '港口 守夜人')
  } finally { restore() }
})

test('template fallback is labelled and points at the settings entry', () => {
  const view = searchStatusView({
    provider: 'template', fallback_reason: 'no_model', search: { status: 'skipped' },
  })
  assert.equal(view.kind, 'template')
  assert.match(view.message, /模板兜底/)
  assert.equal(view.showConfig, true)
  assert.equal(view.canRetry, false)
})

test('an empty search asks for a supplemental query and offers retry', () => {
  const view = searchStatusView({
    provider: 'llm',
    search: { status: 'empty', requested: true, message: '本次未检索到可用资料，已按你的原提示生成。' },
  })
  assert.equal(view.kind, 'search-empty')
  assert.match(view.message, /本次未检索到可用资料/)
  assert.equal(view.canRetry, true)
})

test('a failed search still generated text and can be retried; ok reports source count', () => {
  const failed = searchStatusView({
    provider: 'llm', search: { status: 'error', message: '联网检索失败，已按你的原提示生成。' },
  })
  assert.equal(failed.kind, 'search-error')
  assert.equal(failed.canRetry, true)

  const ok = searchStatusView({ provider: 'llm', search: { status: 'ok', count: 3 } })
  assert.equal(ok.kind, 'search-ok')
  assert.match(ok.message, /3 条/)

  assert.equal(searchStatusView({ provider: 'llm', search: { status: 'skipped' } }).kind, 'search-skipped')
  assert.equal(searchStatusView({ provider: 'llm' }), null)
})
