import { PageHeader } from '../ui.jsx'
import NarrativeStyleSection from '../narrative/NarrativeStyleSection.jsx'
import NarrativePerspectiveSection from '../narrative/NarrativePerspectiveSection.jsx'
import NarrativeLengthSection from '../narrative/NarrativeLengthSection.jsx'
import NarrativeHintSection from '../narrative/NarrativeHintSection.jsx'
import NarrativeRulesSection from '../narrative/NarrativeRulesSection.jsx'
import NarrativeOocSection from '../narrative/NarrativeOocSection.jsx'
import NarrativeSamplingSection from '../narrative/NarrativeSamplingSection.jsx'

export default function NarrativePage({
  narrStyle, setNarrStyle,
  narrPerspective, setNarrPerspective,
  narrLength, setNarrLength,
  narrHint, setNarrHint,
  showRules, setShowRules,
  allowOoc, setAllowOoc,
  topP, setTopP,
  presence, setPresence,
  frequency, setFrequency,
}) {
  return (
    <div className="space-y-7">
      <PageHeader
        title="叙事"
        description="叙事风格、人称、篇幅、提示词开关与采样参数。空选项表示跟随当前世界。"
      />
      <NarrativeStyleSection narrStyle={narrStyle} setNarrStyle={setNarrStyle} />
      <div className="grid gap-6 sm:grid-cols-2">
        <NarrativePerspectiveSection
          narrPerspective={narrPerspective}
          setNarrPerspective={setNarrPerspective}
        />
        <NarrativeLengthSection narrLength={narrLength} setNarrLength={setNarrLength} />
      </div>
      <NarrativeHintSection narrHint={narrHint} setNarrHint={setNarrHint} />
      <NarrativeRulesSection showRules={showRules} setShowRules={setShowRules} />
      <NarrativeOocSection allowOoc={allowOoc} setAllowOoc={setAllowOoc} />
      <NarrativeSamplingSection
        topP={topP}
        setTopP={setTopP}
        presence={presence}
        setPresence={setPresence}
        frequency={frequency}
        setFrequency={setFrequency}
      />
    </div>
  )
}
