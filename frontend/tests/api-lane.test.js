import test from 'node:test'
import assert from 'node:assert/strict'

import { fetchEngineAvailability } from '../src/api.js'

function stubFetch(impl) {
  const original = globalThis.fetch
  globalThis.fetch = impl
  return () => { globalThis.fetch = original }
}

test('an unreachable engine is reported as unreachable, not as unbound', async () => {
  const restore = stubFetch(async () => { throw new TypeError('network down') })
  try {
    const lane = await fetchEngineAvailability('camp')
    assert.equal(lane.bound, false)
    assert.equal(lane.reachable, false)
    assert.match(lane.error, /network down/)
  } finally { restore() }
})

test('a 5xx from the lane is unreachable; a 200 unbound campaign is reachable', async () => {
  let restore = stubFetch(async () => new Response('boom', { status: 503 }))
  try {
    const failed = await fetchEngineAvailability('camp')
    assert.equal(failed.reachable, false)
    assert.equal(failed.bound, false)
  } finally { restore() }

  restore = stubFetch(async () => new Response(JSON.stringify({ bound: false }), {
    status: 200,
    headers: { 'content-type': 'application/json' },
  }))
  try {
    const unbound = await fetchEngineAvailability('camp')
    assert.equal(unbound.bound, false)
    assert.equal(unbound.reachable, true)
  } finally { restore() }
})

test('a bound campaign reports reachable with its lane', async () => {
  const calls = []
  const restore = stubFetch(async (url) => {
    calls.push(url)
    if (String(url).endsWith('/lane')) {
      return new Response(JSON.stringify({ bound: true, world_id: 'w1' }), {
        status: 200, headers: { 'content-type': 'application/json' },
      })
    }
    return new Response(JSON.stringify({ version: 7 }), {
      status: 200, headers: { 'content-type': 'application/json' },
    })
  })
  try {
    const lane = await fetchEngineAvailability('camp')
    assert.equal(lane.bound, true)
    assert.equal(lane.reachable, true)
    assert.equal(lane.worldId, 'w1')
    assert.deepEqual(lane.state, { version: 7 })
    assert.ok(calls.some((url) => String(url).endsWith('/state')))
  } finally { restore() }
})
