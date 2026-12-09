import { defineConfig } from '@playwright/test'

// Starts the API (on its own database, wiped and re-seeded) and the Vite dev server, then drives Chromium.
// Needs the local database: docker compose up -d
const PASSWORD = process.env.DEMO_PASSWORD ?? 'e2e-demo-password'
process.env.DEMO_PASSWORD = PASSWORD

export default defineConfig({
  testDir: './e2e',
  // The classifier walkthrough needs the promoted practice model and is slow (slowMo), so it is opt-in:
  //   E2E_CLASSIFIER_DEMO=1 npx playwright test e2e/classifier-demo.spec.ts --headed
  testIgnore: process.env.E2E_CLASSIFIER_DEMO ? [] : ['**/classifier-demo.spec.ts'],
  timeout: 60_000,
  workers: 1,
  use: { baseURL: 'http://localhost:5173', trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  webServer: [
    {
      command: '.venv/bin/python -m app.seed --reset && .venv/bin/uvicorn app.main:app --port 8787',
      cwd: '../backend',
      url: 'http://127.0.0.1:8787/docs',
      env: {
        DEMO_PASSWORD: PASSWORD,
        APP_ENV: 'test',
        DATABASE_URL: process.env.E2E_DATABASE_URL ?? 'postgresql+psycopg://arview:arview@localhost:5433/arview_e2e',
        STORAGE_DIR: 'storage/e2e',
      },
      reuseExistingServer: false,
      timeout: 180_000,
    },
    { command: 'npm run dev', url: 'http://localhost:5173', reuseExistingServer: true },
  ],
})
