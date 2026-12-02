---
name: deploy-home-k8s
description: Deploy, roll back, inspect or reconfigure the production Chinese AI News on the owner's Kubernetes cluster (Flux GitOps from a separate infrastructure repo). Use for releases, secret rotation, scaling the worker, or when the site is down.
---

# Deploy to the owner's cluster

Cluster-specific values (kubectl context, manifest path, private hostnames) are kept out of this public repo. On the
owner's machine they are in `local.md` next to this file (gitignored). Below, `$K` means
`kubectl --context <context> -n <namespace>` and `$INFRA` the app's folder in the infrastructure repo.

- Manifests in `$INFRA`: Postgres, API (with a `cain bootstrap` init container), worker, SearXNG, Services and
  ingress; Flux image automation; a SOPS-encrypted secret; the nightly backup CronJob.
- Image: `ghcr.io/dbirks/chinese-ai-news:main`, built by this repo's CI after tests pass.
- Public site: https://chinese-ai.news (admin is not exposed publicly).

## Release

Push to `main` here. CI is green → image pushed → Flux image automation commits the new digest to the infrastructure
repo → pods roll (≈10 min). The init container migrates; the worker waits for the schema. Check:

```sh
gh run list -L 3                               # CI green?
$K get pods | grep chinese-ai-news
curl -s https://chinese-ai.news/api/health
$K exec deploy/chinese-ai-news-worker -- cain jobs stats --json
```

## Rules

- GitOps only: edit files in the infrastructure repo, commit, push. No `kubectl apply/patch` against live objects.
- Secrets only as SOPS-encrypted files made with
  `kubectl create secret generic <name> --from-literal=… --dry-run=client -o yaml | sops encrypt --input-type yaml --output-type yaml /dev/stdin > <file>.enc.yaml`.
  Keys: POSTGRES_PASSWORD, CAIN_DATABASE_URL, CAIN_LLM_API_KEY, CAIN_LLM_BASE_URL, CAIN_ADMIN_TOKEN,
  CAIN_SESSION_SECRET (≥ 32 random chars). CAIN_SEARCH_URL is a plain env value on the worker. Never print secret values.
- Touch only this app's manifests.
- Pause the pipeline: set the worker `replicas: 0` and push. Roll back: see docs/RUNBOOK.md.

## Admin login

The owner reads `CAIN_ADMIN_TOKEN` from the app secret themselves and pastes it into /admin. Agents give the owner
the command and never run it, so the token never lands in a transcript or log.

## Backups

The backup CronJob (03:30 UTC) runs `cain backup dump` to a PVC (14-day retention). Manual run:
`$K create job --from=cronjob/chinese-ai-news-backup backup-manual-$(date +%s)`.
Restore with `cain backup restore <file>` into an empty database (docs/RUNBOOK.md "Backups and restore").
