<!-- Author: Animesh Kumar Dubey -->

# OpsPilot Frontend

React + TypeScript SRE console for incident triage, evidence-linked agent investigations, sandbox simulation, and approval requests. The current UI uses synthetic data. Simulation and approval actions update demo state only; the app cannot execute production changes.

## Requirements

- Node.js 20.19+ or 22.12+ (Node.js 22 LTS recommended)
- npm 10+
- Backend services are optional for exploring the demo UI.

## Install and run locally

```bash
cd frontend
npm install
npm run dev
```

Open the local address printed by Vite, usually `http://localhost:5173`.

Build and preview the production bundle:

```bash
npm run build
npm run preview
```

Run the UI tests:

```bash
npm test
```

Run them with line coverage (fails below 90%):

```bash
npm run coverage
```

## Run with the local platform

From the repository root, start the API, AI service, PostgreSQL, Redis, and Keycloak using Docker Compose:

```bash
docker compose up --build
```

In a second terminal run `cd frontend && npm install && npm run dev`. The UI can be explored without a backend. OIDC login and API integration are connected as those service endpoints are implemented; frontend bundles must never contain client secrets.

## Tests and build

Vitest and React Testing Library verify incident selection, simulation gating, and the requirement for a second reviewer. GitHub Actions runs the test suite with a 90% line coverage gate and the production build on pushes and pull requests.
