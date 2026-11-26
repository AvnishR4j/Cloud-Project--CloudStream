import { fetchAuthSession } from 'aws-amplify/auth'
import { config } from './config'
import { getToken } from './session'
import { mockApi } from './mock'
import type {
  Assignment,
  ClassRef,
  Grade,
  GradeInput,
  Insights,
  IntegrityReport,
  RemindResult,
  TelegramLink,
  Me,
  MySubmissions,
  NewAssignment,
  RosterRow,
  UploadTicket,
  VerifyResult,
} from './types'

export class ApiError extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export interface Api {
  me(): Promise<Me>
  createClass(name: string): Promise<ClassRef>
  joinClass(joinCode: string): Promise<{ classId: string; name: string }>
  listAssignments(classId: string): Promise<Assignment[]>
  createAssignment(classId: string, data: NewAssignment): Promise<Assignment>
  getAssignment(assignmentId: string): Promise<Assignment>
  uploadUrl(assignmentId: string): Promise<UploadTicket>
  upload(ticket: UploadTicket, file: File, onProgress: (fraction: number) => void): Promise<void>
  mySubmissions(assignmentId: string): Promise<MySubmissions>
  roster(assignmentId: string): Promise<{ rows: RosterRow[] }>
  fileUrl(assignmentId: string, studentId: string, version: number): Promise<string>
  saveGrade(assignmentId: string, studentId: string, input: GradeInput): Promise<Grade>
  exportCsv(assignmentId: string): Promise<Blob>
  exportZip(assignmentId: string): Promise<{ url: string; files: number }>
  verify(receiptId: string): Promise<VerifyResult>
  integrity(assignmentId: string): Promise<IntegrityReport>
  insights(assignmentId: string): Promise<Insights | null>
  generateInsights(assignmentId: string): Promise<Insights>
  remind(assignmentId: string): Promise<RemindResult>
  telegramLink(): Promise<TelegramLink>
  telegramUnlink(): Promise<void>
}

async function token(): Promise<string> {
  if (config().provider === 'azure') {
    const own = getToken()
    if (!own) throw new ApiError(401, 'signed_out', 'Your session has ended. Please sign in again.')
    return own
  }
  const session = await fetchAuthSession()
  const id = session.tokens?.idToken?.toString()
  if (!id) throw new ApiError(401, 'signed_out', 'Your session has ended. Please sign in again.')
  return id
}

async function request<T>(method: string, path: string, body?: unknown, auth = true): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (auth) headers.Authorization = `Bearer ${await token()}`
  let res: Response
  try {
    res = await fetch(`${config().apiUrl}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'network', "Can't reach CloudStream. Check your internet connection.")
  }
  const type = res.headers.get('content-type') ?? ''
  if (!type.includes('application/json')) {
    if (!res.ok) throw new ApiError(res.status, 'http', `Request failed (${res.status}).`)
    return (await res.blob()) as T
  }
  const json = await res.json()
  if (!res.ok || json.error) {
    const err = json.error ?? {}
    throw new ApiError(res.status, err.code ?? 'http', err.message ?? json.message ?? `Request failed (${res.status}).`)
  }
  return json.data as T
}

function uploadWithProgress(ticket: UploadTicket, file: File, onProgress: (f: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    // Azure SAS URLs cannot cap the size, so check here (the pipeline checks again on the server).
    if (ticket.method === 'PUT' && file.size > ticket.maxBytes) {
      return reject(new ApiError(413, 'too_large', 'This file is larger than the 10 MB limit.'))
    }
    const xhr = new XMLHttpRequest()
    let payload: XMLHttpRequestBodyInit
    if (ticket.method === 'PUT') {
      xhr.open('PUT', ticket.url)
      Object.entries(ticket.headers ?? {}).forEach(([k, v]) => xhr.setRequestHeader(k, v))
      payload = file
    } else {
      const form = new FormData()
      Object.entries(ticket.fields).forEach(([k, v]) => form.append(k, v))
      form.append('file', file) // must be the last field for S3 presigned POST
      xhr.open('POST', ticket.url)
      payload = form
    }
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total)
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) return resolve()
      const tooBig = xhr.responseText.includes('EntityTooLarge')
      reject(
        new ApiError(
          xhr.status,
          tooBig ? 'too_large' : 'upload_failed',
          tooBig ? 'This file is larger than the 10 MB limit.' : 'The upload failed. Please try again.',
        ),
      )
    }
    xhr.onerror = () => reject(new ApiError(0, 'network', 'The upload was interrupted. Check your connection and retry.'))
    xhr.send(payload)
  })
}

const realApi: Api = {
  me: () => request('GET', '/me'),
  createClass: (name) => request('POST', '/classes', { name }),
  joinClass: (joinCode) => request('POST', '/classes/join', { joinCode }),
  listAssignments: (classId) => request('GET', `/classes/${classId}/assignments`),
  createAssignment: (classId, data) => request('POST', `/classes/${classId}/assignments`, data),
  getAssignment: (id) => request('GET', `/assignments/${id}`),
  uploadUrl: (id) => request('POST', `/assignments/${id}/upload-url`, {}),
  upload: uploadWithProgress,
  mySubmissions: (id) => request('GET', `/assignments/${id}/my-submissions`),
  roster: (id) => request('GET', `/assignments/${id}/submissions`),
  fileUrl: async (aid, sid, v) =>
    (await request<{ url: string }>('GET', `/submissions/${aid}/${sid}/${v}/file`)).url,
  saveGrade: (aid, sid, input) => request('PUT', `/submissions/${aid}/${sid}/grade`, input),
  exportCsv: (aid) => request('GET', `/assignments/${aid}/export.csv`),
  exportZip: (aid) => request('POST', `/assignments/${aid}/export.zip`, {}),
  verify: (receiptId) => request('GET', `/verify/${encodeURIComponent(receiptId)}`, undefined, false),
  integrity: (aid) => request('GET', `/assignments/${aid}/integrity`),
  insights: (aid) => request('GET', `/assignments/${aid}/insights`),
  generateInsights: (aid) => request('POST', `/assignments/${aid}/insights`, {}),
  remind: (aid) => request('POST', `/assignments/${aid}/remind`, {}),
  telegramLink: () => request('POST', '/telegram/link', {}),
  telegramUnlink: async () => {
    await request('POST', '/telegram/unlink', {})
  },
}

export function api(): Api {
  return config().mock ? mockApi : realApi
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message
  if (err instanceof Error) return err.message
  return 'Something went wrong. Please try again.'
}
