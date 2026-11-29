import { ToggleRow } from '../ui.jsx'

export default function NarrativeTogglesSection({ showRules, setShowRules, allowOoc, setAllowOoc }) {
  return (
    <div className="space-y-3">
      <ToggleRow checked={showRules} onChange={setShowRules}>
        在叙事里点出判定结果（例如「察觉检定失败」）
      </ToggleRow>
      <ToggleRow checked={allowOoc} onChange={setAllowOoc}>
        允许场外提示（用 [] 包裹，用于提问或调整方向）
      </ToggleRow>
    </div>
  )
}