# VoyageMind frontend

This application keeps the adapted layout, navigation, theme system, and UI components from [satnaing/shadcn-admin](https://github.com/satnaing/shadcn-admin), upstream commit `de00d9aecf83d50a2aba9770fdf25c4811b39281`. The upstream MIT license is retained in [LICENSE](LICENSE); project-specific notice details are in [../THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md).

Install with `pnpm install --frozen-lockfile`, then run `pnpm dev` for the Vite development server. The development server proxies `/api` to `http://127.0.0.1:8000`; set `VOYAGEMIND_API_PROXY_TARGET` to override it. Use `pnpm test`, `pnpm lint`, and `pnpm build` for local checks.
