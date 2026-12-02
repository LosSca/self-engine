import PresetForm from './PresetForm.jsx'
import PresetList from './PresetList.jsx'

export default function PresetsTab({
  presets, presetDraft, setPresetDraft, editingPresetId, savingPreset,
  onSave, onCancelEdit, onEditPreset, onRemovePreset,
}) {
  return (
    <div className="flex flex-col gap-5">
      <p className="text-xs text-[#8a857c] leading-relaxed">
        预设参考 SillyTavern 的采样器：温度、top_p/top_k、min_p、重复与存在惩罚、停止词和系统提示。所有参数只影响生成，不会绕过规则判定。
      </p>

      <PresetForm
        presetDraft={presetDraft}
        setPresetDraft={setPresetDraft}
        savingPreset={savingPreset}
        editingPresetId={editingPresetId}
        onSave={onSave}
        onCancelEdit={onCancelEdit}
      />

      <PresetList
        presets={presets}
        onEdit={onEditPreset}
        onRemove={onRemovePreset}
      />
    </div>
  )
}
