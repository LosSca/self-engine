// ---------- 角色包 / 立绘差分 ----------
import { BASE, jsonOrThrow } from './client.js'

export async function fetchCharactersByScenario(scenarioId) {
  const r = await fetch(`${BASE}/scenarios/${scenarioId}/characters`)
  return jsonOrThrow(r, '读取角色包失败')
}

export async function updateCharacter(characterId, patch) {
  const r = await fetch(`${BASE}/characters/${characterId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
  return jsonOrThrow(r, '更新角色失败')
}

export async function deleteCharacter(characterId) {
  const r = await fetch(`${BASE}/characters/${characterId}`, { method: 'DELETE' })
  if (!r.ok) throw new Error('删除角色失败')
  return r.json()
}

export async function addCharacterLook(characterId, look) {
  const r = await fetch(`${BASE}/characters/${characterId}/looks`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(look),
  })
  return jsonOrThrow(r, '添加立绘差分失败')
}

export async function updateCharacterLook(lookId, patch) {
  const r = await fetch(`${BASE}/characters/looks/${lookId}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  })
  return jsonOrThrow(r, '更新立绘失败')
}

export async function deleteCharacterLook(lookId) {
  const r = await fetch(`${BASE}/characters/looks/${lookId}`, { method: 'DELETE' })
  if (!r.ok) throw new Error('删除立绘失败')
  return r.json()
}

export async function uploadCharacterImage(file) {
  const form = new FormData()
  form.append('file', file)
  const r = await fetch(`${BASE}/characters/upload`, { method: 'POST', body: form })
  return jsonOrThrow(r, '上传图片失败')
}

export async function fetchCampaignCharacter(campaignId) {
  const r = await fetch(`${BASE}/campaigns/${campaignId}/character`)
  return jsonOrThrow(r, '读取角色形象失败')
}

export async function setCampaignCharacter(campaignId, picks) {
  const r = await fetch(`${BASE}/campaigns/${campaignId}/character`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(picks),
  })
  return jsonOrThrow(r, '保存角色形象失败')
}

export async function fetchLibraryCharacters() {
  const r = await fetch(`${BASE}/characters`)
  return jsonOrThrow(r, '读取角色库失败')
}

export async function createLibraryCharacter(data) {
  const r = await fetch(`${BASE}/characters`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  return jsonOrThrow(r, '创建角色失败')
}

export async function importCharacterToLibrary(characterId) {
  const r = await fetch(`${BASE}/characters/${characterId}/library/import`, { method: 'POST' })
  return jsonOrThrow(r, '收录到角色库失败')
}
