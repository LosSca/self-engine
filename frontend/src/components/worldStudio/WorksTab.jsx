import { Badge, EmptyHint, SectionNote } from './ui'
import { inputClass, primaryButton } from './constants'


export default function WorksTab({ studio }) {
  const { works, worksBusy, selectedWork, setSelectedWork, selectedCharacter, setSelectedCharacter, currentWork, enterCurrentWork, loadWorks } = studio

  return (
                <div className="flex flex-col gap-5">
                  <SectionNote>
                    从作品库里挑一部作品和一位角色，生成一个连通的初始世界并保存。作品档案决定地点与角色，模型只在作品不在库里时兜底。
                  </SectionNote>

                  <div className="flex flex-wrap items-end gap-3">
                    <label className="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c]">
                      作品
                      <select
                        className={inputClass + ' min-w-[14rem]'}
                        value={selectedWork}
                        onChange={(e) => {
                          setSelectedWork(e.target.value)
                          setSelectedCharacter('')
                        }}
                        aria-label="作品"
                      >
                        {(works || []).map((item) => (
                          <option key={item.title} value={item.title}>
                            {item.title}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c]">
                      角色
                      <select
                        className={inputClass + ' min-w-[14rem]'}
                        value={selectedCharacter || (currentWork && currentWork.characters[0] ? currentWork.characters[0].name : '')}
                        onChange={(e) => setSelectedCharacter(e.target.value)}
                        aria-label="角色"
                      >
                        {((currentWork && currentWork.characters) || []).map((item) => (
                          <option key={item.name} value={item.name}>
                            {item.name}（{item.role || '角色'}）
                          </option>
                        ))}
                      </select>
                    </label>
                    <button
                      onClick={enterCurrentWork}
                      disabled={worksBusy || !currentWork}
                      className={primaryButton}
                    >
                      {worksBusy ? '生成中…' : '生成世界并进入'}
                    </button>
                    <button onClick={loadWorks} className="text-[10px] text-[#8a857c] hover:text-[#1a1a1a] tracking-[0.15em] uppercase">
                      刷新作品库
                    </button>
                  </div>

                  {currentWork && (
                    <div className="rounded-2xl border border-[#e4e0d8] bg-[#fbfaf7] p-4 flex flex-col gap-2">
                      <div className="text-sm font-bold text-[#1a1a1a]">
                        {currentWork.title}
                        <span className="ml-2 text-[10px] font-mono uppercase tracking-[0.2em] text-[#1a1a1a]/35">
                          {currentWork.medium} · {currentWork.source}
                        </span>
                      </div>
                      {currentWork.summary && <p className="text-xs text-[#5c574f] leading-relaxed">{currentWork.summary}</p>}
                      {currentWork.tone && <p className="text-[11px] text-[#8a857c]">基调：{currentWork.tone}</p>}
                      <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c] mt-1">地点</div>
                      <div className="flex flex-wrap gap-2">
                        {(currentWork.locations || []).map((name) => (
                          <Badge key={name} tone="accent">{name}</Badge>
                        ))}
                      </div>
                      <div className="text-[10px] font-mono uppercase tracking-[0.2em] text-[#8a857c] mt-1">角色</div>
                      <ul className="flex flex-col gap-1">
                        {(currentWork.characters || []).map((item) => (
                          <li key={item.name} className="text-xs text-[#5c574f]">
                            <span className="text-[#1a1a1a] font-bold">{item.name}</span>
                            {item.role ? <span className="text-[#8a857c]"> · {item.role}</span> : null}
                            {item.description ? <div className="text-[11px] text-[#8a857c]">{item.description}</div> : null}
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
  )
}
