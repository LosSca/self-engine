/** Render text with @mentions highlighted in indigo */
export default function MentionText({ children }) {
  if (typeof children !== 'string') return children
  // Match @Name (captures multi-word names like @Satoru Gojo until punctuation or end)
  const parts = children.split(/(@[A-Z\u00C0-\u024F][A-Za-z\u00C0-\u024F]*(?:\s+[A-Z\u00C0-\u024F][A-Za-z\u00C0-\u024F]*)*)/g)
  if (parts.length === 1) return children
  return parts.map((part, i) => {
    if (part.startsWith('@')) {
      return (
        <span key={i} className="text-indigo-400 font-medium" title={part.slice(1)}>
          {part}
        </span>
      )
    }
    return part
  })
}
