import ResourceTab from './ResourceTab'

function makeTab(kind, name) {
  const Tab = ({ studio }) => <ResourceTab studio={studio} kind={kind} />
  Tab.displayName = name
  return Tab
}

export const ItemsTab = makeTab('item', 'ItemsTab')
export const DoorsTab = makeTab('door', 'DoorsTab')
export const EntitiesTab = makeTab('entity', 'EntitiesTab')
export const EventsTab = makeTab('event', 'EventsTab')
export const QuestsTab = makeTab('quest', 'QuestsTab')
export const ActionsTab = makeTab('action', 'ActionsTab')
