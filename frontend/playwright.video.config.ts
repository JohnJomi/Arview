import { defineConfig } from '@playwright/test'
import base from './playwright.config'

// Records the walkthrough video: `npm run demo:video`. Not part of `npm run e2e`.
export default defineConfig({ ...base, testMatch: 'demo.video.ts', outputDir: 'test-results/video', timeout: 300_000 })
