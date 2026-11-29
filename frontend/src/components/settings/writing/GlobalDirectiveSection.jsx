import { PenLine } from 'lucide-react'
import { C } from '../constants.js'
import { Card } from '../ui.jsx'

export default function GlobalDirectiveSection({ directive, setDirective }) {
  return (
    <Card title="全局写作指令" icon={PenLine}>
      <textarea
        data-testid="settings-directive"
        value={directive}
        onChange={(e) => setDirective(e.target.value)}
        rows={8}
        maxLength={4000}
        placeholder="例如：第三人称、冷峻短句，不写内心独白；每次回应不超过三段。"
        className={C.input + ' leading-relaxed resize-y min-h-[180px]'}
      />
      <p className={C.help}>
        排在预设系统提示之后；只有世界专属指令为空时才用它。它是一层完整的写作指令，
        不会推翻规则判定（奖励、伤害、事件结果仍由规则决定）。{directive.length}/4000
      </p>
    </Card>
  )
}