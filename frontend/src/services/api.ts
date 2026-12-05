import type { JobState, PresetType, ProviderType, TranscriptionDetail, TranscriptionSummary } from '../types/api'

const base = (import.meta.env.VITE_API_URL ?? '').replace(/\/$/, '')
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${base}/api${path}`, init)
  if (!response.ok) {
    let message = `Erro ${response.status}`
    try { const body: unknown = await response.json(); if (typeof body === 'object' && body && 'detail' in body) message = String(body.detail) } catch { /* response without JSON body */ }
    throw new Error(message)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}
export const api = {
  list: (search = '', preset = 'all', signal?: AbortSignal) => request<TranscriptionSummary[]>(`/transcriptions?search=${encodeURIComponent(search)}&preset=${encodeURIComponent(preset)}`, { signal }),
  get: (id: string) => request<TranscriptionDetail>(`/transcriptions/${encodeURIComponent(id)}`),
  youtube: (urls: string[], opts: { preset: PresetType; provider: ProviderType; force_whisper: boolean; language: string | null; keywords: string | null }) => request<JobState[]>('/jobs/youtube', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ urls, ...opts }) }),
  files: (files: File[], opts: { preset: PresetType; provider: ProviderType; keywords: string | null }) => { const form = new FormData(); files.forEach(file => form.append('files', file)); const params = new URLSearchParams({ preset: opts.preset, provider: opts.provider }); if (opts.keywords) params.set('keywords', opts.keywords); return request<JobState[]>(`/jobs/files?${params.toString()}`, { method: 'POST', body: form }) },
  reprocess: (id: string, preset: PresetType, provider: ProviderType) => request<TranscriptionDetail>(`/transcriptions/${encodeURIComponent(id)}/reprocess`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ preset, provider }) }),
  cancelJob: (jobId: string) => request<JobState>(`/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' }),
  remove: (id: string) => request<void>(`/transcriptions/${encodeURIComponent(id)}`, { method: 'DELETE' }),
  exportUrl: (id: string, format: 'md' | 'txt' | 'pdf') => `${base}/api/transcriptions/${encodeURIComponent(id)}/export/${format}`,
  streamUrl: () => `${base}/api/jobs/stream`,
}
