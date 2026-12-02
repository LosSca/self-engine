import { useState } from 'react'

/** Character art shown when an NPC enters the scene */
export default function CharacterCard({ image }) {
  const [failed, setFailed] = useState(false)
  if (failed) return null
  return (
    <figure className="mb-4 overflow-hidden rounded-xl border border-white/10 shadow-[0_8px_30px_rgba(0,0,0,0.4)]">
      <img
        src={image.url}
        alt={image.name}
        loading="lazy"
        onError={() => setFailed(true)}
        className="w-full block"
      />
      {(image.caption || image.name) && (
        <figcaption className="px-4 py-2 bg-[#fffdf9] text-[10px] font-bold uppercase tracking-widest font-mono text-white/50">
          {image.caption ? `${image.caption} · ${image.name}` : image.name}
        </figcaption>
      )}
    </figure>
  )
}
