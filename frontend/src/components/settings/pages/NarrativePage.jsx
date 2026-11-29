import { PageHeader } from '../ui.jsx'
import NarrativeStyleSection from '../narrative/NarrativeStyleSection.jsx'
import NarrativePerspectiveSection from '../narrative/NarrativePerspectiveSection.jsx'
import NarrativeLengthSection from '../narrative/NarrativeLengthSection.jsx'
import NarrativeHintSection from '../narrative/NarrativeHintSection.jsx'
import NarrativeRulesSection from '../narrative/NarrativeRulesSection.jsx'
import NarrativeOocSection from '../narrative/NarrativeOocSection.jsx'
import NarrativeSamplingSection from '../narrative/NarrativeSamplingSection.jsx'
import SuggestionSettingsSection from '../narrative/SuggestionSettingsSection.jsx'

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
  suggestions, onSuggestionsChange,
  error,
}) {
  return (
    <div className="space-y-7">
      <PageHeader
        title="叙事"
        description="叙事风格、人称、篇幅、提示词开关、采样参数与可点选项。空选项表示跟随当前世界。"
      />
      {error && (
        <p data-testid="narrative-error" className="text-sm text-rose-700">{error}</p>
      )}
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
      <SuggestionSettingsSection
        suggestions={suggestions}
        onChange={onSuggestionsChange}
      />
    </div>
  )
}
