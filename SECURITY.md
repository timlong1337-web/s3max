# S3X Security Model

## Credentials

- S3X resolves credentials **only** through the boto3 provider chain: shared
  config/credentials profiles, environment variables, IAM roles (EC2 instance,
  ECS/container, IRSA), SSO, and explicitly configured STS assume-role setups.
- Secret access keys and session tokens are **never** stored, displayed,
  logged, or written to SQLite/config files. The profiles UI shows names only.
- The structured logger (`logging_setup.py`) additionally redacts anything that
  pattern-matches a secret before it reaches a log sink.

## Authorization

- S3X never bypasses IAM, KMS key policies, SCPs, bucket policies, VPC
  endpoints, or Block Public Access. A denied API call surfaces in the UI/CLI
  as **Permission Required** with the exact operation name.
- The policy analyzer and "why can this principal access" explainer evaluate
  only the resource policy they are given and say so explicitly — they do not
  simulate IAM identity policies, boundaries or SCPs.

## Findings quality

Security findings always carry:

- `severity` — CRITICAL / HIGH / MEDIUM / LOW / INFO
- `confidence` — CONFIRMED / LIKELY / POTENTIAL / UNKNOWN
- `evidence` — the actual configuration/policy fragment that triggered the rule
- `remediation` — a concrete fix

Public-accessibility claims are only CONFIRMED when AWS's own evaluation
(`GetBucketPolicyStatus`) or an explicit AllUsers grant provides evidence;
denied probes produce UNKNOWN-confidence findings instead of guesses.

## Destructive-operation safety

Every mutating flow (delete, bulk delete, move, metadata replacement,
storage-class change, lifecycle apply, migration, recovery, batch job creation,
multipart aborts) follows:

1. **dry run** — API returns `dry_run: true` + preview unless `confirm: true`
2. **preview** — affected resources/counts/bytes/cost estimates shown
3. **confirmation** — modal confirmation, with type-to-confirm for bulk deletes
4. **audit log** — every operation recorded with timestamp, app user, profile,
   account, operation, resource, result and an operation ID (`op-…`)
5. S3 Batch Operations jobs are created with `ConfirmationRequired=true`, so
   AWS itself holds them Suspended until explicitly activated.

## Web surface

- All rendered values pass through Jinja autoescaping (server) and an `esc()`
  helper (client) — no `innerHTML` of raw remote strings.
- Presigned download URLs are short-lived (15 minutes).
- S3X is designed to run on a trusted admin network / localhost; place it
  behind your own reverse-proxy authentication if exposed further.

## Reporting a vulnerability

Open a GitHub issue marked `security` (or contact the repository owner
privately for sensitive reports).
