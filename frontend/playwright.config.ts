import { defineConfig, devices } from '@playwright/test';
import os from 'node:os';
import path from 'node:path';

// End-to-end tests run against the real FastAPI backend serving the production
// build, with deterministic fixture providers (no paid API calls, no models).
const PORT = Number(process.env.SWISSVOICE_E2E_PORT ?? 18765);
process.env.SWISSVOICE_E2E_DATA ??= path.join(os.tmpdir(), `swissvoice-e2e-${Date.now()}`);

// Uses an installed Chrome by default; set PW_CHANNEL=chromium after
// `npx playwright install chromium` to use Playwright's bundled browser instead.
const channel = process.env.PW_CHANNEL ?? 'chrome';
const fakeMedia = ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'];

export default defineConfig({
  testDir: 'e2e',
  timeout: 30_000,
  fullyParallel: false,
  workers: 1,
  reporter: [['list']],
  use: {
    baseURL: `http://127.0.0.1:${PORT}`,
    permissions: ['microphone'],
    trace: 'retain-on-failure',
  },
  projects: [
    {
      name: 'desktop',
      grepInvert: /@mobile/,
      use: {
        ...devices['Desktop Chrome'],
        channel: channel === 'chromium' ? undefined : channel,
        launchOptions: { args: fakeMedia },
      },
    },
    {
      // Viewport/touch emulation only: this is Chromium, NOT iPhone Safari.
      name: 'mobile-viewport',
      grep: /@mobile/,
      use: {
        ...devices['iPhone 13'],
        browserName: 'chromium',
        channel: channel === 'chromium' ? undefined : channel,
        launchOptions: { args: fakeMedia },
      },
    },
  ],
  webServer: {
    command: `uv run --project ../backend --extra local swissvoice serve --port ${PORT}`,
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 120_000,
    env: {
      SWISSVOICE_ENABLE_FIXTURE_PROVIDERS: 'true',
      SWISSVOICE_WHISPER_ENABLED: 'false',
      SWISSVOICE_DATA_DIR: process.env.SWISSVOICE_E2E_DATA,
      SWISSVOICE_FRONTEND_DIST: path.resolve('dist'),
      SWISSVOICE_ACCESS_TOKEN: '',
      SWISSVOICE_LOG_LEVEL: 'WARNING',
      OPENAI_API_KEY: '',
      SWISSVOICE_CLAUDE_ENABLED: 'false',
    },
  },
});