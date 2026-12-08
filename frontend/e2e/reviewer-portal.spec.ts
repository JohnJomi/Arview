import { expect, test, type Page } from '@playwright/test'

const PASSWORD = process.env.DEMO_PASSWORD!
const PAPER = 's2' // seeded at the label-review gate

async function signIn(page: Page, role: 'Admin' | 'Reviewer', email: string) {
  await page.goto('/login')
  await page.getByRole('tab', { name: role }).click()
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: /Sign in/ }).click()
}

test('admin assigns a reviewer, who sees, accepts and completes it in the portal', async ({ browser }) => {
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'Admin', 'admin@demo.org')
  await expect(admin).toHaveURL(/\/admin/)

  // Labels → shortlist, choosing only Amara Nwosu.
  await admin.goto(`/admin/articles/${PAPER}`)
  await admin.getByLabel('International Business and FDI').check()
  await admin.getByRole('button', { name: 'Accept labels' }).click()
  const boxes = admin.locator('label.check', { hasText: '· match' }).locator('input[type=checkbox]')
  await expect(boxes.first()).toBeVisible()
  for (const box of await boxes.all()) await box.uncheck()
  await admin.locator('label.check', { hasText: 'Amara Nwosu' }).locator('input').check()
  await admin.getByRole('button', { name: 'Approve shortlist and invite' }).click()
  await expect(admin.getByText(/Amara Nwosu · invited/)).toBeVisible()
  const title = (await admin.locator('h1').first().innerText()).trim()

  // A reviewer who was not chosen sees nothing.
  const sarah = await (await browser.newContext()).newPage()
  await signIn(sarah, 'Reviewer', 'reviewer@demo.org')
  await expect(sarah.getByText('No manuscripts assigned to you yet')).toBeVisible()

  // The assigned reviewer sees the paper, without author details.
  const amara = await (await browser.newContext()).newPage()
  await signIn(amara, 'Reviewer', 'reviewer2@demo.org')
  await expect(amara).toHaveURL(/\/reviewer/)
  const row = amara.locator('tbody tr', { hasText: title })
  await expect(row).toContainText('Invitation pending')
  await row.click() // other specs may have given Amara papers too
  await expect(amara.locator('main')).not.toContainText('Mei Lin')
  await amara.screenshot({ path: 'test-results/reviewer-invited.png', fullPage: true })

  await amara.getByRole('button', { name: 'Accept' }).click()
  await expect(row).toContainText('In progress')
  // Seed papers have no stored PDF.
  await expect(amara.getByText('No PDF is stored for this demo paper.')).toBeVisible()
  await amara.getByLabel('Recommendation').selectOption('accept')
  await amara.getByLabel('Comments to the author').fill('A clear contribution.')
  await amara.getByRole('button', { name: 'Submit report' }).click()
  await expect(row).toContainText('Report submitted')
  await amara.screenshot({ path: 'test-results/reviewer-completed.png', fullPage: true })

  // The editor now sees the completed review and can decide.
  await admin.reload()
  await expect(admin.getByText(/Amara Nwosu · completed/)).toBeVisible()
  await expect(admin.getByRole('button', { name: 'Revise' })).toBeVisible()
})
