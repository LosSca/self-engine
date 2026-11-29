import { Section, ToggleRow } from '../ui.jsx'

export default function NarrativeOocSection({ allowOoc, setAllowOoc }) {
  return (
    <Section label="场外提示">
      <ToggleRow checked={allowOoc} onChange={setAllowOoc}>
        允许场外提示（用 [] 包裹，用于提问或调整方向）
      </ToggleRow>
    </Section>
  )
}
