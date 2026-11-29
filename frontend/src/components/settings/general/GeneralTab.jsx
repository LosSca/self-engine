import ThemeSection from './ThemeSection.jsx'
import ContentPolicySection from './ContentPolicySection.jsx'
import ApiTokenSection from './ApiTokenSection.jsx'
import CombatSection from './CombatSection.jsx'

export default function GeneralTab({
  theme, setTheme,
  nsfw, setNsfw, refusalFallbackOn, setRefusalFallbackOn,
  apiToken, setApiToken,
  combat, setCombat,
  activeCampaignId,
}) {
  return (
    <>
      <ThemeSection theme={theme} setTheme={setTheme} />
      <ContentPolicySection
        nsfw={nsfw}
        setNsfw={setNsfw}
        refusalFallbackOn={refusalFallbackOn}
        setRefusalFallbackOn={setRefusalFallbackOn}
      />
      <ApiTokenSection apiToken={apiToken} setApiToken={setApiToken} />
      {activeCampaignId && <CombatSection combat={combat} setCombat={setCombat} />}
    </>
  )
}