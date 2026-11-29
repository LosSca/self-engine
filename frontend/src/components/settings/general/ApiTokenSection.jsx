import { C } from '../constants.js'
import { Section } from '../ui.jsx'

export default function ApiTokenSection({ apiToken, setApiToken }) {
  return (
    <Section
      label="API 访问令牌（可选）"
      help="仅当后端以 API_TOKEN 启动时填写；令牌只留在本机这一标签页的会话里（不写 localStorage，关掉标签页即失效），不会被后端保存或回传。"
    >
      <input
        type="password"
        value={apiToken}
        onChange={(e) => setApiToken(e.target.value)}
        placeholder="后端未启用 API_TOKEN 时留空"
        autoComplete="off"
        className={C.input}
      />
    </Section>
  )
}