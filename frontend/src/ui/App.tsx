import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AudioLines, Search, Plus, Youtube, FileAudio2, FileUp, Clock3, Copy, Download, RotateCcw, Trash2, ChevronDown, Check, X, PanelLeftClose, PanelLeft, Radio, LoaderCircle, ExternalLink, SlidersHorizontal, Command, FileText, Sparkles, CircleAlert, Menu } from 'lucide-react'
import { api } from '../services/api'
import type { JobState, PresetType, ProviderType, SourceType, TranscriptionDetail, TranscriptionSummary } from '../types/api'

const presetNames: Record<PresetType, string> = { study: 'Estudo', summary: 'Resumo', interview: 'Entrevista', raw: 'Bruto' }
const statusNames = { queued: 'Na fila', ingesting: 'Obtendo mídia', transcribing: 'Transcrevendo', refining: 'Refinando', cancelling: 'Cancelando…', cancelled: 'Interrompida', done: 'Concluído', error: 'Falhou' }
const presetOptions: PresetType[] = ['study', 'summary', 'interview', 'raw']
type Toast = { id: number; text: string; error?: boolean }
const formatDuration = (seconds: number | null) => { if (seconds == null) return '—'; const h = Math.floor(seconds / 3600), m = Math.floor(seconds % 3600 / 60), s = seconds % 60; return h ? `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}` : `${m}:${String(s).padStart(2, '0')}` }
const formatDate = (value: string) => new Intl.DateTimeFormat('pt-BR', { day: '2-digit', month: 'short' }).format(new Date(value)).replace('.', '')
const metaString = (metadata: Record<string, unknown>, key: string) => typeof metadata[key] === 'string' ? metadata[key] as string : null
const sourceLabel = (source: SourceType) => source === 'youtube' ? 'YouTube' : 'Arquivo local'

export default function App() {
  const qc = useQueryClient()
  const [search, setSearch] = useState('')
  const [presetFilter, setPresetFilter] = useState('all')
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [tab, setTab] = useState<'youtube' | 'file'>('youtube')
  const [youtubeUrl, setYoutubeUrl] = useState('')
  const [preset, setPreset] = useState<PresetType>('study')
  const [provider, setProvider] = useState<ProviderType>('auto')
  const [language, setLanguage] = useState('')
  const [keywords, setKeywords] = useState('')
  const [forceWhisper, setForceWhisper] = useState(false)
  const [files, setFiles] = useState<File[]>([])
  const [jobs, setJobs] = useState<JobState[]>([])
  const [cancelingJobIds, setCancelingJobIds] = useState<string[]>([])
  const [toasts, setToasts] = useState<Toast[]>([])
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [showCreate, setShowCreate] = useState(true)
  const [showRaw, setShowRaw] = useState(false)
  const [innerSearch, setInnerSearch] = useState('')
  const [menu, setMenu] = useState(false)
  const [showReprocess, setShowReprocess] = useState(false)
  const [rePreset, setRePreset] = useState<PresetType>('study')
  const [reProvider, setReProvider] = useState<ProviderType>('auto')
  const fileRef = useRef<HTMLInputElement>(null)
  const jobsRef = useRef<JobState[]>([])
  const notify = (text: string, error = false) => { const id = Date.now(); setToasts(prev => [...prev, { id, text, error }]); window.setTimeout(() => setToasts(prev => prev.filter(t => t.id !== id)), 3600) }
  const upsertJob = (job: JobState) => {
    const next = [...jobsRef.current.filter(item => item.job_id !== job.job_id), job]
    jobsRef.current = next
    setJobs(next)
  }
  const list = useQuery({ queryKey: ['transcriptions', search, presetFilter], queryFn: ({ signal }) => api.list(search, presetFilter, signal) })
  const detail = useQuery({ queryKey: ['transcription', selectedId], queryFn: () => api.get(selectedId!), enabled: Boolean(selectedId) })

  useEffect(() => {
    const stream = new EventSource(api.streamUrl())
    stream.onmessage = event => { try { const next = JSON.parse(event.data) as JobState[]; const previous = jobsRef.current; jobsRef.current = next; setJobs(next); for (const job of next) { const prior = previous.find(item => item.job_id === job.job_id); if (prior && prior.status !== 'cancelled' && job.status === 'cancelled') notify('Transcrição interrompida') } if (next.some(j => j.status === 'done')) void qc.invalidateQueries({ queryKey: ['transcriptions'] }) } catch { /* ignore malformed events */ } }
    return () => stream.close()
  }, [qc])
  useEffect(() => {
    const onShortcut = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey)) return
      const key = event.key.toLowerCase()
      if (key === 'k') { event.preventDefault(); document.querySelector<HTMLInputElement>('.search-box input')?.focus() }
      if (key === 'n') { event.preventDefault(); setSelectedId(null); setShowCreate(true) }
      if (key === 'f' && selectedId) { event.preventDefault(); document.querySelector<HTMLInputElement>('.find-in-doc input')?.focus() }
    }
    window.addEventListener('keydown', onShortcut)
    return () => window.removeEventListener('keydown', onShortcut)
  }, [selectedId])
  const submit = useMutation({ mutationFn: () => tab === 'youtube' ? api.youtube(youtubeUrl.split(/[\n,]+/).map(s => s.trim()).filter(Boolean), { preset, provider, force_whisper: forceWhisper, language: language.trim() || null, keywords: keywords.trim() || null }) : api.files(files, { preset, provider, keywords: keywords.trim() || null }), onSuccess: (created) => { const next = [...jobsRef.current.filter(j => !created.some(c => c.job_id === j.job_id)), ...created]; jobsRef.current = next; setJobs(next); setYoutubeUrl(''); setFiles([]); setShowCreate(false); notify(`${created.length} ${created.length === 1 ? 'tarefa enviada' : 'tarefas enviadas'} para processamento`); void qc.invalidateQueries({ queryKey: ['transcriptions'] }) }, onError: e => notify(e.message, true) })
  const cancelJob = useMutation({ mutationFn: api.cancelJob, onMutate: async jobId => { await qc.cancelQueries({ queryKey: ['transcriptions'] }); setCancelingJobIds(prev => prev.includes(jobId) ? prev : [...prev, jobId]) }, onSuccess: job => { upsertJob(job); notify('Cancelamento solicitado'); void qc.invalidateQueries({ queryKey: ['transcriptions'] }) }, onError: e => notify(e.message, true), onSettled: (_data, _error, jobId) => setCancelingJobIds(prev => prev.filter(id => id !== jobId)) })
  const remove = useMutation({ mutationFn: api.remove, onSuccess: (_, id) => { notify('Transcrição excluída'); if (selectedId === id) setSelectedId(null); void qc.invalidateQueries({ queryKey: ['transcriptions'] }) }, onError: e => notify(e.message, true) })
  const reprocess = useMutation({ mutationFn: () => api.reprocess(selectedId!, rePreset, reProvider), onSuccess: async result => { setShowReprocess(false); notify('Transcrição reprocessada'); await qc.invalidateQueries({ queryKey: ['transcriptions'] }); qc.setQueryData(['transcription', selectedId], result) }, onError: e => notify(e.message, true) })
  const selected = list.data?.find(item => item.id === selectedId)
  const doneJobs = jobs.filter(job => job.status === 'done')
  const visibleJobs = jobs.filter(job => job.status !== 'done').slice(-4).reverse()
  const activeJobCount = jobs.filter(job => !['done', 'error', 'cancelled'].includes(job.status)).length
  useEffect(() => { const last = doneJobs.at(-1); if (last?.transcription_id) { setSelectedId(last.transcription_id); void qc.invalidateQueries({ queryKey: ['transcriptions'] }) } }, [jobs.length, doneJobs.length, qc])
  const validUrls = youtubeUrl.split(/[\n,]+/).map(s => s.trim()).filter(Boolean)
  const validYoutube = validUrls.length > 0 && validUrls.every(url => { try { const u = new URL(url); return ['youtube.com', 'www.youtube.com', 'youtu.be', 'm.youtube.com'].includes(u.hostname) && (u.hostname === 'youtu.be' ? u.pathname.length > 1 : u.pathname === '/watch' ? Boolean(u.searchParams.get('v')) : u.pathname.startsWith('/shorts/') || u.pathname.startsWith('/live/')) } catch { return false } })

  return <div className="app-shell">
    <aside className={`sidebar ${collapsed ? 'is-collapsed' : ''} ${mobileOpen ? 'mobile-open' : ''}`}>
      <div className="brand"><div className="brand-icon"><AudioLines size={18}/></div>{!collapsed && <><span className="brand-name">transcriber<span>hub</span></span><button className="icon-button collapse-button" title="Recolher painel" onClick={() => setCollapsed(true)}><PanelLeftClose size={16}/></button></>}</div>
      {collapsed && <button className="icon-button expand-button" title="Expandir painel" onClick={() => setCollapsed(false)}><PanelLeft size={17}/></button>}
      {!collapsed && <>
        <button className="new-button" onClick={() => { setSelectedId(null); setShowCreate(true) }}><Plus size={16}/><span>Nova transcrição</span><kbd>⌘ N</kbd></button>
        <div className="section-head"><span>Biblioteca</span><span className="count">{list.data?.length ?? '—'}</span></div>
        <label className="search-box"><Search size={15}/><input value={search} onChange={e => setSearch(e.target.value)} placeholder="Buscar transcrições"/><kbd>⌘ K</kbd></label>
        <label className="filter-box"><SlidersHorizontal size={14}/><select value={presetFilter} onChange={e => setPresetFilter(e.target.value)}><option value="all">Todos os presets</option>{presetOptions.map(p => <option key={p} value={p}>{presetNames[p]}</option>)}</select><ChevronDown size={13}/></label>
        <div className="history-label">RECENTES</div>
        <div className="history-list">
          {list.isLoading && <div className="history-skeleton"><i/><i/><i/><i/></div>}
          {list.isError && <div className="side-error"><CircleAlert size={15}/><span>Não foi possível carregar o histórico.</span></div>}
          {!list.isLoading && !list.isError && list.data?.length === 0 && <div className="side-empty">{search ? 'Nenhum resultado encontrado.' : 'Suas transcrições aparecerão aqui.'}</div>}
          {list.data?.map(item => <HistoryItem key={item.id} item={item} active={item.id === selectedId} onClick={() => { setSelectedId(item.id); setShowCreate(false); setMobileOpen(false) }} onDelete={() => { if (window.confirm(`Excluir “${item.title}”? Esta ação não pode ser desfeita.`)) remove.mutate(item.id) }}/>) }
        </div>
        <div className="sidebar-footer"><span className={`live-dot ${list.isError ? 'offline-dot' : ''}`}/><span>{list.isSuccess ? 'API conectada' : list.isError ? 'API indisponível' : 'Conectando API'}</span><span className="footer-version">v1.0</span></div>
      </>}
    </aside>
    {mobileOpen && <button className="sidebar-overlay" aria-label="Fechar histórico" onClick={() => setMobileOpen(false)}/>}
    <main className="main-area">
      <header className="topbar"><button className="mobile-nav-button" aria-label="Abrir histórico" onClick={() => setMobileOpen(v => !v)}><Menu size={16}/></button><div className="breadcrumbs"><span>Workspace</span><span className="crumb-sep">/</span><strong>{showCreate || !selectedId ? 'Nova transcrição' : selected?.title ?? 'Transcrição'}</strong></div><div className="top-actions"><span className="engine-state"><span className={`live-dot ${list.isError ? 'offline-dot' : ''}`}/>{list.isSuccess ? 'API conectada' : list.isError ? 'API indisponível' : 'Conectando API'}</span><span className="top-divider"/><button className="avatar" title="Workspace pessoal">T</button></div></header>
      <div className="workspace-scroll">
      {showCreate && <section className="ingest-panel"><div className="panel-heading"><div><div className="eyebrow">INGESTÃO</div><h1>Nova transcrição</h1><p>Transforme áudio e vídeo em texto pesquisável.</p></div><button className="icon-button close-ingest" title="Recolher entrada" onClick={() => setShowCreate(false)}><X size={17}/></button></div>
        <div className="ingest-tabs"><button className={tab === 'youtube' ? 'active' : ''} onClick={() => setTab('youtube')}><Youtube size={15}/>Link do YouTube</button><button className={tab === 'file' ? 'active' : ''} onClick={() => setTab('file')}><FileAudio2 size={15}/>Arquivo local</button><span className="tab-end-note">AUDIO · VÍDEO</span></div>
        {tab === 'youtube' ? <div className="url-row"><div className="url-input-wrap"><Youtube size={17}/><input value={youtubeUrl} onChange={e => setYoutubeUrl(e.target.value)} placeholder="https://www.youtube.com/watch?v=…" aria-label="URLs do YouTube"/><span className="input-hint">Um link por linha</span></div><button className="primary-button" disabled={!validYoutube || submit.isPending} onClick={() => submit.mutate()}>{submit.isPending ? <LoaderCircle className="spin" size={15}/> : <Plus size={16}/>}Processar link</button></div> : <div className="file-zone" role="button" tabIndex={0} onClick={() => fileRef.current?.click()} onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') fileRef.current?.click() }} onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); const incoming = Array.from(e.dataTransfer.files).filter(f => f.type.startsWith('audio/') || f.type.startsWith('video/')); setFiles(incoming) }}><input ref={fileRef} hidden type="file" multiple accept="audio/*,video/*" onChange={e => setFiles(Array.from(e.target.files ?? []))}/><div className="upload-icon"><FileUp size={19}/></div><div className="drop-copy">{files.length ? <><strong>{files.map(file => file.name).join(', ')}</strong><span>{files.length} arquivo(s) selecionado(s) · {(files.reduce((n, f) => n + f.size, 0) / 1024 / 1024).toFixed(1)} MB</span></> : <><strong>Arraste arquivos de áudio ou vídeo</strong><span>ou <b>selecione do computador</b></span></>}</div>{files.length > 0 && <button className="primary-button" onClick={e => { e.stopPropagation(); submit.mutate() }} disabled={submit.isPending}>{submit.isPending ? <LoaderCircle className="spin" size={15}/> : <Plus size={16}/>}Enviar arquivos</button>}<span className="file-types">MP3 · WAV · M4A · MP4 · MOV</span></div>}
        <div className="ingest-options"><label><span>Formato</span><select value={preset} onChange={e => setPreset(e.target.value as PresetType)}>{presetOptions.map(p => <option key={p} value={p}>{presetNames[p]}</option>)}</select></label><label><span>Provedor</span><select value={provider} onChange={e => setProvider(e.target.value as ProviderType)}><option value="auto">Automático</option><option value="groq">Groq</option><option value="google">Google</option><option value="none">Sem refinamento</option></select></label>{tab === 'youtube' && <label className="language-option"><span>Idioma</span><input value={language} onChange={e => setLanguage(e.target.value)} placeholder="Auto" maxLength={10}/></label>}<label className="keyword-option"><span>Palavras-chave</span><input value={keywords} onChange={e => setKeywords(e.target.value)} placeholder="Nomes ou termos técnicos"/></label>{tab === 'youtube' && <label className="check-option"><input type="checkbox" checked={forceWhisper} onChange={e => setForceWhisper(e.target.checked)}/><span>Forçar Whisper</span></label>}</div>
      </section>}
      <div className="content-heading"><div><div className="eyebrow">{selectedId ? 'DOCUMENTO' : 'ATIVIDADE'}</div><h2>{selectedId ? 'Transcrição' : 'Processamento'}</h2></div><div className="content-tools"><button className="shortcut-button" onClick={() => setShowCreate(s => !s)}><Plus size={15}/>{showCreate ? 'Ocultar entrada' : 'Nova transcrição'}</button><span className="kbd-hint"><Command size={12}/> K para buscar</span></div></div>
      {visibleJobs.length > 0 && <section className="jobs-panel"><div className="jobs-title"><Radio size={15}/><span>Fila de processamento</span><span className="job-number">{activeJobCount}</span></div>{visibleJobs.map(job => { const isCanceling = cancelingJobIds.includes(job.job_id) || job.status === 'cancelling'; return <div className="job-row" key={job.job_id}><div className={`job-status-dot ${job.status === 'error' ? 'failed' : job.status === 'cancelled' ? 'cancelled' : ''}`}/><div className="job-main"><div className="job-name">{job.title}</div><div className="job-stage">{statusNames[job.status]}{job.error ? ` · ${job.error}` : ''}</div><div className="progress-track"><i style={{ width: `${job.progress}%` }}/></div></div><span className="job-percent">{job.progress}%</span>{!['done', 'error', 'cancelled'].includes(job.status) && <button className="cancel-job-button" disabled={isCanceling} onClick={() => cancelJob.mutate(job.job_id)}>{isCanceling ? <LoaderCircle className="spin" size={13}/> : <X size={13}/>}<span>{isCanceling ? 'Cancelando…' : 'Cancelar'}</span></button>}</div>})}</section>}
      {selectedId ? <TranscriptWorkspace item={detail.data} loading={detail.isLoading} error={detail.error} showRaw={showRaw} setShowRaw={setShowRaw} innerSearch={innerSearch} setInnerSearch={setInnerSearch} menu={menu} setMenu={setMenu} onCopy={async () => { const text = detail.data?.processed_markdown || detail.data?.raw_transcript; if (text) { await navigator.clipboard.writeText(text); notify('Texto copiado para a área de transferência') } }} onExport={fmt => { if (detail.data) { const a = document.createElement('a'); a.href = api.exportUrl(detail.data.id, fmt); a.download = `${detail.data.title.replace(/[^\p{L}\p{N}_-]/gu, '_')}.${fmt}`; a.click(); notify(`Exportando arquivo .${fmt}`) } }} onReprocess={() => { setRePreset(detail.data?.preset ?? 'study'); setShowReprocess(true) }} onDelete={() => { if (selectedId && window.confirm(`Excluir “${detail.data?.title ?? selected?.title}”? Esta ação não pode ser desfeita.`)) remove.mutate(selectedId) }}/>
        : <EmptyActivity jobs={jobs} onCreate={() => { setShowCreate(true); window.scrollTo({ top: 0, behavior: 'smooth' }) }} />}
      </div>
    </main>
    {showReprocess && <div className="modal-backdrop" onMouseDown={e => { if (e.target === e.currentTarget) setShowReprocess(false) }}><div className="modal"><div className="modal-icon"><RotateCcw size={18}/></div><button className="icon-button modal-close" onClick={() => setShowReprocess(false)}><X size={16}/></button><h3>Reprocessar transcrição</h3><p>A transcrição bruta será refinada novamente com as opções selecionadas.</p><label>Formato<select value={rePreset} onChange={e => setRePreset(e.target.value as PresetType)}>{presetOptions.map(p => <option key={p} value={p}>{presetNames[p]}</option>)}</select></label><label>Provedor<select value={reProvider} onChange={e => setReProvider(e.target.value as ProviderType)}><option value="auto">Automático</option><option value="groq">Groq</option><option value="google">Google</option><option value="none">Sem refinamento</option></select></label><div className="modal-buttons"><button className="secondary-button" onClick={() => setShowReprocess(false)}>Cancelar</button><button className="primary-button" disabled={reprocess.isPending} onClick={() => reprocess.mutate()}>{reprocess.isPending ? <LoaderCircle className="spin" size={15}/> : <RotateCcw size={15}/>}Reprocessar</button></div></div></div>}
    <div className="toast-stack">{toasts.map(toast => <div className={`toast ${toast.error ? 'toast-error' : ''}`} key={toast.id}>{toast.error ? <CircleAlert size={16}/> : <Check size={16}/>}<span>{toast.text}</span><button onClick={() => setToasts(prev => prev.filter(t => t.id !== toast.id))}><X size={14}/></button></div>)}</div>
  </div>
}

function HistoryItem({ item, active, onClick, onDelete }: { item: TranscriptionSummary; active: boolean; onClick: () => void; onDelete: () => void }) {
  return <div className={`history-item ${active ? 'selected' : ''}`}><button className="history-select" onClick={onClick}><span className={`source-mark ${item.source_type}`}>
    {item.source_type === 'youtube' ? <Youtube size={14}/> : <FileAudio2 size={14}/>}</span><span className="history-copy"><span className="history-title">{item.title}</span><span className="history-meta">{formatDate(item.created_at)}<i/> {presetNames[item.preset]}</span></span></button><button className="history-delete" onClick={onDelete} title="Excluir transcrição"><Trash2 size={14}/></button></div>
}

function TranscriptWorkspace({ item, loading, error, showRaw, setShowRaw, innerSearch, setInnerSearch, menu, setMenu, onCopy, onExport, onReprocess, onDelete }: { item: TranscriptionDetail | undefined; loading: boolean; error: Error | null; showRaw: boolean; setShowRaw: (v: boolean) => void; innerSearch: string; setInnerSearch: (v: string) => void; menu: boolean; setMenu: (v: boolean) => void; onCopy: () => void; onExport: (format: 'md' | 'txt' | 'pdf') => void; onReprocess: () => void; onDelete: () => void }) {
  const content = showRaw ? item?.raw_transcript : item?.processed_markdown || item?.raw_transcript
  const highlighted = useMemo(() => { if (!innerSearch.trim() || !content) return content; const escaped = innerSearch.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); return content.replace(new RegExp(`(${escaped})`, 'gi'), '⟦$1⟧') }, [content, innerSearch])
  return <section className="transcript-card">{loading ? <div className="detail-skeleton"><i/><i/><i/><i/><i/></div> : error ? <div className="load-error"><CircleAlert size={18}/><p>{error.message}</p></div> : item ? <>
    <div className="document-header"><div className="document-title-row"><span className={`source-mark large ${item.source_type}`} aria-label={sourceLabel(item.source_type)}>{item.source_type === 'youtube' ? <Youtube size={17}/> : <FileAudio2 size={17}/>}</span><div className="document-title-block"><h3>{item.title}</h3><div className="document-meta"><span className={`source-pill ${item.source_type}`}>{sourceLabel(item.source_type)}</span><span className="mono-meta"><Clock3 size={12}/>{formatDuration(item.duration_seconds)}</span><span className="meta-sep">·</span><span className="mono-meta">{item.language ?? 'Idioma não detectado'}</span><span className="meta-sep">·</span><span>{presetNames[item.preset]}</span>{metaString(item.metadata, 'provider') && <><span className="meta-sep">·</span><span className="provider-label">{metaString(item.metadata, 'provider')}</span></>}</div></div></div><div className="document-actions"><button className="action-button" title="Copiar texto" onClick={onCopy}><Copy size={15}/><span>Copiar</span></button><div className="export-wrap"><button className={`action-button ${menu ? 'active' : ''}`} onClick={() => setMenu(!menu)}><Download size={15}/><span>Exportar</span><ChevronDown size={13}/></button>{menu && <><button className="dismiss-menu" onClick={() => setMenu(false)} aria-label="Fechar menu"/><div className="export-menu"><div className="menu-caption">BAIXAR COMO</div>{(['md', 'txt', 'pdf'] as const).map(fmt => <button key={fmt} onClick={() => { setMenu(false); onExport(fmt) }}><FileText size={14}/><span>{fmt === 'md' ? 'Markdown' : fmt.toUpperCase()}</span><small>.{fmt}</small></button>)}</div></>}</div><button className="action-button" title="Reprocessar" onClick={onReprocess}><RotateCcw size={15}/><span>Reprocessar</span></button><button className="icon-button delete-document" title="Excluir transcrição" onClick={onDelete}><Trash2 size={15}/></button></div></div>
    <div className="document-toolbar"><div className="view-switch"><button className={!showRaw ? 'active' : ''} onClick={() => setShowRaw(false)}>Refinada</button><button className={showRaw ? 'active' : ''} onClick={() => setShowRaw(true)}>Original</button></div><label className="find-in-doc"><Search size={13}/><input value={innerSearch} onChange={e => setInnerSearch(e.target.value)} placeholder="Buscar neste texto"/><kbd>⌘ F</kbd></label><span className="word-count">{content?.trim() ? content.trim().split(/\s+/).length.toLocaleString('pt-BR') : 0} palavras</span></div>
    <div className="reading-area"><div className="reading-content">{highlighted ? <MarkdownText text={highlighted}/> : <div className="empty-transcript">{showRaw ? 'Transcrição bruta indisponível.' : 'Não há conteúdo nesta transcrição.'}</div>}</div></div>
    <div className="document-footer"><span><Sparkles size={13}/>{showRaw ? 'Texto original da transcrição' : item.processed_markdown ? 'Refinado com inteligência artificial' : 'Texto original · sem refinamento'}</span><span className="mono-meta">CRIADO EM {new Intl.DateTimeFormat('pt-BR', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(item.created_at)).toUpperCase()}</span></div>
  </> : null}</section>
}

function MarkdownText({ text }: { text: string }) {
  return <div className="markdown-body">{text.split(/\n{2,}/).map((block, i) => { const trimmed = block.trim(); if (!trimmed) return null; if (/^#{1,3}\s/.test(trimmed)) { const level = Math.min(trimmed.match(/^#+/)?.[0].length ?? 2, 3); const title = trimmed.replace(/^#{1,3}\s*/, ''); return level === 1 ? <h2 key={i}>{title}</h2> : level === 2 ? <h3 key={i}>{title}</h3> : <h4 key={i}>{title}</h4> }; if (/^[-*+]\s/m.test(trimmed)) return <ul key={i}>{trimmed.split('\n').map((line,j) => <li key={j}>{inline(line.replace(/^[-*+]\s*/, ''))}</li>)}</ul>; if (/^\d+\.\s/m.test(trimmed)) return <ol key={i}>{trimmed.split('\n').map((line,j) => <li key={j}>{inline(line.replace(/^\d+\.\s*/, ''))}</li>)}</ol>; if (/^>/.test(trimmed)) return <blockquote key={i}>{trimmed.replace(/^>\s?/gm, '')}</blockquote>; return <p key={i}>{inline(trimmed).map((part, j) => typeof part === 'string' ? part.split(/⟦(.*?)⟧/g).map((frag,k) => k % 2 ? <mark key={`${j}-${k}`}>{frag}</mark> : frag) : part)}</p> })}</div>
}
function inline(text: string): React.ReactNode[] {
   return text.split(/(`[^`]+`|\*\*[^*]+\*\*|\*[^*]+\*|\[[^\]]+\]\([^)]+\))/g).map((part,i) => part.startsWith('`') ? <code key={i}>{part.slice(1,-1)}</code> : part.startsWith('**') ? <strong key={i}>{part.slice(2,-2)}</strong> : part.startsWith('*') ? <em key={i}>{part.slice(1,-1)}</em> : part.startsWith('[') ? <a key={i} href={part.match(/\(([^)]+)\)/)?.[1]} target="_blank" rel="noreferrer">{part.match(/^\[([^\]]+)\]/)?.[1]}<ExternalLink size={11}/></a> : part) 
  }

function EmptyActivity({ jobs, onCreate }: { jobs: JobState[]; onCreate: () => void }) {
  const completed = jobs.filter(j => j.status === 'done').length
  return <div className="empty-state"><div className="empty-art"><div className="wave-bars">{[13,23,35,17,27,41,20,31,12,24,36,17,29,43,21,34,14,25,39,18,30].map((height,i) => <i key={i} style={{ height }}/>)}</div><div className="empty-core"><AudioLines size={25}/></div><span className="orbit orbit-one"/><span className="orbit orbit-two"/></div><div className="empty-eyebrow"><span/> WORKSPACE DE ÁUDIO</div><h3>{jobs.length ? 'Seu processamento está em andamento' : 'Tudo pronto para começar'}</h3><p>{jobs.length ? 'Acompanhe o progresso da sua mídia. Você pode continuar navegando enquanto ela é processada.' : 'Escolha um link do YouTube ou envie um arquivo de áudio para gerar sua primeira transcrição.'}</p><button className="primary-button empty-cta" onClick={onCreate}><Plus size={16}/>Nova transcrição</button><div className="empty-stats"><div><span>ARQUIVOS</span><strong>{completed.toString().padStart(2,'0')}</strong></div><i/><div><span>FORMATOS</span><strong>MP3 · MP4 · WAV</strong></div><i/><div><span>EXPORTAÇÃO</span><strong>MD · TXT · PDF</strong></div></div></div>
}
