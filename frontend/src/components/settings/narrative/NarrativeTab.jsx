import NarrativeStyleSection from './NarrativeStyleSection.jsx'
import NarrativeVoiceSection from './NarrativeVoiceSection.jsx'
import NarrativeHintSection from './NarrativeHintSection.jsx'
import NarrativeTogglesSection from './NarrativeTogglesSection.jsx'
import NarrativeSamplingSection from './NarrativeSamplingSection.jsx'

export default function NarrativeTab({
  narrStyle, setNarrStyle, narrPerspective, setNarrPerspective,
  narrLength, setNarrLength, narrHint, setNarrHint,
  showRules, setShowRules, allowOoc, setAllowOoc,
  topP, setTopP, presence, setPresence, frequency, setFrequency,
}) {
  return (
    <>
      <NarrativeStyleSection narrStyle={narrStyle} setNarrStyle={setNarrStyle} />
      <NarrativeVoiceSection
        narrPerspective={narrPerspective}
        setNarrPerspective={setNarrPerspective}
        narrLength={narrLength}
        setNarrLength={setNarrLength}
      />
      <NarrativeHintSection narrHint={narrHint} setNarrHint={setNarrHint} />
      <NarrativeTogglesSection
        showRules={showRules}
        setShowRules={setShowRules}
        allowOoc={allowOoc}
        setAllowOoc={setAllowOoc}
      />
      <NarrativeSamplingSection
        topP={topP}
        setTopP={setTopP}
        presence={presence}
        setPresence={setPresence}
        frequency={frequency}
        setFrequency={setFrequency}
      />
    </>
  )
}