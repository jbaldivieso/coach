# Claude Code Instructions for Coach

This document provides instructions for AI agents working on this codebase.

## Working Directory Context

Commands should be run from specific directories:
- Backend commands: `cd backend` first, prefix with `DJANGO_SETTINGS_MODULE=config.settings`
- Frontend commands: `cd frontend` first

## Common Tasks

```bash
# Backend tests
cd backend && DJANGO_SETTINGS_MODULE=config.settings uv run pytest -v

# Frontend tests
cd frontend && npm run test:run

# Both dev servers at once, from the repo root (run `npm install` at the root once first)
npm run dev
```

**Note:** The production build uses `base: "/static/"` for Django static file serving. Use `npm run preview` (Vite's preview server) to test production builds locally - it handles the `/static/` base path correctly.

## Code Patterns

New API endpoints go in app-specific `backend/<app>/api.py` routers, registered in `backend/config/api.py`.
The exception is the MCP server for the Claude connector, `backend/lifting/mcp.py`.
It's a plain Django view routed in `backend/config/urls.py` at `/mcp`, with no
trailing slash because the URL must equal the OAuth resource identifier exactly.
It uses OAuth bearer tokens instead of session auth. New MCP tools go in its
`TOOLS`, and they reuse the schemas in `lifting/api.py` and the logic in
`lifting/services.py`.

Frontend API calls go through `api` in `src/api/client.ts`.

Use the components in `src/components/ui/` (AppBar, Btn, Stepper, SetChips,
Sheet, MonthCalendar, Autocomplete, Icon) and the tokens in
`src/styles/tokens.scss`. Yellow (`--y`) means "live / act now" only: the app
bar, the current set, the primary action, the rest screen. Black (`--k`) means
state. Names and labels are condensed caps (`.caps`, `.eyebrow`); numbers and
comments stay regular width. Supersets are the only striped (`--hazard`) element.

## Important Notes

1. **DJANGO_SETTINGS_MODULE:** The environment has `DJANGO_SETTINGS_MODULE=settings.local` set. Always override with `DJANGO_SETTINGS_MODULE=config.settings` for Django commands.

2. **Session Auth:** The app uses Django session authentication (not JWT). Sessions last 2 weeks.

3. **CSRF:** The API client sends the `csrftoken` cookie with every POST/PUT/DELETE, and fetches a token itself when there's no cookie or the server refuses one. Callers don't fetch tokens. `api` calls never throw: a network failure comes back as `{ data: null, error }`.

4. **Mobile First:** Design for a 390px-wide phone first. The smallest target device is an iPhone 12 Pro (390×844 CSS px), so layouts don't need to fit anything narrower. Touch targets are at least 44px. The layout centers at `--content` width on larger screens.

5. **PWA:** Screen Wake Lock API works better when installed as PWA on iOS.

6. **Git:** Commit on the current branch, `main` included. Don't create a new branch to commit unless asked.

## File Locations

| Purpose | Location |
|---------|----------|
| Plan view (new plans, saved plans, editing finished sessions, Edit mid-session at `track-edit`) | `frontend/src/views/PlanView.vue`, logic in `src/utils/plan.ts` |
| Live session state, saving, rest timer | `frontend/src/stores/activeSession.ts` |
| Rest screen (wake lock), rest alarm on Lift and Edit | `frontend/src/components/RestTimer.vue`, `src/composables/useRestAlarm.ts`, `src/utils/audio.ts` |
| Exercise history cache | `frontend/src/composables/useExerciseHistory.ts` |
| What's New entries | `frontend/src/data/changelog.ts` |
| Templates (validation and saving shared by the API and MCP, the "Start from…" list) | `backend/lifting/services.py`, `frontend/src/views/StartFromView.vue` |
| MCP server for the Claude connector, and the OAuth it signs in with | `backend/lifting/mcp.py`, `backend/accounts/oauth.py` |
