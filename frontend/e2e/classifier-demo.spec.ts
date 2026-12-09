import { fileURLToPath } from 'node:url'
import { expect, test, type Page } from '@playwright/test'

// Walks the classifier gate with a real promoted model: a paper it is sure about, and one it is not.
// Opt-in (the default `npm run e2e` skips it; see playwright.config.ts). Needs the promoted practice model in
// backend/models/classifier. Run it where you can watch:
//   E2E_CLASSIFIER_DEMO=1 npx playwright test e2e/classifier-demo.spec.ts --headed
const PASSWORD = process.env.DEMO_PASSWORD!
const SAMPLE = fileURLToPath(new URL('../../backend/samples/01_amj_fit_empirical.pdf', import.meta.url))

const SURE = {
  title: 'Brand Credibility and Consumers Purchase Intention Across Cultures',
  abstract: "We examine how consumers' perceptions of brand credibility shape purchase intention across cultures, using survey data from US and Chinese consumers.",
  topic: 'Consumer Behavior in Brand Consumption and Identification',
}
const UNSURE = {
  title: 'Algorithmic Management and Gig Worker Commitment',
  abstract: 'Three studies with platform workers in India test how algorithmic control affects commitment and turnover intentions.',
}

test.use({ launchOptions: { slowMo: 600 }, viewport: { width: 1280, height: 900 } })

async function signIn(page: Page, role: 'Author' | 'Admin', email: string) {
  await page.goto('/login')
  await page.evaluate(() => { localStorage.clear(); sessionStorage.clear() })
  await page.goto('/login')
  await page.getByRole('tab', { name: role }).click()
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: /Sign in/ }).click()
  await expect(page).toHaveURL(role === 'Admin' ? /\/admin/ : /\/author/)
}

async function upload(page: Page, paper: { title: string; abstract: string }) {
  await page.goto('/author/submit')
  await page.locator('input[type=file]').setInputFiles(SAMPLE)
  await page.getByLabel('Title').fill(paper.title)
  await page.getByLabel('Abstract').fill(paper.abstract)
  await page.locator('label.check input[type=checkbox]').check()
  await page.getByRole('button', { name: 'Submit manuscript' }).click()
  await expect(page.getByText('Manuscript received')).toBeVisible({ timeout: 120_000 })
}

test('a confident paper is pre-filled and an unsure one makes the editor choose', async ({ page }) => {
  test.setTimeout(240_000)

  await signIn(page, 'Author', 'author@demo.org')
  await upload(page, SURE)
  await upload(page, UNSURE)

  await signIn(page, 'Admin', 'admin@demo.org')

  // 1. Confident: the label is filled in and the editor only confirms it.
  await page.goto('/admin/articles')
  await page.getByText(SURE.title).first().click()
  await expect(page.getByRole('heading', { name: SURE.title })).toBeVisible()
  await expect(page.getByText(/Models agree on/).first()).toBeVisible()
  await expect(page.getByText('Suggested by the model; change them if they are wrong.')).toBeVisible()
  await expect(page.getByLabel(SURE.topic)).toBeChecked()
  await expect(page.getByRole('button', { name: 'Accept labels' })).toBeEnabled()
  await page.screenshot({ path: 'test-results/classifier-1-confident.png', fullPage: true })
  await page.waitForTimeout(2500)
  await page.getByRole('button', { name: 'Accept labels' }).click()
  await expect(page.locator('label.check', { hasText: '· match' }).first()).toBeVisible() // moved on to reviewers

  // 2. Unsure: nothing is filled in, and the editor cannot continue until they choose.
  await page.goto('/admin/articles')
  await page.getByText(UNSURE.title).first().click()
  await expect(page.getByRole('heading', { name: UNSURE.title })).toBeVisible()
  await expect(page.getByText(/Not confident/).first()).toBeVisible()
  await expect(page.getByText('The model was not confident, so nothing is filled in.')).toBeVisible()
  await expect(page.locator('fieldset input[type=checkbox]:checked')).toHaveCount(0)
  await expect(page.getByRole('button', { name: 'Accept labels' })).toBeDisabled()
  await page.screenshot({ path: 'test-results/classifier-2-unsure.png', fullPage: true })
  await page.waitForTimeout(2500)

  await page.getByLabel('Digital Marketing and Social Media').check()
  await expect(page.getByRole('button', { name: 'Accept labels' })).toBeEnabled()
  await page.screenshot({ path: 'test-results/classifier-3-chosen.png', fullPage: true })
  await page.waitForTimeout(1500)
  await page.getByRole('button', { name: 'Accept labels' }).click()
  await expect(page.locator('label.check', { hasText: '· match' }).first()).toBeVisible()

  // The audit log records that a person assigned it.
  await expect(page.getByText('labels assigned by hand')).toBeVisible()
  await page.screenshot({ path: 'test-results/classifier-4-audit.png', fullPage: true })
  await page.waitForTimeout(2500)
})
