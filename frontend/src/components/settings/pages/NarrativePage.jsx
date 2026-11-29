import { PageHeader } from '../ui.jsx'
import GlobalDirectiveSection from '../writing/GlobalDirectiveSection.jsx'
import WorldDirectiveSection from '../writing/WorldDirectiveSection.jsx'
import ExtraRulesSection from '../writing/ExtraRulesSection.jsx'
import NarrativeStyleSection from '../narrative/NarrativeStyleSection.jsx'
import NarrativePerspectiveSection from '../narrative/NarrativePerspectiveSection.jsx'
import NarrativeLengthSection from '../narrative/NarrativeLengthSection.jsx'
import NarrativeHintSection from '../narrative/NarrativeHintSection.jsx'
import NarrativeRulesSection from '../narrative/NarrativeRulesSection.jsx'
import NarrativeOocSection from '../narrative/NarrativeOocSection.jsx'
import NarrativeSamplingSection from '../narrative/NarrativeSamplingSection.jsx'
import SuggestionSettingsSection from '../narrative/SuggestionSettingsSection.jsx'

export default function NarrativePage({
  directive, setDirective,
  activeScenarioId, worldDirective, setWorldDirective, directiveNotice,
  extraRules, setExtraRules,
  narrStyle, setNarrStyle,
  narrPerspective, setNarrPerspective,
  narrLength, setNarrLength,
  narrHint, setNarrHint,
  showRules, setShowRules,
  allowOoc, setAllowOoc,
  narrTemp, setNarrTemp,
  narrTokens, setNarrTokens,
  topP, setTopP,
  presence, setPresence,
  frequency, setFrequency,
  suggestions, onSuggestionsChange,
  error,
}) {
  return (
    <div className="space-y-7">
      <PageHeader
        title="叙事与写作"
        description="写作指令是覆盖层：世界专属指令优先于全局指令；叙事风格、人称、生成参数与选项是追加层，排在其后。所有生成参数只在这一页调整。"
      />
      {error && (
        <p data-testid="narrative-error" className="text-sm text-rose-700">{error}</p>
      )}
      <GlobalDirectiveSection directive={directive} setDirective={setDirective} />
      <WorldDirectiveSection
        activeScenarioId={activeScenarioId}
        worldDirective={worldDirective}
        setWorldDirective={setWorldDirective}
        directiveNotice={directiveNotice}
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
        narrTemp={narrTemp}
        setNarrTemp={setNarrTemp}
        narrTokens={narrTokens}
        setNarrTokens={setNarrTokens}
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
      <ExtraRulesSection extraRules={extraRules} setExtraRules={setExtraRules} />
    </div>
  )
}
