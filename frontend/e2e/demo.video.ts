import { expect, test, type Locator, type Page } from '@playwright/test'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const samples = path.join(here, '../../backend/samples')
const SIZE = { width: 1280, height: 800 }
// The sample .txt holds TITLE / ABSTRACT / KEYWORDS blocks.
const [TITLE, ABSTRACT, KEYWORDS] = readFileSync(path.join(samples, '01_amj_fit_empirical.txt'), 'utf8')
  .split(/^(?:TITLE|ABSTRACT|KEYWORDS)$/m).slice(1).map((s) => s.trim())

async function caption(page: Page, text: string, hold = 3000) {
  await page.evaluate((t) => {
    document.getElementById('demo-caption')?.remove()
    const el = document.body.appendChild(document.createElement('div'))
    el.id = 'demo-caption'
    el.textContent = t
    el.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:9999;width:max-content;padding:12px 22px;border-radius:12px;background:#0e0f0a;color:#fff;font:600 17px system-ui;pointer-events:none'
  }, text)
  await page.waitForTimeout(hold)
}

async function click(target: Locator) {
  await target.scrollIntoViewIfNeeded()
  await target.hover()
  await target.page().waitForTimeout(600)
  await target.click()
  await target.page().waitForTimeout(900)
}

async function signIn(page: Page, role: 'Author' | 'Admin' | 'Reviewer', email: string, text: string) {
  await expect(page.getByLabel('Email')).toBeVisible()
  await click(page.getByRole('tab', { name: role }))
  await caption(page, text, 2000)
  await page.getByLabel('Email').pressSequentially(email, { delay: 35 })
  await page.getByLabel('Password').pressSequentially(process.env.DEMO_PASSWORD!, { delay: 35 })
  await click(page.getByRole('button', { name: /Sign in/ }))
}

const signOut = (page: Page) => click(page.getByRole('button', { name: 'Sign out' }))

async function openPaper(page: Page, queue: 'Shortlists' | 'Final decisions') {
  await click(page.getByRole('link', { name: 'Editor queue' }))
  await click(page.getByRole('tab', { name: new RegExp(queue) }))
  await click(page.getByRole('link', { name: TITLE }))
}

test('walkthrough video', async ({ browser, baseURL }, info) => {
  const context = await browser.newContext({ baseURL, viewport: SIZE, recordVideo: { dir: info.outputDir, size: SIZE } })
  const page = await context.newPage()
  page.setDefaultTimeout(20_000)
  await page.goto('/login')

  await signIn(page, 'Author', 'author@demo.org', 'The author submits a manuscript')
  await page.goto('/author/submit')
  await page.locator('input[type=file]').setInputFiles(path.join(samples, '01_amj_fit_empirical.pdf'))
  await page.locator('#title').fill(TITLE)
  await page.locator('#abstract').fill(ABSTRACT)
  await page.locator('#kw').fill(KEYWORDS)
  await caption(page, 'The author submits a manuscript')
  await click(page.locator('label.check input'))
  await click(page.getByRole('button', { name: 'Submit manuscript' }))
  await expect(page.getByText('Manuscript received')).toBeVisible({ timeout: 90_000 })
  await caption(page, 'Manuscript received')
  await signOut(page)

  await signIn(page, 'Admin', 'admin@demo.org', 'The editor assigns a reviewer')
  await openPaper(page, 'Shortlists')
  const approve = page.getByRole('button', { name: 'Approve shortlist and invite' })
  await expect(approve).toBeVisible()
  await caption(page, 'The editor assigns a reviewer: Amara Nwosu')
  for (const box of await page.locator('label.check input[type=checkbox]').all()) {
    if (await box.isChecked()) await click(box)
  }
  await click(page.locator('label.check', { hasText: 'Amara Nwosu' }).locator('input'))
  await click(approve)
  const invited = page.getByText(/Amara Nwosu · invited/)
  await invited.scrollIntoViewIfNeeded()
  await expect(invited).toBeVisible()
  await caption(page, 'Amara Nwosu is invited')
  await signOut(page)

  await signIn(page, 'Reviewer', 'reviewer2@demo.org', 'The reviewer sees the paper and completes the review')
  const row = page.locator('tbody tr', { hasText: TITLE })
  await expect(row).toContainText('Invitation pending')
  await caption(page, 'The assigned paper appears, with author details hidden', 4000)
  await click(page.getByRole('button', { name: 'Accept' }))
  await expect(row).toContainText('In progress')
  await caption(page, 'Invitation accepted')
  await click(page.getByRole('button', { name: 'Mark review complete' }))
  await expect(row).toContainText('Report submitted')
  await caption(page, 'Review marked complete')
  await signOut(page)

  await signIn(page, 'Admin', 'admin@demo.org', 'The editor makes the decision')
  await openPaper(page, 'Final decisions')
  await page.locator('#reason').scrollIntoViewIfNeeded()
  await caption(page, 'The editor makes the decision')
  await page.locator('#reason').pressSequentially('Promising study; please revise.', { delay: 35 })
  await click(page.getByRole('button', { name: 'Revise', exact: true }))
  await caption(page, 'Decision recorded: revise')
  await signOut(page)

  await signIn(page, 'Author', 'author@demo.org', 'The author sees the outcome')
  await expect(page.locator('tbody tr', { hasText: TITLE })).toContainText('Decided')
  await caption(page, 'The author sees the outcome: Decided', 4000)

  const video = page.video()!
  await context.close()
  await video.saveAs(path.join(info.outputDir, 'walkthrough.webm'))
  info.annotations.push({ type: 'video', description: path.join(info.outputDir, 'walkthrough.webm') })
})
