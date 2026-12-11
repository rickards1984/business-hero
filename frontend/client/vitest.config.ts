import { defineConfig, mergeConfig } from 'vitest/config';
import viteConfig from './vite.config';

// MSG-2a: Vitest runs in check.sh. The app refuses to start without an API base URL, so tests get a
// placeholder; every test stubs fetch and never reaches it.
export default mergeConfig(viteConfig, defineConfig({
  test: {
    env: { VITE_API_BASE_URL: 'http://api.test' },
    // OUT-30 (Mike, 11 Dec 2026): screen tests import whole pages; under check.sh full's load the first import can
    // pass the 5 s default. A slower start is not a wrong answer.
    testTimeout: 15000,
  },
}));
