import GlobalDirectiveSection from './GlobalDirectiveSection.jsx'
import WorldDirectiveSection from './WorldDirectiveSection.jsx'

export default function WritingTab({
  directive, setDirective, activeScenarioId, worldDirective, setWorldDirective, directiveNotice,
}) {
  return (
    <>
      <GlobalDirectiveSection directive={directive} setDirective={setDirective} />
      <WorldDirectiveSection
        activeScenarioId={activeScenarioId}
        worldDirective={worldDirective}
        setWorldDirective={setWorldDirective}
        directiveNotice={directiveNotice}
      />
    </>
  )
}