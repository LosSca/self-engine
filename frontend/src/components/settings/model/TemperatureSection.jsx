import { RangeField } from '../ui.jsx'

export default function TemperatureSection({ temp, setTemp }) {
  return (
    <RangeField
      label="创造性（温度）"
      valueText={temp.toFixed(2)}
      min={0}
      max={2}
      step={0.05}
      value={temp}
      onChange={(e) => setTemp(parseFloat(e.target.value))}
      ticks={['精准', '均衡', '天马行空']}
    />
  )
}