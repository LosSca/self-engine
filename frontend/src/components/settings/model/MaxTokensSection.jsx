import { RangeField } from '../ui.jsx'

export default function MaxTokensSection({ tokens, setTokens }) {
  return (
    <RangeField
      label="最大 Token 数"
      valueText={String(tokens)}
      min={256}
      max={8192}
      step={256}
      value={tokens}
      onChange={(e) => setTokens(parseInt(e.target.value, 10))}
      ticks={['简短', '标准', '扩展']}
    />
  )
}