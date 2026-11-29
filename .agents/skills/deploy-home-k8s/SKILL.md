---
name: deploy-home-k8s
description: Deploy, roll back, inspect or reconfigure the production Chinese AI News on the owner's home Kubernetes cluster (Flux GitOps in ~/dev/home-k8s, tailnet-only at chinese-ai-news.beluga-wyvern.ts.net). Use for releases, secret rotation, scaling the worker, or when the site is down.
---

# Deploy to home k8s

- Manifests: `~/dev/home-k8s/apps/chinese-ai-news/`
  - `chinese-ai-news.yaml`: Postgres, API (with a `cain bootstrap` init container), worker, Service and tailnet Ingress.
  - `chinese-ai-news-image-automation.yaml`: Flux image automation.
  - `chinese-ai-news-secrets.enc.yaml`: SOPS-encrypted secret.
- Image: `ghcr.io/dbirks/chinese-ai-news:main` (private), built by this repo's CI after tests pass.
- URL: https://chinese-ai-news.beluga-wyvern.ts.net (tailnet only).
- kubectl: always `--context admin@home` (the default context is broken).

## Release

Push to `main` here. CI is green → image pushed → Flux image automation commits the new digest to home-k8s → pods roll
(≈10 min). The init container migrates; the worker waits for the schema. Check:

```sh
K="kubectl --context admin@home -n default"
gh run list -L 3                               # CI green?
$K get pods | grep chinese-ai-news
curl -s https://chinese-ai-news.beluga-wyvern.ts.net/api/health
$K exec deploy/chinese-ai-news-worker -- cain jobs stats --json
```

## Rules (from home-k8s AGENTS.md)

- GitOps only: edit files in home-k8s, commit, push. No `kubectl apply/patch` against live objects.
- The home-k8s repo is PUBLIC: secrets only as `*.enc.yaml` made with
  `kubectl create secret generic chinese-ai-news-secrets -n default --from-literal=… --dry-run=client -o yaml | sops encrypt --input-type yaml --output-type yaml /dev/stdin > apps/chinese-ai-news/chinese-ai-news-secrets.enc.yaml`.
  Keys: POSTGRES_PASSWORD, CAIN_DATABASE_URL, CAIN_LLM_API_KEY, CAIN_LLM_BASE_URL, CAIN_ADMIN_TOKEN, CAIN_SESSION_SECRET.
  The Collective key comes from the `LLMC_API_KEY` env var; never print it. Reloader restarts pods on secret change.
- Don't touch other apps or the GPU model deployments. Pull secrets: `market-agent-ghcr-pull` (default ns, pods) and
  `communication-ghcr-pull` (flux-system, image scanning).
- Pause the pipeline: set the worker `replicas: 0` and push. Roll back: see docs/RUNBOOK.md.

## Admin login

`kubectl --context admin@home -n default get secret chinese-ai-news-secrets -o jsonpath='{.data.CAIN_ADMIN_TOKEN}' | base64 -d`
(show it only to the owner, never in logs or commits), then sign in at /admin.

## Backups

`chinese-ai-news-backup` CronJob (03:30 UTC) runs `cain backup dump` to the `chinese-ai-news-backups` PVC (14-day
retention; an init container chowns the local-path dir for uid 10001). Manual run:
`kubectl --context admin@home -n default create job --from=cronjob/chinese-ai-news-backup backup-manual-$(date +%s)`.
Restore with `cain backup restore <file>` into an empty database (docs/RUNBOOK.md "Backups and restore").
