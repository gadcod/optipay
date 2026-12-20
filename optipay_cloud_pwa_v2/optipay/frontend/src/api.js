const BASE = '';

export async function apiRequest(path, options = {}) {
  const token = localStorage.getItem('optipay_token') || '';
  const headers = { ...(options.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (!(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }
  const res = await fetch(`${BASE}${path}`, { ...options, headers });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || 'API Error');
  }
  return res.json();
}

export const OptiPayAPI = {
  searchMerchants: (q = '') => apiRequest(`/api/catalog/merchants?q=${encodeURIComponent(q)}`),
  searchTemplates: (q = '', assetType = '') =>
    apiRequest(`/api/catalog/templates?q=${encodeURIComponent(q)}${assetType ? `&asset_type=${assetType}` : ''}`),
  getWallet: () => apiRequest('/api/wallet/assets'),
  addAsset: (payload) => apiRequest('/api/wallet/assets', { method: 'POST', body: JSON.stringify(payload) }),
  deleteAsset: (id) => apiRequest(`/api/wallet/assets/${id}`, { method: 'DELETE' }),
  ingestText: (text) => apiRequest('/api/ingest/text', { method: 'POST', body: JSON.stringify({ text }) }),
  optimize: (payload) => apiRequest('/api/optimize', { method: 'POST', body: JSON.stringify(payload) }),
  optimizePlan: (purchases) => apiRequest('/api/optimize/plan', { method: 'POST', body: JSON.stringify({ purchases }) }),
  confirmTx: (payload) => apiRequest('/api/transactions/confirm', { method: 'POST', body: JSON.stringify(payload) }),
  getDashboard: () => apiRequest('/api/dashboard'),
};
