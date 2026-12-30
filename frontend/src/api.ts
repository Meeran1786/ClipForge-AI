export type StageStatus = 'pending' | 'running' | 'done' | 'failed'
export type JobStatus = 'queued' | 'running' | 'paused' | 'done' | 'failed' | 'cancelled'

export interface Stage {
  name: string
  label: string
  status: StageStatus
  progress: number
  message: string | null
  attempts: number
}

export interface Job {
  id: number
  kind: string
  status: JobStatus
  project_id: number | null
  progress: number
  error: string | null
  created_at: string
  updated_at: string
  params?: Record<string, unknown>
  stages: Stage[]
  priority?: number
  queue_position?: number | null
  pausing?: boolean
}

export interface Media {
  duration: number | null
  width: number | null
  height: number | null
  fps: number | null
  video_codec: string | null
  audio_codec: string | null
  has_audio: boolean
  format: string | null
  size_bytes: number | null
}

export type RightsStatus = 'own' | 'licensed' | 'creator_permission' | 'pending' | 'not_authorized' | 'unverified'
/** What publishing goes by: the recorded status, or `invalid` / `expired` worked out from it. */
export type PublishStatus = RightsStatus | 'invalid' | 'expired'
export type SourceKind = 'local' | 'youtube' | 'twitch' | 'kick'
export type ProjectStatus = 'created' | 'processing' | 'ready' | 'needs_rights' | 'failed'

export interface SourceMeta {
  platform: string
  video_id: string | null
  title: string | null
  creator: string | null
  creator_url: string | null
  duration: number | null
  upload_date: string | null
  licence: string | null
  webpage_url: string | null
}

export interface AnalysisSummary {
  audio: { events: number; silences: number; silence_seconds: number } | null
  video: { cuts: number } | null
  transcript: {
    chunks_done: number
    lines: number
    language: string | null
    model: string | null
    done: boolean
  } | null
  moments: {
    found: number
    selected: number
    provider?: string
    visually_checked?: number
    visual_failed?: number
    note?: string
  } | null
  clips: {
    made: number
    not_valid: number
    duplicates_dropped: number
    multi_part_moments: number
    target_seconds: number
    mode: DurationMode
    split: boolean
  } | null
  captions: {
    made: number
    passed: number
    flagged_words: number
    preset: CaptionPreset
    enabled: boolean
  } | null
  music: { mode: MusicMode; with_music: number; without_music: number } | null
  framing: {
    layout: Layout
    layouts: Partial<Record<Layout, number>>
    detector: boolean
    facecam: { note: string } | null
    facecam_clips: number
    face_clips: number
  } | null
  final: { made: number; passed: number; encoder: string; folder: string } | null
}

export interface Moment {
  id: number
  rank: number
  start: number
  end: number
  peak: number
  category: string
  score: number
  subscores: Record<string, number>
  /** every score the moment has, AI and measured (context blends the AI with the transcript check) */
  parts: Record<string, number>
  measured: {
    context_code?: number
    context_notes?: string[]
    audio_quality?: number
    audio_detail?: { notes: string[] }
    visual_quality?: number
    visual_detail?: { notes: string[] }
  }
  flags: { no_dialogue?: boolean; reaction?: boolean; gameplay?: boolean }
  reason: string
  excerpt: string
  visual: string | null
  visual_checked: boolean
  source: 'ai_text' | 'signals'
  selected: boolean
}

export interface Weights {
  weights: Record<string, number>
  defaults: Record<string, number>
  meaning: Record<string, string>
  source: Record<string, 'ai' | 'measured' | 'ai+measured'>
  note: string
  model: 'v1' | 'v2' | 'v3'
  models: string[]
  v2: WeightSet
  v3: WeightSet
}

export interface WeightSet {
  weights: Record<string, number>
  defaults: Record<string, number>
  made_from: Record<string, number> | null
  made_at: string | null
  rule: string | null
}

export type LearningWindow = 'd7' | 'd28'
export type LearningMetric = 'views' | 'averageViewPercentage' | 'retention3s'
export interface LearningGroup {
  value: string
  n: number
  median: number | null
  min: number | null
  max: number | null
  rest: { n: number; median: number | null }
  enough: boolean
  needs: string | null
  finding?: string
  ratio?: number | null
}
export interface LearningReport {
  dimension: string
  label: string
  with_figures: number
  groups: LearningGroup[]
  findings: string[]
}
export interface LearningSuggestion {
  id: string
  kind: 'weight' | 'default'
  model?: string
  key: string
  change: string
  before: unknown
  after: unknown
  evidence: { text: string; n: number }
}
export interface LearningHistory {
  n: number
  at: string
  action: 'applied' | 'reverted'
  reverts?: number
  change: string
  evidence: { text: string; n: number }
}
export interface Experiment {
  id: number
  name: string
  dimension: string
  a: string
  b: string
  note: string
  status: 'running' | 'ended'
  started_at: string
  ends_at: string
  ended_at?: string
  days: number
  result: {
    arms: Record<'a' | 'b', { value: string; made: number; n: number; median: number | null }>
    shorts: number
    conclusion: string
  }
}
export interface Learning {
  window: LearningWindow
  metric: LearningMetric
  published: number
  with_figures: number
  thresholds: { insight: number; suggest: number; correlation: number }
  groups: LearningReport[]
  correlations: { part: string; n: number; rho: number | null; enough: boolean; needs: string | null }[]
  caution: string
  suggestions: LearningSuggestion[]
  history: LearningHistory[]
  strategy: { action: string; label: string; value: string; n: number; rest_n: number; text: string; evidence: string }[]
  experiments: Experiment[]
  active_experiment: number | null
  explanation: {
    patterns: { text: string; based_on: string }[]
    caveats: string[]
    by: string
    made_at: string
    sent: string
  } | null
  dimensions: Record<string, string>
}
export interface ExplainPreview {
  payload: unknown
  text: string
  hash: string
  shorts: number
  not_sent: string
}

export interface Signals {
  duration: number
  has_audio: boolean
  has_video: boolean
  loudness: number[]
  loudness_hop: number
  motion: number[]
  motion_hop: number
  silences: [number, number][]
  events: { t: number; kind: 'surge' | 'surge_after_silence'; rise_db: number }[]
  cuts: number[]
  fades: SceneEvent[]
  camera_moves: SceneEvent[]
}

/** A transition measured in the picture (never by the AI); confidence is 0-1 where it is known. */
export interface SceneEvent {
  kind: 'cut' | 'fade_out' | 'fade_in' | 'camera_move'
  start: number
  end: number
  source: 'measured'
  confidence: number | null
  picture_moves?: 'left' | 'right' | 'up' | 'down'
}

// ---- 11.5: manual clip editor ----

export type Transition = 'cut' | 'crossfade' | 'dip'
export interface ClipCamera { x: number; y: number; zoom: number; push_in: boolean | null }

export interface EditWord { s: number; e: number; w: string; p: number | null; fixed: string | null; in_clip: boolean }

export interface ClipEdits {
  edited: boolean
  problem: string | null
  layer: { start: number; end: number; words: Record<string, string>; cut_anyway: string[]; caption_style: CaptionStyle | null; music_gap_db: number | null; camera: ClipCamera | null; transition: Transition } | null
  start: number
  end: number
  duration: number
  segments: [number, number][]
  ai: { start: number; end: number; segments: [number, number][]; duration: number }
  words: EditWord[]
  video_duration: number | null
}

export interface EditCheck { problems: string[]; blocking: string[]; segments: [number, number][]; duration: number }

export interface ClipRevision {
  id: number; kind: 'ai' | 'edit' | 'restore'; created_at: string; note: string | null
  segments: [number, number][] | null; start: number | null; end: number | null; words_fixed: number
}

// ---- Agent Studio ----

export interface Colour { brightness: number; contrast: number; saturation: number; warmth: number }
export interface ColourLook { id: string; label: string; colour: Colour }
export type EffectKind = 'punch' | 'shake' | 'flash'
export type TextAnimation = 'pop' | 'slide' | 'fade' | 'typewriter' | 'words'
export type CaptionAnimation = 'pop' | 'slide' | 'fade' | 'build' | 'none'
export interface PieceEffect { kind: EffectKind; at: number }
export interface PieceText { text: string; delay: number; seconds: number; animation: TextAnimation; position: 'top' | 'centre' | 'bottom' }
export interface TimelinePiece {
  id: string; src_in: number; src_out: number; camera: ClipCamera | null; transition_in: Transition | null
  move: ClipCamera | null; effects: PieceEffect[]; text: PieceText | null; colour: Colour | null
}

export interface TimelineDoc {
  version: number
  video: { items: TimelinePiece[]; camera: ClipCamera | null; transition: Transition; colour: Colour | null }
  caption_style: CaptionStyle | null
  music_gap_db: number | null
}

export type TimelineOp =
  | { op: 'ADD_CLIP'; src_in: number; src_out: number; at?: number }
  | { op: 'TRIM_CLIP'; id: string; src_in?: number; src_out?: number }
  | { op: 'SPLIT_CLIP'; id: string; at: number }
  | { op: 'REMOVE_CLIP'; id: string }
  | { op: 'MOVE_CLIP'; id: string; to: number }
  | { op: 'SET_CAMERA'; id?: string; camera: ClipCamera | null }
  | { op: 'SET_TRANSITION'; id?: string; kind: Transition | null }
  | { op: 'SET_MOVE'; id: string; to: ClipCamera | null }
  | { op: 'SET_EFFECTS'; id: string; effects: PieceEffect[] }
  | { op: 'SET_TEXT'; id: string; text: PieceText | null }
  | { op: 'SET_COLOUR'; id?: string; colour: Colour | null }
  | { op: 'SET_CAPTION_STYLE'; style: CaptionStyle | null }
  | { op: 'SET_MUSIC_LEVEL'; gap_db: number | null }

export interface TimelineState {
  colours: (number[] | null)[]  // one per piece, for the draft: the renderer's own colour matrix
  looks: ColourLook[]
  timeline: TimelineDoc
  segments: [number, number][]
  duration: number
  can_undo: boolean
  can_redo: boolean
  notes: string[]
}

export interface RefusedOp { index?: number | null; op: string | null; what?: string; reason: string }

export interface TimelineCheck {
  ok: boolean
  timeline: TimelineDoc | null
  refused: RefusedOp[]
  problems: string[]
  duration?: number
  notes: string[]
  colours: (number[] | null)[]
}

export interface DirectorPlan {
  ok: boolean
  instruction: string
  preset: string | null
  summary: string
  pieces: { id: string; why: string; src_in: number; src_out: number; transition_in: Transition; zoom: number; said: string; move?: ClipCamera | null; effects?: PieceEffect[]; text?: PieceText | null; colour?: string | null }[]
  refused: RefusedOp[]
  problems: string[]
  duration: number | null
  notes: string[]
  not_possible: string[]
  usage: { model: string; requests: number; seconds: number; input_tokens: number | null; output_tokens: number | null } | null
  model: string | null
  stale: boolean
  applied: boolean
  replaces_your_edits: boolean
}

export interface DirectorState {
  job_id: number | null
  status: JobStatus | null
  error: string | null
  made_at?: string
  plan: DirectorPlan | null
  used: { plans: number; requests: number; input_tokens: number; output_tokens: number }
}

export interface StudioStep {
  name: string; label: string; status: StageStatus; attempts: number
  seconds: number | null; peak_mb: number | null
  ai: { model: string; requests: number; input_tokens: number | null; output_tokens: number | null } | null
}

export type StudioRun = { job_id: null } | {
  job_id: number
  status: JobStatus
  error: string | null
  made_at: string
  instruction: string
  clip_id: number | null
  summary: string | null
  not_possible: string[]
  notes: string[]
  refused: RefusedOp[]
  steps: StudioStep[]
  totals: { seconds: number; peak_mb: number | null; retries: number; requests: number; input_tokens: number; output_tokens: number }
}

export interface SceneTrack { id: number; start: number; end: number; samples: number; box: number[] }

export interface ClipPeople {
  tracks: SceneTrack[]
  people: { start: number; end: number; people: number }[]
  most_people: number
  usual_people: number
  samples: number
  speakers?: SpeakerGuess
}

export interface SpeakerGuess {
  available: boolean
  note: string
  method: string
  stretches: { start: number; end: number; track: number | null; confidence: number | null; result: string }[]
  by_track: { track: number; seconds: number; share: number }[]
}

export interface ProjectScene {
  note: string
  video: { available: boolean; measured?: boolean; note: string | null; cuts: SceneEvent[]; fades: SceneEvent[]; camera_moves: SceneEvent[] }
  clips: { id: number; rank: number; part: number | null; people: ClipPeople | null; note?: string;
           transitions: { cuts: SceneEvent[]; fades: SceneEvent[]; camera_moves: SceneEvent[] } | null }[]
}

export interface TranscriptLine {
  id: number
  start: number
  end: number
  text: string
  words?: { s: number; e: number; w: string }[] | null
}

export interface Transcript {
  language: string | null
  model: string | null
  done: boolean
  segments: TranscriptLine[]
}

export interface RightsRecord {
  rights_status: RightsStatus
  creator?: string
  rights_note?: string
  rights_expires?: string | null
  rights_restrictions?: string
}

export interface ProjectOptions {
  categories: string[]
  max_clips: number
  min_score: number
  target_duration: number
  duration_mode: DurationMode
  tolerance_pct: number
  split_parts: boolean
  max_parts: number
  context: ContextLevel
  trim_silence: boolean
  hook: 'auto' | 'story' | 'cold_open'
  caption_style: CaptionStyle
  music_mode: MusicMode
  music_gap_db: number
  layout: Layout
  zoom: boolean
  part_labels: boolean
  credit_tag: boolean
  required_hashtags?: string[]
  brand_profile_id?: number | null
}

export type WatermarkCorner = 'top_right' | 'top_left' | 'bottom_left'

export interface BrandFields {
  name: string
  creator_name: string
  caption_preset: CaptionPreset | null
  caption_font: string | null
  caption_color: string | null
  highlight_color: string | null
  layout: Layout | null
  title_tone: string
  thumbnail_font: string | null
  thumbnail_color: string | null
  watermark: { enabled: boolean; corner: WatermarkCorner; opacity: number; size: number }
}

export interface BrandProfile extends BrandFields {
  id: number
  logo: string | null
  has_logo: boolean
  fills: { caption_style?: Partial<CaptionStyle>; layout?: Layout }
  used_by: { id: number; title: string }[]
  updated_at: string
}

export type MusicMode = 'auto' | 'off' | 'always'
export type Layout = 'auto' | 'stacked' | 'full' | 'facecam_inset' | 'reaction' | 'split'

export const LAYOUT_LABEL: Record<Layout, string> = {
  auto: 'Automatic',
  stacked: 'Whole picture, stacked',
  full: 'Full screen',
  facecam_inset: 'Gameplay with facecam',
  reaction: 'Facecam reaction',
  split: 'Split screen',
}

export interface ClipFraming {
  requested: Layout | null
  layout: Exclude<Layout, 'auto'>
  layout_label: string
  reason: string
  subject: { kind: 'facecam' | 'face' | 'none'; share: number; note: string; facecam: number[] | null }
  samples: number
  detector: boolean
  follow: boolean
  follows_speaker?: boolean
  zoom_at: number | null
}

export interface ClipFinal {
  name: string
  exists: boolean
  size_bytes: number
  width: number
  height: number
  fps: number
  duration: number
  encoder: string
  layout: string
  loudness: { lufs: number | null; true_peak: number | null; gain_db?: number | null; target_lufs?: number }
  checks: { name: string; ok: boolean; detail: string; status?: QcStatus }[]
  passed: boolean
  score?: number
  qc?: QualityReport
  rendered_at: string
}

export type QcStatus = 'ok' | 'warn' | 'fail'

export interface QualityReport {
  score: number
  passed: boolean
  fails: number
  warnings: number
  checks: { name: string; label: string; status: QcStatus; detail: string }[]
  music_gap?: { gap_db: number; speech_db: number; music_in_speech_db: number }
}

export interface ClipMeta {
  title: string
  description: string
  hashtags: string[]
  pinned_comment: string
  by: string
  notes?: string[]
  edited: boolean
  written_at?: string
}

export interface ClipExport {
  folder: string
  video: string
  at: string
  anyway: boolean
}

export interface ExportResult {
  exported: { clip_id: number; rank: number; part: number; folder: string; video: string; files: string[] }[]
  refused: { clip_id: number; rank: number; part: number; reason: string }[]
  folder: string
}

export interface YouTubeStatus {
  client: boolean
  client_error: string | null
  cloud_project: string | null
  connected: boolean
  channel: { id: string; title: string; url: string } | null
  connected_at: string | null
  scopes: string[]
  defaults: { category_id: string; made_for_kids: boolean }
  categories: Record<string, string>
}

export interface ClipYouTube {
  video_id?: string
  url?: string
  studio_url?: string
  privacy?: 'private' | 'unlisted' | 'public'
  upload_status?: string
  channel?: string
  title?: string
  uploaded_at?: string
  published_at?: string | null
  state?: 'uploading' | 'uploaded' | 'removed' | 'scheduled' | null
  note?: string | null
  publish_at?: string | null
  planned_publish_at?: string | null
  schedule_note?: string | null
  scheduled_by?: 'auto' | 'owner' | null
  rejection?: string | null
  failure?: string | null
}

export interface StoryLine {
  id: string
  role: 'hook' | 'context' | 'reaction' | 'outro'
  text: string
  audio: string | null
  seconds: number | null
  at: number | null
  auto_at?: boolean
}

export interface Story {
  lines: StoryLine[]
  cards: { id: string; text: string; at: number; seconds: number }[]
  stickers: { id: string; sticker: string; at: number; seconds: number }[]
  drafted_at: string | null
  updated_at?: string
  contribution: { seconds: number; share: number; lines: number; cards: number; stickers: number }
  in_final: { seconds: number; lines: number } | null
  render_needed: boolean
  stickers_available: Record<string, { text: string; moods: string[] }>
}

export interface ScheduleStatus {
  settings: { enabled: boolean; auto: boolean; times: string[]; timezone: string; require_story: boolean }
  upcoming: {
    clip_id: number
    project_id: number
    project: string
    title: string | null
    publish_at: string
    past: boolean
    video_id: string | null
    url: string | null
    state: string | null
    note: string | null
  }[]
  next_slots: string[]
  connected: boolean
  horizon_hours: number
  max_per_day: number
}

/** An original video ClipForge downloaded, and whether it was or will be deleted to save space. */
export interface OriginalVideo {
  project_id: number
  title: string
  bytes: number
  exists: boolean
  removed_at: string | null
  freed: number | null
  remove_at: string | null
  blocker: string | null
}

export interface CleanupStatus {
  settings: { originals: boolean; shorts: boolean }
  hours: number
  originals: OriginalVideo[]
  shorts: { clip_id: number; project_id: number; title: string | null; remove_at: string }[]
}

export interface SocialPlatform {
  id: 'youtube' | 'instagram' | 'facebook' | 'linkedin' | 'x'
  name: string
  redirect_uri: string
  ready: boolean
}

export interface LinkedAccount {
  id: number
  platform: SocialPlatform['id']
  platform_name: string
  name: string
  url: string | null
  connected_at: string
  expires_at: string | null
  problem: string | null
}

export interface AccountsOverview {
  main_channel: { id: string; title: string; url: string } | null
  accounts: LinkedAccount[]
  platforms: SocialPlatform[]
}

export interface SocialPost {
  id: number
  clip_id: number | null
  project_id: number
  account_id: number
  platform: SocialPlatform['id']
  platform_name: string
  account_name: string
  state: 'scheduled' | 'sending' | 'set' | 'posted' | 'failed' | 'missed' | 'cancelled'
  due_at: string
  at_once: boolean
  title: string
  url: string | null
  note: string | null
  posted_at: string | null
}

export interface NewPosts {
  account_ids: number[]
  when: 'now' | 'slot' | 'at'
  at: string | null
  text: string
  x_text: string
  title: string
  confirm: boolean
  override: boolean
}

export interface PublishChecklist {
  items: { name: string; label: string; status: QcStatus; detail: string; overridable: boolean }[]
  passed: boolean
  passed_with_override: boolean
  fails: number
  warnings: number
  text_differs: boolean
}

export interface ShortRow extends Clip {
  project: { id: number; title: string; rights_status: RightsStatus; creator: string | null }
}

export interface Track {
  id: number
  title: string
  original_name: string | null
  duration: number
  bpm: number | null
  steady_beat: boolean
  loudness_db: number
  moods: string[]
  source: string | null
  licence_name: string | null
  licence_url: string | null
  licence_note: string | null
  attribution: string | null
  requires_attribution: boolean
  usable: boolean
  problems: string[]
  warnings: string[]
  added_at: string
  used_by: number
}

export interface TrackFields {
  title?: string
  moods?: string[]
  source?: string
  licence_name?: string
  licence_url?: string
  licence_note?: string
  attribution?: string
}

export interface MusicMeta {
  moods: { name: string; label: string }[]
  licences: { name: string; requires_attribution: boolean }[]
  category_moods: Record<string, string[]>
  audio_extensions: string[]
  min_gap_db: number
}

export interface ClipMusic {
  used: boolean
  mode: 'auto' | 'manual'
  reason: string
  track_id?: number
  title?: string
  mood?: string | null
  offset?: number
  loop?: boolean
  gain_db?: number
  open_db?: number
  gap_db?: number
  speech_db?: number | null
  level_basis?: string
  beat?: { anchor: number; beat_time: number; kind: 'downbeat' | 'beat'; error_ms: number } | null
  beat_note?: string | null
  licence_name?: string | null
  source?: string | null
  credit?: string | null
  measured?: {
    speech_db: number | null
    music_in_speech_db: number | null
    music_open_db: number | null
    gap_db: number | null
    required_gap_db: number
    ok: boolean
  }
}

export type CaptionPreset = 'viral' | 'bold' | 'minimal' | 'gaming' | 'reel' | 'podcast' | 'storytelling'

export interface CaptionStyle {
  preset: CaptionPreset
  font: string | null
  size: number | null
  text_color: string | null
  highlight_color: string | null
  outline: number | null
  shadow: number | null
  position: number | null
  uppercase: boolean | null
  words_per_line: number | null
  speed: number | null
  enabled: boolean
  profanity_filter?: boolean
  dim_unsure?: boolean
  translated?: boolean
  emoji?: boolean
  animation?: CaptionAnimation | null
}

export interface PresetValues {
  name: CaptionPreset
  label: string
  font: string
  size: number
  text_color: string
  highlight_color: string
  emphasis_color: string | null
  outline: number
  shadow: number
  position: number
  uppercase: boolean
  words_per_line: number
  animation: CaptionAnimation
  speed: number
}

export interface CaptionPresets {
  presets: PresetValues[]
  fonts: { name: string; file: string }[]
}

export interface CaptionLine {
  start: number
  end: number
  text: string
  words: { s: number; e: number; w: string; p: number }[]
}

export interface ShownText { at: number; seconds: number; text: string; position: string; note: string | null; overlaps: string[] }

export interface ClipCaptions {
  texts?: ShownText[]
  edited_words?: { t: number; heard: string; shown: string }[]
  passed: boolean
  word_count: number
  line_count: number
  checks: { name: string; ok: boolean; detail: string }[]
  flagged_words: { t: number; word: string; confidence: number }[]
  lines: CaptionLine[]
  style: CaptionStyle
  position?: number
  moved?: string | null
  face_share?: number
  label?: { text: string; where: string } | null
  tag?: { text: string; where: string } | null
  key_words?: string[]
  chosen_key_words?: string[]
  translated?: { language: string; by: string } | null
  emoji?: { shown: { start: number; end: number; code: string; word: string }[]; missing: string[] } | null
  translation?: { language: string; by: string; at: string; lines: { start: number; end: number; text: string }[] }
}

export type DurationMode = 'strict' | 'smart' | 'flexible'
export type ContextLevel = 'tight' | 'balanced' | 'full'

export interface ClipReport {
  requested_seconds: number
  actual_seconds: number
  mode: DurationMode
  first_word?: string | null
  last_word?: string | null
  sentence_complete?: boolean | null
  question_answered?: boolean
  event_complete?: boolean | null
  speakers_overlap_at_end?: boolean
  ending_quality?: number | null
  last_word_fully_inside?: boolean
  dead_air_removed?: number
  continues_from_previous?: boolean
  repeats_dialogue?: boolean
  skips_dialogue?: boolean
  reasons: string[]
  problems: string[]
  no_fit?: string
}

export interface Clip {
  id: number
  moment_id: number | null
  rank: number | null
  part: number
  parts: number
  start: number
  end: number
  duration: number
  category: string | null
  score: number | null
  valid: boolean
  report: ClipReport
  has_preview: boolean
  has_vertical: boolean
  edited?: boolean
  captions: ClipCaptions | null
  music: ClipMusic | null
  framing: ClipFraming | null
  final: ClipFinal | null
  meta: ClipMeta | null
  exported: ClipExport | null
  youtube: ClipYouTube | null
  export_blocker: string | null
  cleanup?: { remove_at: string | null; removed_at: string | null } | null
  status: 'cut' | 'rendered' | 'exported'
  review: 'pending' | 'approved' | 'rejected'
  overridden: boolean
  suggestions?: ClipSuggestions | null
}

export interface ClipSuggestions {
  hooks: string[]
  titles: string[]
  key_words?: string[]
  refused_titles: { text: string; problems: string[] }[]
  captions: { name: string; how: string }[]
  summary: string
  ending: string
  why_watch: string
  edges: {
    usable: boolean
    why: string | null
    core_start?: number
    core_end?: number
    start?: number
    end?: number
    duration?: number
    before?: { start: number; end: number }
  } | null
  by: string
  edited: boolean
  made_at?: string
  chosen_title?: string
  chosen_hook?: string
  edges_used?: boolean
}

export interface Project {
  id: number
  title: string
  source_kind: SourceKind
  source_url: string | null
  source_path: string | null
  creator: string | null
  rights_status: RightsStatus
  rights_note: string | null
  rights_expires: string | null
  rights_restrictions: string | null
  publish_status: PublishStatus
  options: ProjectOptions
  media: Media | null
  source_meta: SourceMeta | null
  analysis: AnalysisSummary
  has_thumbnail: boolean
  has_proxy: boolean
  has_audio_file: boolean
  download_blocker: string | null
  status: ProjectStatus
  status_detail: string | null
  clip_count: number
  created_at: string
  updated_at: string
}

export interface Stats {
  projects_total: number
  videos_processed: number
  clips_total: number
  clips_exported: number
  jobs_by_status: Partial<Record<JobStatus, number>>
  active_jobs: Job[]
  recent_projects: Project[]
}

export interface SystemInfo {
  version: string
  python: string
  os: string
  ffmpeg: string | null
  ffprobe: string | null
  data_dir: string
  disk_free_gb: number
  disk_total_gb: number
  gemini_route: string
  fonts_installed: number
  fonts_total: number
  ai_models: string
  speech_model: string
  categories: string[]
  video_extensions: string[]
}

export interface ThumbCandidate {
  t: number
  file: string
  score: number
  parts: { sharpness: number; brightness: number; face: number; clear: number }
  notes: string[]
  faces: number
}

export interface ThumbDesign {
  t: number
  text: string
  position: 'top' | 'centre' | 'bottom'
  font: string
  size: number
  text_color: string
  outline: number
  outline_color: string
  uppercase: boolean
  logo: string | null
}

export interface ThumbState {
  candidates: ThumbCandidate[]
  stale: boolean
  design: ThumbDesign | null
  files: Record<'landscape' | 'vertical', { width: number; height: number; bytes: number }> | Record<string, never>
  made_at: string | null
  youtube: { status: 'sent' | 'refused' | 'failed'; at: string; error?: string } | null
  video_id: string | null
  has_final: boolean
  duration: number | null
  defaults: ThumbDesign
  fonts: string[]
  logos: string[]
  not_measured: string
}

export interface NewProject {
  source: 'local' | 'url'
  path?: string
  url?: string
  title?: string
  creator?: string
  rights_status: RightsStatus
  rights_note?: string
  rights_expires?: string | null
  rights_restrictions?: string
  options: ProjectOptions
  permission_id?: number
  allow_duplicate?: boolean
}

export type StreamerStatus =
  | 'looking_up' | 'no_contact' | 'queued' | 'sent' | 'followed_up' | 'replied'
  | 'approved' | 'declined' | 'no_reply' | 'bounced' | 'failed' | 'paused'

export interface Streamer {
  id: number
  url: string
  platform: 'youtube' | 'twitch' | 'kick'
  handle: string | null
  name: string | null
  followers: number | null
  channel_url: string | null
  links: { url: string; found: string }[]
  emails: { email: string; found: string }[]
  contact_email: string | null
  status: StreamerStatus
  status_detail: string | null
  subject: string | null
  body: string | null
  sent_at: string | null
  followup_at: string | null
  followup_due: boolean  // a follow-up is ready; it goes only when the owner presses Send follow-up
  reply: { from: string; date: string; snippet: string; text: string } | null
  evidence: string | null
  conditions: string | null
  decided_at: string | null
  created_at: string
}

export interface OutreachSettings {
  daily_limit: number
  spacing_minutes: number
  followup_days: number
  close_days: number
  sender_name: string
  channel_name: string
  channel_url: string
  subject: string
  body: string
  followup_body: string
}

export interface OutreachStatus {
  client: boolean
  connected: boolean
  address: string | null
  settings: OutreachSettings
  channel_name: string
  channel_url: string
  missing: string | null
  sent_last_day: number
  last_error: string | null
  last_tick: string | null
  counts: Partial<Record<StreamerStatus, number>>
}

export interface ApprovedStreamer {
  id: number
  name: string
  platform: string
  channel_url: string | null
  conditions: string | null
  note: string
}

export interface TitleSpec {
  enabled: boolean
  text: string
  subtitle: string
  seconds: number
  font: string
  size: number
  text_color: string
  subtitle_color: string
  outline: number
  outline_color: string
  shadow: number
  background: 'none' | 'box' | 'band'
  background_color: string
  background_opacity: number
  position: 'top' | 'centre' | 'bottom'
  animation_in: 'pop' | 'fade' | 'slide' | 'none'
  animation_out: 'fade' | 'slide' | 'none'
  uppercase: boolean
  accent_bar: boolean
  logo: string | null
}

export interface TitlePlaced {
  shown: boolean
  seconds: number
  requested: string
  position: string
  size: number
  moved: string | null
  face_share: number
  overlaps: string[]
  box: [number, number, number, number]
}

export interface TitleState {
  title: TitleSpec
  active: boolean
  updated_at: string | null
  in_preview: TitlePlaced | null
  in_final: TitlePlaced | null
  render_needed: boolean
  length: number
  defaults: TitleSpec
  presets: Record<string, Partial<TitleSpec> & { label: string }>
  fonts: string[]
  logos: string[]
  limits: { seconds: [number, number]; size: [number, number] }
}

export class ApiError extends Error {
  status: number
  body: unknown
  constructor(message: string, status: number, body?: unknown) {
    super(message)
    this.status = status
    this.body = body
  }
}


// ---- Phase 12: analytics and performance -------------------------------------------------------

export type FigureSource = 'actual' | 'estimated' | 'unavailable'

export interface Figure {
  value: number | null
  source: FigureSource
  n?: number
  of?: number
  note?: string
}

export interface AnalyticsState {
  enabled: boolean
  connected: boolean
  state: { last_fetch?: string; last_error?: string | null; last_error_at?: string }
}

export interface DayFigures {
  day: string
  metrics: Record<string, number | null> & { subscriberCount_why?: string | null }
  sources: Record<string, FigureSource>
}

export interface PerformanceShort {
  clip_id: number
  project_id: number
  project: string
  title: string
  video_id: string
  url: string | null
  category: string | null
  score: number | null
  status: string
  public_since: string | null
  age_days: number | null
  too_new: boolean
  fetched: string | null
  metrics: Record<string, number | null>
  sources: Record<string, FigureSource>
  views_per_day: Figure
}

export interface Performance {
  analytics: AnalyticsState
  counts: { generated: number; approved: number; uploaded: number; scheduled: number; public: number }
  cards: Record<string, Figure>
  shorts: PerformanceShort[]
  best: PerformanceShort[]
  worst: PerformanceShort[]
  ranked: number
  series: DayFigures[]
  totals: DayFigures | null
  too_new_days: number
  has_data: boolean
}

export interface ThresholdProgress {
  label: string
  target: number
  days: number
  current: number | null
  source: FigureSource
  percent: number | null
  remaining: number | null
  needed_per_day?: number
  per_day_now?: number | null
  met?: boolean
}

export interface MonetizationProgram {
  id: string
  group: 'entry' | 'ongoing'
  name: string
  from: string | null
  until: string | null
  source: string
  note: string | null
  applies: 'current' | 'upcoming' | 'ended'
  subscribers?: ThresholdProgress
  uploads?: ThresholdProgress
  paths: ThresholdProgress[]
}

export interface Monetization {
  as_of: string | null
  last_checked: string
  check_again: boolean
  stale_days: number
  sources: string[]
  programs: MonetizationProgram[]
  disclaimer: string
}

export interface DailyClip {
  clip_id: number
  project_id: number
  project: string
  score: number | null
  category: string | null
  title: string | null
  duration: number | null
  quality?: number | null
}

export interface Daily {
  date: string
  target: { per_day: number; today: number; note: string }
  candidates: { moment_id: number; project_id: number; project: string; score: number; category: string;
    start: number; end: number; reason: string; excerpt: string }[]
  review: DailyClip[]
  review_total: number
  ready: DailyClip[]
  ready_total: number
  scheduled: { clip_id: number; project_id: number; project: string; title: string | null; publish_at: string }[]
  recent: PerformanceShort[]
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, {
      ...init,
      headers: init?.body ? { 'Content-Type': 'application/json' } : undefined,
    })
  } catch {
    throw new ApiError('Cannot reach ClipForge. Is the app still running?', 0)
  }
  if (res.status === 204) return undefined as T
  const body: unknown = await res.json().catch(() => null)
  if (!res.ok) {
    const message =
      body && typeof body === 'object' && 'error' in body && typeof body.error === 'string'
        ? body.error
        : `Request failed (${res.status})`
    throw new ApiError(message, res.status, body)
  }
  return body as T
}

const post = <T,>(path: string, body?: unknown) =>
  request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })

export const api = {
  stats: () => request<Stats>('/api/stats'),
  system: () => request<SystemInfo>('/api/system/info'),
  pickFile: () => post<{ path: string | null }>('/api/system/pick-file'),
  defaults: () => request<ProjectOptions>('/api/settings/defaults'),
  saveDefaults: (o: ProjectOptions) =>
    request<ProjectOptions>('/api/settings/defaults', { method: 'PUT', body: JSON.stringify(o) }),
  projects: () => request<Project[]>('/api/projects'),
  project: (id: number) => request<Project>(`/api/projects/${id}`),
  createProject: (p: NewProject) => post<Project>('/api/projects', p),
  cleanup: () => request<CleanupStatus>('/api/settings/cleanup'),
  saveCleanup: (v: Partial<CleanupStatus['settings']>) =>
    request<CleanupStatus>('/api/settings/cleanup', { method: 'PUT', body: JSON.stringify(v) }),
  original: (id: number) => request<OriginalVideo>(`/api/projects/${id}/original`),
  deleteOriginal: (id: number) => request<OriginalVideo>(`/api/projects/${id}/original`, { method: 'DELETE' }),
  originalAgain: (id: number) => post<Project>(`/api/projects/${id}/original`),
  deleteShortFile: (projectId: number, clipId: number) =>
    request<Clip>(`/api/projects/${projectId}/clips/${clipId}/final`, { method: 'DELETE' }),
  deleteProject: (id: number) => request<void>(`/api/projects/${id}`, { method: 'DELETE' }),
  updateRights: (id: number, r: RightsRecord) =>
    request<Project>(`/api/projects/${id}/rights`, { method: 'PATCH', body: JSON.stringify(r) }),
  attachFile: (id: number, path: string) => post<Project>(`/api/projects/${id}/attach`, { path }),
  signals: (id: number) => request<Signals>(`/api/projects/${id}/signals`),
  scene: (id: number) => request<ProjectScene>(`/api/projects/${id}/scene`),
  transcript: (id: number) => request<Transcript>(`/api/projects/${id}/transcript`),
  analyze: (id: number) => post<Project>(`/api/projects/${id}/analyze`),
  moments: (id: number) => request<Moment[]>(`/api/projects/${id}/moments`),
  detect: (id: number) => post<Project>(`/api/projects/${id}/detect`),
  updateOptions: (id: number, o: ProjectOptions) =>
    request<Project>(`/api/projects/${id}/options`, { method: 'PATCH', body: JSON.stringify(o) }),
  clips: (id: number) => request<Clip[]>(`/api/projects/${id}/clips`),
  cut: (id: number) => post<Project>(`/api/projects/${id}/cut`),
  reviewClip: (projectId: number, clipId: number, review: Clip['review'], override = false) =>
    request<Clip>(`/api/projects/${projectId}/clips/${clipId}`, {
      method: 'PATCH',
      body: JSON.stringify({ review, override }),
    }),
  tracks: () => request<Track[]>('/api/music'),
  musicMeta: () => request<MusicMeta>('/api/music/meta'),
  pickAudio: () => post<{ path: string | null }>('/api/system/pick-audio'),
  importTrack: (t: TrackFields & { path: string }) => post<Track>('/api/music/import', t),
  updateTrack: (id: number, t: TrackFields) =>
    request<Track>(`/api/music/${id}`, { method: 'PATCH', body: JSON.stringify(t) }),
  deleteTrack: (id: number, force = false) =>
    request<void>(`/api/music/${id}${force ? '?force=true' : ''}`, { method: 'DELETE' }),
  setClipMusic: (projectId: number, clipId: number, mode: 'auto' | 'none' | 'track', trackId?: number) =>
    request<Clip>(`/api/projects/${projectId}/clips/${clipId}/music`, {
      method: 'PATCH',
      body: JSON.stringify({ mode, track_id: trackId ?? null }),
    }),
  captionPresets: () => request<CaptionPresets>('/api/captions/presets'),
  setClipLayout: (projectId: number, clipId: number, layout: Layout) =>
    request<Clip>(`/api/projects/${projectId}/clips/${clipId}/framing`, {
      method: 'PATCH',
      body: JSON.stringify({ layout }),
    }),
  renderFinal: (projectId: number, clipIds?: number[]) =>
    request<Project>(`/api/projects/${projectId}/render-final`, {
      method: 'POST',
      body: JSON.stringify({ clip_ids: clipIds ?? null }),
    }),
  shorts: () => request<ShortRow[]>('/api/shorts'),
  youtube: () => request<YouTubeStatus>('/api/youtube'),
  youtubeClient: (path: string) => post<YouTubeStatus>('/api/youtube/client', { path }),
  youtubeConnect: () => post<{ url: string }>('/api/youtube/connect'),
  youtubeDisconnect: () => post<YouTubeStatus>('/api/youtube/disconnect'),
  youtubeDefaults: (d: YouTubeStatus['defaults']) =>
    request<YouTubeStatus>('/api/youtube/defaults', { method: 'PUT', body: JSON.stringify(d) }),
  uploadShorts: (projectId: number, clipIds: number[], override = false) =>
    post<Project>(`/api/projects/${projectId}/upload`, { clip_ids: clipIds, override }),
  publishShort: (projectId: number, clipId: number, privacy: 'public' | 'unlisted' | 'private', title: string) =>
    post<Clip>(`/api/projects/${projectId}/clips/${clipId}/publish`, { privacy, title, confirm: true }),
  accounts: () => request<AccountsOverview>('/api/accounts'),
  saveAccountKeys: (platform: 'instagram' | 'linkedin' | 'x', client_id: string, client_secret: string) =>
    request<AccountsOverview>(`/api/accounts/keys/${platform}`, { method: 'PUT', body: JSON.stringify({ client_id, client_secret }) }),
  connectAccount: (platform: SocialPlatform['id']) => post<{ url: string }>(`/api/accounts/connect/${platform}`),
  unlinkAccount: (id: number) => request<AccountsOverview>(`/api/accounts/${id}`, { method: 'DELETE' }),
  posts: () => request<SocialPost[]>('/api/posts'),
  postText: (projectId: number, clipId: number) =>
    request<{ text: string; x_text: string; title: string }>(`/api/projects/${projectId}/clips/${clipId}/post-text`),
  makePosts: (projectId: number, clipId: number, body: NewPosts) =>
    post<SocialPost[]>(`/api/projects/${projectId}/clips/${clipId}/posts`, body),
  xCheck: (text: string) => post<{ length: number; limit: number; links: number; price: number }>('/api/posts/x-check', { text }),
  retryPost: (id: number) => post<SocialPost>(`/api/posts/${id}/retry`),
  cancelPost: (id: number) => request<SocialPost>(`/api/posts/${id}`, { method: 'DELETE' }),
  schedule: () => request<ScheduleStatus>('/api/schedule'),
  title: (projectId: number, clipId: number) => request<TitleState>(`/api/projects/${projectId}/clips/${clipId}/title`),
  saveTitle: (projectId: number, clipId: number, t: TitleSpec) =>
    request<TitleState>(`/api/projects/${projectId}/clips/${clipId}/title`, { method: 'PUT', body: JSON.stringify(t) }),
  titlePreview: async (projectId: number, clipId: number, t: TitleSpec, at: number): Promise<{ url: string; moved: string | null }> => {
    const res = await fetch(`/api/projects/${projectId}/clips/${clipId}/title/preview`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: t, at }),
    })
    if (!res.ok) {
      const body: unknown = await res.json().catch(() => null)
      const msg = body && typeof body === 'object' && 'error' in body && typeof body.error === 'string' ? body.error : `Preview failed (${res.status})`
      throw new ApiError(msg, res.status)
    }
    return { url: URL.createObjectURL(await res.blob()), moved: res.headers.get('X-Title-Moved') }
  },
  uploadTitleLogo: async (projectId: number, file: File): Promise<{ logo: string; logos: string[] }> => {
    const form = new FormData()
    form.append('file', file)
    const res = await fetch(`/api/projects/${projectId}/title/logo`, { method: 'POST', body: form })
    const body: unknown = await res.json().catch(() => null)
    if (!res.ok) {
      const msg = body && typeof body === 'object' && 'error' in body && typeof body.error === 'string' ? body.error : `Upload failed (${res.status})`
      throw new ApiError(msg, res.status)
    }
    return body as { logo: string; logos: string[] }
  },
  titleLogoUrl: (projectId: number, name: string) => `/api/projects/${projectId}/title/logo/${encodeURIComponent(name)}`,
  brands: () => request<BrandProfile[]>('/api/brand'),
  createBrand: (b: BrandFields) => post<BrandProfile>('/api/brand', b),
  updateBrand: (id: number, b: Partial<BrandFields>) =>
    request<BrandProfile>(`/api/brand/${id}`, { method: 'PATCH', body: JSON.stringify(b) }),
  deleteBrand: (id: number, confirm = false) =>
    request<{ deleted: number }>(`/api/brand/${id}${confirm ? '?confirm=true' : ''}`, { method: 'DELETE' }),
  uploadBrandLogo: async (id: number, file: File): Promise<BrandProfile> => {
    const form = new FormData()
    form.append('file', file)
    const res = await fetch(`/api/brand/${id}/logo`, { method: 'POST', body: form })
    const body: unknown = await res.json().catch(() => null)
    if (!res.ok) {
      const msg = body && typeof body === 'object' && 'error' in body && typeof body.error === 'string' ? body.error : `Upload failed (${res.status})`
      throw new ApiError(msg, res.status)
    }
    return body as BrandProfile
  },
  brandLogoUrl: (id: number, v: string) => `/api/brand/${id}/logo?v=${encodeURIComponent(v)}`,
  clipEdits: (projectId: number, clipId: number) => request<ClipEdits>(`/api/projects/${projectId}/clips/${clipId}/edits`),
  checkEdits: (projectId: number, clipId: number, start: number, end: number) =>
    post<EditCheck>(`/api/projects/${projectId}/clips/${clipId}/edits/validate`, { start, end }),
  saveEdits: (projectId: number, clipId: number, body: { start: number; end: number; words: Record<string, string>; cut_anyway: boolean; caption_style: CaptionStyle | null; music_gap_db: number | null; camera: ClipCamera | null; transition: Transition }) =>
    request<{ job: Job; recorded_problems: string[] }>(`/api/projects/${projectId}/clips/${clipId}/edits`, { method: 'PUT', body: JSON.stringify(body) }),
  timeline: (projectId: number, clipId: number) => request<TimelineState>(`/api/projects/${projectId}/clips/${clipId}/timeline`),
  checkTimeline: (projectId: number, clipId: number, ops: TimelineOp[]) =>
    post<TimelineCheck>(`/api/projects/${projectId}/clips/${clipId}/timeline/check`, { ops }),
  applyTimeline: (projectId: number, clipId: number, ops: TimelineOp[], cutAnyway: boolean) =>
    post<TimelineState>(`/api/projects/${projectId}/clips/${clipId}/timeline/ops`, { ops, cut_anyway: cutAnyway }),
  stepTimeline: (projectId: number, clipId: number, to: 'undo' | 'redo') =>
    post<TimelineState>(`/api/projects/${projectId}/clips/${clipId}/timeline/${to}`),
  transcriptWords: (id: number) => request<Transcript>(`/api/projects/${id}/transcript?words=true`),
  directorPresets: () => request<{ id: string; name: string; how: string }[]>('/api/projects/director/presets'),
  director: (projectId: number, clipId: number) => request<DirectorState>(`/api/projects/${projectId}/clips/${clipId}/director`),
  planEdit: (projectId: number, clipId: number, instruction: string, preset: string | null) =>
    post<Job>(`/api/projects/${projectId}/clips/${clipId}/director/plan`, { instruction, preset }),
  studioRun: (projectId: number) => request<StudioRun>(`/api/projects/${projectId}/studio/run`),
  startStudioRun: (projectId: number, instruction: string, preset: string | null) =>
    post<Job>(`/api/projects/${projectId}/studio/run`, { instruction, preset }),
  applyPlan: (projectId: number, clipId: number, jobId: number, cutAnyway: boolean) =>
    post<TimelineState>(`/api/projects/${projectId}/clips/${clipId}/director/apply`, { job_id: jobId, cut_anyway: cutAnyway }),
  clipRevisions: (projectId: number, clipId: number) => request<ClipRevision[]>(`/api/projects/${projectId}/clips/${clipId}/revisions`),
  restoreClip: (projectId: number, clipId: number, to: 'ai' | 'revision', revisionId?: number) =>
    post<{ job: Job }>(`/api/projects/${projectId}/clips/${clipId}/restore`, { to, revision_id: revisionId ?? null }),
  setKeyWords: (projectId: number, clipId: number, words: string[]) =>
    request<{ key_words: string[]; not_said: string[] }>(`/api/projects/${projectId}/clips/${clipId}/key-words`,
      { method: 'PUT', body: JSON.stringify({ words }) }),
  translate: (projectId: number, language: string, clipIds: number[]) =>
    post<Job>(`/api/projects/${projectId}/translate`, { language, consent: true, clip_ids: clipIds }),
  deleteTranslation: (projectId: number, clipId: number) =>
    request<{ deleted: boolean }>(`/api/projects/${projectId}/clips/${clipId}/translation`, { method: 'DELETE' }),
  thumbnail: (projectId: number, clipId: number) =>
    request<ThumbState>(`/api/projects/${projectId}/clips/${clipId}/thumbnail`),
  thumbnailCandidates: (projectId: number, clipId: number) =>
    post<ThumbState>(`/api/projects/${projectId}/clips/${clipId}/thumbnail/candidates`),
  saveThumbnail: (projectId: number, clipId: number, d: ThumbDesign) =>
    request<ThumbState>(`/api/projects/${projectId}/clips/${clipId}/thumbnail`, { method: 'PUT', body: JSON.stringify(d) }),
  sendThumbnail: (projectId: number, clipId: number) =>
    post<ThumbState>(`/api/projects/${projectId}/clips/${clipId}/thumbnail/youtube`),
  thumbFrameUrl: (projectId: number, clipId: number, file: string) =>
    `/api/projects/${projectId}/clips/${clipId}/thumbnail/frames/${file}`,
  thumbImageUrl: (projectId: number, clipId: number, format: 'landscape' | 'vertical', v: string) =>
    `/api/projects/${projectId}/clips/${clipId}/thumbnail.jpg?format=${format}&v=${encodeURIComponent(v)}`,
  story: (projectId: number, clipId: number) => request<Story>(`/api/projects/${projectId}/clips/${clipId}/story`),
  draftStory: (projectId: number, clipId: number) => post<Story>(`/api/projects/${projectId}/clips/${clipId}/story/draft`),
  saveStory: (projectId: number, clipId: number, s: unknown) =>
    request<Story>(`/api/projects/${projectId}/clips/${clipId}/story`, { method: 'PUT', body: JSON.stringify(s) }),
  uploadStoryTake: async (projectId: number, clipId: number, lineId: string, blob: Blob): Promise<Story> => {
    const form = new FormData()
    form.append('file', blob, blob.type.includes('mp4') ? 'take.m4a' : 'take.webm')
    const res = await fetch(`/api/projects/${projectId}/clips/${clipId}/story/lines/${lineId}/audio`, { method: 'POST', body: form })
    const body = (await res.json().catch(() => null)) as { error?: string } | null
    if (!res.ok) throw new ApiError(body?.error ?? `Request failed (${res.status})`, res.status)
    return body as unknown as Story
  },
  deleteStoryTake: (projectId: number, clipId: number, lineId: string) =>
    request<Story>(`/api/projects/${projectId}/clips/${clipId}/story/lines/${lineId}/audio`, { method: 'DELETE' }),
  storyTakeUrl: (projectId: number, clipId: number, lineId: string, v: number | null) =>
    `/api/projects/${projectId}/clips/${clipId}/story/lines/${lineId}/audio?v=${v ?? 0}`,
  importMusicFolder: (folder: string) =>
    post<{ added: Track[]; skipped: { file: string; reason: string }[] }>('/api/music/import-folder', { folder }),
  putSchedule: (s: Partial<ScheduleStatus['settings']>) =>
    request<ScheduleStatus>('/api/schedule', { method: 'PUT', body: JSON.stringify(s) }),
  scheduleShort: (projectId: number, clipId: number, at?: string) =>
    post<Clip>(`/api/projects/${projectId}/clips/${clipId}/schedule`, { confirm: true, at: at ?? null }),
  unscheduleShort: (projectId: number, clipId: number) =>
    request<Clip>(`/api/projects/${projectId}/clips/${clipId}/schedule`, { method: 'DELETE' }),
  publishChecklist: (projectId: number, clipId: number) =>
    request<PublishChecklist>(`/api/projects/${projectId}/clips/${clipId}/publish-checklist`),
  sendTextToYouTube: (projectId: number, clipId: number) =>
    post<Clip>(`/api/projects/${projectId}/clips/${clipId}/youtube-text`),
  refreshShort: (projectId: number, clipId: number) =>
    post<Clip>(`/api/projects/${projectId}/clips/${clipId}/youtube-refresh`),
  editClipText: (
    projectId: number,
    clipId: number,
    text: { title: string; description: string; hashtags: string[]; pinned_comment: string },
  ) => request<Clip>(`/api/projects/${projectId}/clips/${clipId}/meta`, { method: 'PATCH', body: JSON.stringify(text) }),
  writeAgain: (projectId: number, clipIds: number[]) =>
    request<Project>(`/api/projects/${projectId}/metadata`, { method: 'POST', body: JSON.stringify({ clip_ids: clipIds }) }),
  exportShorts: (projectId: number, clipIds?: number[], override = false) =>
    request<ExportResult>(`/api/projects/${projectId}/export`, {
      method: 'POST',
      body: JSON.stringify({ clip_ids: clipIds ?? null, override }),
    }),
  openExports: (projectId?: number) =>
    post<{ folder: string }>(`/api/system/open-exports${projectId ? `?project_id=${projectId}` : ''}`),
  updateCaptions: (projectId: number, style: CaptionStyle) =>
    request<Project>(`/api/projects/${projectId}/captions`, { method: 'PATCH', body: JSON.stringify(style) }),
  weights: () => request<Weights>('/api/settings/weights'),
  saveWeights: (w: Record<string, number>, model: 'v1' | 'v2' | 'v3' = 'v1') =>
    request<Weights>(`/api/settings/weights?model=${model}`, { method: 'PUT', body: JSON.stringify(w) }),
  setScoreModel: (model: 'v1' | 'v2' | 'v3') =>
    request<Weights>('/api/settings/score-model', { method: 'PUT', body: JSON.stringify({ model }) }),
  jobs: (projectId?: number) =>
    request<Job[]>(projectId === undefined ? '/api/jobs' : `/api/jobs?project_id=${projectId}`),
  selfTest: (stageSeconds: number) => post<Job>('/api/jobs/selftest', { stage_seconds: stageSeconds }),
  cancelJob: (id: number) => post<Job>(`/api/jobs/${id}/cancel`),
  retryJob: (id: number) => post<Job>(`/api/jobs/${id}/retry`),
  pauseJob: (id: number) => post<Job>(`/api/jobs/${id}/pause`),
  resumeJob: (id: number) => post<Job>(`/api/jobs/${id}/resume`),
  setJobPriority: (id: number, priority: number) => post<Job>(`/api/jobs/${id}/priority`, { priority }),
  createProjects: (body: Omit<NewProject, 'source' | 'path' | 'url' | 'title'> & {
    items: { source: 'local' | 'url'; path?: string; url?: string }[]
  }) => post<{ created: Project[]; skipped: { item: { path?: string; url?: string }; reason: string; duplicate: boolean }[] }>('/api/projects/batch', body),
  outreach: () => request<OutreachStatus>('/api/outreach'),
  outreachSettings: (s: Partial<OutreachSettings>) =>
    request<OutreachStatus>('/api/outreach/settings', { method: 'PUT', body: JSON.stringify(s) }),
  outreachPreview: (s: Partial<OutreachSettings>) =>
    post<{ subject: string; body: string; followup: string }>('/api/outreach/preview', s),
  gmailConnect: () => post<{ url: string }>('/api/gmail/connect'),
  gmailDisconnect: () => post<OutreachStatus>('/api/gmail/disconnect'),
  streamers: () => request<Streamer[]>('/api/streamers'),
  approvedStreamers: () => request<ApprovedStreamer[]>('/api/streamers/approved'),
  addStreamer: (url: string, email?: string) => post<Streamer>('/api/streamers', { url, email: email || null }),
  addStreamers: (text: string) =>
    post<{ added: Streamer[]; skipped: { line: string; reason: string }[] }>('/api/streamers/bulk', { text }),
  editStreamer: (id: number, s: { contact_email?: string; subject?: string; body?: string }) =>
    request<Streamer>(`/api/streamers/${id}`, { method: 'PATCH', body: JSON.stringify(s) }),
  sendStreamer: (id: number) => post<Streamer>(`/api/streamers/${id}/send`),
  checkStreamer: (id: number) => post<Streamer>(`/api/streamers/${id}/check`),
  followupStreamer: (id: number) => post<Streamer>(`/api/streamers/${id}/followup`),
  performance: () => request<Performance>('/api/analytics/performance'),
  learning: (window: LearningWindow, metric: LearningMetric) =>
    request<Learning>(`/api/learning?window=${window}&metric=${metric}`),
  applyLearning: (id: string, window: LearningWindow, metric: LearningMetric) =>
    post<{ applied: LearningHistory }>('/api/learning/apply', { id, window, metric }),
  revertLearning: (n: number) => post<{ reverted: LearningHistory }>(`/api/learning/history/${n}/revert`),
  explainPreview: (window: LearningWindow, metric: LearningMetric) =>
    request<ExplainPreview>(`/api/learning/explain/preview?window=${window}&metric=${metric}`),
  explain: (hash: string, window: LearningWindow, metric: LearningMetric) =>
    post<Job>('/api/learning/explain', { consent: true, hash, window, metric }),
  deleteExplanation: () => request<{ deleted: boolean }>('/api/learning/explain', { method: 'DELETE' }),
  startExperiment: (e: { name: string; dimension: string; a: string; b: string; days: number; note: string }) =>
    post<Experiment>('/api/learning/experiments', e),
  endExperiment: (id: number) => post<Experiment>(`/api/learning/experiments/${id}/end`),
  suggestHooks: (projectId: number, clipIds: number[]) =>
    post<Job>(`/api/projects/${projectId}/suggest-hooks`, { clip_ids: clipIds }),
  editSuggestions: (projectId: number, clipId: number, edit: Partial<Pick<ClipSuggestions, 'hooks' | 'titles' | 'summary' | 'ending' | 'why_watch'>>) =>
    request<Clip>(`/api/projects/${projectId}/clips/${clipId}/suggestions`, { method: 'PATCH', body: JSON.stringify(edit) }),
  useSuggestion: (projectId: number, clipId: number, kind: 'title' | 'hook' | 'edges' | 'edges_undo', text?: string) =>
    post<Clip & { note: string | null }>(`/api/projects/${projectId}/clips/${clipId}/suggestions/use`, { kind, text }),
  monetization: () => request<Monetization>('/api/analytics/monetization'),
  daily: () => request<Daily>('/api/analytics/daily'),
  setDailyTarget: (per_day: number) =>
    request<Daily>('/api/analytics/daily/target', { method: 'PUT', body: JSON.stringify({ per_day }) }),
  analyticsCollection: (enabled: boolean) =>
    request<AnalyticsState>('/api/analytics/collection', { method: 'PUT', body: JSON.stringify({ enabled }) }),
  analyticsConnect: () => post<{ url: string }>('/api/analytics/connect'),
  analyticsDisconnect: () => post<AnalyticsState>('/api/analytics/disconnect'),
  analyticsFetch: (refresh: boolean) =>
    post<{ cached: boolean; job_id: number | null }>('/api/analytics/fetch', { refresh }),
  analyticsDeleteAll: () => request<AnalyticsState>('/api/analytics', { method: 'DELETE' }),
  lookupStreamer: (id: number) => post<Streamer>(`/api/streamers/${id}/lookup`),
  approveStreamer: (id: number, evidence: string, conditions: string) =>
    post<Streamer>(`/api/streamers/${id}/approve`, { evidence, conditions }),
  declineStreamer: (id: number) => post<Streamer>(`/api/streamers/${id}/decline`, {}),
  deleteStreamer: (id: number) => request<void>(`/api/streamers/${id}`, { method: 'DELETE' }),
}
