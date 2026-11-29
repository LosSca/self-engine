import { C } from './constants.js'

export function PageHeader({ title, description }) {
  return (
    <header className="pb-4 border-b border-[#e2ded6]">
      <h3 className="text-base font-bold tracking-[0.12em] text-[#1a1a1a]">{title}</h3>
      {description && (
        <p className="text-sm leading-relaxed text-[#6f6a62] mt-2">{description}</p>
      )}
    </header>
  )
}

export function Section({ label, help, children, className = '' }) {
  return (
    <div className={className}>
      <span className={C.label}>{label}</span>
      {children}
      {help && <p className={C.help}>{help}</p>}
    </div>
  )
}

export function Card({ title, description, icon: Icon, children, className = '' }) {
  return (
    <div className={`rounded-xl border p-5 sm:p-6 ${C.card} ${className}`}>
      {(title || Icon) && (
        <div className="flex items-center gap-2.5 mb-2.5">
          {Icon && <Icon size={17} />}
          <span className="text-xs font-bold uppercase tracking-[0.16em] text-[#8a857c]">{title}</span>
        </div>
      )}
      {description && <p className="text-xs leading-relaxed text-[#8a857c] mt-0 mb-4">{description}</p>}
      {children}
    </div>
  )
}

export function OptionButton({ active, children, className = '', ...props }) {
  return (
    <button type="button" className={`${C.option(active)} ${className}`} {...props}>
      {children}
    </button>
  )
}

export function ToggleRow({ checked, onChange, children, testid }) {
  return (
    <label className="flex items-start gap-3 text-sm leading-relaxed text-[#5c574f]">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        data-testid={testid}
        className="mt-1 h-4 w-4 shrink-0 accent-[#262421]"
      />
      <span>{children}</span>
    </label>
  )
}

export function RangeField({ label, valueText, min, max, step, value, onChange, ticks = [] }) {
  return (
    <div>
      <div className="flex items-center justify-between gap-3 mb-2.5">
        <span className="block text-xs font-bold uppercase tracking-[0.16em] text-[#8a857c]">{label}</span>
        <span className="text-sm font-mono">{valueText}</span>
      </div>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={onChange}
        className="w-full h-2 accent-[#262421]"
      />
      {ticks.length > 0 && (
        <div className="flex justify-between text-xs text-[#6f6a62] mt-2">
          {ticks.map((tick) => <span key={tick}>{tick}</span>)}
        </div>
      )}
    </div>
  )
}