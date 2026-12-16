# Handoff notes

Shared scratchpad for whoever (or whichever agent) picks this up next. Keep it
short — a line or two per item, delete entries once they are done. This is not
a changelog; `git log` already is one.

Architectural decisions that back these items live in [ADR.md](ADR.md). **Always
update ADR.md in the same change** when you add, change, or close a Handoff item
that implies a decision (Handoff = list; ADR = context / decision / consequences).

Last updated: 2026-12-15 (ADR-104 GitLab rhlw-seed repo)

## Where the pieces live

| Piece | Repo |
|---|---|
| Helm charts, Showroom content, dashboard | this repo (`rhpds/lightwell-workshop`), pushes straight to `main` |
| Catalog item `lb1815-lightwell-tenant` | `rhpds/agnosticv`, `rh1-2027/` — via PR |
| OpenCode agent prompts, EDA rulebooks, AAP playbooks | `rhpds/lw-sdlc-opencode` — via PR |
| Acme sample apps (6) | `redhat-ads-tech/{wire-transfer-svc,benefits-mgmt-app,report-generator-app,wire-transfer-audit,wire-transfer-notify,wire-transfer-compliance}` |
| Lightwell remediation seed | `redhat-ads-tech/lb1815-lw-seed` → per-tenant GitLab `rhlw-seed` (public) |
| Acme deployment manifests | `redhat-ads-tech/acme-deployment` — Helm chart for Argo CD app-of-apps |
| Tekton remediation operator helper + docs | this repo — [`remediation-helper/`](remediation-helper/) (scripts + [`docs/`](remediation-helper/docs/)) |
| Tekton remediation pipeline stages | this repo — [`PIPELINE-FLOW.md`](PIPELINE-FLOW.md) (intake ≠ app; three pipelines) |
| PR failure adapt-plan (plan issue → `/approve-plan` on issue → push onto Renovate MR; Dev Spaces on re-fail) | OpenSpec [`openspec/changes/build-failure-adapt-plan/`](openspec/changes/build-failure-adapt-plan/) · [ADR-070](ADR.md#adr-070--build-pull-request-failure-adapt-plan-junction) · [ADR-082](ADR.md#adr-082--one-mr-adapt-plan-approve-on-issue) · [ADR-072](ADR.md#adr-072--dev-spaces-on-adapt-plan-re-failure) · E2E `qa-automation/test-adapt-plan-flow.sh` · agent/runner in `rhpds/lw-sdlc-opencode` |

## Recently done

- **GitLab rhlw-seed repo for remediation fixtures (15 Dec, ADR-104).**
  Per-tenant public `rhlw-seed` project seeded from
  `redhat-ads-tech/lb1815-lw-seed` (main). `publish-remediation.sh` now
  tries the GitLab repo first (Maven layout) before local fixtures or
  restamp. When the seed version exists, uploads **all** artifacts to
  Nexus (jar, pom, sources, javadoc, SBOM, provenance, GPG signatures,
  checksums, maven-metadata.xml) — preserving the real Lightwell POM and
  `.asc` signatures. Falls back to generated POM + restamp when the
  version is not in the seed repo. `fetch_showroom_fixture()` removed.
  Source URL configurable via `rhlwSeed.repoURL` / `rhlwSeed.sourceRef`.
  → [ADR-104](ADR.md#adr-104--gitlab-rhlw-seed-repo-for-remediation-fixtures)

- **Pipeline-level results for PipelineRun attestations (14 Dec,
  ADR-103).** Added `IMAGE_URL` and `IMAGE_DIGEST` as pipeline results
  in `build-push-to-main.yaml` across all 6 Acme app repos. Chains now
  stores the PipelineRun attestation as an OCI referrer alongside the
  image — 3 referrers per image (TaskRun provenance, PipelineRun
  provenance, cosign signature). Verified with `cosign verify-attestation`
  on all 6 apps. Changes applied to both upstream GitHub repos and
  tenant GitLab (qb2p8).
  → [ADR-103](ADR.md#adr-103--pipeline-level-results-for-pipelinerun-attestation-storage)

- **OCI 1.1 referrers and operator-managed Chains audience (14 Dec,
  ADR-102).** Switched Chains from legacy `.sig`/`.att` tags to
  `sigstore-bundle` (OCI 1.1 Referrers API). Replaced fragile
  InstallerSet Python patching with operator-managed
  `options.deployments` block in TektonConfig CR. Linked
  `nexus-push-credentials` to `pipeline` SA for Chains registry auth.
  Verified: `cosign tree` shows referrers; `cosign verify-attestation`
  passes against cluster TUF root. Amends ADR-017.
  → [ADR-102](ADR.md#adr-102--oci-11-referrers-and-operator-managed-chains-audience)

- **PAUSED 11 Dec — MLflow is not currently wanted.** The work below is
  **still deployed and running** on `v2-main`: RHOAI (operator,
  dashboard, MLflow, PostgreSQL — roughly 1 CPU / 3Gi / 30Gi PVC) and
  the MLflow exporter + noise filter on the shared collector. That is a
  deliberate decision, not an oversight; leave it alone unless you need
  the capacity. To switch it off cleanly, set `rhoai.enabled: false` and
  `lightwellObservability.mlflow.enabled: false` in
  `automation/gitops/bootstrap-infra/values.yaml` — Argo prunes the
  RHOAI Application and the collector reverts to Tempo-only, with the
  code left in git. Snapshot branches to resume from:
  [`feat/rhoai-mlflow-agent-traces`](https://github.com/rhpds/lightwell-workshop/tree/feat/rhoai-mlflow-agent-traces)
  here, and `feat/mlflow-trace-export` in `blues-man/lw-sdlc-opencode`
  (prompt/response capture — stdlib-only OTLP exporter, needs an
  `sdlc-opencode` image rebuild to take effect).
  Two items were never built: per-tenant workspaces/experiments and
  RHOAI dashboard RBAC. Both are blocked on the same constraint —
  bootstrap-infra does not know tenant guids, and MLflow authorises per
  namespace, so per-tenant visibility needs a collector in the tenant
  chart.

- **MLflow from RHOAI as a second trace sink (11 Dec, ADR-101).** New
  chart `automation/gitops/cluster/rhoai` — rhods-operator `stable-3.x`
  (3.5.5), a DataScienceCluster with only `mlflowoperator` + `dashboard`
  Managed, the cluster-scoped singleton `MLflow` CR and its PostgreSQL.
  **No agent was reconfigured**: the fan-out is a second exporter
  `otlphttp/mlflow` beside `otlp/tempo` in the collector OpenCode
  already points at, so the tenant chart is untouched.
  Four things to know before you touch this, all in
  [`cluster/rhoai/README.md`](automation/gitops/cluster/rhoai/README.md):
  (1) without `mlflow.opendatahub.io/workspace=true` on
  `lightwell-observability`, **every** MLflow call 404s "Workspace not
  found" — so a 404 does not mean you have the path wrong;
  (2) ingest is `/v1/traces` (no prefix) but the REST API is
  `/mlflow/api/2.0/mlflow/...` (prefix) — both are correct;
  (3) `experiments/search` is POST-only, a GET gets a 404 HTML page;
  (4) the experiment id is patched in by a PostSync hook, and it
  survives because the chart **does not render that header at all** —
  `ignoreDifferences` + `RespectIgnoreDifferences` were measured here to
  be insufficient on their own, since they do not protect a field the
  desired manifest declares.
  No DSCI monitoring patch was needed here — `default-dsci` went
  `Ready=True` by itself with COO in `openshift-operators`.
  → [ADR-101](ADR.md#adr-101--mlflow-from-rhoai-as-a-second-trace-sink-via-collector-fan-out)

- **Bridge resolves Snow on MR merge, not ArgoCD Healthy (9 Dec,
  ADR-100).** Deleted `maybe_resolve_promoted_apps`,
  `deployment_health_for_app`, `deploy_paths_for_revision` (~-65 lines
  net). Snow child resolves when `scan_merged_mrs()` sees a merged
  Lightwell MR; parent resolves when all children are done. ArgoCD
  `scan_argo_app()` now posts deploy comments only. Fixes premature
  resolution from seed builds and unrelated promotes.
  Bridge RBAC: added `lightwell-backport-briefs` to ConfigMap access.
  GitLab group labels `lightwell/clean` (green, priority 2) and
  `lightwell/adapt` (red, priority 1) created at provisioning;
  `report-validation` auto-labels MRs. Intake pipeline name prefix
  changed from `lw-` to `lw-intake-`. `publish-remediation.sh` uses
  `oc replace` instead of `oc apply` for backport brief ConfigMap.
  Module 2 content updated with current advisory count + brief line.
  → [ADR-100](ADR.md#adr-100--bridge-resolves-snow-on-mr-merge-not-argocd-healthy)

- **Multi-app org.json blast radius (8 Dec, ADR-099).** Three new
  Quarkus 3.40.1 apps (`wire-transfer-audit`, `wire-transfer-notify`,
  `wire-transfer-compliance`) added to `appSeeds`. All use
  `org.json:json:20220320`; tests pass with both original and
  remediated jar (no deep nesting). Intake blast radius correctly finds
  4 affected apps, opens Snow children + one-shot Renovate Jobs for
  each. Three go green (auto_approve/LOW), wire-transfer-svc goes red
  (adapt-plan). GitHub repos at `redhat-ads-tech/*` with `main` +
  `v2-main` branches. `acme-deployment` updated with 3 new entries.
  PaC `build-pull-request.yaml` git safe.directory fix applied to all
  6 app repos.
  → [ADR-099](ADR.md#adr-099--multi-app-orgjson-blast-radius)

- **One-shot Renovate Job (8 Dec, ADR-098).** Intake now creates a
  `batch/v1 Job` instead of a `RenovateJob` CR. Fires immediately (no
  cron wait), self-cleans via `ttlSecondsAfterFinished: 300`. Bridge no
  longer deletes `RenovateJob` CRs — dead code removed (`delete_renovate_job`,
  `RENOVATE_API`, `renovate_job_name_for_path`). RBAC: added `create`/`delete`
  to `batch/jobs` in `renovatejob-manager` Role. Secret key is `RENOVATE_TOKEN`
  (not `token`). Module 2's cron RenovateJob still uses the operator.
  → [ADR-098](ADR.md#adr-098--one-shot-renovate-job-for-intake)

- **Module 3 content de-Renovated (8 Dec).** Replaced "RenovateJob",
  "Renovate opens", "Renovate merge request" with platform-neutral language.
  Remaining `renovate` references are the `policy.json` owner value.

- **Module 2 switched to tomcat-embed-core (8 Dec).** `jackson-databind`
  caused Module 3 crosstalk (wire-transfer-svc also uses it). Module 2
  now publishes `org.apache.tomcat.embed:tomcat-embed-core:9.0.83.rhlw-00001`
  targeting only `report-generator-app`.

- **Snow parent/child UI (3 Dec).** Expandable parent/child grouping in
  the incident list with triangle expanders, indented child cells, blue
  stripe, persist state. Detail view shows parent/child links with
  truncated descriptions. Attachments API (upload/download/list).
  → [ADR-097](ADR.md#adr-097--snow-parent-child-ui-and-attachments)

- **Idempotent seed (7 Dec, ADR-096).** `create-gitlab-tenant` checks if
  the GitLab repo already has commits and skips the clone/force-push.
  Prevents re-syncs from overwriting merged MRs and causing conflicts.
  → [ADR-096](ADR.md#adr-096--idempotent-create-gitlab-tenant)

- **publish-remediation.sh fixes (7 Dec, ADR-095).** Purl API for CVE
  discovery (falls back to free-text). Table-formatted advisory output.
  Removed CVE/OSV count limits. Showroom host derived from NEXUS_HOST
  domain (tenant user can't `oc get route` in showroom namespace).
  → [ADR-095](ADR.md#adr-095--purl-api-and-showroom-host-derivation)

- **Helm/RBAC fixes for V2 provisioning (7 Dec, ADR-094).** rhads chart
  broken by `{{ namespace }}` in a comment. sdlc namespace + RBAC moved
  to wave 0 for remiq-agent PAT. DevSpaces namespace always created.
  Python heredoc in devfile rewriter replaced with inline `python3 -c`.
  → [ADR-094](ADR.md#adr-094--v2-provisioning-fixes)

- **Multi-step intake + intake brief (4 Dec, ADR-093).** `lightwell-intake`
  is five tasks with shared workspace logs; `generate-brief` builds/attaches
  markdown (TPA apps + osv.dev) when publish fixture missing. Fixes attach
  race vs Nexus webhook.
  → [ADR-093](ADR.md#adr-093--multi-step-lightwell-intake--intake-owned-backport-brief)

- **Kill RenovateJob after MR opens (4 Dec, ADR-092).** Bridge polls
  opened Lightwell/Renovate MRs and deletes intake `lw-{app}` jobs in
  `user-{guid}-renovate` (Module 2 `renovate-{guid}` untouched). RBAC +
  `RENOVATE_NAMESPACE` on the bridge Deployment. Roll live tenants
  (ConfigMap + Role; ADR-051). Catch-up must **not** delete on historical
  merged MRs (races next GAV) — open/new-merge only.
  → [ADR-092](ADR.md#adr-092--delete-intake-renovatejob-once-its-mr-is-open)

- **Backport brief → SNOW attachments (4 Dec, ADR-091).** Took snow
  Attachment API from workshop `v2-main` `846eecd` (not a hand-roll);
  `publish-remediation.sh` stores brief in `lightwell-backport-briefs`;
  intake attaches on ticket create; bridge re-attaches before resolve.
  Curated `org.json_json_20220320.0.0.rhlw-00003.md` fixture. Smoked on
  `snow-8qwsl` (INC0023254 after pull).
  → [ADR-091](ADR.md#adr-091--publish-time-backport-brief-attached-to-snow)

- **Remediation lifecycle gaps (4 Dec, ADR-090).** Tekton `cicd-eda-bridge`
  redeployed for SNOW comments/Resolved + plan-issue close on MR merge;
  intake writes `lightwell-snow-map`; apply runner posts Adaptation Complete;
  `verify-remediation-kickoff.sh` for benefits Nexus+TPA. OpenSpec
  `openspec/changes/remediation-lifecycle-gaps/`. Rebuild `sdlc-opencode`
  (script in `lw-sdlc-opencode`) + sync tenant chart for bridge Deployment.
  → [ADR-090](ADR.md#adr-090--tekton-lifecycle-snow-close-out-apply-completion-note-plan-issue-close)

- **Showroom kickoff for adapt-plan junction (4 Dec, ADR-087).**
  `publish-remediation.sh adapt-plan` alias + hard-stop jar mirrored under
  `content/modules/ROOT/attachments/`. Piped Showroom runs discover the
  tenant Showroom Route and download the jar (no restamp). Module 3 section
  “When Validation Fails (adapt-plan)” has the student one-liner.
  → [ADR-087](ADR.md#adr-087--orgjson-junction-gav-must-be-the-hard-stop-jar)

- **Plan issue OpenVEX + threat model (4 Dec, ADR-089).** Builds OpenVEX
  0.2 and runs `rgctl vuln threat-model` on main; Verdict table ends with a
  **Threat model** link; both `openvex.json` and `threat-model.json` are
  attached on the plan issue. First ship (`sdlc-opencode-33`) broke plan on
  2tj57 `adapt-28`: ash rejected bash `ATTACH_ARGS=()`, then busybox `cp`
  same-file aborted before issue-create. Fixed POSIX attach flags + no-op
  copy; image `sdlc-opencode-35`.
  → [ADR-089](ADR.md#adr-089--adapt-plan-issue-carries-openvex)

- **Clean junction cycle on 2tj57 (4 Dec).** Wipe MRs/issues + reset
  wire-transfer; Renovate `versioningTemplate` has `(\.0)*`; publish
  fixture hard-stop → intake → Renovate [!25](https://gitlab-gitlab.apps.cluster-v8nml.dyn.redhatworkshops.io/acme-2tj57/wire-transfer-svc/-/merge_requests/25)
  → PaC red (`SwiftMessageParserIT#pathologicalNestingStillParses`) →
  plan [#11](https://gitlab-gitlab.apps.cluster-v8nml.dyn.redhatworkshops.io/acme-2tj57/wire-transfer-svc/-/issues/11)
  (Mermaid + Attack boundaries + MR already-fixed). `/approve-plan`
  started apply but **no commit** landed — see Next up 00ak / ADR-088.

- **org.json junction hard-stop jar (4 Dec, ADR-087).** Root cause of
  green PaC on !24: `publish-remediation.sh` restamped upstream (same
  `JSONML.class`). Now vendors
  `remediation-helper/fixtures/org.json-json-20220320.0.0.rhlw-00003.jar`,
  refuses restamp for that GAV, verifies nesting marker. Replaced Nexus
  component on 2tj57; recheck PR failed
  `pathologicalNestingStillParses` (depth 512) and kicked adapt-plan.
  → [ADR-087](ADR.md#adr-087--orgjson-junction-gav-must-be-the-hard-stop-jar)

- **adapt-plan deep-look on main + MR already-fixed (4 Dec, ADR-086).**
  `MODE=plan` now analyzes **main** for the issue body (taint/boundaries/OpenSpec
  like the #9 probe) and runs a second **stock** analyze on the Renovate MR head
  for section “What the Renovate MR already fixed” (usually the pom bump).
  Shared helper `remiq_deep_look.sh`. Rebuild `sdlc-opencode` and re-fire plan.
  → [ADR-086](ADR.md#adr-086--adapt-plan-deep-look-on-main--mr-already-fixed-report)

- **adapt-plan taint skipped on Lightwell bumps (4 Dec).** Issue #8 on
  2tj57 had sinks in TPA OSV but `vuln analyze` early-exited
  `not_affected`/`component_not_present` after `deps_check` because the MR
  already pins OSV `fixed` (`20220320.0.0.rhlw-00003`). Superseded for the
  plan body by ADR-086 (main baseline); rewrite + sink-first remain on the
  main pass. Rebuild `sdlc-opencode` and re-run plan to see JSONML paths.
  → [ADR-085](ADR.md#adr-085--publish-remediation-osv-enrichment--demo-sinks) /
  [ADR-086](ADR.md#adr-086--adapt-plan-deep-look-on-main--mr-already-fixed-report)

- **publish OSV enrichment + org.json sinks (4 Dec, ADR-085).**
  `publish-remediation.sh` / `build-osv-advisory.py` pull GHSA severity,
  aliases, and refs from `api.osv.dev`; `org.json:json` advisories include
  curated `JSONML`/`XML` `affected_methods` for rgctl taint. Re-publish the
  junction GAV on the live tenant, then re-run adapt-plan so TPA serves the
  enriched doc.
  → [ADR-085](ADR.md#adr-085--publish-remediation-osv-enrichment--demo-sinks)

- **adapt-plan `rgctl discover --full` (4 Dec, ADR-083).** Plan/apply run
  `rgctl discover . --full` (CFG/Universe/taint/semantic). Sandbox
  `imagePullPolicy: Always` — issue #6 on 2tj57 was bundle-only because a
  node still had a pre-deep-look `:v2-main` image. Rebuild image + refresh
  Pipeline, then re-run plan for !22.
  → [ADR-083](ADR.md#adr-083--remiq-deep-look-on-adapt-plan-tpa-osv--rgctl)

- **Renovate `.0` padding versioning (4 Dec, ADR-084).** Intake
  `versioningTemplate` now has `(\.0)*` so `20220320` →
  `20220320.0.0.rhlw-00003` is a real bump (without it Renovate treated them
  as different compatibility lines and opened nothing; the bad
  `20220320.rhlw-00003` restamp did open and stayed green). Rebuild
  `lightwell-remediated` maven-metadata after Nexus deletes. Patch or
  re-intake live RenovateJobs.
  → [ADR-084](ADR.md#adr-084--renovate-regex-versioning-ignores-0-padding-before-rhlw)

- **remIQ deep-look on plan (4 Dec, ADR-083).** `MODE=plan` clones the
  Renovate MR, fetches OSV from TPA when possible, runs rgctl
  classify/blast/taint + SBOM communities, and writes a remIQ-shaped issue
  (still never edits `pom.xml`). Needs TPA `oidc-cli` in `sdlc-{guid}`,
  rebuild `sdlc-opencode`, refresh `adapt-plan` Pipeline, re-seed PaC.
  → [ADR-083](ADR.md#adr-083--remiq-deep-look-on-adapt-plan-tpa-osv--rgctl)

- **One-MR adapt-plan (4 Dec, ADR-082).** Plan issue remains the only
  `/approve-plan` gate; plan posts a link comment on the Renovate MR; apply
  pushes adapts onto that branch (no second fix MR). PaC re-fail → Dev Spaces
  when the Renovate MR fails after `lightwell-adapt-applied`. Rebuild
  `sdlc-opencode` + re-seed Acme `.tekton` before demo.
  → [ADR-082](ADR.md#adr-082--one-mr-adapt-plan-approve-on-issue)

- **GitLab remIQ agent user (4 Dec, ADR-081).** User `remiq-agent` (display
  **remIQ agent**) + PAT in `sdlc-{guid}/gitlab-remiq-agent-pat`; adapt-plan
  Sandbox uses it for issues/notes/push/MR so UI attribution is not
  Administrator. Plan titles stay `fix(lightwell): …`; git author matches.
  → [ADR-081](ADR.md#adr-081--gitlab-remiq-agent-user-for-adapt-plan-attribution)

- **Adapt-plan authorship + issue title (4 Dec, ADR-079).** Plan issues titled
  `fix(lightwell): adapt for failing checks` (not "remIQ …"). Apply commits
  use `remIQ agent <remiq-agent@lightwell.local>`. Rebuild `sdlc-opencode`.
  → [ADR-079](ADR.md#adr-079--remiq-shaped-adapt-plan--rgctl-knowledge-graph)

- **OpenCode image JDK 17 + Maven (4 Dec, ADR-080).** `sdlc-opencode` installs
  `openjdk17-jdk` + `maven` so adapt-plan apply can `mvn verify`. Adapt
  Sandboxes get tenant Nexus `MAVEN_MIRROR_URL` + 3Gi limit. Rebuild image
  and refresh live `adapt-plan` Pipeline after chart sync.
  → [ADR-080](ADR.md#adr-080--opencode-image-includes-jdk-17--maven)

- **remIQ adapt-plan + rgctl (4 Dec, ADR-079).** Plan issues use Coolstore-style
  remIQ sections with exact Failsafe failures; remiq skills vendored into
  `lw-sdlc-opencode`; image installs rgctl. `/approve-plan` posts start notes on
  issue + Renovate MR; agent posts status when adapts land on that MR. Rebuild
  `sdlc-opencode` and push Acme `.tekton` for `test_failures[]`.
  → [ADR-079](ADR.md#adr-079--remiq-shaped-adapt-plan--rgctl-knowledge-graph)

- **PaC GitLab pipeline links → OpenShift Console (3 Dec, ADR-078).**
  Empty `custom-console-*` / `tekton-dashboard-url` made status links
  `https://dashboard.is.not.configured/`. `tektonconfig-patch` now sets
  console deep-links for PipelineRun details/logs.
  → [ADR-078](ADR.md#adr-078--pac-status-links-use-openshift-console)

- **Dev Spaces `acme-labs` needs che-code contribution (3 Dec, ADR-077).**
  Without `spec.contributions` → che-code, Traefik routers stay empty and
  the UI shows “Failed to fetch Devfile”. MR links use
  `…/user-{guid}/acme-labs/3100/`.
  → [ADR-077](ADR.md#adr-077--dev-spaces-factory-links-on-lightwell-mrs)

- **Dev Spaces DevFile `projects:` + seed origin rewrite (3 Dec, ADR-077).**
  App `devfile.yaml` files now declare MCA-style `projects` +
  `checkoutFrom` (empty `/projects` without this). Seed rewrites origin to
  tenant GitLab/`main`. `acme-labs` DW sets `vscode-projects` for Explorer.
  → [ADR-077](ADR.md#adr-077--dev-spaces-factory-links-on-lightwell-mrs)

- **Dev Spaces pre-warmed `acme-labs` workspace (3 Dec, ADR-077).**
  GitOps `DevWorkspace` with all three Acme apps on `main` + Java/OpenCode;
  sync Job mounts LLM + git credentials; MR links use `?existing=acme-labs`
  and a `git checkout <branch>` snippet (not cold factory clones).
  → [ADR-077](ADR.md#adr-077--dev-spaces-factory-links-on-lightwell-mrs)

- **Demo reset covers Snow + Tekton (3 Dec).**
  `remediation-helper/reset-demo-repos.sh` now also deletes RenovateJobs,
  wipes `build-<guid>` PipelineRuns/TaskRuns (after webhook settle), and
  resets Snow mock `/data/state.json` to seed fixtures.

- **Push SBOM syft OCI auth (3 Dec).** `generate-upload-sbom` pulled
  `registry:…` without the `nexus-push-credentials` dockerconfig →
  `UNAUTHORIZED` after a green merge. All three Acme `.tekton/build-push-to-main.yaml`
  now mount `docker-credentials` into that task and set `DOCKER_CONFIG`.
  `reset-demo-repos.sh` aligned to `v2-main` + `remediation_owner=platform`.
  Intake ConfigMap already comes from `files/lightwell_intake.py` (`platform`|`ao`);
  re-apply CM on live tenants if Argo is out of date.

- **OpenCode image from `lw-sdlc-opencode` `v2-main` (2 Dec, ADR-075).**
  `gitRef`, ImageStream `tag`, tenant `opencodeImageTag`, and helper
  default are all `v2-main` (no commit SHA pins).
  → [ADR-075](ADR.md#adr-075--build-sdlc-opencode-from-lw-sdlc-opencode-v2-main)

- **Acme app seeds from `v2-main` (2 Dec, ADR-074).**
  `gitlab.appSeeds` for `wire-transfer-svc`, `benefits-mgmt-app`, and
  `report-generator-app` now use `sourceRef: v2-main` (GitHub
  `redhat-ads-tech/*`). Tenant GitLab default branch stays `main` (force-push
  of that ref). Re-seed live tenants after chart change; `acme-deployment`
  unchanged (`main`).
  → [ADR-074](ADR.md#adr-074--seed-acme-apps-from-github-v2-main)

- **wire-transfer org.json junction fixture (2 Dec, ADR-073).** In
  `redhat-ads-tech/wire-transfer-svc` (local `../wire-transfer-svc`): declare
  `org.json:json:20220320`, `SwiftMessageParser` + `SwiftMessageParserIT`
  (realistic depth green; pathological 600-depth asserts parse — red on
  `20220320.0.0.rhlw-00003` with nesting hard-stop). Renovate bumps pom;
  adapt-plan fixes code/tests only. Upstream `mvn verify` green; rhlw IT
  failure confirmed. Still open: push app seeds to GitHub/tenant GitLabs;
  seed rhlw jar in Nexus; retarget Module 3 high-risk publish from h2 →
  org.json; live prove bump → red PaC → `/approve-plan` → push onto Renovate MR.
  → [ADR-073](ADR.md#adr-073--wire-transfer-orgjson-adapt-plan-junction-fixture)

- **Shipped gated adapt-plan + Dev Spaces (2 Dec, ADR-070/072, cluster v8nml).**
  `MODE=plan` creates the GitLab issue deterministically (no LLM flake);
  `/approve-plan`|`/tweak-plan` → apply/tweak Sandbox (push onto Renovate MR;
  ADR-082). Re-fail after adapt applied → DevWorkspace + factory URL. Image
  `sdlc-opencode:sha-01d62ed`. Dev Spaces CheCluster Active at
  `https://devspaces.apps.cluster-v8nml.dyn.redhatworkshops.io`.
  E2E `./qa-automation/test-adapt-plan-flow.sh 2tj57` → **PASS** (issue !2).
  Acme `.tekton` on GitHub + all four tenant GitLab groups; note webhooks on.
  Still open: live prove of `/approve-plan` apply + second-failure Dev Spaces
  link on a real red MR.
  → [ADR-070](ADR.md#adr-070--build-pull-request-failure-adapt-plan-junction)
  → [ADR-072](ADR.md#adr-072--dev-spaces-on-adapt-plan-re-failure)

- **Ephemeral Agent Sandbox adapt-plan (2 Dec).** Parallel `Sandbox/adapt-*`
  sessions (not shared `Sandbox/opencode`). Proven on `2tj57` for issue
  creation (`lightwell-adapt-plan`). Image pin was `sdlc-opencode:sha-9b9cd92`
  before the comment-gate image rebuild.
  → [ADR-070](ADR.md#adr-070--build-pull-request-failure-adapt-plan-junction)

- **Tekton is the remediation control plane (24 Nov, tenant `6wprg`).**
  Chart default `sdlc.drive` is `tekton`. The loop is `lightwell-intake`,
  then `build-pull-request`, then `build-push-to-main` after a person
  merges. [`openspec/changes/agent-sandbox-orchestrator`](openspec/changes/agent-sandbox-orchestrator/)
  is not that control plane: do not build its HTTP service, lane Claims,
  or SQLite store. `Sandbox/opencode` and Tempo stay.
  Proven on `6wprg`: `commons-text` `1.9.rhlw-00001` skipped `adapt` on a
  clean diff, the merge was by hand, Argo went Healthy, and both incidents
  resolved; `postgresql` `42.3.8.rhlw-00001` skipped `report-generator-app`
  and created no RenovateJob. Do not press Sync on
  `lightwell-tenant-6wprg` until this branch is what that Application
  tracks. A git sync renders `rhpds` `main` and drops intake.
  → [ADR-069](ADR.md#adr-069--tekton-runs-are-the-remediation-control-plane),
  [`openspec/changes/tekton-remediation-pipeline`](openspec/changes/tekton-remediation-pipeline/)

- **Sandbox agent traces go to a cluster Tempo (17 Nov).** One
  `lightwell-observability` stack (Tempo pv, OTLP collector, console
  **Observe → Traces**). Tenant `Sandbox/opencode` only sets
  `OTEL_EXPORTER_OTLP_ENDPOINT`. The collector writes to the Tempo gateway
  with its ServiceAccount token (`create` on `tempo.grafana.com` resource
  `lightwell` / `traces`). AO stays. Compare remediations by
  `session.id` plus the AAP deep link. OpenCode 1.19.6 does not open a
  new trace per prompt.
  → [ADR-066](ADR.md#adr-066--trace-sandbox-agents-in-a-cluster-tempo-keep-ao)

- **OpenCode server is `Sandbox/opencode` (17 Nov).** `bootstrap-infra`
  subscribes to the Red Hat build of Agent Sandbox (`preview-0.9`,
  CSV `v0.9.0`) in `openshift-operators`. The tenant chart no longer renders
  `Deployment/opencode`; Service `opencode:4096` and the UI gate stay.
  `sync-gitlab-pat` deletes the Sandbox pod instead of rolling a
  Deployment. The v0.9.0 CRD has no `failedPodPolicy`; `operatingMode: Running`
  still recreates a deleted pod. Lab sync on dev cluster `fvllf` (tenant `qkjst`):
  operator CSV in `openshift-operators`, `Sandbox/opencode` Ready in `sdlc-qkjst`, Service
  `opencode:4096` selects that pod, Deployment pruned, pod delete recreated
  Ready.   Automated sync is off on `lb1815-lightwell`, `agent-sandbox`, and
  `lightwell-tenant-qkjst` so `feat/aws-noobaa-support` does not revert the
  local charts. [`openspec/changes/agent-sandbox-orchestrator/`](openspec/changes/agent-sandbox-orchestrator/)
  is not the remediation control plane.
  → [ADR-069](ADR.md#adr-069--tekton-runs-are-the-remediation-control-plane)
  → [ADR-065](ADR.md#adr-065--opencode-runs-as-an-agent-sandbox-sandbox),
  [ADR-067](ADR.md#adr-067--use-the-red-hat-build-of-agent-sandbox)
- **Module 3 restructured into procedural steps (18–19 Nov, committed 19 Nov).**
  Every hands-on section now uses numbered do/check steps with explicit
  "you should see" assertions; fixed the ADR-056 row-count wording (seven
  measured checks plus the risk-class row), replaced the unverifiable
  deployment-route TODO with the Topology *Route* link, labelled the TPA
  numbers as reference-tenant values, simplified section titles and prose to
  plain developer language, and made the framing OpenShift-first with the
  workflow (not AO) as the default actor. The duplicate high-risk Argo CD
  screenshot is gone; deploy evidence is now a per-application footer capture
  on both paths, and the affected captures were re-shot and annotated
  (`m3-pipeline-run.png`, `m3-snow-parent-incident.png`,
  `m3-snow-child-incident.png`, plus the new `m3-mr-auto-merged-ao.png`,
  `argocd-acme-apps-synced-app.png`, `m3-hr-merge-app.png` — **the page links
  to those three, so they must be committed with it**). Antora build verified
  locally (0 errors). **Still to do:** live-tenant verification.
  → [ADR-065](ADR.md#adr-065--module-3-instructions-must-be-procedural-not-prose-as-proof)

- **ADR-064 implemented (9 Nov, `f6rc7` / `cluster-vj6w6`).** Impact
  was hanging on OpenCode `question` / stopping after a risk paragraph,
  then AO crashed on empty `iteration_outcome` because failed AAP jobs
  drop `set_stats`. Fixes: deny `question`+`task` in
  `lw-sdlc-opencode` `opencode.json` + skill/agent wording; Impact
  playbook always exports `iteration_outcome` (soft-fail, job stays
  successful); scoped MR poll; Start canvas gates Verifier on
  `mr_opened` else `snow_iter_impact_fail`. Chart pin is now
  `sha-7971cad` (`lw-sdlc-opencode` main, 17 Nov). **Still needs:** infra
  sync so `opencode-image` rebuilds, refresh AAP project, republish AO
  Start on tenants. → [ADR-064](ADR.md#adr-064--opencode-question-hang-and-unscoped-mr-poll)

- **Showroom ZT `runner` sidecar CrashLoopBackOff, fixed in the content repo
  (4 Nov).** Seat `user-9wjsj-showroom` never went Ready — `runner` cycling
  with `restartCount 6`, `exitCode 0 / Completed` after ~89 s, Showroom Route
  503, Ansible wait giving up at `attempts: 60`. `zt-runner`'s `/health`
  returns 503 when `/showroom/repo/runtime-automation` is missing; three failed
  liveness probes (~70 s) SIGTERM it, gunicorn exits 0, `restartPolicy: Always`
  makes that a crashloop. The directory was simply absent from this repo.
  **Not an agnosticv change:** `rh1-2027/lb1815-lightwell-tenant` never sets
  `ocp4_workload_showroom_runtime_automation_enable` on any branch, and the
  role defaults it to `false` from v1.6.6 to HEAD. The role's floating chart
  range `2.1.*` is the quiet part — 2.1.4 added the sidecar and hardcodes
  `ZT_UI_ENABLED: "true"` for every lab, 2.1.6 moved it to
  `zt-runner:v2.5.0`. Fix: [`runtime-automation/README.md`](runtime-automation/README.md)
  so the health contract is met without an agnosticv PR — verified against the
  real image: 503 without the directory, 200 with it.
  **Still to do:** merge to `main`, then `oc rollout restart deploy/showroom`
  on affected seats (the dir only arrives with the next pod's clone); find
  where that seat's `runtime_automation.setup=true` came from before the next
  event. → [ADR-062](ADR.md#adr-062--the-content-repo-must-ship-runtime-automation-even-when-unused)

- **Renovate promote no longer fans out AO Deploy (26 Oct).** Bridge
  `deploy_paths_for_revision`: parsed promote not in `AO_APP_PATHS` → `[]`
  (was fan-out all). Proven leak on `lmk2m` Module 2; fix in
  `files/cicd-eda-bridge/bridge.py`. Live tenants need ConfigMap apply +
  rollout (ADR-051). → [ADR-061](ADR.md#adr-061--non-ao-promote-must-not-start-ao-deploy)

- **OpenCode session deep link rendered `b44` instead of the transcript
  (26 Oct).** `opencode-ui-gate/proxy.py` de-chunked on the request path but
  not on the response path. OpenCode serves the SPA document with
  `Transfer-Encoding: chunked` and no `Content-Length`, so the gate buffered
  the raw framing, dropped `transfer-encoding` as hop-by-hop, and declared a
  `Content-Length` covering it — the browser rendered the first chunk-size
  line (`b44` = 2884) as the first text on the page and the SPA never booted.
  **It is latent, not a regression:** the same code serves a `Content-Length`
  response perfectly, and `proxy.py` has not changed since Shaaf added it on
  16 Oct; what changed is the framing OpenCode chose.
  **Second, separate defect in the same file:** stripping `Transfer-Encoding`
  on the streaming path has been wrong the whole time and would show as a
  session page that loads but never updates — the fix forwards the header
  there rather than buffering, which SSE cannot tolerate.
  **Still to do:** verify against a live OpenCode upstream. The local test
  (`/tmp/lwtest/gate_itest.py`, boots the real `proxy.py` against a stub that
  chunks the same way) reproduces `b44` unpatched and passes patched, but
  nobody has swapped the ConfigMap on a tenant yet — that needs cluster-admin.
  → [ADR-059](ADR.md#adr-059--the-ui-gate-must-de-chunk-not-just-forward)

- **The Showroom terminal has no identity until the attendee logs in
  (22 Oct).** `publish-remediation.sh` died silently after
  `--- Discovering Nexus ---` on a tenant that had skipped Module 2's
  `oc login`. The terminal mounts a PVC at `/home/lab-user` but no
  kubeconfig, so `oc` falls back to the Showroom pod's own service account
  (`edit` in its own namespace only); `oc whoami \| sed 's/user-//'` then
  produced `system:serviceaccount:<guid>-showroom:showroom` and the script
  looked for a namespace of that name. The route lookup's error went to
  `/dev/null` and `set -e` did the rest. The script now checks the identity
  up front and prints the login command; Module 3 has its own
  `Logging In to OpenShift` section before the first command, worded to skip
  if Module 2's login is still live. **Quick triage:** `~/.kube/` with only
  `cache/` and no `config` means they never logged in.
  → [ADR-057](ADR.md#adr-057--the-showroom-terminal-has-no-identity-until-the-attendee-logs-in)
- **Attendees can see the agent's namespaces (22 Oct).** `sdlc-<guid>`
  (the `opencode` deployment) and `sdlc-sandboxes-<guid>` (the ephemeral
  verification Jobs) had no RoleBinding for the tenant user, so they were
  invisible in the console project list. Added two `view` bindings to
  `bootstrap-tenant/templates/rbac.yaml` — `view`, not `edit`, because
  `sdlc-<guid>` holds the GitLab PAT and the model API key. Applied by hand
  to all 11 tenants on `cluster-2jr49`; other live clusters need an Argo
  sync or the same `oc create rolebinding`. The runtime `pr-test-mr-*`
  namespaces are still not visible.
  → [ADR-058](ADR.md#adr-058--tenant-users-can-see-the-agents-namespaces-read-only)
- **Showroom content polish (20–21 Oct).** Renamed modules: "Automated
  Dependency Updates" / "AI-Assisted Remediation". Removed "Path 1"/"Path 2",
  "deterministic", "mock" terminology. Downplayed Nexus (say "artifact
  manager", note JFrog Artifactory). Downplayed Renovate (one option,
  not the star). Converted Module 2 to numbered steps with `+`
  continuation. Split Module 2 and 3 into nav sub-sections. Added
  "Using This Environment" guide to Lab Overview. Made all images
  clickable. All console references now "Switch to the *Tab* tab".
  Fixed lab title ("Lightwell Patch to Production"), site URL, and
  Showroom header logo. Removed WIP warnings.
- **Resource sizing for 10+ tenants (20 Oct).** TPA server 8Gi→512Mi,
  importer 8Gi→128Mi requests; workdir PVC 32Gi→2Gi. Quay removed
  entirely. AO workers scaled to 4 replicas. Storage quota 50Gi→20Gi.
  10 tenants now fit on 3 workers (was impossible before). Capacity:
  ~10 tenants/3 workers, ~20/4 workers, ~30/5–6 workers (16 CPU/64Gi each).
- **Build revision footer on all 3 sample apps (20 Oct).** Multi-stage
  Containerfile (Tomcat apps) or `USER 0` RUN (Spring Boot) writes
  `revision.json` at build time with commit SHA, message, and date.
  Pipeline passes `--build-arg=COMMIT_SHA` and single-quoted
  `'--build-arg=COMMIT_MSG'` (spaces survive `xargs -n1` in buildah
  task). Footer displays "Build: sha · message · X minutes ago".
- **Pipeline run names include app name (21 Oct).** `build-push-to-main`
  → `wire-transfer-svc-build`, `benefits-mgmt-app-build`,
  `report-generator-app-build`. Easier to identify in OpenShift console.
- **AgnosticV PRs (20 Oct):**
  - #28658 — Showroom tabs: Renovate, ServiceNow, Argo CD + reorder
  - #28660 — Move workshop UI language from cluster to tenant CI
  - #28661 — Bump tenant health retries to 180
- **benefits-mgmt-app fixes (20 Oct).** SSO disabled (fixed 15s load
  delay). Red "ACME INC. BENEFITS MANAGEMENT" header. Mock API servlet.
- **All seven validation rows now measured, and a green table is the merge
  gate (21 Oct).** Lives in the **app repos** (`redhat-ads-tech/*`,
  `.tekton/build-pull-request.yaml`), not here. Licence was Pending only on
  `benefits-mgmt-app` because `publish-remediation.sh` published a
  licence-less artifact — commons-text inherits Apache-2.0 from
  `commons-parent` → `org.apache:apache` and the script only copied inline
  `<licenses>`; h2 declares its own, which is why it looked app-specific.
  Both the script and the check now walk `<parent>`. A new `baseline-tests`
  task re-runs the suite against the target branch's pom and diffs **per-test
  outcomes**, so `Regression scan` reports a real behavioural diff (~43s
  extra, measured). `report-validation` then exits non-zero unless every row
  is `passed` — `warning` and `pending` block too. Renovate MRs are unaffected
  (no `lw:validation` markers → early return), so Module 2 is untouched.
  **Two traps worth remembering**, both of which gave confident wrong answers
  rather than errors: `-Dmaven.build.directory` does *not* move
  `project.build.directory` (the baseline wrote into `target/`, failed on
  "Operation not permitted", and then "compared" the head run with itself for
  a fake "0 regressions"), and `tally()`'s recursive glob counted the baseline
  too, doubling 4/4 into 8/8. → [ADR-056](ADR.md#adr-056--measure-the-regression-scan-and-make-a-green-table-the-merge-gate)

  **Rollout state.** GitHub (`redhat-ads-tech/*`) is the source of truth and
  has all three repos updated, so any *newly ordered* tenant gets it. Existing
  tenants were seeded at creation and still run the old pipeline unless the
  file is pushed into their GitLab copy — done so far only for `8djv7`
  (`benefits-mgmt-app`, `wire-transfer-svc`). **Nothing is left broken by the
  mix:** a tenant with the merge gate on but the old pipeline still merges
  normally, because the old `report-validation` exits 0 with rows Pending. The
  only difference is whether `Regression scan` is measured.

- **Merge is now gated on the PaC pipeline (21 Oct).** `job-create.yaml` sets
  `only_allow_merge_if_pipeline_succeeds` on the three Acme app repos (sixth
  `seed_app` arg, default `true`; `acme-deployment` passes `false` because
  nothing runs a pipeline there). External Status Checks would need Ultimate —
  this GitLab is **17.4.1 CE** — but PaC registers its PipelineRun as an
  `external` pipeline on the MR head commit, so the stock CE setting gates on
  it. Verified on `8djv7/benefits-mgmt-app`: blocked as `ci_must_pass` from the
  moment the MR opened (**before any pipeline existed** — the window fails
  safe), `mergeable` once green, AO auto-merged 9s later with no `405`.
  Side benefit: ADR-050's fail-open is now enforced by GitLab rather than by
  the AO poller. **Existing tenants need the setting applied to their app
  repos.** Read `detailed_merge_status`, not `merge_status` — the latter only
  reports conflicts. → [ADR-055](ADR.md#adr-055--gitlab-blocks-the-merge-until-the-pac-pipeline-succeeds)

- **Module 3 screenshots + two content bugs (21 Oct).** Added the three
  screenshots asked for in the 20 Oct sync: `m3-ao-task-output.png` (Shaaf's
  per-task output panel), `m3-hr-auto-approve-false.png` (the `Auto-approve?`
  False branch, red callout), and `m3-pipeline-run.png` (closing the
  `// TODO screenshot`). While wiring them: the "Merge Request the Agent
  Wrote" section showed a **wire-transfer/h2** title under instructions to open
  **benefits-mgmt-app**, and claimed the coloured dot "encodes severity" — it
  encodes the *application's risk class*, which is why a 9.8 CVE shows 🟢.
  Both fixed.

- **Harness bug: the high-risk path was a silent no-op after the first run
  (21 Oct).** Nexus fires only on component *created*; `next_suffix` read the
  rhlw number from the pom on `main`, which the high-risk MR never updates
  because it is never merged. So every re-run republished `rhlw-00001`, no
  webhook fired, no AO run, no MR — and publish still reported PASS. Now takes
  the higher of the pom and `lightwell-remediated`.

- **Tenants would not schedule — TPA reserved 16.5Gi each (20 Oct).** A new
  tenant on `cluster-sgdql` parked with the showroom pod `Pending`:
  `0/6 nodes are available: 3 Insufficient memory, 3 node(s) had untolerated
  taint(s)`. Not a config bug — capacity. Measured on `cluster-8tskw`
  (identical 3×~58.7Gi workers): **20.6Gi and 3.6 CPU per tenant, 16.5Gi and
  2 CPU of it TPA**, because the upstream chart defaults `modules.server` and
  `modules.importer` to `cpu 1 / memory 8Gi` and we never overrode it. Real
  usage: importer **8Mi** (it is disabled by design), server **171–267Mi**.
  Fixed by James in `0c21217`: server `requests 100m/512Mi, limits 2Gi`,
  importer `requests 50m/128Mi, limits 1Gi`, and `workingDirectory` 32Gi →
  2Gi. `27ffde7` also removes Quay, freeing ~15Gi more. Per tenant → roughly
  5Gi / 1.5 CPU, so ten tenants fit. Two things to watch: the explicit limits
  supersede the LimitRange 8Gi default, so the server is now OOM-killable
  above 2Gi (7.5× its observed peak, measured at rest), and **existing
  tenants keep the old reservation until their TPA Application re-syncs.**
  → [ADR-054](ADR.md#adr-054--override-the-tpa-charts-8gi-request-defaults-to-fit-ten-tenants)

- **Fleet test runner + parallel-safety fixes (20 Oct).**
  `qa-automation/test-fleet.sh` runs `test-lab-flow.sh` across many guids
  at once (`--jobs N`, `--stagger S`, args after `--` passed through) and
  samples the cluster while they run, so a failure can be attributed to
  the lab or to capacity — peak Pending pods, new FailedScheduling,
  OOMKilled, Evicted, node CPU/memory, plus which checks failed in more
  than one tenant. Built for the 10-tenant scale test.
  Two latent bugs had to be fixed first, both of which would have given
  **wrong answers rather than errors**: `test-lab-flow.sh` used fixed
  `/tmp/m3-snow.txt` and three siblings (now `/tmp/lw-<guid>/`), and
  `publish-remediation.sh` used fixed `/tmp/lw-remediation.txt` and
  `/tmp/lw-placeholder.txt` (now `mktemp`), which would cross-contaminate
  tenants. Students run one at a time and were never affected.
  Dry-run against a stub flow script before any cluster use.

- **`argo-notifications-eda` namespace fix (19 Oct).** The Job was
  templated into `{{ .Release.Namespace }}` (`openshift-gitops`) while
  requesting the `lightwell-tenant-jobs` SA, which only exists in
  `lightwell-tenant-{guid}`. No pod was ever created, so the Sync hook
  never reached a terminal phase and every tenant order parked at wave 4
  until the RHDP playbook timed out — three orders failed this way before
  it was spotted. Now uses the `bootstrap-tenant.jobNamespace` helper
  like every other Job in the chart. The three live tenants were
  recovered by hand (terminate op, strip the hook finalizer, delete the
  stale Job, hard refresh), so **a fresh order is still the only real
  proof** — worth one before the next demo. → [ADR-036](ADR.md#adr-036--cicd--eda-bridge-pipelinerun--argo-producers)
- **`publish-remediation.sh` JAR fix (18 Oct).** Natale's change to
  republish the real upstream JAR meant Syft read `version=2.13.5` from
  the embedded `pom.properties`, so the SBOM showed no version change.
  Fixed: the script now patches `pom.properties` and the embedded
  `pom.xml` inside the JAR to reflect the `.rhlw` version before upload.
  Note which artifacts this applies to: `jackson-databind`,
  `commons-fileupload` and `flyway-core` all embed
  `META-INF/maven/.../pom.properties`, so the patch is what makes Syft
  report the remediated version. **`h2` embeds none**, so the patch is a
  no-op there and Syft falls back to the filename, which already carries
  the `.rhlw` version. Both paths work; only the first needs the fix.
- **`publish-remediation.sh` TPA route fix (18 Oct).** The SME's TPA
  route discovery used `oc get route` in the TPA namespace, which the
  tenant user can't access. Added `|| true` and a fallback to
  `server-tpa-{guid}.{domain}` (the API-serving route).
- **Argo CD app-of-apps for sample apps (16 Oct).** Per-tenant AppProject
  (`acme-{guid}`), Argo CD Application pointing at GitLab
  `acme-{guid}/acme-deployment`, role-based RBAC so tenant users see
  only their apps. Deployment repo cloned into GitLab during
  provisioning. `seed-app-tags` Job reads commit SHAs after initial
  builds and updates `values.yaml`. Promotion is a separate git commit
  (not pipeline-driven) — ready for AO integration. **Superseded:**
  `promote-to-deployment-repo` merged in the app repos' PR #1, so a
  merge to main now bumps `imageTag` in `acme-deployment` from the
  pipeline and Argo CD deploys it. Verified end to end.
  Upstream deployment chart: `redhat-ads-tech/acme-deployment`.
- **Sample apps now runnable (16 Oct).** `report-generator-app` switched
  to H2 in-memory + landing page at `/`. `benefits-mgmt-app` runs on
  Tomcat with mock API servlet (benefits plan data). `wire-transfer-svc`
  rebranded to "Acme Inc. Bank". All three have unit tests (`mvn verify`)
  and PaC `run-tests` pipeline step.
- **Tekton remediation operator helper** in [`remediation-helper/`](remediation-helper/) —
  scripts POST Nexus-shaped `CREATED` to EDA (`needs-approval` / `auto-approve`)
  and reset Acme repos. AO-context docs:
  [`DEMO-FLOW.md`](remediation-helper/docs/DEMO-FLOW.md) (narrative),
  [`architecture.md`](remediation-helper/docs/architecture.md) (wiring),
  [`DEMO-FLOW-INVESTIGATION.md`](remediation-helper/docs/DEMO-FLOW-INVESTIGATION.md)
  (live snapshot). Index: [`docs/README.md`](remediation-helper/docs/README.md).
  → [ADR-031](ADR.md#adr-031--showcase-nexus-webhook-trigger-script)

- **OpenCode web UI shows agent sessions.** Route `opencode-ui` now targets
  `opencode-ui-gate` (HTML bootstrap injecting `/app` into the SPA's open-
  projects localStorage). Fresh browsers list Impact/Verifier transcripts;
  AAP still calls Service `opencode:4096` directly. Live on `t8s2n` without
  restarting the opencode pod. → [ADR-029](ADR.md#adr-029--opencode-ui-gate-for-web-session-visibility)

- **Multi-app AO path (15–16 Oct).** Built the multi-app AO+SNOW+classify
  path (15 Oct), then hardened merge/OpenCode/classify, removed dual-Verifier,
  fixed approval branching, and taught Impact/AO to short-circuit when the
  remediating GAV is already on `main` (16 Oct). Live on `t8s2n` as AO
  **v18**; playbooks on tenant GitLab `lw-sdlc-opencode-local` + AAP sync.
  Details:
  → [ADR-028](ADR.md#adr-028--multi-app-ao-path-and-oct-16-hardening),
  [ADR-022](ADR.md#adr-022--snow-mock-comments-via-configmap--multi-app-ao-policy)–[027](ADR.md#adr-027--impact-already_current-skips-mr-poll)

- **`demo-update` landed on `rhpds/main`; tenant Argo sync restored.** Chart
  + AO canvas + snow-mock are on `main`; `lightwell-tenant-t8s2n` syncs from
  there. → [ADR-028](ADR.md#adr-028--multi-app-ao-path-and-oct-16-hardening)

- **OpenSpec multi-app smoke leftovers closed.** Benefits auto-approve with a
  real TPA hit; Renovate skip on classify comment. Verifier still defaults to
  GitLab “MR open” until ephemeral OpenCode skill is fixed
  (`verifier_use_opencode: true`).
  → [ADR-022](ADR.md#adr-022--snow-mock-comments-via-configmap--multi-app-ao-policy)

- Tenant renders and syncs with **no Lightwell Network credentials**. Nexus
  Secret no longer uses `required`; `nexus-reconcile.py` skips repos it cannot
  create instead of exiting 1. Credentials can be injected later with
  `automation/gitops/bootstrap-tenant/scripts/inject-env-secrets.sh`.
  → [ADR-001](ADR.md#adr-001--optional-lightwell-network-credentials)
- Dashboard is **off by default** (`sdlc.dashboard.enabled: false`). Its
  credential-sync hook sits at sync-wave 3 and used to block waves 4–5.
  → [ADR-002](ADR.md#adr-002--dashboard-off-by-default)
- EDA job templates are created **per AAP organization**, not Controller-wide
  by name, and all five exist. Previously the second tenant onwards got none.
  → [ADR-003](ADR.md#adr-003--eda-job-templates-scoped-per-aap-organization)
- `sdlc.opencodePermission: allow` — OpenCode defaults bash to `ask`, and a
  headless pod parks on that prompt forever.
  → [ADR-004](ADR.md#adr-004--unattended-opencode-tool-permission)
- Sandbox namespaces are **per tenant**: `sdlc-sandboxes-<guid>` and ephemeral
  prefix `pr-test-mr-<guid>`. Agent prompts read `SDLC_SANDBOX_NAMESPACE` /
  `EPHEMERAL_NS_PREFIX` from env (lw-sdlc-opencode#3, merged).
  → [ADR-005](ADR.md#adr-005--per-tenant-sandbox-namespaces)
- LiteLLM/MaaS wired through AgnosticV: model `qwen3-235b-a22b` (switched
  from alias `qwen3-235b` after Vertex AI shut it down 2026-10-21), 14d virtual keys.
  → [ADR-006](ADR.md#adr-006--litellm-model-alias-for-maas)
- EDA rulebook defaults from `sdlc.orchestrator.enabled` (true →
  `sdlc-remediation.yml` AO bridge; false → `sdlc-remediation-legacy.yml`).
  SCM default `rhpds/lw-sdlc-opencode`. See AO item below.
  → [ADR-007](ADR.md#adr-007--eda-rulebook-selected-by-orchestrator-flag),
  [ADR-009](ADR.md#adr-009--sdlc-scm-at-rhpdslw-sdlc-opencode)

- **`impact-analyzer` no longer hangs.** It carried `bash."*": "ask"`, and
  agent-level permission beats the chart's `sdlc.opencodePermission: allow`
  (the image's `/app/opencode.json` loads *after* `OPENCODE_CONFIG_CONTENT`).
  Fixed in [lw-sdlc-opencode#4](https://github.com/rhpds/lw-sdlc-opencode/pull/4),
  built as `sha-aad125a`. → [ADR-004](ADR.md#adr-004--unattended-opencode-tool-permission)

A full pipeline run was proven on tenant `49t9b`: Nexus `CREATED` → EDA →
Query TPA → Impact Analyzer → OpenCode → GitLab MR → MR Verifier.
On `tr59k-1` the AO path was also proven: Nexus → EDA Start → AO canvas
(Query TPA → Impact) → MR → Resume → MR Verifier.
Re-proven end to end on `8vjv7` (2026-10-09) on image `sha-aad125a`, with
`com.h2database:h2:2.2.219.rhlw-00001`: cache → Start Orchestrator → AO →
Query TPA → Impact Analyzer → MR !1 (one-line `pom.xml` bump) → Resume
Orchestrator → MR Verifier, ~90s from trigger to MR.
- **Renovate operator** deployed at cluster level (`bootstrap-infra`
  `templates/renovate/` — Argo CD child Application pointing at the upstream
  OCI Helm chart v6.4.0, `nonroot-v2` SCC, OpenShift Route for the web UI,
  CRD install via template mode). Per-tenant SA + SCC + `renovate-token`
  secret deployed by `bootstrap-tenant`. Student creates the RenovateJob CR
  on demand from Showroom. Tested end-to-end on tenant `kbdhw`: Renovate
  discovered `lw-demo-help-app-kbdhw`, found `woodstox-core 6.0.3.rhlw-00001`
  in the tenant Nexus `lightwell-java-remediated` repo, and created MRs.
  Uses the upstream `lightwell-experience/renovate-config:java-remediated`
  preset via `extends`. → [ADR-012](ADR.md#adr-012--renovate-for-deterministic-remediation)
- **ServiceNow mock** deployed per tenant via `bootstrap-tenant`
  `templates/snow/` (namespace `snow-<guid>`, Deployment, Service, Route).
  Default: ConfigMap-mounted app from `files/snow-mock/` on UBI Python
  (comments API + UI). Override with `snow.image`. `SNOW_URL` /
  `SNOW_SVC_URL` on `tenant-integration`.
  → [ADR-022](ADR.md#adr-022--snow-mock-comments-via-configmap--multi-app-ao-policy)
- **Argo CD admin password Job removed** from `bootstrap-infra`. The
  `set-admin-password` Job raced with the OpenShift GitOps operator. Use
  the operator-managed password or "Log in via OpenShift" instead.
- **Nexus startupProbe** added to the tenant StatefulSet (10s interval,
  60 attempts = 10 min). Nexus 3.76 takes 3-5+ minutes to start and the
  liveness probe was killing it before startup completed.
- **App-of-apps refactor** of `bootstrap-infra`. The monolithic chart (56
  templates, single Argo CD app) is now an app-of-apps that creates 8 child
  Applications, each pointing at a standalone subchart under
  `automation/gitops/cluster/`. Components sync in parallel (GitLab + AAP
  at wave 0, Quay at wave 1, AO at wave 3). No AgnosticV changes — `repo_path`
  stays `automation/gitops/bootstrap-infra`.
  → [ADR-014](ADR.md#adr-014--app-of-apps-infra-pattern)
- **Per-tenant GitLab groups** with three Acme sample apps. Replaced the shared
  `lightwell` group and single `lw-demo-help-app` with per-tenant `acme-{guid}`
  groups containing `wire-transfer-svc` (high risk, AI target),
  `benefits-mgmt-app`, and `report-generator-app`. `gitlab.appSeeds` is a
  configurable list. `REMEDIATION_APP_GITLAB_PATH` points to `wire-transfer-svc`.
  → [ADR-015](ADR.md#adr-015--per-tenant-gitlab-groups-with-acme-apps)
- **Renovate-bot GitLab user** created per tenant with a scoped PAT. MRs from
  Renovate show as `Renovate Bot` instead of `root`. PAT stored as
  `renovate-token` secret in `sdlc-{guid}`.
  → [ADR-012](ADR.md#adr-012--renovate-for-deterministic-remediation)
- **Keycloak login label** set to "Lightwell Patch to Production Workshop" via
  a sync hook Job that patches the realm `displayName`.
- **BuildConfig `triggers: []` drift** fixed — OpenShift strips empty trigger
  arrays, causing perpetual OutOfSync.
- **Renovate operator web UI wired to Keycloak SSO.** OIDC client
  `renovate-ui` created by a sync hook Job in `bootstrap-infra`. Students
  log in with their tenant SSO credentials and only see their own
  RenovateJobs via `spec.access.adminUsers` (matched on Keycloak email,
  e.g. `user-{guid}@demo.redhat.com`).
  → [ADR-030](ADR.md#adr-030--renovate-oidc-via-keycloak)
- **Renovate namespace** moved from `sdlc-{guid}` (not accessible to tenant
  users) to `{username}-renovate` with `edit` RoleBinding + custom Role
  for RenovateJob/RenovateProject CRDs. Students create RenovateJobs from
  the Showroom terminal.
- **All hook Jobs switched to `BeforeHookCreation`** delete policy (12 Jobs
  across tenant and cluster charts). Prevents "spec.template immutable"
  errors when scripts change between syncs.
- **SDLC Inventory auto-created** in tenant AAP org. AAP 2.5+ doesn't
  create a default inventory; the EDA bootstrap script now creates one
  with a localhost host.
- **Build namespace RBAC** — tenant user granted `admin` in `build-{guid}`
  so they can view pipeline runs.
- **Repo name alignment** — `lightwell-java-remediated` → `lightwell-remediated`
  across showroom and RenovateJob config (matches ADR-021 naming).
- **GitHub Pages + spell check workflows** added. Antora site deploys to
  Pages on push to main; cspell checks `content/**/*.adoc` on push and PRs.
- **Showroom Module 2 rewritten** — Renovate web UI flow (OIDC login,
  Trigger button, Logs), `publish-remediation.sh` attachment script,
  `maven-public` registry URL, per-user access control, enterprise
  callouts (auto-merge, 100+ ecosystems, Vault/ExternalSecrets), SLSA
  Level 3 compliance, tradeoffs section.
- **PaC build infrastructure** per tenant. `build-{guid}` namespace with 3 PaC
  Repository CRs (one per app from `gitlab.appSeeds`), GitLab push webhooks
  pointing at the PaC controller, and secrets (GitLab PAT, Nexus push
  credentials, TPA OIDC). Repository CRs pass tenant-specific params
  (`image-registry`, `image-name`, `tpa-url`, `issuer-url`) so `.tekton/`
  PipelineRun YAML is identical across tenants. Toggle: `build.enabled`.
  `.tekton/` + `Containerfile` added to all 3 source repos. Pipeline
  verified end-to-end: git-clone → maven → buildah → SBOM → TPA upload.
  → [ADR-020](ADR.md#adr-020--pipelines-as-code-for-per-tenant-build-pipelines)
- **Maven builds via Nexus group with Lightwell hosted repos.** Removed
  redundant `maven-central-{guid}` and `maven-releases-{guid}` (Nexus is
  already per-tenant). Created `lightwell-remediated` and `lightwell-validated`
  hosted repos (aligned with official Lightwell Network naming). Updated
  `maven-public` group to include them (search order: lightwell repos first,
  then defaults). Pipeline Maven task uses `MAVEN_MIRROR_URL` pointing at the
  group URL. Lightwell proxy repos in the ConfigMap stay untouched (EDA/OpenCode
  need them). Hosted repos need seeding with `-rhlw-*` artifacts separately.
  → [ADR-021](ADR.md#adr-021--maven-builds-via-nexus-group-with-lightwell-hosted-repos)
- **OCI container registry in per-tenant Nexus.** Added Docker Bearer Token
  Realm, OCI hosted repository (`oci`) on port 5000, OCI Route
  (`nexus-oci-{guid}.{domain}`), and short-URL Route for the UI
  (`nexus-{guid}.{domain}`). Storage increased from 20Gi to 50Gi.
  `nexus-reconcile.py` creates the OCI repo and enables the token realm
  idempotently. Anonymous read, admin push.
  Nexus bumped from 3.76.1 to **3.96.4-ubi** for native OCI 1.1 referrers
  (Tekton Chains stores attestations without tag-based fallback). Community
  Edition EULA is accepted automatically by the reconcile script (required
  since 3.77). Verified end-to-end on fresh tenant `t3st1`: OCI repo
  created, image push + catalog working, no manual intervention.
  → [ADR-019](ADR.md#adr-019--oci-container-registry-in-per-tenant-nexus)
- **Per-tenant TPA** via upstream Helm chart. Removed the shared `rhtpa-operator`
  and `TrustedProfileAnalyzer` CR from `cluster/rhads`. Each tenant gets a
  `tpa-{guid}` namespace with PostgreSQL, S3 (ObjectBucketClaim), TPA server,
  importer, and a short-URL Route. RHDA backend is optional (`tpa.rhda.enabled`).
  Keycloak OIDC clients (`tpa-frontend`, `tpa-cli`) created once at cluster level
  in the `sso` realm; client secret copied per tenant. Default scopes:
  `create/read/update:document`; `delete:document` requires `tpa-admin` role.
  Templates live in `bootstrap-tenant/templates/tpa/` (not a subchart — Helm
  subchart value scoping prevents `guid` from reaching the subchart without
  AgnosticV changes). Old seed templates (`seed-tpa-keycloak.py`, demo-sbom
  ConfigMap) removed. Dataset uploaded per tenant via a Job using `tpa-cli`
  client credentials.
  → [ADR-018](ADR.md#adr-018--per-tenant-tpa-via-helm-chart)
- **OpenShift Pipelines + Tekton Chains keyless signing** added to the `rhads`
  child app. Pipelines operator installs via `subscription-pipelines.yaml`
  (channel `pipelines-1.24`, Automatic). A PostSync Job patches TektonConfig for
  multi-PVC support and configures Chains to use TAS Fulcio/Rekor with the
  cluster Kubernetes OIDC issuer. TAS namespace is now `trusted-artifact-signer`
  (was `lightwell-tas`). Keycloak OIDC client `trusted-artifact-signer` is
  created by the `rhtas-keycloak-setup` Sync Job. **Amended by ADR-102:**
  InstallerSet patching replaced with operator-managed audience config;
  attestations now stored as OCI 1.1 referrers (`sigstore-bundle`).
  → [ADR-017](ADR.md#adr-017--keyless-signing-via-tas--tekton-chains),
  [ADR-102](ADR.md#adr-102--oci-11-referrers-and-operator-managed-chains-audience)

## Next up

00an. **~~Intake multi-step + brief~~ done (ADR-093).** Agent-authored
   Chuck narrative still future; deterministic TPA+OSV brief ships now.
   Roll Pipeline + `lightwell-intake-script` on tenants (ADR-051).

00am. **~~Chart-sync ADR-092 to v8nml tenants~~ done (4 Dec).** All four
   (`8qwsl`, `2tj57`, `hdqjz`, `pgjjs`): bridge.py + renovate RoleBinding +
   `RENOVATE_NAMESPACE`; created missing Deployments on `hdqjz`/`pgjjs`.
   Re-roll after ADR-092 catch-up fix + ADR-093 intake Pipeline.
   → [ADR-091](ADR.md#adr-091--publish-time-backport-brief-attached-to-snow)
   → [ADR-092](ADR.md#adr-092--delete-intake-renovatejob-once-its-mr-is-open)
   → [ADR-093](ADR.md#adr-093--multi-step-lightwell-intake--intake-owned-backport-brief)

00al. **Roll ADR-090 live on all v8nml tenants.** Sync `lightwell-tenant-*`
   (bridge Deployment), rebuild/push `sdlc-opencode:v2-main`, prove benefits
   publish→MR, SNOW Resolved after Healthy, Adaptation Complete note, issue
   close. OpenSpec tasks still open for full QA assertions.
   → [ADR-090](ADR.md#adr-090--tekton-lifecycle-snow-close-out-apply-completion-note-plan-issue-close)

00ak. **Apply push must target Renovate `source_branch` (not `mr-${IID}`).**
   On !26/#12 the agent committed + `git push origin HEAD` while checked out
   as synthetic `mr-26`, so GitLab grew orphan `mr-26` and the Renovate MR
   stayed on the pom-only tip — status note lied. Manually FF’d adapt commit
   onto `renovate/org.json-json-3.x`. Runner now checks out/pushes
   `source_branch` from `mr-get` and verifies remote SHA (`7bcf2fe` /
   `sdlc-opencode-29`).
   → [ADR-088](ADR.md#adr-088--apply-progress-is-mr-commits-not-worktree-dirt)

00aj. **~~Rebuild `sdlc-opencode` + re-fire adapt-plan (ADR-086)~~ done.**
   Image shipped dual-scan; #11 on !25 matches main probe + MR already-fixed.

00ai. **Deploy fires before Merged (deferred 10 Nov, `f6rc7`).** Not a
   Merged bug — Deploy is decoupled (bridge POSTs on any Argo
   Synced/Healthy + new revision). Lab: `reset-demo-repos` pushed
   policy.json → PaC promoted `0531a527…` → Deploy completed during
   Start/Merge, before Merged polled merge `6be75083…`; a second
   Deploy then fired for the real promote. Preferred fix later:
   Merged/Poll arms an allowlist (path + merge SHA); bridge only
   POSTs Deploy when promote title SHA matches. Alt: fold Deploy
   into Merged after Poll. Do **not** paper over with sleeps.
   → ADR TBD when we pick the approach.

00ah. **~~OpenCode concurrency / question hang~~ → ADR-064 implemented
   (9 Nov).** Code in `lw-sdlc-opencode` + `bootstrap-ao-tenant.py`;
   rollout (image rebuild / AAP SCM / AO republish) still open per
   Recently done.

00ag. **Module 2 publish → Start/Verifier — cluster-validated on `4brjh`
   (28 Oct, `cluster-k6zxt`).** Natural jackson publish
   (`2.13.5.rhlw-00001`) → Start #24 → Prepare #26 → Impact #28 → Verifier
   #30 **all successful**. Crosstalk confirmed: Module 2 Nexus CREATED
   starts AO. Prepare `ao_apps=[wire]`, `renovate_skips=[report]`; wire
   now **declares** jackson-databind `2.9.8` in pom (ADR-016’s “not in
   pom” no longer true for this seed), so Impact opened MR !1 and
   lightweight Verifier passed. **BP1 fall-through also proven** by
   forcing Impact against `benefits-mgmt-app` (no jackson): agent said
   “not found in pom” / “no merge request **will be** created”, but
   `detect-impact-outcome` only matches “**was** created” →
   `pending_mr` → poll fail → no `set_stats` (Impact #36 failed);
   Verifier #38 with `merge_request_iid=0` asserts exactly as Start
   would after Impact `continue_on_failure`. Logs under
   `/tmp/lw-jackson-4brjh/`. Fix options still open (ADR-063); also
   widen the already_current regex / treat “not found in pom”.
   → [ADR-063](ADR.md#adr-063--module-2-nexus-publish-must-not-break-start-at-verifier)

00af. **~~AO → AAP job log link 403 for tenant user~~ → ADR-053.**
   `create-aap-tenant` only granted gateway **Organization Member**. That
   cannot list JTs or read `/jobs/{id}/stdout` (verified `user-cng2l`:
   jobs count 0, job 785 → 403). Gateway **Organization Audit** is a no-op
   for Controller jobs. Fix: also attach Controller org **Auditor** via
   `/api/controller/v2/roles/{auditor}/users/`. Chart updated; **cng2l
   patched live** (Auditor + Member). Reused tenants need the same attach
   or a re-run of `create-aap-tenant`.
   → [ADR-053](ADR.md#adr-053--tenant-users-get-controller-org-auditor-for-job-logs)

00ae. **~~SNOW titles `[unknown]` despite TPA CVE~~ → ADR-052 (lab on cng2l).**
   Nexus → Start forwards `cve_id: unknown` as an AAP **extra_var**, which
   shadows every later `set_fact: cve_id=CVE-…` from query-tpa. Parent PATCH
   and child create read the extra_var and wrote `[unknown]` even when
   `package_info.cve_id` was correct. Fix (local `lw-sdlc-opencode`, injected
   into AAP project 7 on `cng2l`): pick first `^CVE-[0-9]` from
   `package_info` / `resolved_cve_id` / `cve_id`; normalize `unknown` → `CVE-`
   at Start + parent create. Verified e2e: commons-text
   `1.9.rhlw-102844` → INC titles `[CVE-2022-42889]`, benefits !10 merged,
   parent Resolved; h2 `2.2.224.rhlw-102845` → `[CVE-2023-48795]`, wire !18
   left open. **Still push `lw-sdlc-opencode`** (not on SCM yet).
   → [ADR-052](ADR.md#adr-052--snow-cve-titles-ignore-extra_var-unknown)

00ad. **~~auto_approve merge waits 2 minutes~~ → ADR-041 (lab on cng2l).**
   Start Merge JT pauses `merge_delay_seconds=120` before GitLab merge so
   the open MR is visible. Node renamed “Wait 2m + merge…”. Inject
   `merge-gitlab-mr.yml` + republish Start; push `lw-sdlc-opencode`.

00ac. **~~Deploy fan-out → wire finalize fail~~ → ADR-049 (lab on cng2l).**
   Bridge POSTed Deploy for every AO path on shared Argo Healthy; wire had
   no child → finalize failed → `completed_with_errors`. Fix: bridge POSTs
   only the app in the promote commit title; finalize soft-skips when no
   parent. Bridge promote-scoped + finalize soft-skip live on `cng2l`; push
   `lw-sdlc-opencode` for SCM durability.
   → [ADR-049](ADR.md#adr-049--deploy-signals-only-the-promoted-app-finalize-soft-skips-orphans)

00ab. **~~Deploy finalize empty parent~~ (lab cng2l).** Deploy *did* fire
   (bridge `20116e7b` → lifecycle OK with `parent_incident=INC0000001`);
   finalize failed because Deploy EDA has no `trigger.parent_incident`.
   Fix: finalize ← `${lc_deployed.artifacts.parent_incident}`; lifecycle
   never exports `""` (AAP drops it); finalize also looks up by
   `cmdb_ci`/`gitlab_path`. Deploy **v5**; reinjected; catch-up finalize
   **#679** successful → parent Resolved. Still push `lw-sdlc-opencode`.
   Superseded for fan-out noise by **00ac** / ADR-049.

0000000. **Module 2 (Renovate) — one real bug, now fixed; the other was my
   test.** Diagnosed with `LOG_LEVEL=debug` on the Renovate job (at default
   level it logs nothing about which versions it retrieved or discarded).

   **Real bug, fixed:** the repo's `renovate.json` extends
   `github>lightwell-experience/renovate-config:java-remediated`, whose
   custom manager hardcodes
   `"registryUrlTemplate": "https://packages.redhat.com/lightwell/java/remediated"`.
   The tenant gets `401 Dependency lookup unauthorized` from it. Module 2's
   `packageRules.registryUrls` override does **not** displace a manager's own
   `registryUrlTemplate` — confirmed with both `custom.regex` and `regex`.
   Fix: module 2's RenovateJob now redefines `customManagers` inline with the
   tenant Nexus, instead of trying to patch the preset's manager.

   **Not a bug — my test harness:** the second symptom (no update proposed
   even with the right registry) was caused by the test generating
   clock-derived suffixes. The versioning regex maps the rhlw digits to
   `major`, so `rhlw-121618` is a major increment of ~121k and Renovate
   silently drops it:
   `Skipping …@2.13.5.rhlw-999999 because major increment 878381 exceeds maxMajorIncrement 500`.
   With an increment of 1 it works immediately — verified, Renovate opened
   `[Lightwell] Update dependency com.fasterxml.jackson.core:jackson-databind`.
   `test-lab-flow.sh` now derives the suffix from the pom's current rhlw
   number + 1, matching the lab's `rhlw-00001` / `rhlw-00002` sequence.

   Worth knowing generally: a suffix that jumps by more than 500 is discarded
   without an error. Anyone hand-triggering a demo should keep the sequence
   tight.

   Still outstanding: `publish-remediation.sh` overwrites
   `maven-metadata.xml` rather than appending, so Nexus lists only the newest
   rebuild.

000000. **CVE lookup fixed and verified; CVSS still blank.**
   `lw-sdlc-opencode` PR #8 is merged and confirmed on `8gmp5` (AAP project
   synced to `a8386b6`, Prepare job 328). All four new tasks ran and the MR
   facts now resolve from the Lightwell advisory:

   ```
   cve_id:          CVE-2022-42889
   cve_title:       Apache Commons Text prior to 1.10.0 allows RCE ...
   cve_description: <full upstream text>
   cvss_score:      ""          <- still empty
   ```

   **Remaining gap:** `cvss_score` stays blank because the seeded CVE records
   carry no `base_score`, so the MR renders "CVSS Score: not scored" even
   with the CVE correctly identified. Either the dataset needs records with
   scores, or the MR body should fall back to the advisory's own
   `severity[].score` (publish-remediation.sh writes a CVSS v3 vector into
   every RHLW advisory, so the data is already there).

   Requires advisories published with the coordinate in the summary — i.e.
   `publish-remediation.sh` at 3bda34f or later.

00000a. **Blast radius 504s on a reused tenant.** Hit three times on `8gmp5`:
   `"benefits-mgmt-app: packages: HTTP Error 504"` from
   `/api/v3/sbom/{id}/packages`, after which classify fails closed with
   "No blast radius ... Skipping remediation". The same call returns 200 in
   0.46s when TPA is idle, and a fresh tenant (`jq89x`) produced MRs fine.
   Correlates with accumulated SBOMs — `8gmp5` had 7 for one app and
   Postgres at ~500m CPU. Fails safe, but it silently drops an app from the
   blast radius, so a demo re-run on a warm tenant can look like the
   remediation simply ignored an application. Worth a retry/backoff in
   `tpa_blast_radius.py` rather than one attempt.

   On `qkjst` (18 Nov) the same 504 was the planner, not only CPU. A direct
   `flyway-core` lookup is ~30ms; `/packages?q=` with the default join order
   runs for minutes and the playbook's 60s client records a 504 while
   Postgres keeps going. Fixed in the tenant chart (ADR-068):
   `wal-tuning.conf` sets `join_collapse_limit = 1` and `work_mem = 128MB`.
   A new tenant gets that at provision. `qkjst` already has the same two
   parameters on `tpadb`; its ConfigMap will not follow the chart until
   applied by hand (ADR-051). CPU stays 500m — raising it to 2 did not
   finish the bad plan inside 60s.

00000. **TPA CVE dataset silently does not ingest on a fresh tenant.**
   Both tenants on `cluster-klrql` came up with `GHSA-OSV: 285` and
   **`CVElist-v5: 0`**, while `8gmp5` on the older cluster has 222. The
   `tpa-dataset-upload-cve` Job reports `HTTP response code: 201` and
   "Upload and ingestion successful" — nothing lands. Consequence: no CVE
   records at all, so `/api/v3/vulnerability` is empty and every remediation
   MR renders `CVE: not referenced`, which is what made Module 3 look like it
   had no advisory data.

   **Workaround (verified):** re-POST the zip by hand and it ingests in ~7s —
   `curl -k -X POST "$TPA/api/v3/dataset?labels.importer=CVElist-v5"
   -H "Content-Type: application/zip" -H "Authorization: Bearer $TOK"
   --data-binary @lb1815-cve.zip` → 201 with the full file list, and the count
   goes 285 → 507.

   **Unproven hypothesis:** the CVE and OSV upload Jobs both sit at sync-wave
   3 and POST concurrently; one appears to be accepted and dropped. Serialising
   them (wave 3 and 4) is the obvious thing to try. Not yet tested.

   Worth fixing properly — a fresh tenant is what every attendee gets, and
   this one fails silently with a success message.

0000. **Gotcha, not a task: script ConfigMap edits never reach an *existing*
   tenant.** The tenant Argo Application sets
   `ignoreDifferences: [{jsonPointers: ["/data"], kind: ConfigMap}]` — a rule
   from the RHDP side, in neither this repo nor agnosticv. File-backed script
   ConfigMaps are frozen at creation-time content while Argo reports
   `Synced`. Affects `bridge.py`, `snow-mock` code/static,
   `nexus-reconcile.py`, eda/ao bootstrap sources, `opencode-ui-gate`.

   **Not a lab problem:** every attendee gets a newly ordered tenant, and
   creation is not a diff — a fresh order always has current content. This
   only bites a lab developer reusing one tenant across chart changes.

   **Workaround when it does bite** (a plain sync will not do it, hard
   refresh or not):
   ```
   oc create configmap <name> -n <ns> --from-file=<key>=<path> \
     --dry-run=client -o yaml | oc apply -f -
   oc rollout restart deploy/<name> -n <ns>
   ```
   How it surfaced: Shaaf's ADR-049 promote-scoping looked broken on `8djv7`
   when his code was fine — the tenant was running a 401-line `bridge.py`
   against 493 in the repo, so `wire-transfer-svc` (never merged) was marked
   deployed three times. Patched by hand on both `8djv7` and `8gmp5`.
   Decided **not** to engineer around it.
   → [ADR-051](ADR.md#adr-051--script-configmap-edits-do-not-reach-an-existing-tenant-accepted)

000. **FIXED (pending PR merge + AO republish): `auto_approve` merged with
   the validation table still `Pending`.** On `8djv7`, AO merged the MR ~33 s
   after it opened while `build-pull-request` — the pipeline that fills the
   table — did not start until 43 s *after* the merge. All seven rows stayed
   `Pending` and SNOW still recorded "auto-merged after the verifier passed".
   `verifier_ok` only checks that the Verifier JT returned successful, and
   those JTs report success as soon as they launch the async agent, so the
   gate could not fail. The h2 → `wire-transfer-svc` run cleared the table
   logic itself (6/7 ✅ Passed, 🔴 HIGH, correctly left open) — it was only
   ever a race on the auto path.

   **Fix:** `merge-gitlab-mr.yml` polls the `build-pull-request` commit
   status on the MR head and asserts green before merging. Inside the merge
   playbook rather than as a separate AO node (Shaaf's call, and the better
   one): check and merge stay atomic, and the Start canvas keeps a single
   node. The fixed `merge_delay_seconds=120` pause is dropped — the real
   wait already leaves the MR open ~110 s, which is the window it existed
   for, and a sleep cannot tell a slow pipeline from a failed one.

   This reverses the earlier "not adopted" position (previous ADR-050),
   decided by Natale.

   **To land:** [PR #7](https://github.com/rhpds/lw-sdlc-opencode/pull/7)
   must merge, **then** AO republish. Until both, tenants auto-merge
   unvalidated exactly as before. Then re-run both scenarios and confirm the
   auto-merged MR comes out with a filled table.
   → [ADR-050](ADR.md#adr-050--gate-auto_approve-on-the-pull-request-check-inside-the-merge)

000a. **Idea (Natale): pre-pull Tekton images with a DaemonSet.** Cold
   cluster image pulls delay first PaC runs; a prepuller would make Module
   3 timings more predictable.

0a. **Remediation MR body — verified end to end on a freshly seeded tenant
   (`54dp7`, 18 Oct).** Seed -> Nexus event -> AO -> MR
   `[LW] 🔴 Bump h2 ... to fix CVE-2023-48795` -> pipeline fills the
   validation table -> merge -> promote -> Argo CD deploys. Agent side is
   merged (`sha-7447545`).
   → [ADR-032](ADR.md#adr-032--remediation-mr-body-as-the-review-artifact)

0b. **Upstream PRs: six merged (18 Oct), three open.** The app repos own
   their pipelines — the chart does not inject them (removed in 24f3114,
   because James iterates on the same PaC pipelines and a seed-time copy
   would silently overwrite him). `#1` pipelines and `#2` integration
   tests are merged in all three repos. **`#3` artifact checks is open**
   in each ([wire-transfer-svc](https://github.com/redhat-ads-tech/wire-transfer-svc/pull/3),
   [benefits-mgmt-app](https://github.com/redhat-ads-tech/benefits-mgmt-app/pull/3),
   [report-generator-app](https://github.com/redhat-ads-tech/report-generator-app/pull/3)):
   those commits were pushed after `#1` had already been merged, so they
   never reached main.

0c. **Validation table: six of eight rows are real.** Unit and integration
   tests from surefire/failsafe; binary integrity verified against the
   checksum Nexus records (an *integrity* check — the tenant mirror ships
   no detached GPG signature, so it is labelled as such); licence compared
   between the base and remediated POM, normalised so h2's
   "MPL 2.0 or EPL 1.0" vs "MPL 2.0" + "EPL 1.0" is not a false alarm;
   SBOM generated by the CycloneDX Maven plugin and asserted to list the
   bumped coordinate; dependency compatibility asserts the pom declares
   what the build resolved. **Regression scan is still Pending and needs a
   decision** — "behavioural diff" means running the suite against the
   target-branch baseline too, which doubles build time. Nothing is ever
   reported green without having been measured.
1. **~~The auto-approve path cannot happen~~ → fixed (real TPA blast radius).**
   `query-tpa.yml` matches GAV → SBOM `name` → `acme-{guid}/{app}`
   (`tpa_blast_radius.py`). Live on `cng2l`: flyway → benefits; h2 → wire.
   Parent/child SNOW + canvas in workshop + `lw-sdlc-opencode` (`ece73c4`).
   **Still push** local `fetch-app-policy.yml` (`auto_approve` allowlist) and
   republish AO + sync AAP for CI/CD gates (1a).
   → OpenSpec `ao-operator-async-remediation`; [ADR-033](ADR.md#adr-033--async-cicd-via-ao-approval-patch)

1a. **Merged+Build poll PaC (ADR-039) — live on cng2l (lab inject).**
   AO Merged **v3**: SNOW merged → Poll PaC → SNOW build_*; on
   `build_failed`, lifecycle JT fails after commenting (`fail_on_bad_outcome`)
   so the AO run is Failed. Build WF retired; bridge quiet. Controller
   project `scm_update_on_launch=false` + playbook inject (push
   `lw-sdlc-opencode` for durability). TPA SBOM upload 500 remains.
   → [ADR-039](ADR.md#adr-039--mergedbuild-one-canvas-poll-pac)

1b. **Prepare Remediation (ADR-040) — live on cng2l (lab inject).**
   Start **v4**: `eda_trigger` → JT `SDLC Prepare Remediation` (parent
   SNOW → TPA → classify → comment → children) → `apps_loop`. Playbook
   `prepare-remediation.yml` + JT #24 injected; push `lw-sdlc-opencode`
   when you want SCM durability.
   → [ADR-040](ADR.md#adr-040--start-prep-as-one-aap-jt-prepare-remediation)

1c. **snow-mock list filters `cmdb_ci` + `guid`.** Lifecycle lookup uses
   `GET /api/v1/incidents?cmdb_ci=…&guid=…&open_only=1` instead of scanning
   200 opens client-side. Create playbooks stamp `guid` on parent/child.
   Roll snow-mock + reinject `snow-lifecycle-event.yml` on live tenants.

1e. **benefits missing GitLab MR→EDA webhook (cng2l).** Chart `ensure_mr_webhook`
   should cover every `remediation_owner=ao` seed; live tenant only had it on
   wire-transfer. AO auto-merge of benefits MR !1 did not start Merged WF.
   Hook added by hand on benefits; confirm create-gitlab job covers all AO
   seeds on next provision / re-run.

1d. **Prepare set_stats concat (cng2l Start v5 fail).** AAP concatenates
   string/list `set_stats` across plays in one job →
   `parent_incident=INC…INC…`, duplicated `ao_apps` without
   `child_incident` on the first item → Impact/loop fail. Fix:
   `sdlc_suppress_set_stats` in imported plays + one final export in
   `prepare-remediation.yml`. Reinject before next smoke.

2. **Automation Orchestrator** is installed by `bootstrap-infra` (AO CR +
   CNPG) and wired per tenant via `sdlc.orchestrator` (`enabled`, webhook
   paths, `existingSecret` from `ao-bootstrap`). Keep SCM on
   `rhpds/lw-sdlc-opencode`. The `APP_INTEGRATION_URL_ALLOWED_HOSTS` gap is
   **closed** — verified on `8vjv7`, the AAP route host is present on the
   backend, background-worker and worker, and the AAP integration created
   cleanly. → [ADR-008](ADR.md#adr-008--automation-orchestrator-on-the-shared-platform)
3. **CI on `rhpds/lw-sdlc-opencode` is dead** (org/Actions policy). Lab path is
   now **shared BuildConfig → ImageStream (OpenShift integrated registry)** via
   `bootstrap-infra` `opencodeImage` (ADR-013). Tenants leave
   `sdlc.opencodeImage` empty. External quay.io pins remain an override only.
   → [ADR-013](ADR.md#adr-013--shared-opencode-image-build-to-openshift-integrated-registry)
4. **First infra sync after enablement** must finish Job
   `opencode-image-publish` (ImageStream build) before OpenCode pods can pull.
   Keep `opencodeImage.gitRef`/`tag` and tenant `sdlc.opencodeImageTag` on `v2-main`.
5. **`nexus.lightwellNetwork` is still empty in AgnosticV**, so a fresh tenant
   comes up green with no Lightwell proxy repos and therefore **no Nexus
   webhooks** — the whole chain has no entry point until credentials are
   injected (`scripts/inject-env-secrets.sh`, then `nexus-reconcile` re-runs
   and creates both repos and both webhooks). Planned fix is a fake Lightwell
   Maven mirror. Real upstream
   (`packages.redhat.com/lightwell/java/remediated/`) is browsable with the
   credentials and carries `jackson/` and `woodstox/` trees, e.g.
   `jackson-databind` has 12 `.rhlw-*` rebuilds — useful for seeding.
   **Naming:** the chart creates `redhat-packages-{validated,remediated}-{guid}`.
   The name `lightwell-java-remediated` used in ADR-012 appears nowhere in
   `automation/` or `content/` — settle which is canonical before writing the
   seeding Job or the Renovate `hostRules`.
   **Contents:** seed only coordinates an Acme app declares *directly* in its
   `pom.xml` — SBOM matching is broader than the pom, and the agent dies on
   `dependency … not found in pom.xml` otherwise. Today only
   `com.h2database:h2` qualifies (upstream has no `org/apache/struts/`), so
   `benefits-mgmt-app` and `report-generator-app` cannot yet be targets.
   → [ADR-016](ADR.md#adr-016--trigger-artifacts-must-be-declared-dependencies-of-a-seeded-app)
6. **Renovate module content (Module 2) tested end-to-end (18 Oct).**
   `publish-remediation.sh` publishes a remediated JAR (real upstream binary
   with patched `pom.properties` so Syft reports the `.rhlw` version) and
   OSV advisories to TPA. Renovate detects the bump, student merges, Tekton
   builds, TPA shows reduced vuln count. Screenshots added.
   **Remaining:** AgnosticV needs Showroom UI tabs for TPA and Nexus
   (currently patched manually on test clusters via `SHOWROOM_UI_CONFIG`).
7. **Older tenants on `zlvnr` are missing EDA job templates** (provisioned
   before the org-scoping fix). Re-run the bootstrap job or re-order them.
8. **`publishing-house/spec/modules/*.md` and `spec/design.md` still say
   Artifactory / Deep Agent / RHACM.** The Showroom content under `content/`
   was updated to Nexus / Lightwell OpenCode Agents / TSSC + DevSecOps; the
   outlines were not.

### Smaller things

- `podman-compose.yaml` has a `$PID`/`$!` interpolation bug and an obsolete
  `version:` key.
- Running the local Antora preview rewrites `site.yml` (the dev-mode container
  injects `/antora/lib/dev-mode.js`). Revert it before committing.

## Gotchas worth knowing

- **Never use `.Release.Namespace` in `bootstrap-tenant`.** The chart is
  deployed by an Application whose destination is `openshift-gitops`, so
  `.Release.Namespace` renders as `openshift-gitops` — not the tenant
  namespace you probably meant. Jobs belong in
  `{{ include "bootstrap-tenant.jobNamespace" . }}`, which is where the
  `lightwell-tenant-jobs` SA lives. A Job pointed elsewhere never gets a
  pod (`error looking up service account ...: not found`), and as a Sync
  hook it then blocks the whole tenant sync forever. `helm template`
  renders it happily; only a real order catches it.
- **Argo needs both a hard refresh and a sync when chart *files* change.**
  An explicit sync alone picked up a changed ConfigMap *key* on `cd2fp`,
  but on `54dp7` a change to `files/snow-mock/app.py` (pulled in by
  `.Files.Get`) was invisible: the app reported `Synced` at the right
  revision, did not list the ConfigMap as OutOfSync, and the live object
  had not been touched for three days. `argocd.argoproj.io/refresh=hard`
  first, *then* sync. Pods also need a rollout restart afterwards —
  a ConfigMap change does not restart them.
- **The EDA activation's extra_vars never reach AO-launched job templates.**
  AO passes its own payload, so anything set only on the activation is
  invisible. Per-app data has to travel in `.lightwell/policy.json`, which
  classify carries into `affected_repos`.
- **Demo Path 2 entry = `publish-remediation.sh` only.** Do **not** use
  `trigger-nexus-webhook.sh` for demos/e2e — testing/debug when Nexus→EDA
  webhooks are missing. Real path: publish → Nexus CREATED webhook → EDA → AO.

- **`trigger-nexus-webhook.sh` synthesises a version that is not in Nexus.**
  Fine for exercising AO, but any build of the resulting MR dies on
  `Could not find artifact`. To test a build or a merge, trigger with a
  version `publish-remediation.sh` actually published.
- **After a hibernation everything takes minutes to serve.** GitLab, Keycloak,
  TPA and the AAP gateway all return HTTP 000 until they are ready. macOS also
  caches the negative DNS from while the cluster was down — use `--resolve`,
  or fire requests from inside the cluster.
- **TPA OIDC setup Job must not be a Sync hook.** Argo CD processes hooks
  separately from regular resources. If the OIDC Job is a hook, the RBAC
  (Roles/RoleBindings) in the same sync never gets applied before the hook
  runs, causing a permissions loop. The Job is a regular resource at
  sync-wave 0; RBAC is at sync-wave -1.
- **TPA server needs 8Gi memory.** The per-tenant LimitRange defaults to
  8Gi per container. Lower limits cause OOMKill.
- **Migrating from shared to per-tenant TPA** leaves orphaned resources
  (old seed ConfigMaps, keycloak RBAC) that Argo CD reports as `PruneSkipped`.
  Delete them manually or provision fresh tenants.
- **Watch for fail-open.** Four separate bugs here had the same shape: the
  component reported success and left the tenant non-functional. Prefer a loud
  failure at render or bootstrap time over a green sync that does nothing.
  → [ADR-011](ADR.md#adr-011--prefer-fail-closed-over-fail-open)
- Hook Jobs now use `hook-delete-policy: BeforeHookCreation` — the old
  Job is deleted before the new one is created on each sync. Absence
  between syncs means the previous run completed (check Argo CD sync
  result for success/failure).
- **AgnosticV `common_password` can lack digits.** `lookup('password', ...,
  chars=['ascii_letters', 'digits'])` is a uniform sample — ~2% chance of
  all letters, no digits. AO rejects passwords without 3+ character classes.
  Workaround: the AO bootstrap script should append `1!` to the password,
  or AgnosticV should guarantee complexity.
- **Do not trigger within a minute of a tenant sync.** The sync re-runs
  `eda-bootstrap`, which can disable/enable the activation and restart the
  webhook listener; a Nexus POST landing in that gap is lost silently. Seen on
  `8vjv7`: listener pod created 23:46:59, trigger at 23:47:00, no chain. Check
  the `activation-job-*` pod age in `aap` before firing.
- **A cached artifact cannot re-trigger.** The webhook fires on *component
  created*, so re-pulling the same GAV does nothing — use a different version.
- **MR Verifier runs `verify-mr-<iid>` as a Job inside
  `sdlc-sandboxes-<guid>`**, not in an ephemeral `pr-test-mr-*` namespace.
  Looking for the latter and finding nothing is not a failure.
- Both OpenCode job templates **start the agent asynchronously** and report
  `successful` immediately. A green AAP job says nothing about whether the
  agent worked — read the `opencode` pod log or the session transcript.
- Debugging a live tenant needs **cluster-admin**
  (`cluster_admin_agnosticd_sa_token` from the order), not the tenant login.
  The tenant user is Forbidden on `sdlc-<guid>` and `openshift-gitops`.
