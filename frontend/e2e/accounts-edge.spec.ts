import { fileURLToPath } from 'node:url'
import { expect, test, type Page } from '@playwright/test'

const GOOD = 'a-long-enough-passphrase'
const STAMP = Date.now()
const SAMPLE = fileURLToPath(new URL('../../backend/samples/01_amj_fit_empirical.pdf', import.meta.url))

async function register(page: Page, tag: string, email = `${tag}${STAMP}@uni.edu`) {
  await page.goto('/register')
  await page.getByLabel('Full name').fill(`Tester ${tag}`)
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Institution').fill('Uni of Testing')
  await page.getByLabel('Password').fill(GOOD)
  await page.getByRole('button', { name: /Create account/ }).click()
  return email
}

async function signIn(page: Page, role: 'Author' | 'Reviewer' | 'Admin', email: string, password: string) {
  await page.goto('/login')
  await page.getByRole('tab', { name: role }).click()
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: /Sign in/ }).click()
}

test('a newly registered author can submit a paper and sees only their own', async ({ page }) => {
  test.setTimeout(150_000)
  await register(page, 'sub')
  await expect(page).toHaveURL(/\/author/)
  await page.goto('/author/submit')
  await page.locator('input[type=file]').setInputFiles(SAMPLE)
  await page.getByLabel('Title').fill('Voice and Silence in New Accounts')
  await page.getByLabel('Abstract').fill('Managers and employees in firms: a study of voice in teams.')
  await page.locator('label.check input[type=checkbox]').check()
  await page.getByRole('button', { name: 'Submit manuscript' }).click()
  await expect(page.getByText('Manuscript received')).toBeVisible({ timeout: 120_000 })
  await page.goto('/author')
  await expect(page.getByText('Voice and Silence in New Accounts')).toBeVisible()
  await expect(page.getByText('Psychological Safety and Voice in Distributed Teams')).toHaveCount(0)  // a seeded author's paper
})

test('five wrong passwords lock the account, and the message says so', async ({ browser }) => {
  const email = await register(await (await browser.newContext()).newPage(), 'lock')
  const page = await (await browser.newContext()).newPage()
  for (let i = 0; i < 5; i++) {
    await signIn(page, 'Author', email, `wrong-password-${i}`)
    await expect(page.getByRole('alert')).toContainText('Incorrect email or password')
  }
  await signIn(page, 'Author', email, GOOD)  // the right password, but the account is locked
  await expect(page.getByRole('alert')).toContainText('Too many attempts')
  await expect(page).toHaveURL(/\/login/)
})

test('registering twice, or signing in on the wrong tab, gives a clear message', async ({ browser }) => {
  const first = await (await browser.newContext()).newPage()
  const email = await register(first, 'dup')
  await expect(first).toHaveURL(/\/author/)
  const second = await (await browser.newContext()).newPage()
  await register(second, 'dup', email.toUpperCase())
  await expect(second.getByRole('alert')).toContainText('already exists')

  const wrongTab = await (await browser.newContext()).newPage()
  await signIn(wrongTab, 'Admin', email, GOOD)
  await expect(wrongTab.getByRole('alert')).toContainText('not registered as an admin')
})

test('a missing, made-up or too-short set-password link is explained, not accepted', async ({ page }) => {
  await page.goto('/set-password')
  await expect(page.getByRole('alert')).toContainText('The link is incomplete')

  await page.goto('/set-password?token=made-up-token')
  await page.getByLabel('New password', { exact: true }).fill('short')
  await expect(page.getByRole('button', { name: /Save and sign in/ })).toBeDisabled()
  await page.getByLabel('New password', { exact: true }).fill(GOOD)
  await page.getByLabel('Repeat the password').fill(GOOD)
  await page.getByRole('button', { name: /Save and sign in/ }).click()
  await expect(page.getByRole('alert')).toContainText('expired or was already used')
  await expect(page).toHaveURL(/set-password/)
})

test('pages are guarded by role', async ({ browser }) => {
  const anon = await (await browser.newContext()).newPage()
  await anon.goto('/admin/users')
  await expect(anon).toHaveURL(/\/login/)

  const author = await (await browser.newContext()).newPage()
  await register(author, 'guard')
  await expect(author).toHaveURL(/\/author/)
  await author.goto('/admin/users')
  await expect(author).toHaveURL(/\/author/)  // sent back to their own area
  const res = await author.request.get('/api/admin/users', { headers: { Authorization: `Bearer ${await author.evaluate(() => sessionStorage.getItem('jr.token.v1'))}` } })
  expect(res.status()).toBe(403)  // and the API refuses them too
})
