export type Role = 'author' | 'reviewer' | 'admin'

export type SubmissionState =
  | 'SUBMITTED'
  | 'SCOPE_FLAGGED'
  | 'PLAGIARISM_FLAGGED'
  | 'CLASSIFICATION_REVIEW'
  | 'SHORTLIST_PENDING'
  | 'IN_REVIEW'
  | 'AWAITING_DECISION'
  | 'DESK_REJECTED'
  | 'DECIDED'

export type Stage = 'scope' | 'plagiarism' | 'classification' | 'reviewers'

export interface PipelineRun {
  stage: Stage
  score: number | null
  flagged: boolean
  summary: string
  tools: string[]
  evidence: string[]
  modelVersion: string
  ts: string
}
export interface AuditEntry { ts: string; actor: string; event: string; detail: string }
export interface Candidate { id: string; name: string; institution: string; domains: string[]; score: number; workload: string }
export type Recommendation = 'accept' | 'minor_revision' | 'major_revision' | 'reject'
export const RECOMMENDATION_LABEL: Record<Recommendation, string> = {
  accept: 'Accept', minor_revision: 'Minor revision', major_revision: 'Major revision', reject: 'Reject',
}
// commentsToEditor is confidential: the API never sends it to authors.
export interface Report { recommendation: Recommendation; commentsToAuthor: string; commentsToEditor: string; submittedAt: string }
export interface Assignment { reviewerId: string; name: string; status: 'invited' | 'accepted' | 'declined' | 'completed'; report?: Report }

export interface User {
  id: string
  name: string
  email: string
  role: Role
  institution: string
  joined: string
  reviewerId?: string
}

// What the API returns to a reviewer: the manuscript and their own status, never the author.
export interface ReviewAssignment {
  id: string; title: string; abstract: string; keywords: string[]; hasPdf: boolean
  createdAt: string; subdomains: string[]; status: Assignment['status']; open: boolean; report?: Report
}

export interface Reviewer {
  id: string
  name: string
  email: string
  institution: string
  domains: string[]
  workload: number
  workloadCap: number
  active: boolean
}

export interface Submission {
  id: string
  journalId: string
  institution: string
  authorId: string
  authorName?: string  // the editor's view only
  title: string
  abstract: string
  keywords: string[]
  fileName: string
  fileSize: number
  state: SubmissionState
  createdAt: string
  runs: PipelineRun[]
  audit: AuditEntry[]
  shortlist: Candidate[]
  assignments: Assignment[]
  // needsManual: the model was not confident, so `subdomains` is empty and `suggested` is only a hint
  labels?: { subdomains: string[]; keywords: string[]; suggested?: string[]; needsManual?: boolean }
  decision?: 'accept' | 'revise' | 'reject'
}

// What the API returns to authors: no scores, reviewers or audit trail.
// Once decided, `reviews` holds each report's comments to the author, without names or recommendations.
export type AuthorSubmission = Omit<Submission, 'audit' | 'shortlist' | 'assignments' | 'runs'> & {
  runs: { stage: Stage }[]; reviews: { commentsToAuthor: string }[]
}

export const JOURNAL = { id: 'amj', name: 'Academy of Management Journal' }


export const USERS: User[] = [
  { id: 'u1', name: 'Priya Raman', email: 'author@demo.org', role: 'author', institution: 'IIM Bangalore', joined: '2026-08-12' },
  { id: 'u2', name: 'Daniel Okafor', email: 'daniel.okafor@lse.ac.uk', role: 'author', institution: 'London School of Economics', joined: '2026-09-02' },
  { id: 'u3', name: 'Mei Lin', email: 'mei.lin@nus.edu.sg', role: 'author', institution: 'National University of Singapore', joined: '2026-09-18' },
  { id: 'u4', name: 'Lucas Becker', email: 'l.becker@wu.ac.at', role: 'author', institution: 'WU Vienna', joined: '2026-10-05' },
  { id: 'u5', name: 'Sarah Whitfield', email: 'reviewer@demo.org', role: 'reviewer', institution: 'Wharton School', joined: '2026-07-21', reviewerId: 'r1' },
  { id: 'u7', name: 'Amara Nwosu', email: 'reviewer2@demo.org', role: 'reviewer', institution: 'INSEAD', joined: '2026-07-25', reviewerId: 'r3' },
  { id: 'u6', name: 'Admin', email: 'admin@demo.org', role: 'admin', institution: 'Editorial Office', joined: '2026-07-01' },
]

const r = (id: string, name: string, email: string, institution: string, domains: string[], workload: number, workloadCap: number, active = true): Reviewer =>
  ({ id, name, email, institution, domains, workload, workloadCap, active })

export const REVIEWERS: Reviewer[] = [
  r('r1', 'Sarah Whitfield', 'reviewer@demo.org', 'Wharton School', ['Organizational Behavior', 'Leadership', 'Consumer Behavior in Brand Consumption and Identification'], 2, 4),
  r('r2', 'Hiroshi Tanaka', 'h.tanaka@hit-u.ac.jp', 'Hitotsubashi University', ['Strategy', 'International Business', 'International Business and FDI', 'Cultural Differences and Values'], 3, 3),
  r('r3', 'Amara Nwosu', 'reviewer2@demo.org', 'INSEAD', ['Entrepreneurship', 'Innovation'], 1, 4),
  r('r4', 'Carlos Medina', 'cmedina@ie.edu', 'IE Business School', ['Human Resource Management', 'Customer Service Quality and Loyalty'], 0, 3),
  r('r5', 'Elena Petrova', 'e.petrova@lbs.edu', 'London Business School', ['Strategy', 'Corporate Governance', 'Marketing and Advertising Strategies', 'Environmental Sustainability in Business'], 2, 5),
  r('r6', 'James Holloway', 'jholloway@stanford.edu', 'Stanford GSB', ['Organizational Theory', 'Networks'], 4, 4),
  r('r7', 'Fatima Al-Sayed', 'f.alsayed@kfupm.edu.sa', 'KFUPM', ['International Business', 'Emerging Markets'], 1, 3),
  r('r8', 'Ravi Menon', 'ravi.menon@iima.ac.in', 'IIM Ahmedabad', ['Entrepreneurship', 'Family Business'], 2, 4),
  r('r9', 'Ingrid Solberg', 'ingrid.solberg@bi.no', 'BI Norwegian Business School', ['Organizational Behavior', 'Teams'], 0, 2, false),
  r('r10', 'Thomas Reed', 't.reed@mit.edu', 'MIT Sloan', ['Technology Management', 'Innovation'], 3, 4),
  r('r11', 'Grace Mbeki', 'g.mbeki@uct.ac.za', 'University of Cape Town', ['Human Resource Management', 'Diversity', 'Customer Service Quality and Loyalty'], 1, 3),
  r('r12', 'Marco Bianchi', 'marco.bianchi@unibocconi.it', 'Bocconi University', ['Strategy', 'Mergers & Acquisitions'], 2, 3),
]
