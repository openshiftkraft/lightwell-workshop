# Architecture Decision Records

Decisions that shape the Lightwell demo platform. Keep this file **in sync with
[HANDOFF.md](HANDOFF.md)**: when you add, change, or close a Handoff item that
implies an architectural choice, update (or add) the matching ADR here in the
same change.

- **HANDOFF.md** — short operational list (what’s done / next / gotchas).
- **ADR.md** — why we chose it (context, decision, consequences).

Last synced with HANDOFF: 2026-12-15 (ADR-104 GitLab rhlw-seed repo)

---

## Template for future ADRs

Copy and fill for each new decision:

```markdown
## ADR-NNN — Short title

| Field | Content |
|-------|---------|
| **Date** | YYYY-MM-DD |
| **Title** | |
| **Context** | |
| **Decision** | |
| **Consequences** | |
```

---

## ADR-001 — Optional Lightwell Network credentials

| Field | Content |
|-------|---------|
| **Date** | 2026-10-07 |
| **Title** | Tenant sync must succeed without Lightwell Network credentials |
| **Context** | Real Lightwell Maven credentials are often missing at provision time. Requiring them blocked Nexus Secret creation and failed the whole tenant Argo sync. |
| **Decision** | Nexus Secret fields are not `required`. `nexus-reconcile.py` skips repos it cannot create instead of exiting 1. Credentials may be injected later via `automation/gitops/bootstrap-tenant/scripts/inject-env-secrets.sh`. |
| **Consequences** | Tenants come up green without Lightwell. Validated/remediated proxy repos may be absent until secrets are injected. Prefer loud failure only when credentials *are* present but invalid. |

## ADR-002 — Dashboard off by default

| Field | Content |
|-------|---------|
| **Date** | 2026-10-07 |
| **Title** | Disable the demo dashboard unless explicitly enabled |
| **Context** | The dashboard’s credential-sync hook at sync-wave 3 could poll/fail and block waves 4–5 (`eda-bootstrap`, `nexus-reconcile`), failing the tenant sync. |
| **Decision** | `sdlc.dashboard.enabled` defaults to `false`. Enable only when `nexus.lightwellNetwork` is populated and the hook is safe. |
| **Consequences** | Default path has one fewer failure mode. Operators who want the dashboard must opt in and own the Lightwell secret lifecycle. |

## ADR-003 — EDA job templates scoped per AAP organization

| Field | Content |
|-------|---------|
| **Date** | 2026-10-07 |
| **Title** | Create SDLC job templates per tenant AAP organization |
| **Context** | Template names are unique per organization, not Controller-wide. A Controller-wide “already exists” check let the first tenant win; later tenants skipped creation while EDA resolved JTs by `(name, organization)` and failed. |
| **Decision** | `bootstrap-aap-eda.py` lists/creates job templates filtered by the tenant’s Controller organization id. All five templates (Start/Resume Orchestrator + Query TPA / Impact / MR Verifier) are ensured in that org. |
| **Consequences** | Multi-tenant shared clusters work. Older tenants provisioned before the fix may still lack JTs and need a bootstrap re-run. |

## ADR-004 — Unattended OpenCode tool permission

| Field | Content |
|-------|---------|
| **Date** | 2026-10-07 |
| **Title** | Set OpenCode permission to allow for EDA-driven agents |
| **Context** | OpenCode defaults bash (and other tools) to `ask`. In a headless pod driven by EDA/AAP there is no operator to answer prompts, so the agent hangs forever. |
| **Decision** | Chart default `sdlc.opencodePermission: allow` (wired into the OpenCode deployment). **Agent-level permission in the image's `/app/opencode.json` overrides this** — that file is loaded *after* `OPENCODE_CONFIG_CONTENT`, so the chart cannot reach it. Every agent that runs headless must therefore also carry `bash."*": "allow"` in `rhpds/lw-sdlc-opencode`'s `opencode.json`. |
| **Consequences** | Agents can run the remediation pipeline unattended. Broader tool allowlist increases blast radius inside the sandbox; rely on sandbox RBAC and skill permissions for containment. The chart-level knob alone is **not** sufficient — verified on tenant `8vjv7` (2026-10-09), where `impact-analyzer` still had `bash."*": "ask"` and parked on a prompt nobody could answer while AAP reported every job successful. Fixed by [lw-sdlc-opencode#4](https://github.com/rhpds/lw-sdlc-opencode/pull/4). |

## ADR-005 — Per-tenant sandbox namespaces

| Field | Content |
|-------|---------|
| **Date** | 2026-10-07 |
| **Title** | Isolate OpenCode / MR-verifier sandboxes per guid |
| **Context** | A shared `sdlc-sandboxes` namespace let tenants interfere with each other and did not match multi-tenant RBAC. |
| **Decision** | Sandbox namespace `sdlc-sandboxes-<guid>` and ephemeral prefix `pr-test-mr-<guid>`. Agent prompts read `SDLC_SANDBOX_NAMESPACE` / `EPHEMERAL_NS_PREFIX` from the environment (`lw-sdlc-opencode` #3). |
| **Consequences** | OpenCode images must honor those env vars; older images that hardcode `sdlc-sandboxes` are unsupported. Chart pins an image known to carry the prompts. |

## ADR-006 — LiteLLM model alias for MaaS

| Field | Content |
|-------|---------|
| **Date** | 2026-10-07 (updated 2026-10-22) |
| **Title** | Use the upstream model name `qwen3-235b-a22b` for MaaS |
| **Context** | Originally the RHDP MaaS / LiteLLM gateway rejected the upstream name `qwen3-235b-a22b` and required the alias `qwen3-235b`. On 2026-10-21 Google Vertex AI shut down the MaaS endpoint for `qwen3-235b`; the RHDP MaaS team rerouted `qwen3-235b-a22b` to an alternative backend. AgnosticV wires per-tenant virtual keys (14d). |
| **Decision** | Use the full upstream model name `qwen3-235b-a22b` as the configured model id (`litellm/{model}`). AgnosticV PR [#28692](https://github.com/rhpds/agnosticv/pull/28692). |
| **Consequences** | The old alias `qwen3-235b` no longer works. Key rotation / TTL is owned by the litellm_virtual_keys role. |

## ADR-007 — EDA rulebook selected by Orchestrator flag

| Field | Content |
|-------|---------|
| **Date** | 2026-10-08 |
| **Title** | Toggle AO vs legacy remediation via `sdlc.orchestrator.enabled` |
| **Context** | Two rulebooks exist: legacy EDA owns Query TPA → Impact → MR Verifier; AO path makes EDA a sensor (Start/Resume Orchestrator) and AO owns the canvas. Choosing the wrong rulebook without AO credentials fails the first event. |
| **Decision** | Helper `edaRulebookName` / `rulebookName`: `orchestrator.enabled=true` → `sdlc-remediation.yml`; `false` → `sdlc-remediation-legacy.yml`. Override only via explicit `sdlc.rulebookName`. Tenant AO knobs live under `sdlc.orchestrator` (not a separate `sdlc.ao` block). |
| **Consequences** | Enabling AO without a working AO install/SA secret yields loud bootstrap/runtime failures (preferred over silent no-op). Legacy remains a supported fallback. |

## ADR-008 — Automation Orchestrator on the shared platform

| Field | Content |
|-------|---------|
| **Date** | 2026-10-08 |
| **Title** | Install AO (+ CNPG) in bootstrap-infra; isolate tenants in AO projects |
| **Context** | Students need a visible orchestration canvas and per-tenant isolation. Shared AAP/EDA alone does not give per-user workflow UI isolation. |
| **Decision** | `bootstrap-infra` installs Automation Orchestrator (operator CR, Route `ao.<domain>`, CNPG Postgres). Per tenant, `ao-bootstrap` creates AO project `lightwell-{guid}`, local user, EDA service account, AAP credential + global AAP integration, and publishes the **Lightwell Remediation** workflow (Query TPA → condition → Impact; resume → MR Verifier) with guid-scoped webhook paths. |
| **Consequences** | AO must allowlist the AAP Route hostname (`APP_INTEGRATION_URL_ALLOWED_HOSTS` / workflow HTTP allowlist) when the Route resolves to a private IP, or integration create fails SSRF checks. SCM must include Start/Resume + worker playbooks (`rhpds/lw-sdlc-opencode`). |

## ADR-009 — SDLC SCM at rhpds/lw-sdlc-opencode

| Field | Content |
|-------|---------|
| **Date** | 2026-10-08 |
| **Title** | Single SCM URL for EDA rulebooks and Controller playbooks |
| **Context** | Rulebooks and playbooks must stay versioned together. Forks (personal GitHub, blues-man) drifted and broke AO playbooks. |
| **Decision** | Default `sdlc.scmUrl: https://github.com/rhpds/lw-sdlc-opencode.git` for both the EDA project and the Controller playbooks project. |
| **Consequences** | Chart and Argo overrides must not silently point at personal forks. Playbook/rulebook changes land via PR to `rhpds/lw-sdlc-opencode`. |

## ADR-010 — OpenCode image pin (hand-built tag)

| Field | Content |
|-------|---------|
| **Date** | 2026-10-08 |
| **Title** | Pin OpenCode to a known-good hand-built image while CI is broken |
| **Status** | Superseded by [ADR-013](#adr-013--shared-opencode-image-build-to-openshift-integrated-registry) for lab clusters with bootstrap-infra image build |
| **Context** | GitHub Actions on `rhpds/lw-sdlc-opencode` fails at `startup_failure` with no jobs since 2026-10-07. Chart needs the per-tenant sandbox prompts (ADR-005). |
| **Decision** | Pin `sdlc.opencodeImage` to `quay.io/bluesman/sdlc-opencode:sha-5e19550` (built from `lw-sdlc-opencode` `main` @ `5e19550`). Treat as temporary until CI publishes tags again. |
| **Consequences** | Quay org mismatch vs repo variable `QUAY_IMAGE_NAME` (`quay.io/sshaaf/...`). Rebuild/repoint when CI is healthy; document which org is canonical. |

## ADR-011 — Prefer fail-closed over fail-open

| Field | Content |
|-------|---------|
| **Date** | 2026-10-07 |
| **Title** | Loud failure at render/bootstrap over green sync that does nothing |
| **Context** | Multiple bugs reported success while leaving tenants non-functional (missing JTs, empty AO canvas, hung agents). |
| **Decision** | Prefer assert/fail at Helm render or bootstrap Job time when required wiring is incomplete. Hook Jobs use `hook-delete-policy: HookSucceeded` — absence means success. |
| **Consequences** | Sync may show red more often; debugging is clearer. Do not “fix” missing Jobs after HookSucceeded. |

## ADR-012 — Renovate for deterministic remediation

| Field | Content |
|-------|---------|
| **Date** | 2026-10-08 |
| **Title** | Use the Renovate operator for non-AI deterministic remediation |
| **Context** | The workshop primarily showcases AI-driven remediation (OpenCode / Deep Agent). A second path demonstrates deterministic (non-AI) remediation using Renovate to bump Lightwell `rhlw` rebuild versions. The real Lightwell Maven repository (`packages.redhat.com`) requires customer credentials; the workshop seeds a per-tenant Nexus `lightwell-java-remediated` repo with fake `.rhlw-*` artifacts instead. |
| **Decision** | Install the Renovate operator at cluster level (`bootstrap-infra`) via an Argo CD child Application pointing at the upstream OCI Helm chart (`ghcr.io/mogenius/helm-charts/renovate-operator`). CRDs use `mode: template` (not hook Jobs) to avoid OpenShift SCC issues. The operator SA gets `nonroot-v2` SCC. Per-tenant infrastructure (SA, SCC ClusterRoleBinding, `renovate-token` secret) is deployed by `bootstrap-tenant`. The RenovateJob CR is **not** in the chart — the student creates it on demand from the Showroom lab guide. The repo's `renovate.json` uses the upstream `lightwell-experience/renovate-config:java-remediated` preset via `extends`, with `hostRules` and `packageRules` overriding the registry to point at the tenant's Nexus. |
| **Consequences** | Renovate runs only when the student triggers it (no premature MRs during the AI module). The Renovate operator image runs as uid 12021 — executor pods need the `renovate-runner` SA with `nonroot-v2` SCC. The `lightwell-java-remediated` Nexus repo must be seeded with fake `.rhlw-*` artifacts during provisioning (not yet automated). The upstream preset uses `managerFilePatterns` which requires Renovate v44+; the RenovateJob image must be pinned accordingly. |

## ADR-013 — Shared OpenCode image build → OpenShift integrated registry

| Field | Content |
|-------|---------|
| **Date** | 2026-10-08 |
| **Title** | Build OpenCode once on the platform; tenants pull from the integrated registry |
| **Context** | External quay.io pins (ADR-010) and broken GH Actions make labs brittle. In-cluster Quay is often unavailable or slow on lab clusters. Tenants should not each rebuild the same control-plane image. |
| **Decision** | `bootstrap-infra` owns a shared BuildConfig + ImageStream in `lightwell-images` (source `rhpds/lw-sdlc-opencode` @ pinned `gitRef`). Sync Job `opencode-image-publish` runs `oc start-build` into that ImageStream. Tenants leave `sdlc.opencodeImage` empty and resolve `image-registry.openshift-image-registry.svc:5000/lightwell-images/sdlc-opencode:<tag>`. Lab-wide `system:image-puller` on `lightwell-images` lets every tenant SA pull. |
| **Consequences** | Infra sync waits on first build (egress to GitHub/ghcr/mirror.openshift.com). No dependency on Quay for OpenCode. Override `sdlc.opencodeImage` still allowed for offline/dev. **A version bump touches six files, not three** — missing the helper default silently pins tenants to the old image: `bootstrap-infra/values.yaml`, `cluster/opencode-image/values.yaml` (`gitRef` + `tag`), `bootstrap-tenant/values.yaml` (`sdlc.opencodeImageTag`), `bootstrap-tenant/templates/_helpers.tpl` (fallback default), `bootstrap-infra/scripts/verify-bootstrap-infra.sh`, and `bootstrap-tenant/README.md`. |

## ADR-014 — App-of-apps infra pattern

| Field | Content |
|-------|---------|
| **Date** | 2026-10-08 |
| **Title** | Refactor bootstrap-infra into an app-of-apps pattern |
| **Context** | The monolithic infra chart (56 templates, single Argo CD Application) was hard to debug — a failure in any component blocked the entire sync. Components like Quay and AO have slow hook Jobs that serialized unnecessarily. |
| **Decision** | `bootstrap-infra` becomes an app-of-apps chart that renders 8 child Argo CD Application CRs, each pointing at a standalone Helm subchart under `automation/gitops/cluster/`. Sync-wave ordering on Application CRs: cnpg (-3), keycloak (-2), rhads (-1), gitlab+aap (0), quay (1), opencode-image (2), ao (3). Renovate stays as an existing child Application (OCI chart). Values flow from parent to children via `helm.valuesObject`. |
| **Consequences** | 10 Argo CD apps total (parent + 8 children + renovate-operator). Each component independently syncable and debuggable. GitLab, AAP, and Quay sync in parallel, reducing total provision time. No AgnosticV changes — `repo_path` stays `automation/gitops/bootstrap-infra`. Sync-waves on Application CRs control creation order but do not guarantee child health before the next wave starts — components with cross-dependencies rely on internal retry logic. |

## ADR-015 — Per-tenant GitLab groups with Acme apps

| Field | Content |
|-------|---------|
| **Date** | 2026-10-08 |
| **Title** | Isolate tenants in per-tenant GitLab groups with three sample apps |
| **Context** | The shared `lightwell` group exposed all tenant projects to each other. The single `lw-demo-help-app` from a personal GitHub repo (`sshaaf/lw-demo-help-app`) didn't reflect a realistic multi-app portfolio. The workshop narrative needs high-risk and low-risk apps to demonstrate remediation priority. |
| **Decision** | Replace the shared `lightwell` group with per-tenant `acme-{guid}` groups (private, Maintainer access for `user-{guid}`). Three Acme Inc. sample apps seeded from `redhat-ads-tech/` GitHub org: `wire-transfer-svc` (high risk, AI remediation target), `benefits-mgmt-app` (low risk), `report-generator-app` (low risk, Renovate target). `gitlab.appSeeds` is a configurable list in `values.yaml`. `REMEDIATION_APP_GITLAB_PATH` points to `wire-transfer-svc`. A dedicated `renovate-bot` GitLab user with per-tenant PAT is created for Renovate MRs. |
| **Consequences** | Tenants only see their own apps. `discoveryFilters` for Renovate scopes naturally to `acme-{guid}/*`. EDA webhook set only on `wire-transfer-svc`. Existing AO/EDA/dashboard wiring unchanged — reads from `demoProjectPath` helper. Apps have intentional vulnerabilities and each repo contains a `renovate.json` with the Lightwell preset + placeholder `hostRules`. |

## ADR-016 — Trigger artifacts must be declared dependencies of a seeded app

| Field | Content |
|-------|---------|
| **Date** | 2026-10-09 |
| **Title** | Only publish Lightwell rebuilds that some Acme app declares directly |
| **Context** | The chain starts when a `.rhlw-*` artifact is cached in the tenant Nexus proxy. TPA then matches affected repos from the SBOM, and `impact-analyzer` bumps the version in `pom.xml`. SBOM matching is broader than the pom: on tenant `8vjv7`, `jackson-databind` matched `wire-transfer-svc` via `sbom_label_and_dependency_coordinate`, but that pom declares struts / h2 / commons-dbcp and no jackson. The agent ran correctly and died on `ERROR: dependency com.fasterxml.jackson.core:jackson-databind not found in pom.xml`. Re-running with `com.h2database:h2:2.2.219.rhlw-00001`, which `wire-transfer-svc` does declare, produced MR !1 immediately. |
| **Decision** | The demo trigger set is restricted to artifacts that at least one seeded Acme app declares **directly** in its `pom.xml`. The fake-Lightwell mirror seeds exactly those coordinates, and Showroom instructs students to trigger with one of them. |
| **Consequences** | Pairs the mirror contents to the app poms — changing either side requires changing the other. Today only `com.h2database:h2` qualifies (upstream has no `org/apache/struts/`), so `benefits-mgmt-app` and `report-generator-app` need either matching rebuilds or pom changes before they can be remediation targets. Handling transitive-only findings would need `dependencyManagement` support in `gitlab_api.py bump-maven-mr`; out of scope for now. |

## ADR-017 — Keyless signing via TAS + Tekton Chains

| Field | Content |
|-------|---------|
| **Date** | 2026-10-12 |
| **Title** | Use Trusted Artifact Signer (TAS) with Tekton Chains for keyless container signing |
| **Context** | The workshop platform needs a supply-chain security story. Static key signing requires long-lived credentials and key rotation overhead. TAS is the Red Hat-supported Sigstore distribution (Fulcio, Rekor, CTLog, TSA, TUF). |
| **Decision** | Install OpenShift Pipelines (channel `pipelines-1.24`) via the `rhads` Argo CD child app. Configure Tekton Chains for keyless signing using the cluster Kubernetes OIDC issuer for Fulcio certificate issuance and Rekor for transparency logging. Keycloak provides OIDC for human/email workflows via a dedicated `trusted-artifact-signer` client. TAS namespace changed from `lightwell-tas` → `trusted-artifact-signer`. A PostSync Job (`tektonconfig-patch-job`) patches TektonConfig and updates the Chains InstallerSet audience to `trusted-artifact-signer`. Keycloak OIDC client is configured by a Sync Job (`rhtas-keycloak-setup`). |
| **Consequences** | No long-lived signing credentials in the cluster. If the Chains audience patch fails (InstallerSet race), signing is misconfigured silently — the PostSync Job now validates the patch applied and warns if not. The `rhtas-setup` SA is scoped to a namespaced Role reading only `keycloak-initial-admin` (not a ClusterRole). ClusterInterceptor binding is scoped to `system:serviceaccounts:openshift-pipelines` — EventListeners in tenant namespaces that need ClusterInterceptors require an additional binding. |

## ADR-018 — Per-tenant TPA via Helm chart

| Field | Content |
|-------|---------|
| **Date** | 2026-10-12 |
| **Title** | Deploy TPA per tenant via upstream Helm chart, not a shared operator instance |
| **Context** | TPA does not support multi-tenancy — all users see each other's SBOMs, advisories, and vulnerability data. The original cluster-level deployment via the `rhtpa-operator` gave every tenant a shared view, which is unsuitable for a workshop where each student should see only their own analysis results. The dev-days project proved a per-tenant TPA pattern using the upstream Helm chart deployed as a nested Argo CD Application per user. |
| **Decision** | Remove the `rhtpa-operator` subscription and shared `TrustedProfileAnalyzer` CR from the `rhads` cluster chart. Deploy TPA per tenant using the upstream `redhat-trusted-profile-analyzer` Helm chart (from `charts.openshift.io`) as a nested Argo CD Application rendered by the tenant chart. Each tenant gets: namespace `tpa-{guid}` with its own PostgreSQL, S3 bucket (ObjectBucketClaim via NooBaa), TPA server, importer, and a short-URL Route (`tpa-{guid}.{domain}`). RHDA backend is optional (`tpa.rhda.enabled`). Keycloak OIDC clients (`tpa-frontend` public, `tpa-cli` confidential) are created once at cluster level in the `sso` realm by `job-tpa-keycloak-setup.yaml`. All tenants share these clients; data isolation comes from each tenant having its own TPA server and database. Default client scopes grant `create:document`, `read:document`, `update:document` to all users; `delete:document` is optional and requires the `tpa-admin` realm role. The `tpa-cli` client secret is stored in the `keycloak` namespace and copied into each tenant's namespace by a per-tenant OIDC setup Job. |
| **Consequences** | Each tenant consumes ~3 CPU, 12Gi memory (TPA server + PostgreSQL + importer), plus ~1 CPU, 2Gi if RHDA is enabled. Clusters must be sized for N × these resources. The `rhtpa-operator` is no longer installed — TPA is deployed purely via Helm. The old `trusted-profile-analyzer` Keycloak realm and its dot-separated scopes (`create.sbom`, etc.) are replaced by the shared `sso` realm with colon-separated scopes (`create:document`, etc.). Existing AgnosticV catalog items that create users in the old realm need updating. The per-tenant TPA templates live in `bootstrap-tenant/templates/tpa/` (not a Helm subchart) because Helm subchart value scoping prevents the parent's `guid` from reaching the subchart without changes to AgnosticV. A demo dataset is uploaded per tenant via a Job at sync-wave 3 using `tpa-cli` client credentials. |

## ADR-019 — OCI container registry in per-tenant Nexus

| Field | Content |
|-------|---------|
| **Date** | 2026-10-13 |
| **Title** | Add OCI hosted repository to per-tenant Nexus for container image storage |
| **Context** | Tekton build pipelines need to push container images to a per-tenant registry. Nexus already runs per tenant for Maven artifacts. Adding OCI support to Nexus keeps all build artifacts (JARs + images) in one tool per tenant, avoids deploying a separate registry, and gives each tenant isolated image storage. |
| **Decision** | Add OCI registry support to the existing per-tenant Nexus: a Docker Bearer Token Realm, an OCI hosted repository (`oci`) on port 5000, a dedicated OCI Route (`nexus-oci-{guid}.{domain}`), and a short-URL Route for the Nexus UI (`nexus-{guid}.{domain}`). The `nexus-reconcile.py` script creates the OCI repo and enables the token realm idempotently. Storage increased from 20Gi to 50Gi. Authentication: anonymous read, admin credentials for push (reusing the existing Nexus admin Secret). Nexus bumped from 3.76.1 to 3.96.4-ubi for native OCI 1.1 referrers support (needed for Tekton Chains attestation storage without tag-based fallback). The reconcile script accepts the Community Edition EULA automatically (required since 3.77). |
| **Consequences** | Each tenant's Nexus PVC grows from 20Gi to 50Gi. Existing tenants keep the old PVC size unless manually expanded. The OCI Route uses edge TLS termination — pipeline `buildah` tasks must set `TLSVERIFY=false` or trust the cluster CA. The port name `oci-http` replaces the old `http` on the StatefulSet/Service (existing port 8081 renamed to `nexus-http`). Nexus 3.77+ (Community Edition) has a 40,000-component limit and 100,000 requests/day — sufficient for workshop use. The EULA must be accepted before any API calls work; the reconcile script handles this idempotently. |

## ADR-020 — Pipelines-as-Code for per-tenant build pipelines

| Field | Content |
|-------|---------|
| **Date** | 2026-10-14 |
| **Title** | Use Pipelines-as-Code with per-tenant Repository CRs for automated builds |
| **Context** | Each tenant has 3 Java app repos in GitLab that need automated build pipelines triggered on merge to `main`. The pipeline must build the app (Maven), build a container image with OCI labels (for SBOM source tracking), push to the tenant's Nexus OCI registry, generate an SBOM with syft, and upload the SBOM to the tenant's TPA. Pipeline definitions must live in the repo (`.tekton/`) so students can see and modify them. |
| **Decision** | Use Pipelines-as-Code (PaC) with per-tenant infrastructure in `bootstrap-tenant/templates/build/`. Each tenant gets a `build-{guid}` namespace with 3 PaC Repository CRs (one per app), GitLab push webhooks pointing at the PaC controller, and secrets for GitLab PAT, Nexus push credentials, and TPA OIDC. Repository CRs pass tenant-specific params (`image-registry`, `image-name`, `tpa-url`, `issuer-url`) so the `.tekton/` PipelineRun YAML is identical across all tenants. The PipelineRun uses separate Tekton tasks: `git-clone` → `maven` → `buildah` (with `BUILD_EXTRA_ARGS` for OCI labels) → inline `generate-upload-sbom` (syft + TPA upload). Tekton Chains signs the result automatically (ADR-017). |
| **Consequences** | Each tenant gets an additional namespace (`build-{guid}`) and 2 setup Jobs (secrets + webhooks). The `.tekton/` directory and `Containerfile` must be added to the 3 source repos on GitHub (`redhat-ads-tech/`). PaC Repository CR `params` feature (supported in Pipelines 1.24) eliminates tenant-specific templating in the pipeline YAML. WAR apps need a Tomcat-based Containerfile; the Spring Boot app uses a simpler JAR Containerfile. Build toggle: `build.enabled` in values. |

## ADR-021 — Maven builds via Nexus group with Lightwell hosted repos

| Field | Content |
|-------|---------|
| **Date** | 2026-10-14 |
| **Title** | Route Maven builds through Nexus group with Lightwell hosted repositories |
| **Context** | Pipeline Maven builds pull from Maven Central directly, missing the tenant's Nexus cache and unable to resolve Lightwell `-rhlw-*` rebuild artifacts. Each tenant also creates redundant `maven-central-{guid}` and `maven-releases-{guid}` repos that duplicate the default Nexus repos — since Nexus is already per-tenant, the guid suffix adds no isolation value. The official Lightwell Network publishes remediated and validated packages under `packages.redhat.com/lightwell/java/{remediated,validated}/`. |
| **Decision** | Remove `maven-central-{guid}` and `maven-releases-{guid}` from the repositories ConfigMap. Create two hosted repos aligned with official Lightwell Network naming: `lightwell-remediated` and `lightwell-validated`. Update the default `maven-public` group to include them (search order: `lightwell-remediated`, `lightwell-validated`, `maven-releases`, `maven-snapshots`, `maven-central`). The pipeline's Maven task uses `MAVEN_MIRROR_URL` pointing at `http://nexus.lightwell-nexus-{guid}.svc:8081/repository/maven-public` (cluster-internal, passed via PaC Repository CR param). All Maven downloads route through this single group URL — standard deps cache in `maven-central`, `-rhlw-*` versions resolve from `lightwell-remediated`. |
| **Consequences** | Lightwell proxy repos (with credentials) stay in the ConfigMap for the EDA/OpenCode remediation pipeline. The hosted `lightwell-remediated`/`lightwell-validated` repos need to be seeded with `-rhlw-*` artifacts separately. Existing tenants keep the old `maven-central-{guid}`/`maven-releases-{guid}` repos (harmless, unused). Maven builds are faster on repeat runs due to Nexus caching. |

---

## ADR-022 — snow-mock comments via ConfigMap + multi-app AO policy

| Field | Content |
|-------|---------|
| **Date** | 2026-10-15 |
| **Title** | Vendored snow-mock with comments API; GitOps-native deploy; per-app `.lightwell/policy.json` + multi-app AO canvas |
| **Context** | Product wants one AO run across wire-transfer (`needs_approval`), benefits (`auto`), and Renovate-owned report-generator, with ServiceNow as the ITSM trail. Upstream `snow-mock:1.0.0` has no comments API; waiting on Quay publish would block GitOps iteration. |
| **Decision** | (1) Vendor snow-mock under `bootstrap-tenant/files/snow-mock/` with `POST/GET …/comments` + UI; deploy via ConfigMap + UBI Python unless `snow.image` is set. (2) Inject `.lightwell/policy.json` from `gitlab.appSeeds[].policy` during `create-gitlab-tenant`. (3) Rebuild AO workflow: SNOW create → Query TPA → classify → for-each (Impact draft MR → Verifier → Switch → Approval/merge) → SNOW finalize; keep resume Verifier as legacy only. (4) Playbooks live in `rhpds/lw-sdlc-opencode` (sibling checkout). |
| **Consequences** | First pod start runs `pip install` (slower cold start). Existing tenants keep old quay image until Argo sync. Policy is chart-owned until upstream Acme repos also carry `.lightwell/`. AO validate/publish and SCM sync required before smoke. OpenCode Impact remains async for MR creation — Verifier may need MR iid lookup until a poll step lands. |

## ADR-023 — Classify candidates are TPA `affected_repos` only

| Field | Content |
|-------|---------|
| **Date** | 2026-10-16 |
| **Title** | Do not expand classify to the three Acme apps; use Query TPA artifacts |
| **Context** | `classify-affected-apps.yml` replaced `affected_repos` with a hardcoded wire/benefits/report list when `blast_radius_mode=multi_app_policy_demo`. On tenant `t8s2n` v9, TPA correctly returned only `wire-transfer-svc`, but AO still looped all three; Impact on `benefits-mgmt-app` found no `com.h2database:h2` and never opened an MR, leaving the JT stuck on MR poll. |
| **Decision** | Classify normalizes candidates strictly from `query_tpa.artifacts.affected_repos`. Policy split (AO vs Renovate vs fail-closed) still runs per candidate. `blast_radius_mode` is informational only. Multi-app demos require TPA to return multiple matches (SBOM coverage), not a classify-side invention. |
| **Consequences** | Single-app TPA results → single for-each iteration (correct). Empty TPA list fails classify loudly. EDA default `blast_radius_mode` renamed to `tpa_affected_repos`. Local GitLab SCM mirror + AAP project update needed before the next smoke. |

## ADR-024 — OpenCode idle wait uses `GET /session/status`

| Field | Content |
|-------|---------|
| **Date** | 2026-10-16 |
| **Title** | Poll documented session status map; do not use `/session/:id` fields |
| **Context** | Impact/Verifier JTs waited on `GET /session/{id}` for `status` / `time.completed`, which the OpenCode 1.19 API never sets (`/session/:id/status` is SPA HTML). Agents finished in ~15–30s but AAP burned ~10 min (60×10s) of false retries. |
| **Decision** | Wait via `GET /session/status` ([docs](https://opencode.ai/docs/server/)): map of `{sessionID: {type: idle\|busy\|retry}}`. Idle sessions are omitted — treat missing id as idle. Shared task `opencode-wait-idle.yml`; settle 2s after `prompt_async` to avoid false idle. Keep GitLab MR poll as Impact completion proof. |
| **Consequences** | Wall time drops from ~10 min tax to agent runtime + settle. Stuck `{type:busy}` sessions (if any) still block until timeout — use `POST /session/:id/abort` operationally. |

## ADR-025 — Drop legacy GitLab MR resume Verifier

| Field | Content |
|-------|---------|
| **Date** | 2026-10-16 |
| **Title** | AO in-loop Verifier only; remove EDA MR-open → Resume |
| **Context** | With multi-app AO canvas, Impact already launches in-loop Verifier. EDA still fired `SDLC Resume Orchestrator` on `update-artifact-*` MR open, starting a second `mr_verifier` session that raced the in-loop agent (4M+ token bash sed/grep loops). |
| **Decision** | (1) Remove GitLab MR-open rule from `sdlc-remediation.yml`. (2) Remove AO `resume_trigger` + `mr_verifier_legacy` nodes. (3) Keep `sdlc-remediation-legacy.yml` for `orchestrator.enabled=false` only. (4) Approval branching uses `auto_approve` / `needs_approval` (not bare `auto` — Ansible/AO reserved); see ADR-026 for condition vs switch. Verifier JT defaults to GitLab MR-open check (`verifier_use_opencode: false`) until ephemeral skill is fixed in image. |
| **Consequences** | No dual Verifier. Benefits/low-risk apps use `approval: auto_approve`; wire-transfer uses `needs_approval`. Full ephemeral verify needs skill + image bump. |

## ADR-026 — Approval policy as condition, not switch

| Field | Content |
|-------|---------|
| **Date** | 2026-10-16 |
| **Title** | Binary if/else for auto vs human merge after Verifier |
| **Context** | AO `switch` with `default_port: auto_approve` and a case also named `auto_approve` fails at runtime: `Case port 'auto_approve' conflicts with default_port` (seen on `t8s2n` v11–v16). Two-way approval does not need multi-case switch semantics. |
| **Decision** | Replace `approval_switch` with condition node `approval_auto`: `${verifier.artifacts.approval} == "auto_approve"` → true=`merge_auto`, false=`human_approval`. Keep artifact values `auto_approve` / `needs_approval` (never bare `auto`). |
| **Consequences** | Unknown/empty approval falls through to human gate (safer than auto-merge). Republish `Lightwell Remediation` after bootstrap-ao so tenants leave the broken switch behind. |

## ADR-027 — Impact `already_current` skips MR poll

| Field | Content |
|-------|---------|
| **Date** | 2026-10-16 |
| **Title** | Treat “already on fix version” as a successful Impact outcome |
| **Context** | Classify/`ao_apps` means TPA-affected + AO policy, not “still needs a pom bump.” After earlier smokes, `wire-transfer-svc` already had `com.h2database:h2:2.2.219.rhlw-00001`. Impact OpenCode correctly returned “already current / no MR,” then the playbook still polled GitLab 90× (~15 min) and failed. |
| **Decision** | (1) After OpenCode idle, detect `already_current` from agent text and/or default-branch `pom.xml` containing the fix GAV. (2) Skip `poll-gitlab-mr` when already current; `set_stats` `iteration_outcome=already_current` (else `mr_opened`). (3) AO condition `impact_already` → true=`snow_iter_already`, false=Verifier→approval→merge. |
| **Consequences** | Re-triggers on already-remediated apps finish in seconds with a SNOW note instead of hanging. Classify pre-filter remains optional. ADR-024’s “MR poll as completion proof” applies only to the `mr_opened` path. |

## ADR-028 — Multi-app AO path and Oct 16 hardening

| Field | Content |
|-------|---------|
| **Date** | 2026-10-16 |
| **Title** | Rollup: multi-app AO+SNOW+classify, then runtime hardening |
| **Context** | Across 15–16 Oct the lab path moved from Demo-A single-app to a multi-app AO canvas with ServiceNow audit, then hit runtime failures on `t8s2n` (dual Verifier, switch `default_port` conflict, OpenCode idle API misuse, Impact MR-poll hang when GAV already on `main`, classify inventing apps). Work spans this repo (`bootstrap-ao-tenant`, snow-mock) and `rhpds/lw-sdlc-opencode` (playbooks/rulebooks). |
| **Decision** | Treat ADR-022–027 as one delivery arc: (1) **15 Oct** — multi-app AO+SNOW+classify path (create → TPA → classify → for-each Impact/Verifier/approval/merge → finalize; vendored snow-mock; policy files). (2) **16 Oct** — harden merge (undraft then merge), OpenCode idle via `/session/status`, classify = TPA `affected_repos` only, drop EDA/AO legacy MR resume (no dual Verifier), approval as condition not switch, Impact `already_current` short-circuit. Proven on `t8s2n` AO **v18**. |
| **Consequences** | Demo path is coherent on the tenant when playbooks + AO are republished. **Done:** `demo-update` → `rhpds/main` and tenant Argo sync restored; OpenSpec leftovers (benefits auto-approve with real TPA hit; Renovate skip on classify) closed. Auto-approve smoke with a *new* bump still needs an app whose pom is not already on the fix GAV (or a pom rollback). Sibling playbook commits land via tenant GitLab mirror / AAP project sync until chart SCM points at published `lw-sdlc-opencode`. Verifier still on GitLab MR-open check until ephemeral OpenCode skill + `verifier_use_opencode: true`. |

## ADR-029 — OpenCode UI gate for web session visibility

| Field | Content |
|-------|---------|
| **Date** | 2026-10-16 |
| **Title** | Route the OpenCode web UI through a bootstrap gate; keep AAP on the raw Service |
| **Context** | On `t8s2n`, `GET /session` returned 26 agent sessions under `directory=/app`, but the embedded web UI showed "No projects open" / empty sidebar. OpenCode 1.19 keeps *open projects* in browser `localStorage` and does not auto-adopt the server cwd (upstream #37096 / #44216; fix still open as #55230). Deep-linking a session ID works once `/app` is seeded; a fresh browser does not. |
| **Decision** | When `sdlc.exposeUi` is true: (1) Deploy `opencode-ui-gate` (same OpenCode image, `python3` reverse proxy from `files/opencode-ui-gate/proxy.py`) that injects a bootstrap into `text/html` responses registering `/app` as an open project and redirecting bare `/` to the `/app` workspace URL. (2) Point Route `opencode-ui` at Service `opencode-ui-gate:8080`. (3) Leave Service `opencode:4096` for AAP/EDA — no HTML injection on the API path. |
| **Consequences** | Demo browsers see Impact/Verifier transcripts without DevTools. Gate can roll independently of the opencode pod (preserves emptyDir sessions). Drop the gate when upstream auto-adopts the server directory. WebSocket/SSE are tunneled; do not put AAP traffic through the gate. |

## ADR-030 — Renovate OIDC via Keycloak

| Field | Content |
|-------|---------|
| **Date** | 2026-10-15 |
| **Title** | Wire the Renovate operator web UI to Keycloak SSO for per-user visibility |
| **Context** | The Renovate operator web UI shows all tenants' RenovateJobs by default. Without authentication, students could see and trigger each other's jobs. The operator supports OIDC for the web UI and per-job `spec.access` rules for visibility control. |
| **Decision** | A sync hook Job in `bootstrap-infra/templates/renovate/oidc-setup-job.yaml` creates a `renovate-ui` OIDC client in the Keycloak `sso` realm and stores the client secret in the `renovate-operator` namespace. The operator Helm values enable `auth.oidc` with the SSO issuer URL and redirect callback. Each student's RenovateJob sets `spec.access.adminUsers` to their Keycloak email (`{user}@demo.redhat.com`). The Renovate namespace is `{username}-renovate` (not `sdlc-{guid}`) with an `edit` RoleBinding and a custom Role granting access to `renovatejobs` and `renovateprojects` CRDs. |
| **Consequences** | Students log in via SSO and only see their own RenovateJobs. The OIDC client uses a wildcard redirect URI (`/*`). The operator matches `adminUsers` against the OIDC email claim, not the username — the `@demo.redhat.com` domain comes from the Keycloak user setup in AgnosticV. If the Keycloak email domain changes, the showroom's `oc apply` and the matching must be updated. |

## ADR-031 — Showcase Nexus webhook trigger script

| Field | Content |
|-------|---------|
| **Date** | 2026-10-16 |
| **Title** | Repo-local script to fire Path 2 (AO) via EDA without Nexus upload |
| **Context** | Demo / operator smoke needs a repeatable way to start the multi-app AO canvas for both approval policies. Real Nexus webhooks are often missing (empty Lightwell Network creds) and a cached GAV cannot re-fire. Showroom `inject-remediation.sh` uploads to Nexus for Renovate (Path 1), not EDA. |
| **Decision** | Keep an AO Path 2 operator helper under [`ao-trigger-helper/`](ao-trigger-helper/): (1) **Demo entry** = `publish-remediation.sh` (Nexus upload → real webhook → EDA → AO). (2) `trigger-nexus-webhook.sh` is **testing only** (synthetic `CREATED` when Nexus→EDA is broken). (3) `reset-demo-repos.sh` re-seeds `acme-<guid>/*` from GitHub + `.lightwell/policy.json`. (4) Docs in [`ao-trigger-helper/docs/`](ao-trigger-helper/docs/). Entry: [`ao-trigger-helper/README.md`](ao-trigger-helper/README.md). |
| **Consequences** | Operators can demo AO without seeding Nexus and reset GitLab apps between runs without re-provisioning the tenant. Docs stay with the helper so Path 2 wiring / investigation are not confused with Showroom or Path 1. Auto-approve still depends on TPA SBOM coverage for the chosen GAV (override `AUTO_APPROVE_GAV` if needed). Scripts are not student Showroom content; Path 1 keeps using `inject-remediation.sh`. Upstream GitHub repos are never modified. |

## ADR-032 — Remediation MR body as the review artifact

| Field | Content |
|-------|---------|
| **Date** | 2026-10-16 |
| **Title** | Rich, two-phase MR description for agent remediations |
| **Context** | The MR opened by `impact-analyzer` carried only artifact, version, GitLab path, a free-text paragraph and the handoff JSON. A reviewer could not see which CVE was addressed, its severity, whether the application is one where dependency changes need sign-off, or whether anything had been tested. The MR is the only artifact a human actually reads in this demo, so it has to carry the decision. |
| **Decision** | `build_mr_description` renders Summary, Vulnerability Details, Automated Validation, Risk Assessment and Recommended Action; the title is `[LW] <dot> Bump <artifact> to <version> to fix <CVE>`. Filled in **two phases**, because test results do not exist at MR-creation time: `impact-analyzer` writes every validation row as `Pending`, and `mr-verifier` calls the new `gitlab_api.py mr-validation` once the verify Job has run. That command rewrites only the text between `lw:validation` / `lw:action` markers and derives Recommended Action itself (failed check → do not merge; HIGH/CRITICAL risk class → human review; otherwise safe to merge). Advisory data comes from a TPA `/api/v3/vulnerability` lookup added to `query-tpa.yml`; risk class comes from `gitlab.appSeeds[].riskClass` in the tenant chart, surfaced as `APP_RISK_METADATA`. |
| **Consequences** | A check that nobody reported stays `Pending` rather than defaulting to passed — the table is only worth having if a reviewer can trust it, and both skill docs tell the agents not to invent advisory data or results. The advisory lookup is best-effort: a tenant whose TPA has no advisory still gets the MR, with "not referenced" / "not scored" in place of fabricated values. `riskClass` lives in `.lightwell/policy.json` next to `approval`, because the EDA activation's extra_vars never reach AO-launched job templates. Changing the section layout means updating both the builder and the marker-replacement path together. |
| **Checks** | Six of eight rows are measured. Unit and integration tests come from surefire/failsafe. **Binary signature is an integrity check, not a signature**: the tenant mirror publishes jar/pom/metadata with no detached GPG signature, so the jar is verified against the checksum Nexus records (read from the REST assets API — Nexus writes no `.sha1` sibling for raw PUT uploads). Licence compares base against remediated POM, normalised so h2's `MPL 2.0 or EPL 1.0` versus `MPL 2.0` + `EPL 1.0` is not a false alarm. SBOM is generated by the CycloneDX Maven plugin in the same invocation as the tests and asserted to list the bumped coordinate. Dependency compatibility asserts the pom declares what the build resolved. **Regression scan is unimplemented**: a behavioural diff needs the suite run against the target-branch baseline, doubling build time, so it stays Pending rather than being faked. |

## ADR-033 — Async CI/CD via AO Approval PATCH

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Park post-merge build/deploy on Approval gates; EDA decides via Approvals API |
| **Context** | Operators need one AO run from Nexus through deploy Healthy. Product **Wait** is duration-only (no external resume). Re-using `eda_trigger` / Start Orchestrator for PipelineRun or Argo would spawn a second remediation (forbidden by ADR-025). Live spike on `cng2l`: `POST …/activities/{id}/signal` returns Temporal 500; `PATCH /api/v1/approvals/{id}` with `{"status":"approved"}` advances the parked node. |
| **Decision** | (1) After merge, canvas parks on Approval nodes `await_build` then `await_deploy` (`decision_window` 1800s, `fallback_decision: reject`, `continue_on_failure: true`). Prompts embed `gitlab_path` + `guid`. (2) EDA rules for `pipelinerun_terminal` and `argo_app_health` run JT `SDLC Signal AO CI/CD Gate` only — never Start. (3) JT authenticates with the EDA bridge SA (`client_credentials`) and PATCHes the matching pending approval (`approval_node_id` + path/guid). (4) Bootstrap assigns the SA **project-user** so it has `approval:decide:project`. (5) Smoke helper `ao-trigger-helper/trigger-cicd-signal.sh`; tenant Job stamps `lightwell.eda-webhook` on Acme Applications. Full Argo Notifications controller→EDA service wiring remains optional until cluster CM ownership is settled. Parent/child SNOW (create children after classify; comments on children) ships in the same delivery arc. |
| **Consequences** | Operator sees Waiting on named CI/CD gates; one execution through deploy. Timeout → reject → child `build_failed` / `deploy_failed` with manual-verify note. Requires sdlc SCM push + AAP sync + AO republish. Progressing-only Argo events must not approve deploy. |

## ADR-034 — Student merges needs_approval MRs in GitLab

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | AO merges only auto_approve; needs_approval merges happen in GitLab |
| **Context** | Parking on AO “Approve remediation MR” taught the wrong demo story: the human review artifact is the GitLab MR. AO should not be the merge button for high-risk apps. ADR-025 already forbids MR-**open** → Resume (dual Verifier). We still need a lifecycle signal when the student **merges** so the same AO run can await build/deploy. |
| **Decision** | (1) `auto_approve` → JT Merge MR → `await_build` → `await_deploy`. (2) `needs_approval` → Approval gate `await_gitlab_merge` (prompt: merge in GitLab; AO will not merge) → on EDA signal → `await_build` → `await_deploy`. (3) Remove `human_approval` + `merge_approved`. (4) EDA rule: GitLab `object_kind=merge_request` + `object_attributes.action=merge` → Signal `await_gitlab_merge` (never Start; never act on MR open). (5) MR webhooks to EDA only on `needs_approval` AO apps. |
| **Consequences** | Module 3 review happens in GitLab. Merge starts PaC (`build-push-to-main`) via push webhook; AO tracks CI/CD via existing Approval gates. Republish AO + sync rulebook/playbook + ensure GitLab MR hook. Soft-skip Signal JT if no pending `await_gitlab_merge` (benign races). |
| **Superseded by** | [ADR-035](#adr-035--webhook-driven-ao-no-approval-nodes) (all merges in GitLab; no AO Approvals). |

## ADR-035 — Webhook-driven AO (no Approval nodes)

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Remove AO Approvals; GitLab merge + EDA→AO lifecycle webhooks |
| **Context** | Approval gates (`await_gitlab_merge` / `await_build` / `await_deploy`) and AO merge for `auto_approve` made the UX look like AO is the human gate. Product Wait cannot resume on events; Approval+PATCH was a workaround (ADR-033). Operators want a simple story: student merges in GitLab → webhook → pipelines continue; AO listens via `eda_trigger` webhooks. |
| **Decision** | (1) **No** `type: approval` nodes and **no** AO Merge JT on the canvas. (2) Start path: Nexus → SNOW → TPA → classify → for-each (Impact → Verifier → SNOW `awaiting_merge`) → parent note; execution completes. (3) Students merge **only** in GitLab (policy labels remain informational). (4) Additional AO `eda_trigger` paths — `merged` / `build` / `deploy` — each start a short execution that books SNOW (resolve child by `gitlab_path`). (5) EDA rules POST those paths via JT `SDLC AO Lifecycle Webhook` (never Start remediation; never MR-open). (6) MR webhooks on **all** AO-owned apps. |
| **Consequences** | One Nexus start run no longer spans deploy; lifecycle is a series of webhook-driven AO executions (honest for AO’s trigger model). Supersedes Approval parking in ADR-033/034. Requires republish AO + push `lw-sdlc-opencode` rulebook/playbooks + AAP/EDA sync. Old parked Approval executions on tenants should be cancelled. |
| **Amended by** | [ADR-041](#adr-041--ao-merges-auto_approve-after-verifier) — restores AO Merge JT for `auto_approve` only; Approval-node removal stands. |
| **Superseded in part by** | [ADR-037](#adr-037--single-ao-eda_trigger--switch-on-triggertype) (path model) → [ADR-038](#adr-038--four-ao-workflows-one-eda_trigger-each). |

## ADR-036 — CI/CD → EDA bridge (PipelineRun + Argo producers)

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Per-tenant watcher POSTs build/deploy events to EDA |
| **Context** | ADR-035 added AO `build`/`deploy` eda_triggers and EDA rules for `pipelinerun_terminal` / `argo_app_health`, but only GitLab MR-merged was wired as a producer. PaC push webhooks go to the PaC controller (not EDA). OpenShift GitOps on this cluster has the Notifications CRD but no notifications controller pod; owning cluster-wide `argocd-notifications-cm` is multi-tenant fraught (ADR-033 deferred). |
| **Decision** | Deploy `cicd-eda-bridge` per tenant (`bootstrap-tenant/templates/cicd-eda-bridge/`): a small Python poller (SA in `lightwell-tenant-{guid}`) that (1) lists PipelineRuns in `build-{guid}` with PaC `push` event-type, and on terminal Succeeded/Failed POSTs `pipelinerun_terminal` with `gitlab_path` from PaC labels; (2) watches Application `acme-apps-{guid}`, and on Synced+Healthy or Degraded/Missing POSTs `argo_app_health` for each AO-owned `gitlab.appSeeds` path. Idempotency via annotations `lightwell.io/eda-build-signaled` / `lightwell.io/eda-deploy-signaled` (**revision-keyed** for deploy — see ADR-045). Startup primes existing terminal objects without POSTing. Keep `trigger-cicd-signal.sh` as a manual fallback. |
| **Consequences** | Build/deploy AO lifecycle runs fire without changing Acme `.tekton/` pipelines or enabling cluster Notifications. Deploy fan-out may comment SNOW for every AO app when the shared Acme Application goes Healthy (acceptable for demo; tighten with per-app Argo apps later). Bridge must stay Running; hibernation delays signals until the next poll after wake. The companion `argo-notifications-eda-{guid}` Sync hook annotates the Applications; it runs in `lightwell-tenant-{guid}` because that is where its `lightwell-tenant-jobs` SA lives, while its Role/RoleBinding stay in `openshift-gitops` where the Applications are. Templating that Job into `openshift-gitops` instead broke every tenant order on 19 Oct — see the Handoff gotcha. |

## ADR-037 — Single AO eda_trigger + switch on trigger.type

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Collapse four AO webhook paths into one; route with switch |
| **Context** | ADR-035 used four `eda_trigger` paths (`start` / `merged` / `build` / `deploy`). Feedback: prefer a single trigger and branch on payload. AO switch uses ordered `cases[{port,label,condition}]` + `default_port` (not value-match); ADR-026’s conflict was case port == `default_port`. A single path does **not** make one continuous execution — each EDA POST still starts a new run. |
| **Decision** | (1) One `eda_trigger` on `lightwell-remediation-{guid}` (shorter than the old `*-start-*` path). (2) Switch `route` cases on `${trigger.type}` → `start` / `merged` / `build` / `deploy`; `default_port: unmatched` (no downstream). (3) Chart helpers alias merged/build/deploy/resume paths to that single path unless overridden. (4) EDA lifecycle rules set `ao_lifecycle_webhook_path` to `ao_start_webhook_path`. (5) Keep separate Start vs Lifecycle JTs so lifecycle never re-enters Nexus remediation (ADR-025). (6) When republishing over a multi-trigger canvas, `POST …/unpublish` then publish — if AO still returns `WEBHOOK_TRIGGER_PATH_CONFLICT` on the old path, publish with the new `lightwell-remediation-{guid}` path (seen on `cng2l` v8→v10). |
| **Consequences** | Simpler AO surface and EDA→AO wiring; still N short executions for merge/build/deploy. Republish AO + sync `lw-sdlc-opencode` rulebook/playbook + refresh EDA activation extra vars (all path keys → single path). |
| **Superseded by** | [ADR-038](#adr-038--four-ao-workflows-one-eda_trigger-each) |

## ADR-038 — Four AO workflows (one eda_trigger each)

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Split remediation into Start / Merged / Build / Deploy workflows |
| **Context** | ADR-037 put start + lifecycle on one canvas behind a switch. That hid the apps `for_each` loop next to short lifecycle branches and made demos hard to follow. Product still cannot resume a run on external events, so merge/build/deploy remain separate executions either way. |
| **Decision** | (1) Four published workflows per tenant: `Lightwell Remediation — Start` (Nexus → SNOW → TPA → classify → **apps_loop** Impact/Verifier), `— Merged`, `— Build`, `— Deploy`. (2) One `eda_trigger` + guid-scoped path each (`…-start/merged/build/deploy-{guid}`). (3) Bootstrap retires legacy monolith `Lightwell Remediation` (unpublish + disable). (4) EDA Start JT → start path; Lifecycle JT → merged/build/deploy paths. |
| **Consequences** | Start canvas is only the multi-app loop; lifecycle canvases stay short. Students see four workflows in the project. Republish AO + refresh EDA extra vars + sync rulebook. **OpenCode bake:** `ao-bootstrap` exports `OPENCODE_BASE_URL` / username / password (from `opencode-server` secret or chart default); `_trigger_common` writes them into Start node `extra_vars` so Impact does not 401 when EDA omits the password (same class of bug as empty `snow_url`). |
| **Superseded in part by** | [ADR-039](#adr-039--mergedbuild-one-canvas-poll-pac) (Build canvas folded into Merged). |

## ADR-039 — Merged+Build one canvas (poll PaC)

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Fold Build into Merged; poll PaC commit status instead of PipelineRun webhook |
| **Context** | ADR-038 used separate Merged / Build AO executions. AO cannot resume on Tekton events; `cicd-eda-bridge` POSTed `pipelinerun_terminal` to start Build. Demos want one story from student merge through CI. AAP JTs already poll (OpenCode idle / GitLab MR); PaC already mirrors PipelineRun onto GitLab commit statuses. |
| **Decision** | (1) **Merged** workflow: SNOW `merged` → JT `SDLC Poll Build Status` (GitLab commit statuses for `build-push-to-main` on `merge_commit_sha`) → condition → SNOW `build_succeeded` / `build_failed`. (2) On `build_failed`, SNOW lifecycle sets `fail_on_bad_outcome` so the JT fails after commenting — the AO run ends **Failed** (no `continue_on_failure`). (3) Retire AO workflow `Lightwell Remediation — Build` (unpublish + disable). (4) EDA drops PipelineRun→AO rules; chart `aoBuildWebhookPath` aliases to merged. (5) Bridge stops POSTing `pipelinerun_terminal` by default (`POST_BUILD_EVENTS=false`); still watches Argo for Deploy. (6) Bake `GITLAB_URL` / `GITLAB_TOKEN` into Merged node vars. |
| **Consequences** | Three AO workflows (Start / Merged / Deploy). Merged runs longer (poll up to ~15 min). Failed PaC builds fail the Merged execution (SNOW note still written). Deploy unchanged. Requires `lw-sdlc-opencode` playbook + rulebook sync + AO republish + bridge rollout. |

## ADR-040 — Start prep as one AAP JT (Prepare Remediation)

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Collapse Start canvas prep (SNOW→TPA→classify→children) into one JT |
| **Context** | ADR-038 Start had five AAP nodes before `apps_loop` (Create SNOW, Query TPA, Classify, SNOW Comment, Create Children). That made the canvas noisy and forced AO to thread `parent_incident` / `affected_repos` / `ao_apps` across node artifacts. Facts already persist across plays in one Controller job via `set_fact`. |
| **Decision** | (1) New playbook `prepare-remediation.yml` (`import_playbook` of create → TPA → classify → comment → children). (2) JT `SDLC Prepare Remediation`. (3) Start canvas: `eda_trigger` → **prepare** → `apps_loop` (Impact → Verifier → iteration SNOW) → parent awaiting-merge note. (4) Final `set_stats` from create-children still export `ao_apps` (with `child_incident`) + `parent_incident` + `package_info` for the loop. |
| **Consequences** | Start shows one prep node before the multi-app loop. Lab: JT inject + Start **v4** on `cng2l`. Push `lw-sdlc-opencode` for SCM durability (`scm_update_on_launch` stays false until then). |

## ADR-041 — AO merges auto_approve after Verifier

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Restore AO merge for `auto_approve`; keep `needs_approval` open in GitLab |
| **Context** | ADR-035 removed AO Approval gates *and* the Merge JT, so both policy types waited for a student merge — Module 3’s low-risk vs human-gate contrast went flat (HANDOFF 00). |
| **Decision** | After Verifier pass on Start: condition `${loop.item.approval} == "auto_approve"` → JT `SDLC Merge GitLab MR` (pauses `merge_delay_seconds`, default **120**) → SNOW `merged`; else → SNOW `awaiting_merge` (MR stays open). No Approval nodes. Merged/Deploy webhooks unchanged (student or AO merge both fire GitLab `action=merge`). |
| **Consequences** | Benefits/low-risk auto-merges in AO after a short demo window so the open MR is visible; wire-transfer stays for GitLab review. Bake `GITLAB_URL`/`GITLAB_TOKEN`/`merge_delay_seconds` into the Merge node. Republish Start + inject `merge-gitlab-mr.yml`. |

## ADR-042 — Meaningful SNOW comments with MR / pipeline URLs

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | SNOW iteration/lifecycle comments carry human headlines + clickable URLs |
| **Context** | Demo comments were sparse bullets (`outcome`, `MR: !N`, `guid`). Impact already exported `merge_request_url`; PaC commit statuses expose `target_url` — neither reached the SNOW body. |
| **Decision** | (1) `snow-iteration-comment` / `snow-lifecycle-event` use outcome headlines and append MR URL (artifact or `{gitlab_url}/{path}/-/merge_requests/{iid}`) and build/pipeline URL. (2) `poll-build-status` exports `build_url` from GitLab status `target_url`. (3) Merge JT exports `merge_request_url`. (4) AO Start/Merged bake `gitlab_url` + pass `merge_request_url` / `build_url` into comment JTs. |
| **Consequences** | Child INC comments link straight to GitLab MR and Tekton/PaC UI. Lab: reinject playbooks + republish Start/Merged; push `lw-sdlc-opencode` for SCM durability. |

## ADR-043 — OpenCode session deep links + summary in AAP/SNOW

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | After Impact idle, export UI deep link + short agent summary |
| **Context** | AO/AAP only showed `opencode_session_id`. Full reasoning lives in OpenCode UI; operators had to hunt sessions. `GET /session/{id}/message` returns the transcript while the pod’s emptyDir still holds it (ADR-029). |
| **Decision** | (1) Bake `OPENCODE_UI_URL` (`https://opencode-ui-sdlc-{guid}.{domain}`) into Start nodes. (2) Task `opencode-session-summary.yml` after idle: fetch session + messages, summarize last assistant text (`files/opencode_session_summary.py`), log to AAP stdout, export `opencode_session_ui_url` (`…/global/session/{id}`), title, summary. (3) Iteration SNOW comments include OpenCode link + truncated summary; lifecycle keeps pipeline URL. |
| **Consequences** | Demo path: click OpenCode from the child INC; AAP Impact job Output shows the same summary. Transcripts still die on OpenCode pod restart. |

## ADR-044 — snow-mock comment Markdown + autolink

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Render journal comments with a safe Markdown subset in the mock UI |
| **Context** | ADR-042/043 put URLs and agent summaries into comments, but the SPA escaped everything as plain `pre-wrap` text. |
| **Decision** | Client-side escape-first renderer: headings, lists, `hr`, bold/italic/code, `[label](https://…)`, bare `http(s)` autolinks (`target=_blank`). No raw HTML. AO comment playbooks emit that Markdown. |
| **Consequences** | Activity feed is readable in demos; XSS surface stays closed. Duplicate “Work notes list” panel removed — comments appear only under Activities. Roll `snow-mock-static` ConfigMap on existing tenants. |

## ADR-045 — Deploy bridge signal keyed by Argo revision

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | `eda-deploy-signaled` includes git revision so each promote can fire Deploy |
| **Context** | After flyway auto_approve, PaC promoted and Argo reached Synced/Healthy, but AO Deploy never started. Annotation was sticky `Synced/Healthy` (set at prime or first success); later returns to the same status were no-ops. |
| **Decision** | Key `lightwell.io/eda-deploy-signaled` as `{sync}/{health}@{revision}` (`status.sync.revision`, else operation/history/reconciledAt). Also keep a process-local set (Argo self-heal can strip CR annotations). Payload includes `revision`. Legacy annotations without `@` are not re-primed — first scan POSTs once (catch-up). |
| **Consequences** | Each `acme-deployment` bump that reconciles Healthy fires `argo_app_health` again. Restart primes when annotation absent; in-memory set stops re-storm if the annotation is wiped. Roll `cicd-eda-bridge` ConfigMap + restart. |

## ADR-046 — Deploy SNOW comments link Argo / Route / console

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Deploy lifecycle + finalize comments include operational deep links |
| **Context** | Deploy SNOW notes said Healthy but gave operators nowhere to click. |
| **Decision** | Bake `ARGO_CD_URL`, `OPENSHIFT_CONSOLE_URL`, `APPS_NAMESPACE`, `APPS_DOMAIN` into AO Deploy nodes. Shared task builds (1) Argo Application URL, (2) `https://{app}-{guid}.{domain}` Route, (3) console `/k8s/cluster/projects/{ns}`. Child `deployed`/`deploy_failed` comments include Argo (+ Route/console when Healthy). Parent deep-link dump removed — see ADR-047. |
| **Consequences** | Demo ITSM trail opens Argo, the app URL, and the OpenShift project from the **child**. Republish Deploy + reinject playbooks. |

## ADR-047 — Parent INC holds top-level status only

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Parent SNOW comments are workflow finish rollups with child links |
| **Context** | Parent tickets accumulated the same MR/build/deploy/agent detail as children, making the parent unreadably long. |
| **Decision** | (1) JT `SDLC SNOW Parent Status` + shared task posts a short headline/plain body + **[open child]** links. (2) Start canvas ends with that JT after `apps_loop` complete. (3) Lifecycle (`merged`/`build_*`/`deploy*`) posts the same brief parent rollup after the child comment. (4) Finalize only PATCHes parent to Resolved — no detail comment. (5) Create-children posts one “Child tickets opened” status with all new child links. |
| **Consequences** | Parent thread = event milestones; child thread = operator detail. Lab: inject playbooks, create JT, republish Start/Merged/Deploy. Push `lw-sdlc-opencode` for SCM durability. |

## ADR-048 — Deploy finalize reads parent from lifecycle artifacts

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Deploy finalize uses `lc_deployed.artifacts.parent_incident`, not the EDA trigger |
| **Context** | Bridge/EDA `argo_app_health` payloads carry `gitlab_path` but not SNOW INC numbers. Lifecycle looked up the child and exported `parent_incident`, yet Deploy finalize was wired to `${trigger.parent_incident}` (always empty) → AO `completed_with_errors` after a successful Deploy signal. |
| **Decision** | (1) Finalize node vars use `${lc_deployed.artifacts.parent_incident}`. (2) Lifecycle/finalize `set_stats` never export `""` (AAP drops empty strings so AO cannot read the property). (3) Finalize playbook can re-resolve parent via `cmdb_ci`/`gitlab_path` when the var is missing. |
| **Consequences** | Deploy ends Resolved on the parent after Healthy. Lab: Deploy **v5** + playbook inject on `cng2l`. Push `lw-sdlc-opencode` for SCM durability. |

## ADR-049 — Deploy signals only the promoted app; finalize soft-skips orphans

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Narrow bridge Deploy fan-out; never fail finalize without a parent INC |
| **Context** | Shared Argo Application `acme-apps-{guid}` goes Synced/Healthy on any `acme-deployment` promote. Bridge POSTed `argo_app_health` for **every** AO-owned path (benefits + wire). Wire had no child INC → lifecycle `parent=unknown` → finalize assert fail → AO Deploy `completed_with_errors` on every auto_approve run even when benefits finalized correctly. |
| **Decision** | (1) Bridge reads the promote commit title via GitLab (`promote <app> to <sha>`) and POSTs Deploy only for matching `AO_APP_PATHS`; fall back to full fan-out if token/parse unavailable. (2) `snow-finalize.yml` soft-skips (success + `finalize_skipped=true`) when parent cannot be resolved after `cmdb_ci` lookup — never fail the JT for orphan paths. |
| **Consequences** | One Deploy execution per real promote in the common case; orphan fan-out (if any) no longer reds the AO canvas. Requires bridge ConfigMap + env (GITLAB_URL/TOKEN) + playbook inject; push `lw-sdlc-opencode` for finalize durability. |

## ADR-050 — Gate `auto_approve` on the pull-request check, inside the merge

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | `merge-gitlab-mr.yml` waits for `build-pull-request` before merging; fixed pause dropped |
| **Context** | Measured on tenant `8djv7`: AO merged the `auto_approve` MR 33 s after it opened, while `build-pull-request` — the pipeline that writes the Automated Validation table — did not start until 43 s **after** the merge. The merged MR carried all seven rows `⏳ Pending`, `updated_at` equal to the merge time, and no verifier note; SNOW still said "auto-merged after the verifier passed". `verifier_ok` only asserts the Verifier *job template* returned successful, and the OpenCode JTs report success the moment they launch the async agent, so the gate could not fail. The h2 → `wire-transfer-svc` run cleared the table logic itself (6/7 ✅ Passed, 🔴 HIGH, correctly left unmerged), so this was only ever a race on the auto path. ADR-041 added `merge_delay_seconds=120` for demo pacing, which incidentally usually hid the symptom; an earlier revision of this ADR recorded the gate as *not adopted* on those grounds. A fixed sleep cannot tell a slow pipeline from a failed one, so a **failed** build still auto-merged. Reversed by Natale. |
| **Decision** | Poll inside `merge-gitlab-mr.yml`, not as a separate AO node (Shaaf's call, and the better one): the canvas keeps a single `Merge GitLab MR (auto_approve)` node, check and merge are **atomic** with no window between them where the MR could change, and the Start canvas stays as flat as ADR-040 intended. The playbook reuses the MR it already fetches, polls the `build-pull-request` commit status on `_mr.json.sha`, and asserts green before merging. Vars: `wait_for_status_context` (`""` disables), `wait_for_status_retries` 60, `wait_for_status_delay` 10 — a 10-minute budget, because a cold cluster pulls Tekton images first (76 s measured from MR open to pipeline start) and a tight timeout would fail a healthy run mid-demo. `merge_delay_seconds` is removed: waiting for the real check already leaves the MR open ~110 s, which is the window the pause existed for, and keeping both pushed the merge out to ~4 minutes. |
| **Consequences** | The auto path can now fail, and the validation table is guaranteed populated before the merge, because the pipeline being waited on is the one that writes it. A non-green check fails the JT with "the MR is left open for human review" — fail-closed, but with no SNOW comment explaining it. Accepted deliberately: the lab only demonstrates the happy path. A "merge withheld" SNOW comment is the upgrade if that path ever needs showing. Requires `lw-sdlc-opencode` [PR #7](https://github.com/rhpds/lw-sdlc-opencode/pull/7) merged **before** an AO republish, or the merge JT runs the old playbook and merges unvalidated as now. |
| **Amends** | [ADR-041](#adr-041--ao-merges-auto_approve-after-verifier) — the merge is gated, and its `merge_delay_seconds` pacing clause is superseded. |

## ADR-051 — Script ConfigMap edits do not reach an existing tenant (accepted)

| Field | Content |
|-------|---------|
| **Date** | 2026-10-19 |
| **Title** | Accept `ignoreDifferences` on ConfigMap `/data`; document the workaround |
| **Context** | The tenant Argo Application carries `ignoreDifferences: [{jsonPointers: ["/data"], kind: ConfigMap}]`, listed twice. The rule is in neither this repo nor agnosticv — the RHDP side that creates the Application sets it. Every file-backed script ConfigMap is therefore frozen at **creation-time** content for the life of that tenant, while Argo reports `Synced`. Found when Shaaf's ADR-049 promote-scoping appeared not to work on `8djv7`: his code was correct, but the live `bridge.py` was still 401 lines against 493 in the repo, so Deploy kept fanning out and `wire-transfer-svc` — never merged, never built — was marked deployed three times. |
| **Decision** | **Do not engineer around it.** Scope is narrow: every attendee is handed a newly ordered tenant, whose ConfigMaps are *created* from current `main` — creation is not a diff, so `ignoreDifferences` does not apply and a fresh order is always correct. The only people affected are lab developers reusing one tenant across chart changes. For them the workaround is two commands: `oc create configmap <name> -n <ns> --from-file=<key>=<path> --dry-run=client -o yaml \| oc apply -f -` then `oc rollout restart deploy/<name> -n <ns>`. A plain Argo sync will not do it, with or without a hard refresh. |
| **Consequences** | No change to seven templates and no ConfigMap rename on every script edit. The cost is that the failure stays silent — Argo says `Synced` while the tenant runs old code — so the gotcha has to be *known*, which is why it is also in Handoff. Revisit only if long-lived shared tenants become normal. The real repair is for the Application template to stop ignoring `/data`; raise it with whoever owns that template, since the duplicated rule looks more like an accident than a decision. |
| **Rejected** | Content-hash ConfigMap names (`cicd-eda-bridge-<sha8>`), which would make edits land by creating a new object. Correct, but it buys nothing for attendees and costs noise on every edit. |

## ADR-052 — SNOW CVE titles ignore extra_var `unknown`

| Field | Content |
|-------|---------|
| **Date** | 2026-10-20 |
| **Title** | SNOW parent/child titles prefer TPA-resolved CVE over AAP extra_var `cve_id` |
| **Context** | On `cng2l`, Prepare resolved `package_info.cve_id=CVE-2022-42889` (and h2 `CVE-2023-48795`) but PATCHed parent + POSTed children with `[unknown]`. Job extra_vars carried `cve_id: unknown` from the Nexus component event via Start → AO. Ansible extra_vars outrank `set_fact`, so query-tpa's `Promote resolved CVE to top-level facts` never stuck; `cve_id \| default(package_info.cve_id)` never fell through because `"unknown"` is defined and non-empty. |
| **Decision** | For SNOW titles and Prepare `set_stats` export, pick the first value matching `^CVE-[0-9]` from `[package_info.cve_id, resolved_cve_id, cve_id]`, else placeholder `CVE-` (never the literal `unknown`). Normalize the same way in `start-orchestrator.yml` and `snow-create-incident.yml` so the pre-TPA parent title is `[CVE-]` not `[unknown]`. Do **not** try to overwrite the extra_var named `cve_id` — read around it. |
| **Consequences** | Demo SNOW cards show real CVEs after Query TPA. Requires playbook changes in `lw-sdlc-opencode` (injected on `cng2l` for the verify run; must be pushed/PRd for SCM durability). CVSS blank gap from Handoff 000000 is unchanged. |

## ADR-053 — Tenant users get Controller org Auditor for job logs

| Field | Content |
|-------|---------|
| **Date** | 2026-10-20 |
| **Title** | Grant Controller organization Auditor (not only gateway Member) so students can open AAP job stdout from AO |
| **Context** | AO `aap_job_template` nodes deep-link into AAP (`/execution/jobs/playbook/{id}/output`). Students log into AAP as `user-{guid}` / `common_password`. `create-aap-tenant` only assigned gateway **Organization Member** (`shared.member_organization` + view org/team). On `cng2l`, that user got `jobs` count 0 and **403** on `/jobs/785` and stdout, while admin could read the same job. Gateway **Organization Audit** / **Auditor** / **Viewer** role_definitions do **not** unlock Controller job read (Audit was assigned and stdout stayed 403). Controller org object role **Auditor** (“Can view all aspects of the organization”) does: after `POST /api/controller/v2/roles/{auditor}/users/`, the same user got 200 on job list, detail, and stdout. **Execute** would also work but lets students launch every JT in the org — unnecessary for the lab. |
| **Decision** | Keep gateway Member (org visible in UI). Additionally attach the Controller org **Auditor** object role in `create-aap-tenant`. Do not use Organization Execute or Admin for students. |
| **Consequences** | New tenants can open AO → AAP log links after login. Existing tenants need a one-shot Auditor attach (or re-run the Job). Students can read credentials/projects/inventories in their org (Auditor scope) — accepted for a shared lab org that already holds the SDLC secrets the platform uses. |

---

## ADR-054 — Override the TPA chart's 8Gi request defaults to fit ten tenants

| Field | Content |
|-------|---------|
| **Date** | 2026-10-20 |
| **Title** | Set `modules.server` / `modules.importer` resources explicitly instead of inheriting the upstream chart's `cpu 1 / memory 8Gi` |
| **Context** | A tenant ordered on `cluster-sgdql` never started: the showroom pod sat `Pending` with `0/6 nodes are available: 3 Insufficient memory, 3 node(s) had untolerated taint(s)` (3 masters correctly skipped, all 3 workers full). Measured on `cluster-8tskw`, which has the identical 3×~58.7Gi worker shape: each tenant **requested 20.6Gi and 3.6 CPU**, of which TPA alone was **16.5Gi and 2 CPU** — the upstream `redhat-trusted-profile-analyzer` chart defaults both `modules.server` and `modules.importer` to `requests: {cpu: 1, memory: 8Gi}`, and our `valuesObject` never overrode them. Actual usage at rest across all three tenants: importer **8Mi** every time, server **171–267Mi**. The importer is idle *by design* — every entry under `modules.createImporters` is `disabled: true`, data arrives via the dataset-upload Jobs. So ~16Gi was reserved per tenant to run ~184Mi. With three tenants the workers sat at 107Gi/176Gi and 27/46.5 CPU; ten tenants would have needed ~206Gi and ~52 CPU, breaking **both** limits. |
| **Decision** | **James Falkner's `0c21217`** sets them explicitly in `bootstrap-tenant`: server `requests 100m/512Mi, limits memory 2Gi`; importer `requests 50m/128Mi, limits memory 1Gi`, plus `workingDirectory.size` 32Gi → **2Gi**, which also reclaims per-tenant PVC storage. Natale reached the same diagnosis independently and the competing change was dropped in favour of this one, which is stricter and covers the working directory as well. Setting explicit limits supersedes the `tpa-limits` LimitRange default of 8Gi, so the burst ceiling is now 2Gi for the server — ~7.5× the highest observed resident size. The `tpa-quota` ResourceQuota (32Gi) was never the binding constraint. |
| **Consequences** | Per tenant drops to roughly 5Gi / 1.5 CPU, so ten tenants fit on a 3-worker cluster with headroom. `27ffde7` additionally removes Quay, freeing a further ~15Gi cluster-wide. Measurements were taken at rest, so if heavy SBOM ingestion is ever added, re-check the server before assuming the 2Gi limit holds — an explicit limit means the pod is now OOM-killable where previously it could reach 8Gi. Existing tenants keep the old reservation until their TPA Application re-syncs. `tpa.chartVersion` is `"*"`, so an upstream bump can still change these defaults without warning. |

---

## ADR-055 — GitLab blocks the merge until the PaC pipeline succeeds

| Field | Content |
|-------|---------|
| **Date** | 2026-10-21 |
| **Title** | Set `only_allow_merge_if_pipeline_succeeds` on the Acme app repos, not on `acme-deployment` |
| **Context** | Two problems with one answer. (1) Adding the `regression` check doubles `build-pull-request`, measured at **43s mean over 5 real runs**, so the validation table would appear at ~86s instead of ~43s; James asked whether a student could merge before the results land. (2) **ADR-050**'s auto-merge gate is enforced by a poller inside the AO workflow — correct today, but a refactor that drops the poll silently restores the fail-open. GitLab Ultimate's External Status Checks would be the textbook fix, but this instance is **17.4.1 CE** (`"enterprise": false`), so they are unavailable. What *is* available: Pipelines-as-Code registers its PipelineRun as a GitLab pipeline of `source: external` bound to the MR head commit (verified: pipeline 156 → `Pipelines as Code CI / build-pull-request`), which means the stock CE setting `only_allow_merge_if_pipeline_succeeds` can gate on it even though there is no `.gitlab-ci.yml`. |
| **Decision** | Enable it in `gitlab/job-create.yaml` via a sixth `seed_app` argument defaulting to `true`, and pass `false` for `acme-deployment`. An explicit argument rather than keying off the existing `VISIBILITY` parameter, which would couple two unrelated concerns. `acme-deployment` is excluded because nothing runs a pipeline there, and a repo that can never satisfy the gate can never be merged into. |
| **Consequences** | Verified end to end on `acme-8djv7/benefits-mgmt-app`: MR opened at 22:38:35 with **no pipeline yet** and GitLab already reported `detailed_merge_status=ci_must_pass` — so the window between the agent opening the MR and PaC registering a run **fails safe**, which was the main risk. It flipped to `mergeable` at 22:40:38 when the run went green, and the AO auto-merge succeeded 9s later at 22:40:47 with no `405` and every downstream AAP job successful. The ADR-050 fail-open is now structurally impossible rather than poller-dependent. Note `merge_status` stays `can_be_merged` throughout — that legacy field only reports conflicts; `detailed_merge_status` is the one to read. Existing tenants need the setting applied to their three app repos, or a re-run of `create-gitlab-tenant`. |

---

## ADR-056 — Measure the regression scan, and make a green table the merge gate

| Field | Content |
|-------|---------|
| **Date** | 2026-10-21 |
| **Title** | Add `baseline-tests` to `build-pull-request`, and fail `report-validation` unless every row is `passed` |
| **Context** | ADR-055 gates the merge on the *pipeline*, which only proves the table was written — MRs !7 and !8 merged with `Regression scan` and `License compliance` still `Pending`. The ask is stronger: nothing merges until every row is green. That is only safe once every row *can* be green, so two rows had to be fixed first. **Licence** was Pending only for `benefits-mgmt-app`: `publish-remediation.sh` copied `<licenses>` from the upstream POM and commons-text declares none (it inherits Apache-2.0 via `commons-parent` → `org.apache:apache`), so a licence-less artifact was published and the check then had nothing to find. h2 declares its licences inline, which is why the bug looked application-specific. **Regression** was never implemented; `module-03` recorded the reason as "roughly doubling build time, and that call has not been made yet". Measured here: `build-pull-request` averages 43s over 5 runs, so the cost is ~86s. |
| **Decision** | Publish the inherited licence (`publish-remediation.sh` walks `<parent>`) and resolve it the same way in the check. Add a `baseline-tests` task that re-runs the suite against the target branch's `pom.xml` and compares **per-test outcomes**, so a test already failing before the bump is not blamed on it. Then `report-validation` exits non-zero unless every row is `passed`. Deliberately strict: `warning` and `pending` block as well as `failed`, because all three mean "not established". `risk_class` is excluded — it reports a classification, not a check. The table is still written before exiting, so a reviewer sees *why* it is red. |
| **Consequences** | A merge request cannot be merged until all seven checks are green, enforced by GitLab rather than by convention. Renovate MRs are unaffected — they carry no `lw:validation` markers and the script returns before the gate, so Module 2 is untouched. Two implementation traps are worth remembering because both produced *confident wrong answers* rather than errors: `-Dmaven.build.directory` does **not** move `project.build.directory`, so the baseline initially wrote into `target/` (owned by the maven task's UID), died on "Operation not permitted" before any test ran, and — because `target/` still held the head reports — reported "0 regressions" having measured nothing; and `tally()`'s recursive glob counted the baseline run too, silently doubling every total from 4/4 to 8/8. The baseline therefore builds in its own copied tree, and `tally()` skips `baseline-build/`. Verified on a live tenant: baseline `BUILD SUCCESS` with its own reports, `Regression scan "0 regressions across 8 tests"`, totals back at 4/4, and a deliberately non-green MR held at `ci_must_pass` with the pipeline red. |

---

## ADR-057 — The Showroom terminal has no identity until the attendee logs in

| Field | Content |
|-------|---------|
| **Date** | 2026-10-22 |
| **Title** | Check `oc whoami` in `publish-remediation.sh`, and repeat the login step in Module 3 |
| **Context** | An attendee on `r5twk` ran the Module 3 publish command and it stopped dead after `--- Discovering Nexus ---` with no error. The terminal container mounts a PVC at `/home/lab-user` but no kubeconfig, so until the attendee runs `oc login` every `oc` call authenticates as the pod's own service account, `system:serviceaccount:user-<guid>-showroom:showroom`, which is `edit` in its own namespace and nothing else. The script derives the GUID with `oc whoami \| sed 's/user-//'`, which turned that into `system:serviceaccount:<guid>-showroom:showroom`, so it looked for a namespace `lightwell-nexus-system:serviceaccount:...`. The route lookup's error was sent to `/dev/null` for the benefit of the `\|\|` fallback, the fallback failed too, and `set -e` killed the script mid-sentence. The login step existed only in Module 2. |
| **Decision** | Validate the identity before using it: accept `GUID` from the environment (how a cluster-admin debugs), otherwise require `oc whoami` to match `user-*` and print the exact `oc login` command when it does not. Treat an empty `NEXUS_HOST` as an error rather than an empty variable. Give Module 3 its own `== Logging In to OpenShift` section before the first command, worded to skip if Module 2's login is still live. |
| **Consequences** | The failure now names itself. Worth knowing for anything else that shells out in the terminal: the Showroom SA is not a tenant identity, so the same silent-death shape is available to any future script that derives a namespace from `oc whoami`. The login is not idempotently re-applied either — the PVC keeps `~/.kube/config` across a pod restart, but a tenant that has never logged in has only `~/.kube/cache`, which is the quickest way to tell the two apart. |

---

## ADR-058 — Tenant users can see the agent's namespaces, read-only

| Field | Content |
|-------|---------|
| **Date** | 2026-10-22 |
| **Title** | Bind the tenant user to `view` in `sdlc-<guid>` and `sdlc-sandboxes-<guid>` |
| **Context** | `bootstrap-tenant/templates/rbac.yaml` bound the tenant user only in `<user>-app`; other bindings exist for `build-`, `snow-`, `renovate`, `nexus`, `tpa` and the tenant-jobs namespace. The two namespaces the lab is *about* — `sdlc-<guid>`, where `deployment/opencode` runs, and `sdlc-sandboxes-<guid>`, where the agent's ephemeral verification Jobs run — had none, so they did not appear in the attendee's console project list at all and `oc get pods -n sdlc-<guid>` was Forbidden. |
| **Decision** | Add two `view` RoleBindings, guarded by `.Values.sdlc.enabled` and at the same sync-wave 2 the namespaces are created in. `view` rather than `edit`: `sdlc-<guid>` holds the GitLab root PAT and the model API key, and `view` excludes secrets. Nothing in the lab asks the attendee to change anything there — they drive the agent through the OpenCode UI and GitLab. |
| **Consequences** | The attendee can watch the agent's pod and its Jobs in the console, which previously required cluster-admin. The agent's throwaway `pr-test-mr-*` namespaces are created at runtime by the OpenCode SA and are **not** covered; making those visible would need a ClusterRole, which is a bigger grant than this buys. Existing tenants need the bindings applied directly or an Argo sync — they were applied by hand across all 11 tenants on `cluster-2jr49` on 22 Oct. |

---

## ADR-059 — The UI gate must de-chunk, not just forward

| Field | Content |
|-------|---------|
| **Date** | 2026-10-26 |
| **Title** | Decode `Transfer-Encoding: chunked` in `opencode-ui-gate/proxy.py` before rewriting HTML, and keep the header on the streaming path |
| **Context** | The `OpenCode: agent session` deep link in a SNOW comment opened a page whose first visible text was **`b44`** and no transcript. `b44` is hex for 2884 — an HTTP chunk-size line rendered as content. The gate de-chunks on the *request* path but never did on the *response* path: OpenCode answers the SPA document with `Transfer-Encoding: chunked` and no `Content-Length`, so the HTML branch buffered the raw framing, dropped `transfer-encoding` as hop-by-hop, and set a `Content-Length` covering the framing. The document was malformed, so the SPA never booted. Confirmed first-hand on tenant `th7gl`: the gate's own 401 body is literally `0\r\n\r\n`, the chunked terminator delivered as content. **Why it was not seen earlier:** the bug is latent. The same code serves a `Content-Length` response perfectly — demonstrated by running the unpatched gate against both upstream shapes, clean page in one, `b44` in the other. `proxy.py` is unchanged since ADR-029 introduced it on 16 Oct, so nothing regressed on our side; what changed is the framing OpenCode chose, and establishing why would need a port-forward to `opencode:4096`. |
| **Decision** | Add a `dechunk()` helper and call it in the buffered HTML branch when upstream was chunked. On the streaming (non-HTML) branch do the opposite — **forward** `Transfer-Encoding: chunked` rather than stripping it — because buffering there would break the SSE stream the live session view runs on, and the client needs the header to decode the framing we are relaying. `dechunk()` returns the input untouched when it does not parse as chunked: silently blanking a body is a worse failure than passing a visible mess. |
| **Consequences** | Two defects, not one. The HTML corruption is what was reported; stripping `Transfer-Encoding` on the streaming path has been wrong since 16 Oct independently of it, and would show as a session page that loads but never updates. Tested with `gate_itest.py`, which boots the real `proxy.py` against a stub upstream that chunks the way OpenCode does: unpatched it reproduces `body starts b'b44\r\n<!doctype h'`, patched all eight checks pass, plus seven unit cases on `dechunk()` itself. **Not yet exercised against the live OpenCode upstream** — that needs cluster-admin on the tenant's cluster to swap the ConfigMap and restart the gate. Existing tenants pick the fix up on an Argo sync; the gate Deployment carries `checksum/proxy`, so the pod rolls automatically when the ConfigMap content changes. |

## ADR-061 — Non-AO promote must not start AO Deploy

| Field | Content |
|-------|---------|
| **Date** | 2026-10-26 |
| **Title** | Bridge skips Deploy when promote app is outside `AO_APP_PATHS` |
| **Context** | ADR-049 scoped Deploy to the app in the PaC promote title, but when that app was **not** in `AO_APP_PATHS` (Renovate-owned `report-generator-app`) the bridge fell back to fan-out-all. Lab on `lmk2m`: Module 2 Renovate merge → promote → Argo Healthy → AO Deploy for wire-transfer + benefits. Merged correctly stayed quiet (no EDA MR hook on renovate apps). |
| **Decision** | In `cicd-eda-bridge` `deploy_paths_for_revision`: if a promote app is parsed and matches no `AO_APP_PATHS` entry, return **`[]`** (no EDA POST). Keep full fan-out only when the commit title/token is unavailable or no promote app can be parsed. |
| **Consequences** | Path 1 / Renovate no longer starts AO Deploy. Path 2 AO-owned promotes unchanged. Existing tenants need ConfigMap apply + `cicd-eda-bridge` rollout (ADR-051). Module 2 Nexus publish → Start remains a separate crosstalk (hosted-repo webhooks); out of scope for this ADR. |
| **Amends** | [ADR-049](#adr-049--deploy-signals-only-the-promoted-app-finalize-soft-skips-orphans) |

## ADR-062 — The content repo must ship `runtime-automation/`, even when unused

| Field | Content |
|-------|---------|
| **Date** | 2026-11-04 |
| **Title** | Fix the ZT runner's CrashLoopBackOff in the content repo, not in agnosticv |
| **Context** | A Lightwell seat (`user-9wjsj-showroom`, cluster `rnk8d`) came up with the Zero Touch `runner` sidecar in `CrashLoopBackOff`: `restartCount 6`, `lastState.terminated exitCode 0 reason Completed`, ~89 s per cycle, pod never Ready, so the showroom Route returned 503 while `nginx`, `content` and `terminal` were fine. Cause: `zt-runner`'s `/health` returns **503** when `$RUNTIME_DIR` is missing; with `showroom-single-pod` 2.1.x mounting only the cloned repo, that path is `/showroom/repo/runtime-automation`. Three failed liveness probes (~70 s) → SIGTERM → gunicorn exits **0** → `restartPolicy: Always` restarts it. `rhpds/lightwell-workshop` has no such directory. `rhpds/agnosticv` never enabled this: `rh1-2027/lb1815-lightwell-tenant` sets no `ocp4_workload_showroom_runtime_automation_enable` on any branch (`git log --all -S` is empty), the showroom role defaults it to `false` at every tag from v1.6.6 to HEAD, and chart `showroom-single-pod` defaults `runtime_automation.setup` to `"false"`. What did change quietly is the role's **floating `2.1.*` chart range**: chart 2.1.4 added the runner sidecar and hardcoded `ZT_UI_ENABLED: "true"` on the content container, and 2.1.6 moved the image to `zt-runner:v2.5.0` with `imagePullPolicy: Always` — the exact shape of the failing pod. So the sidecar was switched on out of band for that seat, and nothing in the repo could keep it healthy. |
| **Decision** | Ship a tracked, documented `runtime-automation/` in this repo (README only, no playbooks), so the health contract is met and the pod becomes Ready regardless of how ZT got enabled. Do **not** open an agnosticv change for this, and do **not** invent solve/validate playbooks: the lab is tab-driven and does not grade itself. If a future seat should genuinely drop the sidecar, that lever is agnosticv-side (`ocp4_workload_showroom_runtime_automation_enable: false`, or a helm override on `runtime_automation.setup`), not this repo. |
| **Consequences** | Any ZT-enabled seat self-heals on its next pod (`git-cloner` clones `main`; existing pods need `rollout restart deploy/showroom`). `/config` returns `{}`, so the Zero Touch panel renders empty rather than erroring. Verified against the real `quay.io/rhpds/zt-runner:v2.5.0` with only `/showroom/repo` mounted: no directory → `503 {"runtime_dir":"missing: /showroom/repo/runtime-automation"}`, directory present → `200 {"runtime_dir":"ok","status":"healthy"}`. The enablement itself remains untracked: a new seat provisioned with runtime automation on will run the sidecar, and that is only visible from the pod spec or the applied values. Chart 2.1.4+ also shows the ZT UI bundle for every lab regardless of the runner, which is why this looked like "zero touch was introduced". |

## ADR-063 — Module 2 Nexus publish must not break Start at Verifier

| Field | Content |
|-------|---------|
| **Date** | 2026-10-28 |
| **Title** | Isolate Path 1 publish from Start; treat Verifier assert as Impact fall-through |
| **Context** | User report: Start fails at MR Verifier randomly when Module 2 publishes a remediation. Static analysis (no cluster yet): Module 2 `publish-remediation.sh` uploads `*.rhlw-*` to the same hosted Nexus repo that fires EDA → **SDLC Start Orchestrator** (rulebook `sdlc-remediation.yml`). Classify skips Renovate-owned `report-generator-app`, but TPA SBOM matching can still put jackson into AO apps (ADR-016). Impact then dies on `dependency … not found in pom.xml`; `detect-impact-outcome` only short-circuits on a narrow agent-text regex / pom-already-current check — “dependency not found” is **not** in that set — so the playbook polls GitLab 90× and aborts **before** Impact `set_stats`. AO `impact` has `continue_on_failure: true`, so the canvas still edges to Verifier with empty/`0` `merge_request_iid`; Verifier’s first assert fails. Lightweight Verifier (`verifier_use_opencode: false`) only checks GitLab `state == opened` and is not itself flaky. Lab tests never assert “Start quiet after Module 2 publish,” so we miss it. |
| **Decision** | (Cluster-confirmed on `4brjh` 2026-10-28; primary fix still open.) **(A)** Stop Module 2 publish from starting AO — e.g. Nexus webhook filter / separate hosted repo without Start webhook / EDA condition that ignores Renovate-target GAVs. **(B)** Harden Impact: treat “dependency not found in pom” / “no merge request will be created” (and poll timeout with no MR) as `already_current` / `skipped`, always `set_stats` before exit, so Verifier is never entered without an iid. **(C)** Harden Start canvas: gate Verifier on `merge_request_iid > 0` (or Impact outcome ∈ `{mr_opened}`), else SNOW-skip. Prefer **A+B**; C alone still burns OpenCode on a false blast radius. Do **not** turn on `verifier_use_opencode` until the ephemeral skill is fixed (ADR-028). Add a Module 2 assertion in `test-lab-flow.sh` that Start did not run (or ended with renovate-only skip). |
| **Consequences** | Validated: Module 2 jackson publish always starts Start. On current seeds wire **has** jackson in pom, so the happy path reaches Verifier and passes. The reported Verifier failure is reproduced when Impact targets an AO app without the GAV: agent wording (“will be created”) misses the `already_current` regex (“was created”) → poll abort before `set_stats` → Verifier assert on iid 0. Until A+B land, triage Impact JT stdout first. Logs: `/tmp/lw-jackson-4brjh/`. |
| **Relates** | [ADR-016](#adr-016--trigger-artifacts-must-be-declared-dependencies-of-a-seeded-app), [ADR-027](#adr-027--impact-already_current-skips-mr-poll), [ADR-028](#adr-028--multi-app-ao-path-and-oct-16-hardening), [ADR-061](#adr-061--non-ao-promote-must-not-start-ao-deploy) |

## ADR-064 — OpenCode `question` hang and unscoped MR poll

| Field | Content |
|-------|---------|
| **Date** | 2026-10-28 (implemented 2026-11-09 on `f6rc7` / `cluster-vj6w6`) |
| **Title** | Headless Impact must not use `question`; MR poll must match the intended bump |
| **Context** | On `4brjh`, three Module 2 jackson publishes that also hit AO `wire-transfer-svc` (`rhlw-00002` overlapping `00003`, then `00004`). Single opencode Deployment (512Mi/2Gi) stayed healthy (~374Mi, 0 restarts) — **not** an OOM/sizing failure. Run1’s Impact session (`ses_e7e007f20ffe…`) invoked tool `question` asking “Confirm MR … proceed?” and remained `busy` with no operator; Impact’s idle wait exhausted 90 retries (`failed_when: false`), summary was “(no assistant text)”, then `poll-gitlab-mr` selected **any** open `update-artifact-*` MR and bound Run1 to Run2’s MR !2 (`rhlw-00003`). Verifier still passed. Run2/Run3 exited the agent loop and opened their own MRs. Reproduced on `f6rc7` (2026-11-09): Impact job 15 wrote only a risk paragraph (no MR); job 21 spawned a `general` subagent that blocked on `question` while AAP abandoned the session and poll-timed-out. AO then crashed on `impact_already` because a **failed** AAP job publishes **empty** artifacts (`iteration_outcome` missing). |
| **Decision** | (1) Deny OpenCode `question` **and** `task` for headless agents (`impact-analyzer`, `mr-verifier`) in image `/app/opencode.json`; skill + agent prompt forbid confirm prompts / subagents and require `bump-maven-mr` after the risk paragraph. (2) Scope MR poll to `update-artifact-<sanitized-new_version>`. (3) Two-phase idle wait (must observe busy, then idle); on never-idle / no MR set `iteration_outcome=failed` via `set_stats` and **leave the AAP job successful** so AO receives artifacts — AO discards stats from failed jobs. (4) Start canvas: `impact_already` → `impact_mr_opened` (`iteration_outcome == mr_opened`) → Verifier; else `snow_iter_impact_fail`. (5) Prefer serialising Start Impact per tenant later. |
| **Consequences** | Overlapping publishes no longer bind the wrong MR via unscoped poll. A stuck/ask agent soft-fails into SNOW instead of a 15‑minute poll + condition crash. Chart pin is `sha-7971cad` (`rhpds/lw-sdlc-opencode` `7971cad`, 2026-11-17). Live tenants still need the ImageStream rebuild, AAP project SCM refresh, and AO Start republish (`ao-bootstrap`). |
| **Relates** | [ADR-004](#adr-004--unattended-opencode-tool-permission), [ADR-027](#adr-027--impact-already_current-skips-mr-poll), [ADR-063](#adr-063--module-2-nexus-publish-must-not-break-start-at-verifier) |

## ADR-065 — OpenCode runs as an agent-sandbox Sandbox

| Field | Content |
|-------|---------|
| **Date** | 2026-11-17 |
| **Title** | The OpenCode server is `Sandbox/opencode`, not a Deployment |
| **Context** | Each tenant ran OpenCode as `Deployment/opencode` in `sdlc-<guid>`. AO, EDA, and AAP call Service `opencode:4096`. The agent-sandbox controller was only an untracked chart, and a dual-runtime sketch (`sdlc.runtime`) called helpers that were never committed, so the tenant chart could not render. |
| **Decision** | `bootstrap-infra` installs kubernetes-sigs/agent-sandbox v1.0.8 in `agent-sandbox-system`. When SDLC is enabled, `bootstrap-tenant` creates `Sandbox/opencode` (`agents.x-k8s.io/v1beta1`) with the same `opencode serve` command, env, service account, and probes. Service `opencode:4096` and Route `opencode-ui` (via `opencode-ui-gate`) stay the caller contract. `sync-gitlab-pat` deletes the `app=opencode` pod so the controller recreates it with the new GitLab token. There is no `sdlc.runtime` flag and no `Deployment/opencode`. Replacing AO, EDA, and AAP on the remediation path is [ADR-069](#adr-069--tekton-runs-are-the-remediation-control-plane), not `openspec/changes/agent-sandbox-orchestrator/`. |
| **Consequences** | Cluster sync must install the controller before a tenant Sandbox will admit. A pod recreate clears sessions on the emptyDir, as a Deployment rollout already did. Existing tenants must drop `deploy/opencode` if Argo prune leaves it, or the Service selects two pods. The upstream v1.0.8 manifest install is replaced by [ADR-067](#adr-067--use-the-red-hat-build-of-agent-sandbox). |
| **Relates** | [ADR-005](#adr-005--per-tenant-sandbox-namespaces), [ADR-013](#adr-013--shared-opencode-image-build-to-openshift-integrated-registry), [ADR-029](#adr-029--opencode-ui-gate-for-web-session-visibility), [ADR-058](#adr-058--tenant-users-can-see-the-agents-namespaces-read-only) |

---

## ADR-066 — Trace Sandbox agents in a cluster Tempo, keep AO

| Field | Content |
|-------|---------|
| **Date** | 2026-11-17 |
| **Title** | OpenCode traces go to a shared Tempo; the tenant only exports |
| **Context** | AO, EDA, and AAP stay the remediation control plane (ADR-065). `Sandbox/opencode` is one long-lived process per tenant, so controller metrics cannot show how an agent did on a given remediation. `lightwell-observability` was sketched for an orchestrator that would emit `lightwell.run_id`. That orchestrator is not the path we are shipping. OpenCode 1.19.6 already exports OTLP when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, and its spans carry `session.id` and `gen_ai.request.model`. |
| **Decision** | `bootstrap-infra` installs one `lightwell-observability` stack: Tempo Operator, OpenTelemetry Operator, and Cluster Observability Operator in `openshift-operators`; `TempoMonolithic` (pv, 2Gi), the OTLP collector, the Distributed Tracing and Perses console plugins, and Perses dashboard `lightwell-remediation` in namespace `lightwell-observability`. Each tenant Sandbox sets `OTEL_EXPORTER_OTLP_ENDPOINT` to `http://lightwell-collector.lightwell-observability.svc:4318` and `OTEL_RESOURCE_ATTRIBUTES` including `lightwell.guid`. The tenant chart does not install Tempo, a collector, or a console plugin. AO is unchanged. |
| **Consequences** | Operators compare remediations in **Observe → Traces** by `lightwell.guid` and `session.id`. The AAP Impact job’s OpenCode deep link is the join to the `rhlw` suffix and the MR. OpenCode 1.19.6 does not start a new trace per prompt, so one Sandbox process is one trace context until the pod is replaced. Lab user `user-<guid>` does not get that console. A Tempo PVC keeps traces across a pod restart. The console plugin skips a Tempo instance with no tenant, so this TempoMonolithic uses OpenShift multitenancy with tenant `lightwell`. The Tempo process only accepts OTLP on localhost; the collector writes to `tempo-lightwell-gateway:4317` with TLS, `X-Scope-OrgID: lightwell`, and the collector ServiceAccount token. That token is allowed by a ClusterRole that can `create` `tempo.grafana.com` resource `lightwell` named `traces`. |
| **Relates** | [ADR-029](#adr-029--opencode-ui-gate-for-web-session-visibility), [ADR-043](#adr-043--opencode-session-deep-links--summary-in-aapsnow), [ADR-065](#adr-065--opencode-runs-as-an-agent-sandbox-sandbox) |

---

## ADR-067 — Use the Red Hat build of Agent Sandbox

| Field | Content |
|-------|---------|
| **Date** | 2026-11-17 |
| **Title** | The cluster controller is the Red Hat operator, not the upstream manifest |
| **Context** | ADR-065 vendored kubernetes-sigs/agent-sandbox v1.0.8. The same cluster's `redhat-operators` catalog offers Red Hat build of Agent Sandbox `v0.9.0` (`preview-0.9`). It is a downstream of that project and serves `Sandbox` `agents.x-k8s.io/v1beta1` plus the three extension CRDs. The CSV supports only `AllNamespaces`. Its Sandbox schema has `operatingMode` and `shutdownPolicy`, and does not declare `failedPodPolicy` (upstream added that field in v1.0.8). |
| **Decision** | `bootstrap-infra` subscribes to `agent-sandbox-operator` in `openshift-operators` at `startingCSV: agent-sandbox-operator.v0.9.0`. The tenant Sandbox stays `operatingMode: Running` and does not set `failedPodPolicy`. Callers still use Service `opencode:4096`. The sandbox router and Kata `runtimeClassName` are not part of this path. |
| **Consequences** | Technology Preview, not a production SLA. A missing pod is recreated because the mode is `Running`; a pod already in phase `Failed` is not replaced by `failedPodPolicy: Recreate`. Do not install the upstream manifest beside this operator: both own the same CRDs. Deleting those CRDs deletes `Sandbox/opencode`. |
| **Relates** | [ADR-065](#adr-065--opencode-runs-as-an-agent-sandbox-sandbox), [ADR-066](#adr-066--trace-sandbox-agents-in-a-cluster-tempo-keep-ao) |

---

## ADR-068 — Keep TPA package search inside the blast-radius timeout
## ADR-065 — Module 3 instructions must be procedural, not prose-as-proof

| Field | Content |
|-------|---------|
| **Date** | 2026-11-18 |
| **Title** | Provision TPA Postgres so `/packages?q=` finishes before the 60s client |
| **Context** | Path 2 blast radius (`tpa_blast_radius.py`) calls `GET /api/v3/sbom/{id}/packages?q={artifact}` with a 60s timeout. On tenant `qkjst` that query ran for minutes. Prepare then failed closed with "No blast radius", so auto-merge never started. A direct purl lookup of the same SBOM is ~30ms. The slow plan is the default `join_collapse_limit` (8) reordering Trustify's explicit joins; `work_mem` at 2MB spills the aggregate. Raising CPU from 500m to 2 did not bring it under 60s. `SET join_collapse_limit = 1` plus `work_mem = 128MB` returned `flyway-core` in 0.7s, and `rhlw-002958` then auto-merged. The container already includes `tpa-pgsql-tuning` on every start (`openshift-custom-postgresql.conf`). |
| **Decision** | The tenant chart sets `tpa.postgresql.tuning.workMem` to `128MB` and `joinCollapseLimit` to `1` in `wal-tuning.conf`. CPU stays 500m. |
| **Consequences** | A newly ordered tenant gets the settings when Postgres is created. `join_collapse_limit = 1` stops the planner reordering explicit joins, so a query written in a poor order stays in that order. Existing tenants do not pick up a ConfigMap `/data` change through Argo (`ignoreDifferences`, [ADR-051](#adr-051--script-configmap-edits-do-not-reach-an-existing-tenant-accepted)); apply the ConfigMap and restart `tpa-postgresql`, or set the two parameters on `tpadb`. |
| **Relates** | [ADR-051](#adr-051--script-configmap-edits-do-not-reach-an-existing-tenant-accepted) |
| **Title** | Targeted restructure of `module-03-ai-remediation.adoc` into numbered steps with explicit expected observations |
| **Context** | The page was factually solid but narratively structured: readers had to extract both the action and the success criterion from paragraphs. The deployment walkthrough was buried in a `===` subsection of the validation-table section, one Argo CD screenshot (`argocd-acme-apps-synced.png`) was used to support two different claims (the low-risk and high-risk promotes), and the page said "eight-row table" although ADR-056 gates **seven measured checks** — the eighth row is the risk class, a classification, not a check. The deployment-route TODO could not be resolved from this repo. |
| **Decision** | Targeted restructure, not a rewrite: keep the section order, the two-policy (low-risk then high-risk) arc, all existing screenshots, and the load-bearing `// VERIFIED` comments. Every hands-on section becomes numbered steps, each ending in an explicit "you should see / confirm" assertion; conceptual orientation (Foundations, Orchestrated Pipeline) stays prose. State "seven measured checks plus the application's risk class". Label the TPA vulnerability-count table as reference-tenant numbers. Replace the route TODO with the Topology side-panel *Route* link, which is verifiable in any seat. Remove the duplicate high-risk Argo CD screenshot; show the deploy evidence as a per-application footer capture on both paths (`argocd-acme-apps-synced-app.png`, `m3-hr-merge-app.png`). |
| **Consequences** | The module is now self-checkable without prose interpretation, and each step pairs an action with an observable outcome — the instructional analogue of ADR-056's "nothing green without being measured". Antora validation passes (22 ordered lists, all image references resolve, nav anchors intact; warnings are only the expected Showroom runtime attributes). The affected captures were re-shot and annotated on 19 Nov, and the load-bearing `// VERIFIED` notes on dependency choice were kept. Not yet verified against a live tenant: run the full Module 3 flow on a fresh seat before the next live event. A follow-up pass (19 Nov) replaced clever section titles with plain action language (for example, "The Incident Opens Before the Change Does" → "Review the ITSM Tickets") and trimmed rhetorical prose throughout for a developer audience. A second follow-up reframed the module OpenShift-first: OpenShift is stated as the application platform hosting every service, the workflow (not Ansible Orchestrator) is the default actor in prose, and AO is named only where the student is genuinely looking at its console. Future content edits should preserve the step/assert pattern and plain-language titles. |
| **Relates** | [ADR-056](#adr-056--measure-the-regression-scan-and-make-a-green-table-the-merge-gate), [ADR-057](#adr-057--the-showroom-terminal-has-no-identity-until-the-attendee-logs-in) |

---

## ADR-069 — Tekton runs are the remediation control plane

| Field | Content |
|-------|---------|
| **Date** | 2026-11-24 |
| **Title** | Three Tekton runs replace Ansible, Event-Driven Ansible, and Automation Orchestrator on the remediation path |
| **Context** | The canvas path created a parent incident, queried Trusted Profile Analyzer, opened Renovate merge requests, and closed incidents from Automation Orchestrator. That control plane is the thing Module 3 has to show. [`openspec/changes/agent-sandbox-orchestrator`](openspec/changes/agent-sandbox-orchestrator/) describes a different one: a custom HTTP service, lane Claims, and a SQLite store. The Agent Sandbox operator, `Sandbox/opencode`, and Tempo stay, but they are not the remediation loop. |
| **Decision** | The remediation control plane is three Tekton runs. `lightwell-intake` runs once per `.rhlw` artifact: parent incident, TPA, policy, one child per platform app, and a RenovateJob only for `remediation_owner: ao`. `build-pull-request` runs on the merge request and calls OpenCode only when the regression scan reports a difference. `build-push-to-main` runs on the merge to the default branch, waits until `acme-apps-{guid}` is Synced and Healthy on the promote commit, and resolves the child; the run that resolves the last sibling resolves the parent. `sdlc.drive` defaults to `tekton`. `ao` still renders the canvas. `remediation_owner: ao` keeps that string and means this Tekton path. `remediation_owner: renovate` is not given a RenovateJob. `auto_approve` stays a risk class and does not merge. A person merges every Lightwell merge request, and GitLab still requires the pipeline to succeed. |
| **Consequences** | Tenant `6wprg` proved both sides on 24 Nov: `commons-text` `1.9.rhlw-00001` produced one intake run, one Renovate merge request, a green `build-pull-request` that skipped `adapt`, a hand merge, a Healthy `build-push-to-main`, and resolved `INC0023250` and `INC0023249`. `postgresql` `42.3.8.rhlw-00001` commented the skip of `report-generator-app` and created no RenovateJob. New orders follow `tekton` unless they set `sdlc.drive=ao`. Removing the `ao` templates and the AAP and AO operators waits until no demo order still sets `ao`. Do not build the orchestrator service from `agent-sandbox-orchestrator`. |
| **Relates** | [HANDOFF.md](HANDOFF.md), [`openspec/changes/tekton-remediation-pipeline`](openspec/changes/tekton-remediation-pipeline/) |

---

## ADR-070 — build-pull-request failure adapt-plan junction

| Field | Content |
|-------|---------|
| **Date** | 2026-12-02 |
| **Title** | Failed `build-pull-request` opens a plan issue; `/approve-plan` or `/tweak-plan` starts apply on an ephemeral Agent Sandbox |
| **Context** | Not-green validation needs an agent fix loop that scales on Agent Sandbox, but implementation must not run until a human gates the plan on the failure issue. Tekton must not park waiting for that person. |
| **Decision** | (1) On not-green measured validation for a **non-adapt** MR, `report-validation` writes a failure bundle and **asynchronously** creates PipelineRun `adapt-plan` with `mode=plan`; parent ends **Failed**. (2) Each run creates its own `Sandbox/adapt-…` in `sdlc-{guid}`. (3) `MODE=plan` deep-looks **main** (+ MR stock report per [ADR-086](#adr-086--adapt-plan-deep-look-on-main--mr-already-fixed-report)), fetches OSV from TPA when possible, creates/updates the GitLab issue (deep-look sections + `/approve-plan`|`/tweak-plan`) via `gitlab_api.py` — does **not** implement — then comments on the Renovate MR ([ADR-083](#adr-083--remiq-deep-look-on-adapt-plan-tpa-osv--rgctl)). (4) Human gate = issue comment `/approve-plan` or `/tweak-plan …` → EventListener `adapt-plan-issue-note` starts `mode=apply|tweak` (approve on the issue only). (5) Apply/tweak uses the OpenCode agent under `src/main/`, `src/test/`, `REMEDIATION.md`, and **pushes onto the original Renovate MR branch** (one MR — [ADR-082](#adr-082--one-mr-adapt-plan-approve-on-issue)). (6) Never edit `pom.xml`. (7) Delete the ephemeral Sandbox when the runner exits. (8) Second failure after adapt applied → [ADR-072](#adr-072--dev-spaces-on-adapt-plan-re-failure). |
| **Consequences** | Plan is reliable without model tool-permission flakes; apply/tweak still need LLM. Requires issue Note Hook + EL, Pipeline params `mode`/`issue-iid`/`comment-body`, and image tag with the gated runner. E2E: `qa-automation/test-adapt-plan-flow.sh`. Spec: [`openspec/changes/build-failure-adapt-plan/`](openspec/changes/build-failure-adapt-plan/). |
| **Relates** | [ADR-069](#adr-069--tekton-runs-are-the-remediation-control-plane), [ADR-067](#adr-067--use-the-red-hat-build-of-agent-sandbox), [ADR-072](#adr-072--dev-spaces-on-adapt-plan-re-failure), [ADR-082](#adr-082--one-mr-adapt-plan-approve-on-issue), [PIPELINE-FLOW.md](PIPELINE-FLOW.md) |

---


## ADR-071 — Remove AO and AAP from this project

| Field | Value |
|-------|-------|
| **Title** | Automation Orchestrator and AAP are out of lightwell-workshop |
| **Status** | Accepted |
| **Context** | ADR-069 made Tekton the remediation control plane. Keeping AO/AAP charts, EDA bootstrap, and `ao-trigger-helper` confused operators and provisioned unused platform. |
| **Decision** | Delete `automation/gitops/cluster/{ao,aap}`, tenant `templates/{ao,aap,eda,cicd-eda-bridge}`, infra `aap.yaml`/`ao.yaml` Applications, and AO bootstrap scripts. Rename `ao-trigger-helper` → `remediation-helper`. Policy enum `remediation_owner=platform` (legacy `ao` still accepted by intake). `sdlc.drive` is `tekton` only. |
| **Consequences** | Existing clusters may still have `aap` / `automation-orchestrator` namespaces until manually cleaned. AgnosticV must stop injecting AO/AAP helm values. Flow of record: [PIPELINE-FLOW.md](PIPELINE-FLOW.md). |
| **Relates** | [ADR-069](#adr-069--tekton-runs-are-the-remediation-control-plane) |

---

## ADR-072 — Dev Spaces on adapt-plan re-failure

| Field | Content |
|-------|---------|
| **Date** | 2026-12-02 |
| **Title** | When adapt-plan still fails CI after apply, open a tenant Dev Spaces workspace and comment the link |
| **Context** | After `/approve-plan` or `/tweak-plan`, the agent may still leave tests red. Looping more autonomous apply runs is the wrong next step for a demo failure scenario — a human needs an IDE. |
| **Decision** | (1) Install OpenShift Dev Spaces (CodeReady) cluster-wide via OLM Subscription + `CheCluster` (`automation/gitops/cluster/devspaces`, infra Application). (2) Each tenant gets namespace `devspaces-{guid}` and RBAC so the `pipeline` SA can create `DevWorkspace` CRs. (3) When `report-validation` fails after adapt has been applied — legacy `lightwell/adapt-*` branches **or** the Renovate MR with a linked issue labeled `lightwell-adapt-applied` ([ADR-082](#adr-082--one-mr-adapt-plan-approve-on-issue)) — create a DevWorkspace for that repo/revision and comment a factory URL on the plan issue or MR. (4) Do **not** start another `mode=plan` adapt-plan run for that failure. |
| **Consequences** | Depends on Dev Spaces / DevWorkspace operators becoming Ready before the second failure. Factory base URL defaults to `https://devspaces.{deployer.domain}`; override via `sdlc.adaptPlan.devspaces.factoryBaseUrl` if the CheCluster Route differs. |
| **Relates** | [ADR-070](#adr-070--build-pull-request-failure-adapt-plan-junction), [ADR-082](#adr-082--one-mr-adapt-plan-approve-on-issue), [PIPELINE-FLOW.md](PIPELINE-FLOW.md) |

---

## ADR-073 — wire-transfer org.json adapt-plan junction fixture

| Field | Content |
|-------|---------|
| **Date** | 2026-12-02 |
| **Title** | Intentional red `build-pull-request` via `org.json` nesting-depth remediation on `wire-transfer-svc` |
| **Context** | ADR-070 needs a reliable not-green validation that is a correct Lightwell remediation with changed behaviour — not a drop-in version bump. Chuck’s CVE-2022-45688 / `org.json` nesting hard-stop is the inspiration; the lab keeps Renovate editing `pom.xml` and adapt-plan editing `src/main` + `src/test` only — same Renovate MR after approve ([ADR-082](#adr-082--one-mr-adapt-plan-approve-on-issue)). |
| **Decision** | (1) `wire-transfer-svc` declares `org.json:json:20220320` and uses `SwiftMessageParser` (`JSONML`) for optional partner SWIFT XML. (2) `SwiftMessageParserIT`: realistic depth (~30) passes on both jars; pathological depth (600) asserts “still parses” on upstream and fails on `20220320.0.0.rhlw-00003` with `JSONException: Maximum nesting depth of 512 reached`. (3) Demo trigger GAV for the junction is that rhlw coordinate (seed Nexus via `publish-remediation.sh` / public Lightwell demo repo). (4) Flow remains Renovate bump MR → red PaC → adapt-plan plan issue → `/approve-plan` → push adapts onto that MR (catch at boundary + flip stress test to expect rejection). (5) Keep `h2` in the pom for other paths; Module 3 high-risk narrative should switch to org.json when content is updated. |
| **Consequences** | Proven locally: upstream `mvn verify` green; same IT red on the rhlw jar. Content / helper publish defaults and SBOM→TPA matching for `org.json` still need follow-through. Do not teach the agent to edit `pom.xml`. |
| **Relates** | [ADR-070](#adr-070--build-pull-request-failure-adapt-plan-junction), [ADR-016](#adr-016--trigger-artifacts-must-match-app-poms), [PIPELINE-FLOW.md](PIPELINE-FLOW.md) |

## ADR-074 — Seed Acme apps from GitHub `v2-main`

| Field | Content |
|-------|---------|
| **Date** | 2026-12-02 |
| **Title** | Tenant GitLab app seeds pull `wire-transfer-svc`, `benefits-mgmt-app`, and `report-generator-app` from `v2-main` |
| **Context** | Sample-app `main` tracks the older lab path. Tekton PaC, adapt-plan, and the org.json junction fixture live on each repo’s `v2-main`. Chart `gitlab.appSeeds[].sourceRef` was still `main`, so new tenants got the wrong tree. |
| **Decision** | Set `sourceRef: v2-main` for all three `gitlab.appSeeds` entries in `bootstrap-tenant/values.yaml`. `create-gitlab-tenant` still force-pushes that ref onto the tenant project’s default branch (`main`). `acme-deployment` stays on its upstream `main`. |
| **Consequences** | New and re-seeded tenants get v2 content (including wire-transfer fixture when present on `v2-main`). Keep GitHub `v2-main` the source of truth for demo app code; do not assume GitHub `main` matches the Tekton demo. |

## ADR-075 — Build `sdlc-opencode` from `lw-sdlc-opencode` `v2-main`

| Field | Content |
|-------|---------|
| **Date** | 2026-12-02 |
| **Title** | OpenCode ImageStream BuildConfig tracks `rhpds/lw-sdlc-opencode` branch `v2-main` with matching tag |
| **Context** | Charts pinned `gitRef` / ImageStream tags to commit SHAs (often from GitHub `main`). Adapt-plan agents and Tekton runner live on `v2-main`. SHA pins force six-file bumps and drift from the branch tip. |
| **Decision** | Use the branch name everywhere for this image: `opencodeImage.gitRef: v2-main`, `opencodeImage.tag: v2-main`, tenant `sdlc.opencodeImageTag: v2-main`, and the `_helpers.tpl` default. No commit SHA tags for `sdlc-opencode` on the Tekton path. |
| **Consequences** | `oc start-build` / sync Job clones `v2-main` and publishes `sdlc-opencode:v2-main`. Rebuilds move the floating tag; tenants pull the branch tip without chart SHA churn. Historical ADRs may still mention old `sha-*` pins. Do not point the BuildConfig back at `main` while the demo is on the Tekton path. |

## ADR-076 — Syft on `build-push-to-main` uses Nexus OCI dockerconfig

| Field | Content |
|-------|---------|
| **Date** | 2026-12-03 |
| **Title** | `generate-upload-sbom` must authenticate to Nexus OCI like buildah |
| **Context** | After a green benefits merge on `2tj57`, `build-push-to-main` failed in `generate-upload-sbom`: `syft registry:nexus-oci-…` returned `UNAUTHORIZED`. `build-image` (buildah) succeeded because it mounts workspace `docker-credentials` (`nexus-push-credentials`). The syft step did not. |
| **Decision** | In each Acme app’s `.tekton/build-push-to-main.yaml`, bind `docker-credentials` into `generate-upload-sbom`, copy `.dockerconfigjson` to `$DOCKER_CONFIG/config.json`, then run syft. Keep using the image reference already pushed by buildah. |
| **Consequences** | Push pipelines can upload CycloneDX to TPA and reach `promote-to-deployment-repo`. Apply the same change on GitHub `v2-main` and tenant GitLab `main` for all three apps. |

## ADR-077 — Dev Spaces factory links on Lightwell MRs

| Field | Content |
|-------|---------|
| **Date** | 2026-12-03 |
| **Title** | Pre-warmed multi-repo Acme Dev Spaces workspace; MR links use `?existing=` |
| **Context** | Cold factory URLs (`#gitlab…/-/tree/<branch>`) opened empty for students (private GitLab clone + toolchain only after postStart). Students need Java + OpenCode ready and all three Acme apps present. Factory URLs do not reliably switch branches inside an existing workspace. |
| **Decision** | (1) GitOps creates one started `DevWorkspace` (`acme-labs`) in `user-{guid}-devspaces` (Che user ns) with **three** projects on `main`, UDI Java/Maven, OpenCode postStart, `vscode-projects`, **and** a `contributions` entry for `che-incubator/che-code/latest` with `controller.devfile.io/merge-contribution` on `tools` (required — without the editor contribution Traefik routers stay empty and the UI says “Failed to fetch Devfile”). (2) Each Acme app `devfile.yaml` declares MCA-style `projects[].git` + `checkoutFrom`; seed rewrites origin → tenant GitLab/`main`. (3) Sync Job mounts LiteLLM + git credentials before clones. (4) MR links use the Che CDE URL `…/user-{guid}/acme-labs/3100/` (Che Code port; bare path does not open IDE) — DW must be in the Che user namespace (dashboard cannot open `devspaces-{guid}/…`). Document `git checkout <branch>` under `/projects/<app>`. (5) Optional ADR-072 re-fail DW remains. (6) RBAC: `user-{guid}` can use the workspace namespace. |
| **Consequences** | One warm workspace per tenant. Branch switch is documented, not automatic. Depends on GitLab PAT/OAuth for clones and on the in-cluster dashboard editor URI for che-code. App DevFiles must keep `projects:`. Relates to [ADR-072](#adr-072--dev-spaces-on-adapt-plan-re-failure). |
| **Status** | Done |

## ADR-079 — remIQ-shaped adapt-plan + rgctl knowledge graph

| Field | Content |
|-------|---------|
| **Date** | 2026-12-04 |
| **Title** | Adapt-plan issues follow remIQ Coolstore format; apply uses rgctl + status notes |
| **Context** | Plan issues were a thin Failure/Proposal/Tasks stub without exact Failsafe details. remIQ ([sshaaf/remiq](https://github.com/sshaaf/remiq), Coolstore issue style) already produces Verdict / call sites / OpenSpec tasks / approval gate, and uses [rgctl](https://rgctl.io) for the knowledge graph. Apply after `/approve-plan` also exited without durable status on the issue or Renovate MR. |
| **Decision** | (1) `report-validation` attaches `test_failures[]` (classname, name, message, stacktrace) to the failure bundle. (2) `MODE=plan` writes a remIQ-shaped GitLab issue titled `fix(lightwell): adapt for failing checks` (labels `lightwell-adapt-plan,remiq`) matching the Coolstore body template, including exact test failures — no "remIQ" in the issue title — and links that issue from the Renovate MR ([ADR-082](#adr-082--one-mr-adapt-plan-approve-on-issue)). (3) Vendor remiq skills into `lw-sdlc-opencode` and install `rgctl` (+ remiq wrapper) in the OpenCode image; adapt-plan agent must `rgctl discover .` before edits. (4) On `/approve-plan`|/`tweak-plan`, the runner immediately `issue-note` + `mr-note` that apply has started; the agent posts status notes (what changed / findings) on the issue and Renovate MR when done. (5) Apply commits use git identity `remIQ agent <remiq-agent@lightwell.local>`. |
| **Consequences** | Requires rebuilding `sdlc-opencode` and re-seeding Acme `.tekton/build-pull-request.yaml`. Plan issues get larger bodies. Apply still must not edit `pom.xml`. Extends ADR-070. |
| **Status** | Done |

## ADR-081 — GitLab remIQ agent user for adapt-plan attribution

| Field | Content |
|-------|---------|
| **Date** | 2026-12-04 |
| **Title** | Dedicated GitLab user `remiq-agent` (display **remIQ agent**) owns adapt-plan API + git push |
| **Context** | Commit author `remIQ agent` alone still left GitLab issues, notes, pushes, and MRs attributed to Administrator because adapt-plan used `gitlab-root-pat`. |
| **Decision** | `create-gitlab-tenant` ensures user `remiq-agent` (name `remIQ agent`, avatar from `files/gitlab/remiq-agent-avatar.jpg`), Maintainer on `acme-{guid}`, PAT in Secret `gitlab-remiq-agent-pat` in `sdlc-{guid}`. Adapt-plan Sandboxes mount that PAT as `GITLAB_PAT`/`GITLAB_TOKEN` (optional fallback to root). Plan issue titles stay `fix(lightwell): …`. |
| **Consequences** | Comments and MRs show remIQ agent in the GitLab UI. Root remains for bootstrap/webhooks/Renovate. Re-sync rotates the agent PAT. Extends ADR-079. |
| **Status** | Done |

## ADR-080 — OpenCode image includes JDK 17 + Maven

| Field | Content |
|-------|---------|
| **Date** | 2026-12-04 |
| **Title** | Bake OpenJDK 17 and Maven into `sdlc-opencode` for adapt-plan `mvn verify` |
| **Context** | After `/approve-plan`, the adapt-plan agent edits Acme sources then must run `mvn verify`. The Alpine OpenCode image had no JDK/Maven, so apply skipped verification and pushed untested adapts. PaC already builds with `ubi9/openjdk-17`. |
| **Decision** | Install `openjdk17-jdk` + `maven` in `lw-sdlc-opencode/container/Dockerfile` (`JAVA_HOME=/usr/lib/jvm/default-jvm`, local repo under `/tmp/.m2`). Ephemeral adapt-plan Sandboxes get `MAVEN_MIRROR_URL=http://nexus.lightwell-nexus-{guid}.svc:8081/repository/maven-public` and 3Gi limit so apply can resolve `.rhlw` artifacts the same way PaC does. |
| **Consequences** | Image grows (~200MB+). Apply Sandboxes need cluster DNS to tenant Nexus. Extends ADR-079 / ADR-013. |
| **Status** | Done |

## ADR-093 — Multi-step lightwell-intake + intake-owned backport brief

| Field | Content |
|-------|---------|
| **Date** | 2026-12-04 |
| **Title** | Split `lightwell-intake` into Pipeline tasks; generate backport brief after TPA |
| **Context** | Monolith intake hid failures in one log stream. Publish-time briefs (ADR-091) raced the Nexus webhook (intake often ran before the brief ConfigMap existed) and could not list TPA-affected apps. |
| **Decision** | (1) Pipeline tasks: `create-parent` → `query-tpa` → `generate-brief` → `create-children` → `create-renovate` (`INTAKE_STEP`). Shared workspace is a **per-PipelineRun PVC** (`volumeClaimTemplate` 64Mi) — `emptyDir` does not cross TaskRun pods. (2) `generate-brief` prefers a curated/publish ConfigMap key when present; otherwise builds markdown from TPA blast + `api.osv.dev` enrichment and writes `lightwell-backport-briefs`, then attaches to parent/children. (3) `create-renovate` is the failing task when the plan is not ok so brief still lands on the parent. |
| **Consequences** | Console shows per-task logs. Chart must roll Pipeline + TriggerTemplate + script ConfigMap (ADR-051). PVC deleted with the PipelineRun. Publish may still store fixtures; intake is source of truth for attach. Agent-authored narrative remains future work. |
| **Relates** | [ADR-091](#adr-091--publish-time-backport-brief-attached-to-snow), [ADR-069](#adr-069--tekton-runs-are-the-remediation-control-plane) |

## ADR-092 — Delete intake RenovateJob once its MR is open

| Field | Content |
|-------|---------|
| **Date** | 2026-12-04 |
| **Title** | Lifecycle bridge deletes `lw-{app}` RenovateJob when a Lightwell/Renovate MR opens |
| **Context** | Intake creates a scheduled RenovateJob (`*/5`) per platform app. After Renovate opens the bump MR the job keeps running and can reopen noise or fight later demo resets. `reset-demo-repos.sh` was the only cleanup. Module 2’s student job (`renovate-{guid}`) must stay untouched. |
| **Decision** | `cicd-eda-bridge` polls MRs on `APP_PATHS`. When an MR looks Lightwell/Renovate (`source_branch` `renovate/*`, title `[Lightwell]`, or author contains `renovate`), delete `RenovateJob/lw-{app-slug}` in `user-{guid}-renovate` as soon as the MR is **opened**; also when that MR is observed as **newly merged**. Do **not** delete merely because an older Lightwell MR is already merged — that races the next intake job before Renovate opens. Idempotent (404 OK). RBAC: Role in the renovate namespace for get/list/delete. Module 2’s `renovate-{guid}` job is never targeted. |
| **Consequences** | Chart must roll bridge ConfigMap + RoleBinding; existing tenants need apply/rollout (ADR-051). Re-intake recreates the job for the next GAV. Leftover pre-ADR jobs after a hand-merge may need a one-shot delete (or wait until the next open/merge cycle). |
| **Relates** | [ADR-090](#adr-090--tekton-lifecycle-snow-close-out-apply-completion-note-plan-issue-close), [ADR-012](#adr-012--renovate-for-deterministic-remediation) |

## ADR-091 — Publish-time backport brief attached to SNOW

| Field | Content |
|-------|---------|
| **Date** | 2026-12-04 |
| **Title** | Library-level backport brief at publish; attach on intake and again before SNOW resolve |
| **Context** | Chuck / RA call for a once-per-Lightwell-build **backport brief** (methods changed, inputs that parse differently, new exceptions). Workshop had OSV + app-side adapt-plan analysis but no first-class brief artifact on the ServiceNow ticket. Attachment API landed on workshop `v2-main` (`846eecd`, multipart + base64 JSON + UI). |
| **Decision** | (1) Use the vendored snow-mock Attachment API from `v2-main` (not a parallel hand-roll). (2) `publish-remediation.sh` writes a markdown brief into ConfigMap `lightwell-backport-briefs` in `build-{guid}` (curated fixture for `org.json…rhlw-00003`; generic template otherwise). (3) Intake attaches the brief (+ link comment) on parent and children after ticket create. (4) `cicd-eda-bridge` re-attaches (idempotent by `file_name`) immediately before resolve so late publishes still land on the ticket. |
| **Consequences** | Chart sync rolls `snow-mock-code`/`snow-mock-static` + bridge + intake script. Full RA (Nemotron diff → MCP `get_brief`) remains future work — curated junction brief is enough for the lab. |
| **Relates** | [ADR-090](#adr-090--tekton-lifecycle-snow-close-out-apply-completion-note-plan-issue-close), [ADR-087](#adr-087--orgjson-junction-gav-must-be-the-hard-stop-jar) |

## ADR-090 — Tekton lifecycle: SNOW close-out, apply completion note, plan-issue close

| Field | Content |
|-------|---------|
| **Date** | 2026-12-04 |
| **Title** | Replace AO SNOW lifecycle; runner-owned Adaptation Complete; close plan issues on MR merge |
| **Context** | After AO/AAP unwiring, intake still opened SNOW parent/child tickets but nothing commented or Resolved them (`cicd-eda-bridge` ConfigMaps remained without Deployments gated on `drive=ao`). `/approve-plan` apply could Succeed without the “Adaptation Complete” issue note (agent-best-effort; idle-exit skip). Merged Renovate MRs left `lightwell-adapt-plan` issues open. Benefits green-path kicks often looked “triggered” while Nexus/TPA/Renovate hops were missing. |
| **Decision** | (1) Re-enable `cicd-eda-bridge` for `drive=tekton`: poll PaC push PipelineRuns, Argo Healthy, and GitLab merged MRs; comment/resolve snow-mock using intake’s `lightwell-snow-map` ConfigMap; close matching plan issues by `lightwell-adapt:…` marker. EDA POSTs off by default. (2) `adapt-plan-autonomous.sh` always posts Adaptation Complete (+ MR pointer) after verified apply/tweak push. (3) `verify-remediation-kickoff.sh` fails loud when Nexus jar or TPA blast for the expected app is missing. (4) Intake writes/updates `lightwell-snow-map` and WARNs on zero RenovateJobs. |
| **Consequences** | Chart must sync Deployments for the bridge; rebuild `sdlc-opencode` for completion notes. Supersedes operational dependence on ADR-036–049 AO lifecycle canvases for SNOW (docs remain historical). OpenSpec: `openspec/changes/remediation-lifecycle-gaps/`. |

## ADR-089 — adapt-plan issue carries OpenVEX

| Field | Value |
|---|---|
| **Status** | Accepted |
| **Date** | 2026-12-04 |
| **Title** | Attach OpenVEX on the plan issue (not only prose verdict) |
| **Context** | remIQ / rgctl already produce exploitability (+ optional `openvex` object). The plan issue held that as tables only. Operators want a portable attestation next to `/approve-plan` so scanners and later audits can reuse the same claim. |
| **Decision** | (1) `remiq_plan_issue_body.py` normalizes/synthesizes an OpenVEX 0.2 document from main-baseline analyze (product PURL = main GAV) and writes `openvex.json`. (2) Issue body gains an **OpenVEX** section (summary table + embedded JSON). (3) On **main**, run `rgctl vuln threat-model` → `threat-model.json`; upload and put a **Threat model** row at the bottom of the Verdict table linking that file; also `--attach` it. (4) `gitlab_api.py issue-create --attach` / `project-upload` for both files. (5) Attach to the **plan issue** (decision gate); MR attach deferred. |
| **Consequences** | Rebuild `sdlc-opencode`. Issue bodies grow; upload needs remIQ PAT with upload scope (same as notes). Threat-model without OSV still useful for DFD/STRIDE; hydrate `.rgctl/osv/` when CVE reachability is needed. Sandbox entrypoint is `/bin/sh` (ash): no bash arrays for `--attach`; do not `cp` threat-model onto itself under `$HOME/remiq-analysis` (`set -e` aborts before issue-create — seen on 2tj57 `adapt-28`). Image `sdlc-opencode-35`. |
| **Relates** | [ADR-083](#adr-083--remiq-deep-look-on-adapt-plan-tpa-osv--rgctl), [ADR-086](#adr-086--adapt-plan-deep-look-on-main--mr-already-fixed-report) |

## ADR-088 — apply progress is MR commits, not worktree dirt

| Field | Value |
|---|---|
| **Status** | Accepted (SCM `61a002f` + `sdlc-opencode-28` → `:v2-main`) |
| **Date** | 2026-12-04 |
| **Title** | Idle nudge / apply success must key off Renovate MR commits |
| **Context** | On 2tj57, `/approve-plan` for #11 ran `adapt-apply-7hllv` (MODE=apply, `mr_iid=25` hydrated). The LLM idled after exploratory reads with **no** edit/commit/push. The runner’s single “nudge if no progress” path uses `git status --porcelain`, but prep already ran `rgctl discover . --full`, which writes `.rgctl/` under the clone — porcelain is never empty, so the nudge is skipped and the PipelineRun still **Succeeded**. |
| **Decision** | (1) Record `PRE_APPLY_HEAD` after MR checkout. (2) “Progress” = `git rev-list --count PRE_APPLY_HEAD..HEAD` (not porcelain). (3) Exclude `.rgctl/` via `.git/info/exclude`. (4) Nudge once when ahead=0; if still ahead=0 after idle, **exit 8**. (5) Resolve GitLab MR `source_branch` via `mr-get`, **checkout that name** (never synthetic `mr-${IID}`), and `git push origin HEAD:<source_branch>`; refuse/fail if the push target looks like `mr-*` or remote SHA ≠ local HEAD. |
| **Consequences** | Without (5), local commits + `git push origin HEAD` published orphan `mr-N` while Renovate MR stayed unchanged (seen on 2tj57 !26). Image `sdlc-opencode-29`. Extends ADR-070 / ADR-082. |
| **Relates** | [ADR-070](#adr-070--build-pull-request-failure-adapt-plan-junction), [ADR-082](#adr-082--one-mr-adapt-plan-approve-on-issue) |

## ADR-087 — org.json junction GAV must be the hard-stop jar

| Field | Value |
|---|---|
| **Status** | Accepted |
| **Date** | 2026-12-04 |
| **Title** | Do not restamp upstream `org.json` for the adapt-plan junction |
| **Context** | `publish-remediation.sh` restamps upstream jars under `.rhlw` so Maven resolves and apps still run. For ADR-073 that made PaC green: Nexus `20220320.0.0.rhlw-00003` had the same `JSONML.class` as upstream, so `SwiftMessageParserIT.pathologicalNestingStillParses` passed and adapt-plan never fired. Docs already preferred the real hard-stop jar; the script did not enforce it. |
| **Decision** | (1) Vendor the nesting hard-stop binary at `remediation-helper/fixtures/org.json-json-20220320.0.0.rhlw-00003.jar` **and** mirror it as a Showroom Antora attachment (`content/modules/ROOT/attachments/` same basename). (2) For GAV `org.json:json:20220320` + suffix containing `rhlw-00003`, publish prefers `REMEDIATED_JAR` → local fixture / attachment sibling → `~/.m2` → **download from this tenant’s Showroom `_attachments/`** (Route `user-{guid}-showroom`), and **refuses** to restamp upstream. (3) Before upload, verify `JSONML.class` contains `Maximum nesting depth`. (4) Alias `adapt-plan` expands to that GAV + `CVE-2022-45688` so Showroom can `curl …/publish-remediation.sh \| bash -s -- adapt-plan`. Other GAVs may still restamp. |
| **Consequences** | Junction demos stay red until adapt. Students kick off the red path from Showroom without a checked-out `fixtures/` tree. Operators must keep helper fixture and Showroom attachment identical when the hard-stop build changes. Proven on `2tj57` MR !24 after replace: IT fails with depth 512 → adapt-plan started. |
| **Relates** | [ADR-073](#adr-073--wire-transfer-orgjson-adapt-plan-junction-fixture), [PIPELINE-FLOW.md](PIPELINE-FLOW.md) |

## ADR-086 — adapt-plan deep-look on main + MR already-fixed report

| Field | Value |
|---|---|
| **Status** | Accepted |
| **Date** | 2026-12-04 |
| **Title** | Plan issue from main deep-look; MR stock analysis for “already fixed” |
| **Context** | Analyzing the Renovate MR head with stock OSV early-exits `not_affected` (pom already at `fixed`), so the plan issue lost taint/boundaries. Rewriting `fixed`→`last_affected` on the MR head recovered reachability but mixed “what’s broken” with “what Renovate already did.” Operators want the plan to match a main-branch probe (#9) and a clear report of the pom-only MR delta. |
| **Decision** | (1) `MODE=plan` clones the **default branch (main)** and runs remIQ deep-look there (optional reachability rewrite + sink-first taint + `blast-radius --classify-boundary`) — that analysis fills Verdict / call sites / taint / boundaries / OpenSpec. (2) A second pass checks out the Renovate MR head and runs **stock** OSV analyze (no rewrite) plus pom/diff comparison → issue section **What the Renovate MR already fixed** (usually the version bump + `not_affected`). (3) Bundle `dependency.previous` = main version, `dependency.version` = MR proposed version. (4) Apply/tweak still implements on the Renovate MR ([ADR-082](#adr-082--one-mr-adapt-plan-approve-on-issue)). Shared runner: `remiq_deep_look.sh`. |
| **Consequences** | Plan Sandboxes run discover/analyze twice (longer). Issue body always distinguishes baseline vs MR. Rebuild `sdlc-opencode`. Amends ADR-083; clarifies ADR-085 reachability caveat. |
| **Relates** | [ADR-083](#adr-083--remiq-deep-look-on-adapt-plan-tpa-osv--rgctl), [ADR-085](#adr-085--publish-remediation-osv-enrichment--demo-sinks), [ADR-082](#adr-082--one-mr-adapt-plan-approve-on-issue) |

## ADR-083 — remIQ deep-look on adapt-plan (TPA OSV + rgctl)

| Field | Content |
|-------|---------|
| **Date** | 2026-12-04 |
| **Title** | Plan mode classifies the vulnerability before proposing adapts |
| **Context** | A red PaC run after a Renovate bump is not enough narrative for the lab: students need to see that remIQ took a deep look (advisory, reachability, blast, communities) before asking for `/approve-plan`. remIQ’s `remediation-orchestrate` does that with OSV + skills; Lightwell must keep **pom.xml** Renovate-owned. |
| **Decision** | (1) Failure bundles carry `dependency` + optional `cve_id` from the MR. (2) `MODE=plan` fetches OSV from tenant TPA when possible (`tpa_fetch_osv.py` + `oidc-cli`), runs remIQ deep-look, and lists TPA SBOM **affected communities**. **Baseline amended by [ADR-086](#adr-086--adapt-plan-deep-look-on-main--mr-already-fixed-report):** deep-look for the plan body is on **main**; MR head gets a stock pass for the already-fixed report. (3) The GitLab issue uses the remIQ section layout (Verdict, MR already-fixed, call sites, taint paths, wave plan, communities, exact test failures, OpenSpec tasks) — tasks never bump the pom. (4) Apply still pushes onto the same MR ([ADR-082](#adr-082--one-mr-adapt-plan-approve-on-issue)). Missing TPA/OSV is best-effort: issue still opens from CI failures. (5) Adapt Sandbox `imagePullPolicy: Always` so deep-look is not served from a stale `:v2-main` node cache. |
| **Consequences** | Plan Sandboxes need TPA URL + client credentials (synced `oidc-cli` into `sdlc-{guid}`). Plan runs longer (clone + `--full` graph, dual analyze after ADR-086). Rebuild `sdlc-opencode`; refresh `adapt-plan` Pipeline + re-seed Acme PaC. Extends ADR-070 / ADR-079 / ADR-082. |
| **Relates** | [ADR-070](#adr-070--build-pull-request-failure-adapt-plan-junction), [ADR-079](#adr-079--remiq-shaped-adapt-plan--rgctl-knowledge-graph), [ADR-082](#adr-082--one-mr-adapt-plan-approve-on-issue), [ADR-086](#adr-086--adapt-plan-deep-look-on-main--mr-already-fixed-report) |

## ADR-084 — Renovate regex versioning ignores `.0` padding before `.rhlw`

| Field | Content |
|-------|---------|
| **Date** | 2026-12-04 |
| **Title** | Intake RenovateJob versioning must treat `BASE` and `BASE.0.0.rhlw-N` as one compatibility line |
| **Context** | Renovate regex versioning refuses to compare versions with different `compatibility` captures. Intake used `^(?<compatibility>.*?)([.-]rhlw-…)`, so `20220320` and the ADR-073 fixture `20220320.0.0.rhlw-00003` were different lines and Renovate opened **no** MR. The mistaken restamp `20220320.rhlw-00003` shared compatibility and did open (green PaC). |
| **Decision** | Intake `versioningTemplate` is `regex:^(?<compatibility>.*?)(\.0)*([.-]rhlw-(?<major>\d+)(\.n(?<minor>\d+))?)?$` so zero-padding between the upstream base and `.rhlw-` does not change compatibility. Keep seeding the hard-stop jar as `20220320.0.0.rhlw-00003`. |
| **Consequences** | Existing RenovateJobs need the inline config refreshed (re-intake or patch). Without `lightwell-remediated` `maven-metadata.xml`, Maven lookups still miss the version — rebuild metadata after deletes. |
| **Relates** | [ADR-073](#adr-073--wire-transfer-orgjson-adapt-plan-junction-fixture) |

## ADR-085 — publish-remediation OSV enrichment + demo sinks

| Field | Content |
|-------|---------|
| **Date** | 2026-12-04 |
| **Title** | Tenant OSV from `publish-remediation.sh` must carry real severity and demo sink symbols |
| **Context** | Adapt-plan deep-look ([ADR-083](#adr-083--remiq-deep-look-on-adapt-plan-tpa-osv--rgctl)) fetches the Lightwell advisory from TPA and runs `rgctl vuln triage` / taint. The heredoc OSV used a hardcoded `C:H/I:H/A:H` CVSS, a single marketing reference, and no `affected_methods` — so triage left `symbol_coverage` unspecified and taint had no sink. Public Lightwell / GHSA for CVE-2022-45688 also omit JVM methods; mirroring them alone cannot unblock reachability. |
| **Decision** | (1) `build-osv-advisory.py` (sibling of `publish-remediation.sh`, embedded for `curl\|bash`) fetches CVE+GHSA from `api.osv.dev` and copies severity, aliases, references, and details into the RHLW document while keeping Lightwell `id`, `credits`, `database_specific.lightwell`, and `fixed: *.rhlw-*`. (2) Curated sink catalog for demo GAVs — today `org.json:json` → `JSONML.toJSONArray` / `toJSONObject` / `XML.toJSONObject` under `affected[].ecosystem_specific` (matches `SwiftMessageParser`). (3) On re-publish, POST then PUT the same `RHLW-*` id so existing tenants can refresh. |
| **Consequences** | Re-run publish with suffix `0.0.rhlw-00003` + explicit `CVE-2022-45688` so TPA holds sinks; then re-run adapt-plan. Generic publishes (jackson, commons-text) get correct CVSS/refs but still no sinks until catalog entries are added. **Reachability:** plan deep-look baselines **main** ([ADR-086](#adr-086--adapt-plan-deep-look-on-main--mr-already-fixed-report)); MR-head stock analyze is expected to early-exit `not_affected` and feeds the already-fixed report. Reachability rewrite / sink-first taint remain available on the main pass. Extends ADR-073 / ADR-083. |
| **Relates** | [ADR-073](#adr-073--wire-transfer-orgjson-adapt-plan-junction-fixture), [ADR-083](#adr-083--remiq-deep-look-on-adapt-plan-tpa-osv--rgctl) |

---

## ADR-082 — One-MR adapt-plan (approve on issue)

| Field | Content |
|-------|---------|
| **Date** | 2026-12-04 |
| **Title** | Plan issue is the only approval gate; adapts push onto the Renovate MR |
| **Context** | A second `lightwell/adapt-*` fix MR confused demos: reviewers chased two MRs, and GitLab attribution / Dev Spaces wiring assumed `Closes #N` on that fix branch. Users should stay on the Renovate bump MR while the plan lives in a linked issue. |
| **Decision** | (1) `MODE=plan` creates the plan issue, then posts an MR note linking to it and stating approval is **issue-only**. (2) `/approve-plan` and `/tweak-plan` remain on the issue (EventListener unchanged). (3) Apply/tweak checks out the Renovate MR head, implements under `src/main` / `src/test` / `REMEDIATION.md`, and `git push`es that branch — **no** `mr-create` / second MR. (4) Status notes go on the issue and the Renovate MR. (5) Post-apply re-failure → Dev Spaces when the Renovate MR fails again and a linked issue has `lightwell-adapt-applied` ([ADR-072](#adr-072--dev-spaces-on-adapt-plan-re-failure)). |
| **Consequences** | One MR to merge (pom bump + code adapt). Rebuild `sdlc-opencode` so runner/agent prompts match. Re-seed Acme PaC for re-fail detection. Legacy `lightwell/adapt-*` still treated as adapt re-fail. Extends ADR-070 / ADR-079. |
| **Relates** | [ADR-070](#adr-070--build-pull-request-failure-adapt-plan-junction), [ADR-072](#adr-072--dev-spaces-on-adapt-plan-re-failure), [ADR-079](#adr-079--remiq-shaped-adapt-plan--rgctl-knowledge-graph) |

---

## ADR-078 — PaC status links use OpenShift Console

| Field | Content |
|-------|---------|
| **Date** | 2026-12-03 |
| **Title** | Set Pipelines-as-Code `custom-console-*` to OpenShift Console PipelineRun URLs |
| **Context** | GitLab external pipeline / “view logs” links from PaC resolved to `https://dashboard.is.not.configured/` because `tekton-dashboard-url` and all `custom-console-*` settings on TektonConfig were empty. OpenShift auto-detect did not fill them on this cluster. |
| **Decision** | In the `rhads` `tektonconfig-patch` PostSync Job, set `custom-console-name` / `custom-console-url` / `custom-console-url-namespace` / `custom-console-url-pr-details` / `custom-console-url-pr-tasklog` to `https://console-openshift-console.{deployer.domain}` with PaC templates `{{ namespace }}`, `{{ pr }}`, `{{ task }}` on the `tekton.dev~v1~PipelineRun` console paths. |
| **Consequences** | New PaC runs post working console deep-links into GitLab. Existing PipelineRun annotations keep the old placeholder until re-run. Relates to ADR-017 (same patch Job). |
| **Status** | Done |

## Mapping to HANDOFF.md

| Handoff theme | ADR |
|---------------|-----|
| Tekton remediation control plane | ADR-069 |
| build-pull-request failure → adapt-plan (comment gate) | ADR-070 |
| Remove AO/AAP from project | ADR-071 |
| Dev Spaces on adapt re-failure | ADR-072 |
| Renovate `.0` padding vs `.rhlw` compatibility | ADR-084 |
| wire-transfer org.json junction fixture | ADR-073 |
| Acme app seeds from `v2-main` | ADR-074 |
| OpenCode image from `lw-sdlc-opencode` `v2-main` | ADR-075 |
| Syft OCI auth on push SBOM | ADR-076 |
| Dev Spaces factory links on Lightwell MRs | ADR-077 |
| PaC GitLab links → OpenShift Console | ADR-078 |
| remIQ-shaped adapt-plan + rgctl | ADR-079 |
| OpenCode image JDK 17 + Maven | ADR-080 |
| GitLab remIQ agent user for adapt-plan | ADR-081 |
| One-MR adapt-plan (approve on issue) | ADR-082 |
| remIQ deep-look (TPA OSV + rgctl) | ADR-083 |
| adapt-plan deep-look on main + MR already-fixed | ADR-086 |
| org.json junction hard-stop jar (no restamp) | ADR-087 |
| publish-remediation OSV enrichment + sinks | ADR-085 |
| No Lightwell credentials / inject later | ADR-001 |
| Dashboard off by default | ADR-002 |
| EDA JTs per org | ADR-003 |
| `opencodePermission: allow` | ADR-004 |
| Per-tenant sandboxes | ADR-005 |
| LiteLLM `qwen3-235b-a22b` (was `qwen3-235b`) | ADR-006 |
| Rulebook from `orchestrator.enabled` | ADR-007 |
| AO infra + tenant canvas | ADR-008 |
| SCM `rhpds/lw-sdlc-opencode` | ADR-009 |
| OpenCode image / Quay / CI | ADR-010 (superseded on-lab by ADR-013) |
| Fail-open gotcha | ADR-011 |
| Renovate for deterministic remediation | ADR-012 |
| Shared OpenCode build → integrated registry | ADR-013 |
| App-of-apps infra pattern | ADR-014 |
| Per-tenant GitLab groups with Acme apps | ADR-015 |
| Remediation MR body / risk class | ADR-032 |
| Trigger artifacts must match app poms | ADR-016 |
| Fake Lightwell / AgnosticV credentials | ADR-016 (contents); install still planned |
| Spec outlines still say Artifactory… | _(content debt, not an ADR)_ |
| TAS + Tekton Chains keyless signing | ADR-017 |
| Per-tenant TPA via Helm chart | ADR-018 |
| OCI container registry in Nexus | ADR-019 |
| PaC build pipelines per tenant | ADR-020 |
| Maven via Nexus group + Lightwell repos | ADR-021 |
| snow-mock comments + multi-app AO policy | ADR-022 |
| Classify candidates = TPA affected_repos only | ADR-023 |
| OpenCode idle wait via GET /session/status | ADR-024 |
| Drop EDA/AO legacy MR resume dual-Verifier | ADR-025 |
| Approval policy = condition (not switch) | ADR-026 |
| Impact already_current skips MR poll | ADR-027 |
| Multi-app AO path + Oct 16 hardening (rollup) | ADR-028 |
| OpenCode UI gate (web sessions visible) | ADR-029 |
| Renovate OIDC via Keycloak | ADR-030 |
| Showcase Nexus webhook trigger script | ADR-031 |
| Async CI/CD Approval gates + parent/child ITSM | ADR-033 (superseded park model → ADR-035) |
| Student merges needs_approval in GitLab | ADR-034 (superseded → ADR-035 all merges in GitLab) |
| Webhook-driven AO, no Approval nodes | ADR-035 |
| CI/CD → EDA bridge (PipelineRun + Argo) | ADR-036 |
| Single AO eda_trigger + type switch | ADR-037 (superseded) |
| Four AO workflows (start/merged/build/deploy) | ADR-038 (Build superseded → ADR-039) |
| Merged+Build poll PaC (retire Build WF) | ADR-039 |
| Start prep = one JT (Prepare Remediation) | ADR-040 |
| AO merges auto_approve after Verifier | ADR-041 |
| SNOW comments with MR / pipeline URLs | ADR-042 |
| OpenCode session deep links + summary | ADR-043 |
| snow-mock comment Markdown + autolink | ADR-044 |
| Deploy bridge signal keyed by Argo revision | ADR-045 |
| Deploy SNOW comments link Argo / Route / console | ADR-046 |
| Parent INC = top-level status + child links only | ADR-047 |
| Deploy finalize parent from lifecycle artifacts | ADR-048 |
| Deploy promote-scoped signal + finalize soft-skip | ADR-049 (amended by ADR-061) |
| Gate auto_approve on the PR check, inside the merge | ADR-050 |
| Script ConfigMap edits skip existing tenants (accepted) | ADR-051 |
| SNOW CVE titles ignore extra_var `unknown` | ADR-052 |
| Tenant AAP job logs need Controller org Auditor | ADR-053 |
| TPA request sizing to fit ten tenants | ADR-054 |
| GitLab blocks the merge until the pipeline passes | ADR-055 |
| Regression scan measured; green table is the gate | ADR-056 |
| Showroom terminal has no identity until `oc login` | ADR-057 |
| Tenant users see the agent's namespaces, read-only | ADR-058 |
| UI gate de-chunks responses ("b44" on the session page) | ADR-059 |
| Non-AO / Renovate promote → no AO Deploy | ADR-061 |
| ZT `runner` crashloop: content repo must ship `runtime-automation/` | ADR-062 |
| Module 2 publish → Start / Verifier crosstalk | ADR-063 |
| OpenCode question hang + unscoped MR poll | ADR-064 |
| OpenCode server is an agent-sandbox Sandbox | ADR-065 |
| Red Hat build of Agent Sandbox operator, not the upstream manifest | ADR-067 |
| Sandbox agent traces in cluster Tempo; tenant only exports | ADR-066 |
| TPA package search stays inside the 60s blast-radius client | ADR-068 |
| Module 3 procedural restructure (pending verification) | ADR-065 |
| V2 provisioning fixes (Helm comment, RBAC wave, heredoc, devspaces ns) | ADR-094 |
| Purl API for CVE discovery + Showroom host derivation | ADR-095 |
| Idempotent create-gitlab-tenant (skip if repo has commits) | ADR-096 |
| Snow parent/child UI + attachments API | ADR-097 |
| One-shot Renovate Job for intake (batch/v1 instead of CronJob) | ADR-098 |

## ADR-094 — V2 provisioning fixes

| Field | Content |
|-------|---------|
| **Date** | 2026-12-07 |
| **Title** | Fix four provisioning blockers on V2 clusters |
| **Context** | (1) rhads chart failed to render — a Helm comment contained `{{ namespace }}` which Helm parsed as a template expression. (2) `create-gitlab-tenant` (wave 1) wrote the remiq-agent PAT to `sdlc-{guid}` but the namespace and RBAC were at wave 2. (3) DevSpaces namespace was conditionally skipped for `user-` prefixed names but RBAC resources targeted it. (4) Devfile rewriter used a bash heredoc (`<<'PY'`) inside a YAML block scalar where the closing delimiter couldn't be at column 0. |
| **Decision** | (1) Remove `{{ }}` from the comment text. (2) Move sdlc namespace + Role/RoleBinding to wave 0. (3) Always create the devspaces namespace at wave 0. (4) Replace heredoc with single-line `python3 -c`. |
| **Consequences** | All four fixes are non-breaking. Existing clusters need a re-sync to pick them up. |

## ADR-095 — Purl API and Showroom host derivation

| Field | Content |
|-------|---------|
| **Date** | 2026-12-07 |
| **Title** | Use TPA purl API for CVE discovery; derive Showroom host from Nexus domain |
| **Context** | (1) `publish-remediation.sh` used free-text TPA search which missed packages whose titles differ from artifactId. (2) The org.json adapt-plan junction needs the real remediated JAR from Showroom, but `oc get route` fails because the tenant user lacks RBAC on the showroom namespace. |
| **Decision** | (1) Primary CVE query via `POST /api/v3/vulnerability/analyze` with purl, falling back to free-text. Captures CVSS/title metadata. Removed `[:10]` and `> 3` advisory limits. Table-formatted output. (2) Derive apps domain from `NEXUS_HOST` (strip first DNS label), construct Showroom URL as `showroom-${NAMESPACE}.${domain}`. |
| **Consequences** | Purl query is more precise. No RBAC needed for Showroom host discovery. |

## ADR-096 — Idempotent create-gitlab-tenant

| Field | Content |
|-------|---------|
| **Date** | 2026-12-07 |
| **Title** | Skip GitLab repo seed when the repo already has commits |
| **Context** | Every push to `v2-main` triggers an ArgoCD re-sync which re-runs `create-gitlab-tenant` (BeforeHookCreation hook). The job force-pushes the GitHub source, overwriting merged MRs and seed commits (.build-trigger, policy.json), causing open Renovate MRs to conflict. |
| **Decision** | Before cloning, check `GET /api/v4/projects/{id}/repository/commits?ref_name=main&per_page=1`. If the repo has commits, print "already seeded — skipping" and return 0. |
| **Consequences** | First provisioning still works (repo starts empty). Re-syncs during development no longer corrupt tenant repos. The `.build-trigger` job already had its own idempotency check. |

## ADR-097 — Snow parent/child UI and attachments

| Field | Content |
|-------|---------|
| **Date** | 2026-12-03 |
| **Title** | Add parent/child incident grouping and file attachments to Snow mock |
| **Context** | The Snow UI showed a flat incident list. Lightwell creates parent/child relationships (one parent per remediation GAV, one child per affected app). The relationship was invisible in the UI. Additionally, adapt-plan needs to attach backport briefs to tickets. |
| **Decision** | (1) Expandable parent/child grouping with triangle expanders, indented child cells, blue stripe, persisted expand state. (2) Parent/child links with truncated descriptions in detail view. (3) Attachment API (POST multipart or JSON base64, GET list, GET download). (4) `formatInlineMd` extended for relative path links. (5) `In Progress` added to `OPEN_STATES`. |
| **Consequences** | UI shows the remediation hierarchy clearly. Agents can attach analysis reports to tickets. |

## ADR-106 — Every PROD promotion is merged by a person

| Field | Content |
|-------|---------|
| **Date** | 2026-12-16 |
| **Title** | GitOps Promoter never merges PROD's promotion by itself |
| **Context** | PROD's promotion was merged by the Promoter for `auto_approve` applications and by a person for `needs_approval` ones. With LOW risk merge requests now merged by GitLab ([ADR-105](#adr-105--renovate-auto-merges-low-risk-lightwell-merge-requests)), a LOW remediation reached PROD with no person at all (tenant `dmn84`: merge to PROD in 3.5 minutes). |
| **Decision** | Every app's PromotionStrategy has `autoMerge: false` on `environment/<app>/prod`. QA stays automatic. PROD's promotion merge request in `acme-deployment` opens once QA is healthy (`argocd-health`) and Conforma passed (`conforma`), and a person merges it. The application policy's `approval` no longer changes the promotion. |
| **Consequences** | Each remediation, whatever its risk, stops before PROD for a person; QA shows the fix running first. EagleEye shows the PROD step as "Waiting for approval" with the promotion merge request. Snow children resolve on the application merge request's merge (ADR-100), not on PROD. |

## ADR-105 — Renovate auto-merges LOW risk Lightwell merge requests

| Field | Content |
|-------|---------|
| **Date** | 2026-12-16 |
| **Title** | A LOW risk application's Lightwell merge request is merged by GitLab once its pipeline succeeds |
| **Context** | Every Lightwell merge request waited for a person ([ADR-069](#adr-069--tekton-runs-are-the-remediation-control-plane)), also for applications whose policy says the change is low risk. The safety the person added is already in GitLab: `only_allow_merge_if_pipeline_succeeds` holds every merge request until `build-pull-request` (the validation table) is green, and a request with no pipeline yet is `ci_must_pass`. PROD is still held by Conforma. |
| **Decision** | `renovate_job()` adds `automerge`, `automergeType: pr` and `platformAutomerge` to the Renovate configuration when the application's `.lightwell/policy.json` has `riskClass: LOW`: Renovate sets GitLab's "merge when pipeline succeeds" when it opens the request. Any other risk class (HIGH, MEDIUM, none) is merged by a person, as before. The request's description says which. `report-generator-app` (owner `renovate`) is not concerned: the intake makes no Renovate Job for it. The intake script's ConfigMap is named by content hash, so tenants run the new script (the tenant application ignores ConfigMap data). |
| **Consequences** | A LOW risk remediation goes from publication to QA with no person: merge on a green pipeline, build, QA; PROD waits for a person ([ADR-106](#adr-106--every-prod-promotion-is-merged-by-a-person)). A failed validation is never merged and goes to the adapt-plan path as before. Module 3's low-risk section shows the request merging itself. GitLab refuses auto-merge until the request has a pipeline, and Renovate's default wait for one (~14 s) is shorter than Pipelines as Code's start (~1 min): the Job sets `RENOVATE_X_GITLAB_AUTO_MERGEABLE_CHECK_ATTEMPS=10` and `RENOVATE_X_GITLAB_MERGE_REQUEST_DELAY=1000` (waits up to ~6 min, stops as soon as the pipeline runs). If it still fails, the request stays open for a person (fails safe). |

## ADR-101 — MLflow from RHOAI as a second trace sink, via collector fan-out

| Field | Content |
|-------|---------|
| **Date** | 2026-12-11 |
| **Title** | OpenCode agent traces land in RHOAI MLflow as well as Tempo, by fanning out at the shared collector |
| **Context** | OpenCode and the adapt-plan sandbox already export OTLP to the shared `lightwell-collector`, which forwards to Tempo ([9045270](https://github.com/rhpds/lightwell-workshop/commit/9045270)). Tempo is a good span store but renders agent sessions as raw spans. MLflow, shipped as a DSC component by RHOAI 3.x, renders the same OTLP spans as agent traces and is the Red Hat-supported place to read them. The question was where to attach it. |
| **Decision** | Fan out at the **collector**, not at the agents. A second exporter `otlphttp/mlflow` is added beside `otlp/tempo` in the existing collector's traces pipeline, so **nothing in the tenant chart changes** — no agent is reconfigured and no new endpoint is handed to a tenant. New chart `automation/gitops/cluster/rhoai` installs rhods-operator (`stable-3.x` → 3.5.5) and a DataScienceCluster with `mlflowoperator` + `dashboard` Managed and the other 15 components explicitly `Removed`, plus the cluster-scoped singleton `MLflow` CR and its PostgreSQL. Infra Application `rhoai` at sync wave 2 — the **same** wave as `lightwell-observability`, deliberately, so a multi-minute RHOAI install does not park the platform behind it. Ordering is solved inside the chart instead: a PostSync hook retries until MLflow answers, creates the `lightwell-agents` experiment, and patches its id into the collector. No DSCI monitoring patch is shipped — unlike the upstream openclaw chart, the auto-created `default-dsci` went `Ready=True` here with COO in `openshift-operators`. |
| **Consequences** | Tempo keeps the cluster-wide view the Perses dashboard reads; MLflow gets the same spans. Exporters have independent queues, so MLflow being absent or unhealthy costs Tempo nothing — during a fresh provision the collector simply logs MLflow errors until the hook runs. Three couplings are now load-bearing and are commented at each site: (1) `lightwell-observability` labels its own namespace `mlflow.opendatahub.io/workspace=true`, without which **every** MLflow call 404s `Workspace not found` — so a 404 proves nothing about the path being right; (2) the collector template **deliberately does not render** `x-mlflow-experiment-id`, because `ignoreDifferences` + `RespectIgnoreDifferences` were measured to be insufficient — a sync reset a patched id back to the templated value, as `RespectIgnoreDifferences` does not protect a field the desired manifest declares. Omitting the key makes three-way merge preserve the hook's patch; `ignoreDifferences` is still needed so the undeclared live field does not read `OutOfSync`; (3) the rhoai chart writes into the observability chart's namespace. The header is never rendered empty either: MLflow treats empty as missing and 422s, which is loud and therefore acceptable, whereas `"0"` would be *accepted* (HTTP 200) and silently file every span under the Default experiment. There is no `x-mlflow-experiment-name` alternative. Added cost: ~1 CPU / ~3Gi and 30Gi of PVC. |

## ADR-100 — Bridge resolves Snow on MR merge, not ArgoCD Healthy

| Field | Content |
|-------|---------|
| **Date** | 2026-12-09 |
| **Title** | Snow resolution gated on Lightwell MR merge, not ArgoCD Healthy |
| **Context** | The bridge resolved Snow tickets when it saw a promote commit + ArgoCD Healthy. This fired for every promote — including seed builds and unrelated pushes — causing premature ticket resolution. The resolve logic ran outside the idempotency guard, spamming `snow resolve` on every 15s poll cycle. |
| **Decision** | Snow resolution moved from `scan_argo_app()` to `scan_merged_mrs()`. When a Lightwell MR merge is detected, the child ticket resolves. When all children in the snow-map are resolved, the parent resolves. `scan_argo_app()` stripped down to deploy comments only. Deleted `maybe_resolve_promoted_apps`, `deployment_health_for_app`, `deploy_paths_for_revision`, `deploy_signal_key` (~65 lines net reduction). Added `_resolved` set + `_check_resolve_parent()`. Also: bridge RBAC now includes `lightwell-backport-briefs` ConfigMap; GitLab group labels `lightwell/clean` (green, priority 2) and `lightwell/adapt` (red, priority 1) created at provisioning and auto-applied by `report-validation`; intake pipeline name prefix `lw-` → `lw-intake-`; `publish-remediation.sh` uses `oc replace` for backport brief ConfigMap. |
| **Consequences** | Seed builds and unrelated promotes cannot resolve tickets. Each child resolves independently on its MR merge. Parent resolves only when all children are done. Multi-app scenario (4 apps, 3 green + 1 adapt-plan) tested end to end: merging one green app resolves only its child, parent stays open. |

## ADR-099 — Multi-app org.json blast radius

| Field | Content |
|-------|---------|
| **Date** | 2026-12-08 |
| **Title** | Add three Quarkus apps to show multi-app blast radius in Module 3 |
| **Context** | The final demo scenario (org.json remediation) only affected `wire-transfer-svc`. To show the platform handling multiple affected apps simultaneously — some going green (auto-approve) and one going red (adapt-plan) — we need more apps that declare `org.json:json:20220320`. |
| **Decision** | Three new Quarkus 3.40.1 microservices: `wire-transfer-audit` (audit logging), `wire-transfer-notify` (notifications), `wire-transfer-compliance` (regulatory checks). All use `org.json` for JSON processing with shallow nesting only (tests pass with both original and remediated jar). Added to `appSeeds` in the tenant chart with `auto_approve`/`LOW` policy. `acme-deployment` chart updated with entries. GitHub repos at `redhat-ads-tech/*` with `main` + `v2-main` branches. PaC `build-pull-request.yaml` git `safe.directory` fix applied across all 6 app repos (container UID mismatch in report-validation step). |
| **Consequences** | Intake blast radius finds 4 apps (wire-transfer-svc + 3 new). Three auto-approve apps go green; wire-transfer-svc goes red and triggers adapt-plan. Total apps per tenant: 6 (3 original + 3 new). Resource impact: 3 extra Deployments (~256Mi each). Build time: Quarkus augmentation adds ~60s to `mvn verify` per app. |

## ADR-098 — One-shot Renovate Job for intake

| Field | Content |
|-------|---------|
| **Date** | 2026-12-08 |
| **Title** | Replace RenovateJob CR with a plain batch/v1 Job for intake-created MRs |
| **Context** | The intake created a `RenovateJob` CR (operator-managed CronJob) for each affected app. This required waiting up to 5 minutes for the next cron tick, and the bridge had to poll GitLab for the MR and then delete the CR. The operator dependency added complexity. |
| **Decision** | `renovate_job()` returns a `batch/v1 Job` with the same Renovate image and config. `ttlSecondsAfterFinished: 300` auto-cleans. `kube_apply_renovate_job()` uses the Jobs API (delete-then-create since Jobs are immutable). Bridge no longer deletes `RenovateJob` CRs — dead code removed. RBAC: `create`/`delete` added to `batch/jobs` in `renovatejob-manager` Role. Secret key: `RENOVATE_TOKEN` (not `token`). |
| **Consequences** | MR opens within seconds (no cron wait). No operator dependency for intake path. Module 2's cron RenovateJob still uses the operator (for the Renovate UI demo). The bridge's `scan_open_mrs_kill_renovate` is now tracking-only. |

## ADR-102 — OCI 1.1 referrers and operator-managed Chains audience

| Field | Content |
|-------|---------|
| **Date** | 2026-12-14 |
| **Title** | Switch Tekton Chains to sigstore-bundle format with operator-managed projected SA token |
| **Context** | Chains stored attestations under legacy `.sig`/`.att` tags alongside the image. The InstallerSet audience patch (Python scripts in `tektonconfig-patch-job.yaml`) raced with operator reconciliation and was fragile. Pipelines 1.24 ships Chains v0.29.x with `storage.oci.encoding-format: sigstore-bundle` support, and Nexus 3.94+ (cluster runs 3.96.4) supports the OCI 1.1 Referrers API natively. Conforma's `ec.oci.image_referrers` Rego builtin landed in RHTAS `stable-v1.4`, removing the last blocker. |
| **Decision** | (1) Add `storage.oci.encoding-format: sigstore-bundle` to the Chains TektonConfig CR patch. (2) Replace InstallerSet patching with the `options.deployments.tekton-chains-controller` block in the TektonConfig CR — the operator manages the projected SA token volume (audience `trusted-artifact-signer`, 600s expiry) directly. (3) Remove `tektoninstallersets` get/list/update from the patch Job's ClusterRole. (4) Link `nexus-push-credentials` to the `pipeline` SA in each `build-{guid}` namespace (`secrets-job.yaml`) so Chains can authenticate when pushing attestations as OCI referrers to tenant Nexus. (5) Grant `build-setup` SA get/update/patch on the `pipeline` SA for the linking step. |
| **Consequences** | Attestations are stored as OCI 1.1 referrers — discoverable by Conforma via `ec.oci.image_referrers` without tag-based fallback. No more InstallerSet race. `cosign tree` shows referrers; `cosign verify-attestation --type=slsaprovenance` validates against the cluster TUF root. Existing legacy `.att`/`.sig` attestations from prior builds are unaffected (still readable). The `nexus-push-credentials` link is idempotent — re-running the secrets job does not duplicate. Amends [ADR-017](#adr-017--keyless-signing-via-tas--tekton-chains). |

## ADR-103 — Pipeline-level results for PipelineRun attestation storage

| Field | Content |
|-------|---------|
| **Date** | 2026-12-14 |
| **Title** | Propagate IMAGE_URL and IMAGE_DIGEST as pipeline results so Chains stores PipelineRun attestations as OCI referrers |
| **Context** | Chains stores attestations as OCI referrers only when it can discover an image subject. For TaskRuns, `buildah` emits `IMAGE_URL` + `IMAGE_DIGEST` results — the `build-image` task attestation was stored correctly. But the PipelineRun attestation had no image subject because those results were not propagated to the pipeline level, so Chains wrote it only as an ephemeral annotation on the PipelineRun object. The PipelineRun attestation contains the full SLSA provenance for all tasks — exactly what Conforma policies need to verify that specific tasks ran and produced expected outputs. |
| **Decision** | Add `results` to the `pipelineSpec` in `build-push-to-main.yaml` across all 6 Acme app repos: `IMAGE_URL: $(tasks.build-image.results.IMAGE_URL)` and `IMAGE_DIGEST: $(tasks.build-image.results.IMAGE_DIGEST)`. `build-pull-request.yaml` is unchanged (no image build). |
| **Consequences** | Each image now has 3 OCI referrers: TaskRun SLSA provenance, PipelineRun SLSA provenance, and cosign signature. Conforma can discover and evaluate the PipelineRun attestation via `ec.oci.image_referrers`, verifying the full build pipeline (all 6 tasks) in a single policy evaluation. Verified on all 6 apps with `cosign verify-attestation --type=slsaprovenance`. |

## ADR-104 — GitLab rhlw-seed repo for remediation fixtures

| Field | Content |
|-------|---------|
| **Date** | 2026-12-15 |
| **Title** | Seed a public `rhlw-seed` repo per tenant for remediation JAR fixtures |
| **Context** | `publish-remediation.sh` resolved remediation JARs from local `fixtures/` directories, Showroom `_attachments/`, or `.m2` cache. The `curl \| bash` path (lab terminal) relied on Showroom serving the fixture, coupling content delivery to the lab guide infrastructure. The remediation seed data lives in `redhat-ads-tech/lb1815-lw-seed` on GitHub, which follows Maven repository layout (`{groupPath}/{artifactId}/{version}/{artifactId}-{version}.jar`). |
| **Decision** | (1) Add `rhlw-seed` as a per-tenant public GitLab project, seeded by `create-gitlab-tenant` from `rhlwSeed.repoURL` / `rhlwSeed.sourceRef` (configurable in `bootstrap-tenant/values.yaml`). Uses the existing `seed_app` function with `visibility: public`, `merge_gate: false`, outside the `appSeeds` range loop (no label priorities or adapt-plan webhooks). (2) `publish-remediation.sh` tries the tenant's GitLab `rhlw-seed` repo as priority #2 (after `REMEDIATED_JAR` env var, before local fixtures) using the raw file API. When the version directory exists in the seed repo, the script downloads and uploads **all** artifacts (jar, pom, sources, javadoc, SBOM, provenance, GPG signatures, checksums, maven-metadata.xml) to Nexus as-is — no generated POM, no restamp. This preserves the real Lightwell POM (with full dependencies and license), `.asc` signatures (used by the binary integrity MR check), and `.cyclonedx.json` / `.provenance.sigstore.json`. When the version is not in the seed repo, the script falls back to its previous behaviour (generated minimal POM with upstream license walk, restamped JAR, single-version metadata). (3) Remove `fetch_showroom_fixture()` — replaced by GitLab lookup. (4) Move `APPS_DOMAIN` derivation earlier (needed for GitLab host construction), remove duplicate in Part 2. |
| **Consequences** | Fixture resolution no longer depends on Showroom pods or local file paths. The GitLab repo is public (anonymous read), so no authentication is needed. The `rhlw-seed` repo is not in the `appSeeds` list — it has no policy, no webhooks, no label priorities. Adding new remediation fixtures means pushing to `redhat-ads-tech/lb1815-lw-seed` on GitHub; existing tenants pick up new content on their next provisioning (seed is idempotent — skips if commits exist). The full-seed path uploads all files from the GitLab version directory, so the generated POM no longer overwrites the real Lightwell POM and the maven-metadata.xml lists all versions instead of just the current one. |
