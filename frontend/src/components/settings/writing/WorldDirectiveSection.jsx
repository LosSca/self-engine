import { C } from '../constants.js'
import { Card } from '../ui.jsx'

export default function WorldDirectiveSection({
  activeScenarioId, worldDirective, setWorldDirective, directiveNotice,
}) {
  return (
    <Card title="本世界专属指令（可选）">
      {activeScenarioId ? (
        <>
          <textarea
            data-testid="settings-world-directive"
            value={worldDirective}
            onChange={(e) => setWorldDirective(e.target.value)}
            rows={6}
            maxLength={4000}
            placeholder="留空则跟随全局写作指令。"
            className={C.input + ' leading-relaxed resize-y min-h-[140px]'}
          />
          <p className={C.help}>
            只影响当前世界；填写后覆盖全局指令。在「世界工坊 → 运行模式」里也能改。
          </p>
        </>
      ) : (
        <p className={C.help}>
          当前不在某个世界里：从首页选一个世界（或进入游戏）后，这里会多出一份只属于那个世界的指令。
        </p>
      )}
      {directiveNotice && <p className="text-xs mt-2.5 text-emerald-700">{directiveNotice}</p>}
    </Card>
  )
}