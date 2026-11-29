// 兼容入口：实现已按领域拆分到 ./api/ 下，这里只做再导出，
// 现有 `import { ... } from './api.js'` 无需改动。
export { BASE } from './api/client.js'

export {
  fetchScenarios, fetchCampaigns, createCampaign, deleteCampaign, deleteScenario, importScenario,
  exportScenario, previewOpening, generateDraft, expandDraft, searchWeb, regenerateOpening,
  authorScenario,
} from './api/scenarios.js'

export {
  fetchCharacters, fetchHistory, streamAction, rewindLastAction, fetchJournal, fetchInventory,
  fetchTraces, deleteTraces, updateInventoryItem, fetchMemoryCrystals, crystallizeMemory,
  fetchNpcMinds, deleteNpcMind, updateNpcMind, generateContent, timeskip, fetchSetupState,
  saveSetupAnswers, fetchScenarioView, updateCampaignSettings, fetchCampaignSuggestions,
  fetchCampaignStory,
} from './api/game.js'

export {
  fetchWorldGraph, searchWorldGraph, fetchWorlds, fetchWorks, enterWork, fetchWorld, createWorld,
  fetchWorldMap, saveWorldLocation, deleteWorldLocation, saveWorldItem, deleteWorldItem,
  saveWorldDoor, deleteWorldDoor, saveWorldEntity, deleteWorldEntity, saveWorldEvent,
  deleteWorldEvent, saveWorldQuest, deleteWorldQuest, saveWorldCustomAction,
  deleteWorldCustomAction, fetchActionTypes, validateWorldEvent, simulateWorldEvent, planRoom,
  explainAction, proposeWorldEdits, commitWorldEdits,
} from './api/world.js'

export {
  fetchCharactersByScenario, updateCharacter, deleteCharacter, addCharacterLook,
  updateCharacterLook, deleteCharacterLook, uploadCharacterImage, fetchCampaignCharacter,
  setCampaignCharacter, fetchLibraryCharacters, createLibraryCharacter, importCharacterToLibrary,
} from './api/characters.js'

export {
  fetchKnowledgeLayers, fetchKnowledge, createKnowledge, updateKnowledge, deleteKnowledge,
  fetchPlayConfig, savePlayConfig, validateKnowledge, previewKnowledgeContext,
  generateKnowledgeDraft, generateStorylineDraft, generateWorldFromPrompt, extractKnowledge,
} from './api/knowledge.js'

export {
  checkNeo4j, updateContentPolicy, fetchContentPolicy, fetchPrefs, fetchProviders, saveProvider,
  forgetProvider, savePrefs, fetchIntentLearnings, addIntentLearning, updateIntentLearning,
  deleteIntentLearning, clearIntentLearnings, updateModelRoute, fetchModelPresets,
  createModelPreset, updateModelPreset, deleteModelPreset, getAgents, testProvider,
} from './api/settings.js'

export {
  fetchActionCatalogue, previewAction, fetchEngineAvailability, submitTextAction,
  submitTextActionStream, submitAction, fetchCampaignSnapshots, fetchCampaignStateDiff,
  rollbackCampaign, fetchActionDetail, fetchCampaignWorldState, bindCampaignWorld,
  fetchCampaignEngineState, exportCampaign, importCampaign, runCombatAction, fetchQuestProgress,
  progressQuestObjective, fetchEventExecutions, fetchCampaignDiagnostics, getAgentCalls,
  fetchDomainEvents, fetchCampaignRequests, fetchActionRecord,
} from './api/engine.js'

export {
  proposeWorldEvolution, fetchEvolutionProposals, approveEvolutionProposal,
  rejectEvolutionProposal,
} from './api/evolution.js'
