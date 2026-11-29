import { Section, ToggleRow } from '../ui.jsx'

export default function NarrativeRulesSection({ showRules, setShowRules }) {
  return (
    <Section label="判定提示">
      <ToggleRow checked={showRules} onChange={setShowRules}>
        在叙事里点出判定结果（例如「察觉检定失败」）
      </ToggleRow>
    </Section>
  )
}
