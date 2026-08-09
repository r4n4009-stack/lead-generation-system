# Vercel migration sources

The migration follows the official Vercel documentation retrieved on 2026-08-09:

1. https://vercel.com/docs/frameworks/backend/fastapi — Vercel's FastAPI guide states that Vercel loads a top-level FastAPI instance named `app` from supported entrypoints, supports `api/` entrypoints, and configures function duration through the `functions` object in `vercel.json`.
2. https://vercel.com/docs/functions/runtimes/python — Vercel's Python runtime guide states that dependencies may be declared in `requirements.txt`, Python versions may be set with `.python-version`, and Python functions can live under `/api` with a top-level ASGI/WSGI `app`.
3. https://vercel.com/docs/project-configuration/vercel-json — Vercel's configuration reference documents the root `vercel.json`, `framework`, `functions`, `excludeFiles`, `headers`, and `rewrites` properties used by this project.
