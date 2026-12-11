import type { KnipConfig } from 'knip'

const config: KnipConfig = {
  entry: ['scripts/e2e.mjs', 'serve.mjs'],
  ignore: ['src/tanstack-table.d.ts'],
}

export default config
