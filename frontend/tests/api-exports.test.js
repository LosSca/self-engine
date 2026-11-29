import test from 'node:test'
import assert from 'node:assert/strict'

import * as api from '../src/api.js'

// Frozen at the moment api.js was split into ./api/ domain modules: moving an
// implementation out of the compatibility entry must never change its surface.
const EXPECTED_EXPORTS = [
  'BASE', 'addCharacterLook', 'addIntentLearning', 'approveEvolutionProposal',
  'authorScenario', 'bindCampaignWorld', 'checkNeo4j', 'clearIntentLearnings',
  'commitWorldEdits', 'createCampaign', 'createKnowledge', 'createLibraryCharacter',
  'createModelPreset', 'createWorld', 'crystallizeMemory', 'deleteCampaign',
  'deleteCharacter', 'deleteCharacterLook', 'deleteIntentLearning', 'deleteKnowledge',
  'deleteModelPreset', 'deleteNpcMind', 'deleteScenario', 'deleteTraces',
  'deleteWorldCustomAction', 'deleteWorldDoor', 'deleteWorldEntity', 'deleteWorldEvent',
  'deleteWorldItem', 'deleteWorldLocation', 'deleteWorldQuest', 'enterWork',
  'expandDraft', 'explainAction', 'exportCampaign', 'exportScenario',
  'extractKnowledge', 'fetchActionCatalogue', 'fetchActionDetail', 'fetchActionRecord',
  'fetchActionTypes', 'fetchCampaignCharacter', 'fetchCampaignDiagnostics', 'fetchCampaignEngineState',
  'fetchCampaignRequests', 'fetchCampaignSnapshots', 'fetchCampaignStateDiff', 'fetchCampaignStory',
  'fetchCampaignSuggestions', 'fetchCampaignWorldState', 'fetchCampaigns', 'fetchCharacters',
  'fetchCharactersByScenario', 'fetchContentPolicy', 'fetchDomainEvents', 'fetchEngineAvailability',
  'fetchEventExecutions', 'fetchEvolutionProposals', 'fetchHistory', 'fetchIntentLearnings',
  'fetchInventory', 'fetchJournal', 'fetchKnowledge', 'fetchKnowledgeLayers',
  'fetchLibraryCharacters', 'fetchMemoryCrystals', 'fetchModelPresets', 'fetchNpcMinds',
  'fetchPlayConfig', 'fetchPrefs', 'fetchProviders', 'fetchQuestProgress',
  'fetchScenarioView', 'fetchScenarios', 'fetchSetupState', 'fetchTraces',
  'fetchWorks', 'fetchWorld', 'fetchWorldGraph', 'fetchWorldMap',
  'fetchWorlds', 'forgetProvider', 'generateContent', 'generateDraft',
  'generateKnowledgeDraft', 'generateStorylineDraft', 'generateWorldFromPrompt', 'getAgentCalls',
  'getAgents', 'importCampaign', 'importCharacterToLibrary', 'importScenario',
  'planRoom', 'previewAction', 'previewKnowledgeContext', 'previewOpening',
  'progressQuestObjective', 'proposeWorldEdits', 'proposeWorldEvolution', 'regenerateOpening',
  'rejectEvolutionProposal', 'rewindLastAction', 'rollbackCampaign', 'runCombatAction',
  'savePlayConfig', 'savePrefs', 'saveProvider', 'saveSetupAnswers',
  'saveWorldCustomAction', 'saveWorldDoor', 'saveWorldEntity', 'saveWorldEvent',
  'saveWorldItem', 'saveWorldLocation', 'saveWorldQuest', 'searchWeb',
  'searchWorldGraph', 'setCampaignCharacter', 'simulateWorldEvent', 'streamAction',
  'submitAction', 'submitTextAction', 'submitTextActionStream', 'testProvider',
  'timeskip', 'updateCampaignSettings', 'updateCharacter', 'updateCharacterLook',
  'updateContentPolicy', 'updateIntentLearning', 'updateInventoryItem', 'updateKnowledge',
  'updateModelPreset', 'updateModelRoute', 'updateNpcMind', 'uploadCharacterImage',
  'validateKnowledge', 'validateWorldEvent',
]

test('api.js keeps exactly the original named exports', () => {
  const actual = Object.keys(api).sort()
  assert.equal(actual.length, EXPECTED_EXPORTS.length)
  assert.deepEqual(actual, EXPECTED_EXPORTS)
})

test('every original export is still a function except BASE', () => {
  for (const name of EXPECTED_EXPORTS) {
    if (name === 'BASE') {
      assert.equal(typeof api.BASE, 'string')
    } else {
      assert.equal(typeof api[name], 'function', `${name} must stay callable`)
    }
  }
})

test('BASE is still the relative /api root outside the desktop shell', () => {
  assert.equal(api.BASE, '/api')
})
