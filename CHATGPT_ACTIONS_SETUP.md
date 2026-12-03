# ChatGPT Actions Setup

This fork adds an authenticated asynchronous API for ChatGPT Actions.

## Deploy on Render

1. Open https://render.com/ and connect your GitHub account.
2. Create a new Blueprint and select this repository.
3. Render reads `render.yaml` and builds the frontend and backend.
4. In the Render service environment, add credentials for the LLM provider you intend to use. The included blueprint provisions `GEMINI_API_KEY` as a secret prompt. Use Google AI Studio's Gemini API Free Tier; do not link Cloud Billing or upgrade the project to a paid tier if you want to keep model calls free.
5. Wait for the deployment to become healthy. The public origin is your Render service URL.

The blueprint generates `CONCORDIA_GPT_API_KEY`. Copy its value from Render's environment settings and keep it private. Never commit it to GitHub or paste it into a normal chat message.

## API endpoints

- `GET /api/gpt/health` checks service availability (public).
- `GET /api/gpt/templates` lists the built-in simulation templates (requires API key).
- `GET /api/gpt/templates/{template_id}` returns a complete editable configuration (requires API key).
- `POST /api/gpt/simulations` validates and queues a run (requires API key).
- `GET /api/gpt/simulations/{run_id}` returns queued/running/completed/failed state and the result (requires API key).

All simulation endpoints require the `X-API-Key` header. GPT Action runs are capped at 20 agents, 100 steps, and one concurrent run because the upstream runner shares process-global simulation state. Run records currently live in process memory and are lost on restart; deploy a single backend instance until persistent job storage is added.

## Create the ChatGPT Action

1. Create a custom GPT in ChatGPT's GPT editor.
2. Add an Action and import `openapi-gpt.yaml`.
3. Replace `https://YOUR_PUBLIC_HOST` in the imported schema with your Render HTTPS origin.
4. Select API Key authentication. Set the header name to `X-API-Key` and paste the generated `CONCORDIA_GPT_API_KEY`.
5. Save and test `checkConcordiaService`, then `listConcordiaTemplates`, `getConcordiaTemplate`, and finally `startConcordiaSimulation`.

## LLM credentials

The Action API key protects your simulation service. It is separate from the provider key used by Concordia to run agent models. For the zero-cost trial, configure `GEMINI_API_KEY` in Render and set `provider: gemini`, `model_name: gemini-3.5-flash-lite` in the simulation request. This repository's Gemini wrapper uses Google's `google.genai` client and reads `GEMINI_API_KEY` from the server environment. The Action schema accepts `llm_settings`; do not put provider keys in the Action request. Use the server environment instead.

## Important operational notes

- This is an integration scaffold, not a service already deployed by this repository change.
- Deploy behind HTTPS and keep the API key private.
- The original web UI API routes are not all covered by the new GPT-specific API-key dependency. Before exposing the full application publicly, add perimeter authentication or protect the entire service with an identity-aware proxy.
- The simulation runner writes logs and result files on the server, but the free Render filesystem is ephemeral: files can be lost when the service sleeps, restarts, or redeploys.
- Start with short simulations. Gemini's Free Tier has rate limits and availability constraints; when the free quota is exhausted, requests may fail until it resets. Do not enable paid billing if you want to avoid charges.
- Run records are currently in-memory and are lost on restart/redeploy. Do not rely on them as durable research records; download/export results and retain logs.
- The integration currently uses one provider setting for both agents and Game Master. Separate Game Master model settings are rejected explicitly rather than silently ignored.
