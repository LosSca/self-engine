import { useEffect, useRef } from 'react'
import { RefreshCw } from 'lucide-react'
import NarrativeMarkdown from './NarrativeMarkdown.jsx'
import MentionText from './MentionText.jsx'
import CharacterCard from './CharacterCard.jsx'
import NarratorSkeleton from './NarratorSkeleton.jsx'
import { splitAtCharacter } from './format.js'

/**
 * Narrative feed: the scenario opening, the turn-by-turn message list and the
 * shimmer skeleton shown while the first token is on its way. Only the scroll
 * position lives here; messages come from the parent as props.
 */
export default function MessageFeed({
  messages,
  isStreaming,
  combatMode,
  opening,
  canRerollOpening,
  regenerating,
  onRerollOpening,
}) {
  const scrollContainerRef = useRef(null)
  const userScrolledUp = useRef(false)
  const bottomRef = useRef(null)

  useEffect(() => {
    const container = scrollContainerRef.current
    if (!container) return
    const handleScroll = () => {
      const { scrollTop, scrollHeight, clientHeight } = container
      userScrolledUp.current = scrollHeight - scrollTop - clientHeight > 120
    }
    container.addEventListener('scroll', handleScroll)
    return () => container.removeEventListener('scroll', handleScroll)
  }, [])

  useEffect(() => {
    if (!userScrolledUp.current) {
      bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
    }
  }, [messages])

  return (
    <div ref={scrollContainerRef} className="flex-1 overflow-y-auto p-4 md:p-8 custom-scrollbar relative">
      <div className="max-w-4xl mx-auto space-y-8 pb-4">
        {opening && (
          <div className="relative bg-white/[0.03] backdrop-blur-xl border border-white/5 rounded-[2rem] p-6 md:p-8 shadow-[0_0_40px_rgba(255,255,255,0.15)]">
            <div className="prose prose-invert max-w-none prose-p:leading-relaxed prose-p:font-light prose-p:text-white font-serif">
              <NarrativeMarkdown>{opening}</NarrativeMarkdown>
            </div>
            {canRerollOpening && (
              <button
                onClick={onRerollOpening}
                title="重新生成 AI 开场"
                aria-label="重新生成开场"
                className="absolute top-4 right-4 p-2 rounded-lg bg-white/5 hover:bg-white/10 border border-white/10 text-white/60 hover:text-white transition-colors disabled:opacity-30"
              >
                <RefreshCw size={14} className={regenerating ? 'animate-spin' : ''} />
              </button>
            )}
          </div>
        )}

        {messages.map((msg, i) => {
          const isUser = msg.role === 'user'
          const displayContent = isUser ? msg.content : msg.content
            .replace(/\[ITEM_ADD:[^\]]+\]/g, '')
            .replace(/\[ITEM_USE:[^\]]+\]/g, '')
            .replace(/\[ITEM_LOSE:[^\]]+\]/g, '')
          return (
            <div key={i} className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}>
              {isUser ? (
                <div className={`max-w-2xl bg-white/10 backdrop-blur-md border border-white/20 text-white px-5 py-3.5 rounded-2xl rounded-tr-sm shadow-[0_4px_20px_rgba(0,0,0,0.2)] ${/^\[META\]/i.test(msg.content) ? 'font-mono' : ''}`}>
                  <p className="text-sm md:text-base font-light tracking-wide leading-relaxed">
                    {(() => {
                      const typeMatch = msg.content.match(/^\[(DO|SAY|CONTINUE|META)\]\s*/i)
                      const actionType = typeMatch ? typeMatch[1] : null
                      const body = typeMatch ? msg.content.slice(typeMatch[0].length) : msg.content
                      return (
                        <>
                          {actionType && (
                            <span className="text-xs font-bold text-white uppercase mr-2 tracking-widest opacity-80">
                              {{ DO: '行动', SAY: '对话', CONTINUE: '继续', META: '旁白' }[actionType] || actionType}
                            </span>
                          )}
                          <MentionText>{body}</MentionText>
                        </>
                      )
                    })()}
                  </p>
                </div>
              ) : (
                <div className="max-w-3xl pr-4">
                  {/* System/Narrator indicator */}
                  <div className="flex items-center gap-2 mb-2 ml-1 opacity-60">
                     <div className={`w-1.5 h-1.5 rounded-full ${combatMode ? 'bg-rose-400' : 'bg-white/[0.03]'}`} />
                     <span className={`text-[10px] font-bold uppercase tracking-widest font-mono ${combatMode ? 'text-rose-300' : 'text-white/60'}`}>
                       {combatMode ? '战斗叙事' : '叙事核心'}
                     </span>
                  </div>
                  <div className="prose prose-invert max-w-none prose-p:leading-relaxed prose-p:font-light prose-p:text-white prose-headings:text-white prose-a:text-white font-serif">
                    {(() => {
                      if (!msg.image?.url) {
                        return <NarrativeMarkdown>{displayContent}</NarrativeMarkdown>
                      }
                      const [before, after] = splitAtCharacter(displayContent, msg.image.name)
                      return (
                        <>
                          {before && <NarrativeMarkdown>{before}</NarrativeMarkdown>}
                          <CharacterCard image={msg.image} />
                          {after && <NarrativeMarkdown>{after}</NarrativeMarkdown>}
                        </>
                      )
                    })()}
                    {isStreaming && i === messages.length - 1 && (
                      <span className={`inline-block w-2 h-4 animate-pulse ml-2 align-middle ${combatMode ? 'bg-rose-400 shadow-[0_0_8px_rgba(244,63,94,0.8)]' : 'bg-white/10 shadow-[0_0_8px_rgba(99,102,241,0.8)]'}`} />
                    )}
                  </div>
                </div>
              )}
            </div>
          )
        })}
        {/* Shimmer skeleton while waiting for first assistant token */}
        {isStreaming && messages.length > 0 && messages[messages.length - 1].role === 'user' && (
          <NarratorSkeleton />
        )}
        <div ref={bottomRef} className="h-4" />
      </div>
    </div>
  )
}
