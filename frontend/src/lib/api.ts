// Submissions come from the FastAPI backend (/api, proxied by Vite).
// Auth, users and the reviewer directory are still mock data.
import { DEMO_PASSWORD, REVIEWERS, USERS } from '../data/seed'
import type { Reviewer, Role, Stage, Submission, User } from '../data/seed'

const delay = (ms = 250) => new Promise((r) => setTimeout(r, ms))

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, init).catch(() => null)
  if (!res) throw new Error('Cannot reach the server.')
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
  await delay()
  const user = USERS.find((u) => u.email.toLowerCase() === email.trim().toLowerCase())
  if (!user || password !== DEMO_PASSWORD) throw new Error('Incorrect email or password.')
  if (user.role !== role) throw new Error(`This account is not registered as ${role === 'author' ? 'an author' : `a ${role}`}.`)
  return user
}

// GET /submissions?authorId=
export const getSubmissions = (authorId?: string) =>
  request<Submission[]>(`/submissions${authorId ? `?authorId=${encodeURIComponent(authorId)}` : ''}`)

export const getSubmission = (id: string) => request<Submission>(`/submissions/${encodeURIComponent(id)}`)

// POST /submissions
export function createSubmission(input: {
  authorId: string; title: string; abstract: string; keywords: string[]; file: File
}) {
  const form = new FormData()
  form.set('authorId', input.authorId)
  form.set('institution', userById(input.authorId)?.institution ?? '')
  form.set('title', input.title)
  form.set('abstract', input.abstract)
  form.set('keywords', input.keywords.join(','))
  form.set('file', input.file)
  return request<Submission>('/submissions', { method: 'POST', body: form })
}

// POST /submissions/{id}/stages/{stage}/decision
export const decide = (id: string, stage: Stage, body: {
  action: 'approve' | 'override' | 'rerun'; reason?: string; subdomains?: string[]; reviewerIds?: string[]
}) => post<Submission>(`/submissions/${id}/stages/${stage}/decision`, body)

export const respondAssignment = (id: string, reviewerId: string, status: 'accepted' | 'declined' | 'completed') =>
  post<Submission>(`/submissions/${id}/assignments/${reviewerId}`, { status })

export const finalDecision = (id: string, decision: 'accept' | 'revise' | 'reject', reason: string) =>
  post<Submission>(`/submissions/${id}/final-decision`, { decision, reason })

// GET /admin/users
export async function listUsers(): Promise<User[]> { await delay(); return USERS }
// GET /reviewers
export async function listReviewers(): Promise<Reviewer[]> { await delay(); return REVIEWERS }

export function userById(id: string) { return USERS.find((u) => u.id === id) }
