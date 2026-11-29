import { PageHeader } from '../ui.jsx'
import ThemeSection from '../general/ThemeSection.jsx'
import ContentPolicySection from '../general/ContentPolicySection.jsx'
import CombatSection from '../general/CombatSection.jsx'

export default function GeneralPage({
  theme, setTheme,
  nsfw, setNsfw,
  refusalFallbackOn, setRefusalFallbackOn,
  combat, setCombat,
  hasCampaign,
}) {
  return (
    <div className="space-y-7">
      <PageHeader
        title="通用"
        description="界面主题、内容策略，以及进入战役后才会出现的战斗开关。"
      />
      <ThemeSection theme={theme} setTheme={setTheme} />
      <ContentPolicySection
        nsfw={nsfw}
        setNsfw={setNsfw}
        refusalFallbackOn={refusalFallbackOn}
        setRefusalFallbackOn={setRefusalFallbackOn}
      />
      {hasCampaign && <CombatSection combat={combat} setCombat={setCombat} />}
    </div>
  )
}
