import { PageHeader } from '../ui.jsx'
import GlobalDirectiveSection from '../writing/GlobalDirectiveSection.jsx'
import WorldDirectiveSection from '../writing/WorldDirectiveSection.jsx'
import ExtraRulesSection from '../writing/ExtraRulesSection.jsx'

export default function WritingPage({
  directive, setDirective,
  activeScenarioId, worldDirective, setWorldDirective, directiveNotice,
  extraRules, setExtraRules,
}) {
  return (
    <div className="space-y-7">
      <PageHeader
        title="写作"
        description="全局指令对所有世界生效；世界专属指令只影响当前世界，并覆盖全局指令；额外写作要求补在风格说明之后。"
      />
      <GlobalDirectiveSection directive={directive} setDirective={setDirective} />
      <WorldDirectiveSection
        activeScenarioId={activeScenarioId}
        worldDirective={worldDirective}
        setWorldDirective={setWorldDirective}
        directiveNotice={directiveNotice}
      />
      <ExtraRulesSection extraRules={extraRules} setExtraRules={setExtraRules} />
    </div>
  )
}
