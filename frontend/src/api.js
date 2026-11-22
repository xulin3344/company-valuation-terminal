import axios from 'axios'

const api = axios.create({ baseURL: '/api', timeout: 60000 })

export async function analyze(ticker, market, overrides = null) {
  const body = { ticker, market }
  if (overrides && Object.keys(overrides).length > 0) {
    body.overrides = overrides
  }
  const { data } = await api.post('/analyze', body)
  return data
}

export async function searchStocks(query, market = '') {
  try {
    const { data } = await api.get('/search', { params: { q: query, market } })
    return data?.results || []
  } catch (e) {
    return []
  }
}

export async function recalculate(params) {
  const { data } = await api.post('/recalculate', params)
  return data
}

export async function getMarketExtras(ticker, market = 'US') {
  const { data } = await api.get('/market/extras', { params: { ticker, market } })
  return data
}

export async function getCompsPool(industry = '') {
  const { data } = await api.get('/comps/pool', { params: industry ? { industry } : {} })
  return data
}

export async function fetchSinglePeer(ticker) {
  const { data } = await api.get('/comps/peer', { params: { ticker } })
  return data?.peer
}

export async function getSotpPresets() {
  const { data } = await api.get('/sotp/presets')
  return data?.presets || []
}

export async function saveProject(name, ticker, market, payload, projectId = null, snapshot = null) {
  const { data } = await api.post('/projects', {
    name,
    ticker,
    market,
    payload,
    project_id: projectId,
    snapshot,
  })
  return data
}

export async function listProjects() {
  const { data } = await api.get('/projects')
  return data
}

export async function loadProject(id) {
  const { data } = await api.get(`/projects/${id}`)
  return data
}

export async function deleteProject(id) {
  const { data } = await api.delete(`/projects/${id}`)
  return data
}

export async function exportProject(id) {
  const { data } = await api.get(`/projects/${id}/export`)
  return data
}

export async function exportProjectPDF(id) {
  const { data } = await api.get(`/projects/${id}/export/pdf`, { responseType: 'blob' })
  return data
}

export async function exportAllProjects() {
  const { data } = await api.get('/projects/export-all')
  return data
}

export async function exportAllProjectsPDF() {
  const { data } = await api.get('/projects/export-all/pdf', { responseType: 'blob' })
  return data
}

export async function exportSelectedProjects(ids) {
  const { data } = await api.post('/projects/export-selected', ids, { responseType: 'blob' })
  return data
}

export async function exportDirectPDF(params) {
  const { data } = await api.post('/export/pdf', params, { responseType: 'blob' })
  return data
}
