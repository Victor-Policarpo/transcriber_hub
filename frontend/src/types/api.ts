export type PresetType = 'study' | 'summary' | 'interview' | 'raw'
export type ProviderType = 'auto' | 'groq' | 'google' | 'none'
export type SourceType = 'youtube' | 'local_file'
export type JobStatus = 'queued' | 'ingesting' | 'transcribing' | 'refining' | 'cancelling' | 'cancelled' | 'done' | 'error'

export interface YoutubeBatchRequest {
  urls: string[]; preset?: PresetType; provider?: ProviderType
  force_whisper?: boolean; language?: string | null; keywords?: string | null
}
export interface ReprocessRequest { preset?: PresetType; provider?: ProviderType }
export interface JobState {
  job_id: string; title: string; status: JobStatus; progress: number
  message: string; transcription_id?: string | null; error?: string | null
}
export interface TranscriptionSummary {
  id: string; title: string; source_type: SourceType; source_url: string | null
  duration_seconds: number | null; language: string | null; preset: PresetType
  metadata: Record<string, unknown>; created_at: string
}
export interface TranscriptionDetail extends TranscriptionSummary {
  raw_transcript: string; processed_markdown: string | null
}
export interface ApiError { detail: string }
