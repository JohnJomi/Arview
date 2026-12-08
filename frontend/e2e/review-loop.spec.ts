import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { expect, test, type Page } from '@playwright/test'

const PASSWORD = process.env.DEMO_PASSWORD!
const SAMPLE = fileURLToPath(new URL('../../backend/samples/01_amj_fit_empirical.pdf', import.meta.url))
const TITLE = 'Manager Check-ins and Employee Voice in Hybrid Teams: A Field Study'
const TO_AUTHOR = 'Strong design. Please report the attrition between survey waves.'
const TO_EDITOR = 'Confidential: the effect sizes look small for the claims made.'

async function signIn(page: Page, role: 'Author' | 'Admin' | 'Reviewer', email: string) {
  await page.goto('/login')
  await page.getByRole('tab', { name: role }).click()
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: /Sign in/ }).click()
}

test('a paper goes from upload to a decision the author can read', async ({ browser }) => {
  test.setTimeout(180_000) // the first upload may load the scope model

  // 1. The author uploads a real PDF.
  const author = await (await browser.newContext()).newPage()
  await signIn(author, 'Author', 'author@demo.org')
  await expect(author).toHaveURL(/\/author/) // signed in before navigating away
  await author.goto('/author/submit')
  await author.locator('input[type=file]').setInputFiles(SAMPLE)
  await author.getByLabel('Title').fill(TITLE)
  await author.getByLabel('Abstract').fill('Hybrid teams, manager check-ins and employee voice in six firms.')
  await author.locator('label.check input[type=checkbox]').check()
  await author.getByRole('button', { name: 'Submit manuscript' }).click()
  await expect(author.getByText('Manuscript received')).toBeVisible({ timeout: 120_000 })

  // 2. The editor approves a shortlist of Amara Nwosu only.
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'Admin', 'admin@demo.org')
  await expect(admin).toHaveURL(/\/admin/)
  await admin.goto('/admin/articles')
  await admin.getByText(TITLE).first().click()
  await expect(admin.getByRole('heading', { name: TITLE })).toBeVisible()
  // Labels: the model's suggestion is kept if it made one; otherwise the editor picks (it was not confident).
  await admin.getByLabel('International Business and FDI').check()
  await admin.getByRole('button', { name: 'Accept labels' }).click()
  const boxes = admin.locator('label.check', { hasText: '· match' }).locator('input[type=checkbox]')
  await expect(boxes.first()).toBeVisible()
  for (const box of await boxes.all()) await box.uncheck()
  await admin.locator('label.check', { hasText: 'Amara Nwosu' }).locator('input').check()
  await admin.getByRole('button', { name: 'Approve shortlist and invite' }).click()
  await expect(admin.getByText(/Amara Nwosu · invited/)).toBeVisible()

  // 3. Amara accepts, downloads the PDF and submits a report.
  const amara = await (await browser.newContext()).newPage()
  await signIn(amara, 'Reviewer', 'reviewer2@demo.org')
  await expect(amara).toHaveURL(/\/reviewer/)
  const row = amara.locator('tbody tr', { hasText: TITLE })
  await row.click()
  await expect(amara.getByRole('button', { name: /Download manuscript/ })).toHaveCount(0) // not before accepting
  await amara.getByRole('button', { name: 'Accept' }).click()
  await expect(row).toContainText('In progress')

  const [download] = await Promise.all([
    amara.waitForEvent('download'),
    amara.getByRole('button', { name: /Download manuscript/ }).click(),
  ])
  expect(download.suggestedFilename()).toMatch(/^manuscript-s-[0-9a-f]+-v1\.pdf$/)
  const bytes = readFileSync((await download.path())!)
  expect(bytes.subarray(0, 4).toString()).toBe('%PDF')
  expect(bytes.equals(readFileSync(SAMPLE))).toBe(true)

  await amara.getByLabel('Recommendation').selectOption('minor_revision')
  await amara.getByLabel('Comments to the author').fill(TO_AUTHOR)
  await amara.getByLabel(/Confidential comments to the editor/).fill(TO_EDITOR)
  await amara.screenshot({ path: 'test-results/review-loop-1-report-form.png', fullPage: true })
  await amara.getByRole('button', { name: 'Submit report' }).click()
  await expect(row).toContainText('Report submitted')
  await expect(amara.getByText(TO_AUTHOR)).toBeVisible()
  await expect(amara.getByRole('button', { name: 'Submit report' })).toHaveCount(0)

  // 4. The editor reads the report, confidential note included, and asks for a revision.
  await admin.reload()
  await expect(admin.getByText(/Amara Nwosu · completed/)).toBeVisible()
  await expect(admin.getByText('Recommends: Minor revision')).toBeVisible()
  await expect(admin.getByText(TO_AUTHOR)).toBeVisible()
  await expect(admin.getByText(TO_EDITOR)).toBeVisible()
  await admin.screenshot({ path: 'test-results/review-loop-2-editor-report.png', fullPage: true })
  await admin.getByLabel(/Reason/).fill('One minor revision requested by the reviewer.')
  await admin.getByRole('button', { name: 'Revise' }).click()
  await expect(admin.getByText(/Decision: revise/)).toBeVisible()

  // 5. The author sees the outcome and the comments meant for them, not the confidential note.
  await author.goto('/author')
  const mine = author.locator('tbody tr', { hasText: TITLE })
  await expect(mine).toContainText('Revision requested')
  await mine.click()
  await expect(author.getByText('Decision: Revision requested')).toBeVisible()
  await expect(author.getByText(TO_AUTHOR)).toBeVisible()
  await expect(author.locator('body')).not.toContainText(TO_EDITOR)
  await expect(author.locator('body')).not.toContainText('Amara')
  await author.screenshot({ path: 'test-results/review-loop-3-author-outcome.png', fullPage: true })
})
