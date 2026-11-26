export type Role = 'teacher' | 'student'

export type PipelineStatus = 'UPLOADED' | 'CHECKED' | 'RECORDED' | 'ANALYSED' | 'REJECTED'

export interface ClassRef {
  classId: string
  name: string
  role: Role
  joinCode?: string
}

export interface Me {
  userId: string
  name: string
  email: string
  role: Role
  telegramLinked: boolean
  telegramAvailable?: boolean
  calendarUrl?: string
  classes: ClassRef[]
}

export interface AiCriterion {
  criterion: string
  marks: number
  max: number
  reason: string
}

export interface AiDraft {
  criteria: AiCriterion[]
  draftMarks: number
  strength: string
  improvements: string[]
  summary: string
}

export interface AiInfo {
  status: 'ready' | 'off' | 'no_text' | 'unavailable'
  draft?: AiDraft
  feedback?: string
  injection: { flag: boolean; evidence: string[]; source?: string }
}

export interface SimilarityInfo {
  status: 'ready' | 'off' | 'unavailable'
  score?: number
  level?: 'flag' | 'review' | 'none'
  matchStudentId?: string
  matchName?: string
}

export interface IntegrityReport {
  pairs: { a: { studentId: string; name: string }; b: { studentId: string; name: string }; score: number; level: 'flag' | 'review' }[]
  injections: { studentId: string; name: string; version: number; evidence: string[]; source?: string }[]
  ledger: { intact: boolean; length: number; brokenAt?: number | null }
  aiStatus: Record<string, number>
  comparedCount: number
  baseline?: number | null
  thresholds: { flag: number; review: number }
}

export interface Insights {
  assignmentId: string
  generatedAt: string
  summary: string
  commonMistakes: { title: string; detail: string; count: number }[]
  strengths: string[]
  suggestion: string
  basedOnCount: number
}

export interface RemindResult {
  students: number
  telegram: number
  email: number
}

export interface TelegramLink {
  deepLink: string
  botUsername: string
  expiresAt: string
}

export interface RubricRow {
  criterion: string
  marks: number
  description: string
}

export interface Version {
  version: number
  channel?: 'web' | 'telegram'
  receivedAt: string
  late?: boolean
  inGrace?: boolean
  minutesLate?: number
  sha256?: string
  sizeBytes?: number
  pages?: number
  pipelineStatus: PipelineStatus
  rejectReason?: string
  receiptId: string
  ledgerSeq?: number
  ai?: AiInfo
  similarity?: SimilarityInfo
}

export interface GradeCriterion {
  criterion: string
  marks: number
  comment?: string
}

export interface Grade {
  marks: number
  criteria: GradeCriterion[]
  feedback: string
  releasedAt?: string | null
  updatedAt?: string
  /** Set only when a late penalty was applied: the teacher's marks before it, and the marks taken off. */
  rawMarks?: number
  latePenalty?: number
}

export interface Progress {
  students: number
  submitted: number
  pending: number
  late: number
  flagged: number
  graded: number
}

export interface StudentSummary {
  submitted: boolean
  latest: Version | null
  grade: Grade | null
}

export interface Assignment {
  assignmentId: string
  classId: string
  title: string
  instructions: string
  dueAt: string
  graceMinutes: number
  allowLate: boolean
  latePenaltyPercent?: number
  maxMarks: number
  rubric: RubricRow[]
  createdAt?: string
  className?: string
  progress?: Progress
  mine?: StudentSummary
}

export interface NewAssignment {
  title: string
  instructions: string
  dueAt: string
  graceMinutes: number
  allowLate: boolean
  latePenaltyPercent?: number
  maxMarks: number
  rubric: RubricRow[]
}

export interface MySubmissions {
  versions: Version[]
  latestVersion: number | null
  grade: Grade | null
}

export interface RosterRow {
  studentId: string
  name: string
  email: string
  latest: Version | null
  versions: Version[]
  grade: Grade | null
}

export interface UploadTicket {
  /** 'POST' = S3 presigned form (AWS); 'PUT' = Azure Blob SAS URL. */
  method?: 'POST' | 'PUT'
  url: string
  fields: Record<string, string>
  headers?: Record<string, string>
  key?: string
  version: number
  maxBytes: number
  expiresIn: number
}

export interface VerifyResult {
  receiptId: string
  receivedAt: string
  fileSha256: string
  ledgerSeq: number
  entryHash: string
  entryValid: boolean
  chain: { intact: boolean; length: number }
  assignmentTitle: string
  className: string
  student: string
}

export interface GradeInput {
  marks?: number
  criteria?: GradeCriterion[]
  feedback: string
  release?: boolean
}
