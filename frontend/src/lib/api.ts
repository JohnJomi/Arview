// Submissions come from the FastAPI backend (/api, proxied by Vite).
// The user and reviewer directories shown in the UI are still mock data.
import { REVIEWERS, USERS } from '../data/seed'
import type { AuthorSubmission, ReviewAssignment, Reviewer, Role, Stage, Submission, User } from '../data/seed'

export const TOKEN_KEY = 'jr.token.v1'
export const SESSION_KEY = 'jr.session.v1'

const delay = (ms = 250) => new Promise((r) => setTimeout(r, ms))

async function request<T>(path: string, init?: RequestInit): Promise<T> {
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
  return res.json() as Promise<T>
}

const post = <T,>(path: string, body: unknown) =>
  request<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

// POST /auth/login
export async function login(email: string, password: string, role: Role): Promise<User> {
  const { token, user } = await post<{ token: string; user: User }>('/auth/login', { email, password })
  if (user.role !== role) throw new Error(`This account is not registered as ${role === 'author' ? 'an author' : `a ${role}`}.`)
  sessionStorage.setItem(TOKEN_KEY, token)
  return user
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

// POST /submissions/{id}/stages/{stage}/decision
export const decide = (id: string, stage: Stage, body: {
  action: 'approve' | 'override' | 'rerun'; reason?: string; subdomains?: string[]; reviewerIds?: string[]
}) => post<Submission>(`/submissions/${id}/stages/${stage}/decision`, body)

export const respondAssignment = (id: string, reviewerId: string, status: 'accepted' | 'declined' | 'completed') =>
  post<Submission>(`/submissions/${id}/assignments/${reviewerId}`, { status })

// Reviewer portal: only the caller's own assignments.
export const getMyAssignments = () => request<ReviewAssignment[]>('/reviewer/assignments')
export const respondAsReviewer = (id: string, status: 'accepted' | 'declined' | 'completed') =>
  post<ReviewAssignment>(`/reviewer/assignments/${encodeURIComponent(id)}`, { status })

export const finalDecision = (id: string, decision: 'accept' | 'revise' | 'reject', reason: string) =>
  post<Submission>(`/submissions/${id}/final-decision`, { decision, reason })

// GET /admin/users
export async function listUsers(): Promise<User[]> { await delay(); return USERS }
// GET /reviewers
export async function listReviewers(): Promise<Reviewer[]> { await delay(); return REVIEWERS }

export function userById(id: string) { return USERS.find((u) => u.id === id) }
