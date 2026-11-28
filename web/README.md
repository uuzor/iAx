# Lussh web workspace

The React/Vite dashboard uses the Lussh control-plane API for account creation,
chat, agents, delegated research tasks, and usage reporting. EasyUI components
are installed in `src/components/ui/`; the app composes the chat, prompt input,
agent activity, and interactive timeline components.
The installed component source is MIT-licensed; see `src/components/ui/LICENSE`.

## Local development

```sh
npm install
npm run dev
```

By default, Vite proxies API routes to `http://127.0.0.1:8000`. Set
`LUSSH_API_TARGET` to use another control-plane address; the legacy
`PAS_API_TARGET` variable is still accepted. For a deployed frontend
served from the same origin as the API, no proxy setting is needed. To point the
browser directly at a separate API origin, set `VITE_API_URL` before building.

## Production build

```sh
npm run build
```
