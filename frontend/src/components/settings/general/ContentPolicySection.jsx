import { OptionButton, Section, ToggleRow } from '../ui.jsx'

const MODES = [
  { id: false, label: '标准' },
  { id: true, label: 'NSFW（本地）' },
]

export default function ContentPolicySection({ nsfw, setNsfw, refusalFallbackOn, setRefusalFallbackOn }) {
  return (
    <Section label="内容策略">
      <div className="grid grid-cols-2 gap-2.5">
        {MODES.map((mode) => (
          <OptionButton key={String(mode.id)} active={nsfw === mode.id} onClick={() => setNsfw(mode.id)}>
            {mode.label}
          </OptionButton>
        ))}
      </div>
      <div className="mt-4">
        <ToggleRow checked={refusalFallbackOn} onChange={setRefusalFallbackOn}>
          上游拒绝时自动改走本地模型重试一次
        </ToggleRow>
      </div>
    </Section>
  )
}