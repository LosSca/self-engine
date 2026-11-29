import { LENGTH_OPTIONS, PERSPECTIVE_OPTIONS, C } from '../constants.js'

export default function NarrativeVoiceSection({
  narrPerspective, setNarrPerspective, narrLength, setNarrLength,
}) {
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
      <label>
        <span className={C.label}>人称</span>
        <select
          value={narrPerspective}
          onChange={(e) => setNarrPerspective(e.target.value)}
          className={C.input}
        >
          {PERSPECTIVE_OPTIONS.map((o) => (
            <option key={o.id || 'auto'} value={o.id}>{o.label}</option>
          ))}
        </select>
      </label>
      <label>
        <span className={C.label}>篇幅</span>
        <select
          value={narrLength}
          onChange={(e) => setNarrLength(e.target.value)}
          className={C.input}
        >
          {LENGTH_OPTIONS.map((o) => (
            <option key={o.id || 'auto'} value={o.id}>{o.label}</option>
          ))}
        </select>
      </label>
    </div>
  )
}