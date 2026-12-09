import { expect, test, type Page } from '@playwright/test'

const PASSWORD = process.env.DEMO_PASSWORD!
const STAMP = Date.now()
const GOOD = 'a-long-enough-passphrase'

async function signIn(page: Page, role: 'Author' | 'Reviewer' | 'Admin', email: string, password: string) {
  await page.goto('/login')
  await page.getByRole('tab', { name: role }).click()
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: /Sign in/ }).click()
}

test('an author registers, an admin invites a reviewer who sets a password, then deactivates them', async ({ browser }) => {
  // 1. Self-registration: signed in straight away, as an author.
  const author = await (await browser.newContext()).newPage()
  await author.goto('/register')
  await author.getByLabel('Full name').fill('Ana Lima')
  await author.getByLabel('Email').fill(`ana${STAMP}@uni.edu`)
  await author.getByLabel('Institution').fill('Uni of Testing')
  await author.getByLabel('Password').fill('short')
  await expect(author.getByRole('button', { name: /Create account/ })).toBeDisabled()  // the rule is enforced before the server
  await author.getByLabel('Password').fill(GOOD)
  await author.getByRole('button', { name: /Create account/ }).click()
  await expect(author).toHaveURL(/\/author/)

  // 2. The admin invites a reviewer and gets a one-time link.
  const admin = await (await browser.newContext()).newPage()
  await signIn(admin, 'Admin', 'admin@demo.org', PASSWORD)
  await expect(admin).toHaveURL(/\/admin/)
  await admin.goto('/admin/users')
  await expect(admin.getByText(`ana${STAMP}@uni.edu`)).toBeVisible()  // the new author is in the real list
  await admin.getByRole('button', { name: 'Invite user' }).click()
  await admin.getByLabel('Full name').fill('Nia Obi')
  await admin.getByLabel('Email').fill(`nia${STAMP}@uni.edu`)
  await admin.getByLabel('Institution').fill('Uni of Testing')
  await admin.getByLabel('Areas of expertise').fill('Strategy, International Business and FDI')
  await admin.getByRole('button', { name: 'Create account and link' }).click()
  const link = await admin.getByLabel('Set-password link').inputValue()
  expect(link).toContain('/set-password?token=')
  await expect(admin.locator('tr', { hasText: `nia${STAMP}@uni.edu` })).toContainText('Invited')

  // Before the password is set, the account cannot sign in.
  const nia = await (await browser.newContext()).newPage()
  await signIn(nia, 'Reviewer', `nia${STAMP}@uni.edu`, GOOD)
  await expect(nia.getByRole('alert')).toContainText('Incorrect email or password')

  // 3. The link sets the password and signs the reviewer in. It works once.
  await nia.goto(link)
  await nia.getByLabel('New password', { exact: true }).fill(GOOD)
  await nia.getByLabel('Repeat the password').fill(GOOD + 'x')
  await expect(nia.getByText('The two passwords differ.')).toBeVisible()
  await nia.getByLabel('Repeat the password').fill(GOOD)
  await nia.getByRole('button', { name: /Save and sign in/ }).click()
  await expect(nia).toHaveURL(/\/reviewer/)
  const again = await (await browser.newContext()).newPage()
  await again.goto(link)
  await again.getByLabel('New password', { exact: true }).fill(GOOD + 'zz')
  await again.getByLabel('Repeat the password').fill(GOOD + 'zz')
  await again.getByRole('button', { name: /Save and sign in/ }).click()
  await expect(again.getByRole('alert')).toContainText('expired or was already used')

  // 4. Deactivating ends their session and blocks sign-in.
  admin.once('dialog', (d) => d.accept())
  await admin.getByRole('button', { name: 'Deactivate Nia Obi' }).click()
  await expect(admin.locator('tr', { hasText: `nia${STAMP}@uni.edu` })).toContainText('Deactivated')
  await nia.reload()
  await expect(nia).toHaveURL(/\/login/)
  const blocked = await (await browser.newContext()).newPage()
  await signIn(blocked, 'Reviewer', `nia${STAMP}@uni.edu`, GOOD)
  await expect(blocked.getByRole('alert')).toContainText('deactivated')
})
