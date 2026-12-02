import ReactMarkdown from 'react-markdown'
import MentionText from './MentionText.jsx'

function processChildren(children) {
  if (!children) return children
  if (typeof children === 'string') return <MentionText>{children}</MentionText>
  if (Array.isArray(children)) {
    return children.map((child, i) => {
      if (typeof child === 'string') return <MentionText key={i}>{child}</MentionText>
      return child
    })
  }
  return children
}

/** ReactMarkdown components override to render @mentions in all text */
const mentionComponents = {
  p: ({ children }) => <p>{processChildren(children)}</p>,
  li: ({ children }) => <li>{processChildren(children)}</li>,
  em: ({ children }) => <em>{processChildren(children)}</em>,
  strong: ({ children }) => <strong>{processChildren(children)}</strong>,
}

/** Narrative prose as markdown, with @mentions highlighted everywhere. */
export default function NarrativeMarkdown({ children }) {
  return <ReactMarkdown components={mentionComponents}>{children}</ReactMarkdown>
}
