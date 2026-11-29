// SSE frame handling for the retired /game/action lane.
//
// The server used to multiplex prose and commands through the same `data:`
// line and the client recognised commands by their "[IMAGE]"-style prefix.
// That made model output indistinguishable from control: prose starting with
// a tag was executed. Frames now carry an explicit SSE event name — prose is
// always `narrative`, commands are `control` with a JSON body — so text is
// only ever rendered and commands are only ever read from a control frame.
//
// Kept dependency-free so it can be unit-tested with `node --test`.

const ITEM_TAG = /\[ITEM_(?:ADD|USE|LOSE):[^\]]*\]/g

const CONTROL_HANDLERS = {
  done: 'onDone',
  error: 'onError',
  narrative_replace: 'onTruncateClean',
  suggestions: 'onSuggestions',
  usage: 'onUsage',
  trace: 'onTrace',
  journal: 'onJournal',
  mode: 'onMode',
  crystal: 'onCrystal',
  plot_auto: 'onPlotAuto',
  inventory: 'onInventory',
  image: 'onImage',
}

/** Inventory markers are display noise, never commands. */
export function stripItemTags(text) {
  return String(text ?? '').replace(ITEM_TAG, '')
}

/**
 * Apply one SSE frame.
 *
 * @param {string} eventName SSE `event:` field ('' when the server omits it)
 * @param {string} data joined `data:` lines
 * @param {object} handlers onChunk plus the lane callbacks
 * @returns {'done'|'consumed'|'ignored'} 'done' asks the reader to stop
 */
export function dispatchSseEvent(eventName, data, handlers = {}) {
  const name = String(eventName || '').trim()
  if (name === 'control') {
    let frame
    try {
      frame = JSON.parse(data)
    } catch {
      return 'ignored'
    }
    if (!frame || typeof frame.kind !== 'string') return 'ignored'
    const handlerName = CONTROL_HANDLERS[frame.kind]
    if (!handlerName) return 'ignored'
    const handler = handlers[handlerName]
    if (frame.kind === 'done') {
      handler?.()
      return 'done'
    }
    if (frame.kind === 'error') {
      handler?.(new Error(String(frame.value || '行动失败')))
      return 'consumed'
    }
    handler?.(frame.value)
    return 'consumed'
  }
  // An untyped frame is what an older server sends for prose. It is rendered,
  // never interpreted: a stale build must not resurrect tag-based commands.
  if (name && name !== 'narrative') return 'ignored'
  const cleaned = stripItemTags(data)
  if (cleaned.trim()) handlers.onChunk?.(cleaned)
  return 'consumed'
}
