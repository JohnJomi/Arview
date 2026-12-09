// Submissions, accounts and sign-in come from the FastAPI backend (/api, proxied by Vite).
// The reviewer directory shown in the admin console is still mock data.
import { REVIEWERS } from '../data/seed'
import type { AuthorSubmission, Recommendation, ReviewAssignment, Reviewer, Role, Stage, Submission, User } from '../data/seed'

export const TOKEN_KEY = 'jr.token.v1'
export const SESSION_KEY = 'jr.session.v1'

const delay = (ms = 250) => new Promise((r) => setTimeout(r, ms))

async function send(path: string, init?: RequestInit): Promise<Response> {
  const headers = new Headers(init?.headers)
  const token = sessionStorage.getItem(TOKEN_KEY)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const res = await fetch(`/api${path}`, { ...init, headers }).catch(() => null)
  if (!res) throw new Error('Cannot reach the server.')
  if (res.status === 401 && path !== '/auth/login') {
    // Expired, or the API restarted: sign in again.
    sessionStorage.removeItem(TOKEN_KEY)
    sessionStorage.removeItem(SESSION_KEY)
    window.location.assign('/login')
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : `Request failed (${res.status}). Is the backend running?`)
  }
  return res
}

const request = async <T,>(path: string, init?: RequestInit) => (await send(path, init)).json() as Promise<T>

// The token is sent in a header, so a plain link cannot fetch the PDF: download it, then save the blob.
export async function downloadManuscript(path: string) {
  const res = await send(path)
  const name = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') ?? '')?.[1] ?? 'manuscript.pdf'
  const url = URL.createObjectURL(await res.blob())
  const a = Object.assign(document.createElement('a'), { href: url, download: name })
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
export const submissionPdfPath = (id: string) => `/submissions/${encodeURIComponent(id)}/manuscript`
export const reviewerPdfPath = (id: string) => `/reviewer/assignments/${encodeURIComponent(id)}/manuscript`

const post = <T,>(path: string, body: unknown) =>
  request<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

// POST /auth/login
export async function login(email: string, password: string, role: Role): Promise<User> {
  const session = await post<Session>('/auth/login', { email, password })
  if (session.user.role !== role) throw new Error(`This account is not registered as ${role === 'reviewer' ? 'a reviewer' : `an ${role}`}.`)
  return startSession(session)
}

// GET /submissions: the server decides what each role sees.
export const getSubmissions = () => request<Submission[]>('/submissions')
export const getMySubmissions = () => request<AuthorSubmission[]>('/submissions')

export const getSubmission = (id: string) => request<Submission>(`/submissions/${encodeURIComponent(id)}`)

// POST /submissions
export function createSubmission(input: {
  title: string; abstract: string; keywords: string[]; file: File
}) {
  const form = new FormData()
  form.set('title', input.title)
  form.set('abstract', input.abstract)
  form.set('keywords', input.keywords.join(','))
  form.set('file', input.file)
  return request<AuthorSubmission>('/submissions', { method: 'POST', body: form })
}

// GET /taxonomy: the subdomains an editor can assign
export const getTaxonomy = () => request<{ version: number; subdomains: string[] }>('/taxonomy')

// POST /submissions/{id}/stages/{stage}/decision
export const decide = (id: string, stage: Stage, body: {
  action: 'approve' | 'override' | 'rerun'; reason?: string; subdomains?: string[]; reviewerIds?: string[]
}) => post<Submission>(`/submissions/${id}/stages/${stage}/decision`, body)

export const respondAssignment = (id: string, reviewerId: string, status: 'accepted' | 'declined' | 'completed') =>
  post<Submission>(`/submissions/${id}/assignments/${reviewerId}`, { status })

// Reviewer portal: only the caller's own assignments.
export const getMyAssignments = () => request<ReviewAssignment[]>('/reviewer/assignments')
export const respondAsReviewer = (id: string, status: 'accepted' | 'declined') =>
  post<ReviewAssignment>(`/reviewer/assignments/${encodeURIComponent(id)}`, { status })
// Completes the review. A report can be submitted once.
export const submitReport = (id: string, report: { recommendation: Recommendation; commentsToAuthor: string; commentsToEditor: string }) =>
  post<ReviewAssignment>(`/reviewer/assignments/${encodeURIComponent(id)}/report`, report)

export const finalDecision = (id: string, decision: 'accept' | 'revise' | 'reject', reason: string) =>
  post<Submission>(`/submissions/${id}/final-decision`, { decision, reason })

// Accounts. A token is kept only for the tab (sessionStorage), like a normal sign-in.
type Session = { token: string; user: User }
function startSession({ token, user }: Session): User {
  sessionStorage.setItem(TOKEN_KEY, token)
  return user
}

// POST /auth/register: authors sign themselves up and are signed in.
export const register = async (input: { name: string; email: string; institution: string; password: string }) =>
  startSession(await post<Session>('/auth/register', input))

// POST /auth/set-password: redeem an invitation or reset link.
export const setPassword = async (token: string, password: string) =>
  startSession(await post<Session>('/auth/set-password', { token, password }))

// POST /auth/password: the old sessions end; this one continues on the new token.
export const changePassword = async (current: string, next: string) =>
  startSession(await post<Session>('/auth/password', { current, new: next }))

// Admin: GET/POST /admin/users, and per user: link, deactivate, reactivate.
export interface AdminUser extends User { active: boolean; pending: boolean; submissions: number }
export interface Invitation { user: User; link: string; expiresInHours: number }
export const listUsers = () => request<AdminUser[]>('/admin/users')
export const inviteUser = (input: { name: string; email: string; institution: string; role: Role; domains: string[]; cap: number }) =>
  post<Invitation>('/admin/users', input)
export const newLink = (id: string) => post<Invitation>(`/admin/users/${encodeURIComponent(id)}/link`, {})
export const deactivateUser = (id: string) => post<AdminUser>(`/admin/users/${encodeURIComponent(id)}/deactivate`, {})
export const reactivateUser = (id: string) => post<AdminUser>(`/admin/users/${encodeURIComponent(id)}/reactivate`, {})

// GET /reviewers (mock)
export async function listReviewers(): Promise<Reviewer[]> { await delay(); return REVIEWERS }
