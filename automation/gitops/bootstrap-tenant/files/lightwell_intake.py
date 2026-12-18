"""One Lightwell rebuild: parent incident, blast radius, Renovate for platform apps.

The EventListener names the PipelineRun from pipeline_run_name(). A second
event for the same artifact and version collides with that name and does not
start another run.

Tekton runs this module as discrete Pipeline tasks (ADR-093) via INTAKE_STEP:
  create-parent | query-tpa | generate-brief | create-children | create-renovate
State is shared on the Pipeline workspace at STATE_DIR (default /workspace/state).
INTAKE_STEP=all keeps the legacy single-step path (tests / manual).
"""

from __future__ import annotations

import base64
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def pipeline_run_name(artifact: str, version: str) -> str:
    """DNS-1123 name. Keep in step with the CEL overlay on the EventListener."""
    art = re.sub(r"[^a-z0-9-]", "-", artifact.lower()).strip("-")[:20].strip("-")
    ver = re.sub(r"[^a-z0-9-]", "-", version.lower()).strip("-")[:30].strip("-")
    name = f"lw-intake-{art}-{ver}".strip("-")
    return name[:63].strip("-")


def event_key(guid: str, group: str, artifact: str, version: str) -> str:
    return f"{guid}:{group}:{artifact}:{version}"


def accept_event(version: str, key: str, existing_keys: set[str]) -> bool:
    if not version or "rhlw-" not in version:
        return False
    return key not in existing_keys


def purl_needle(group: str, artifact: str) -> str:
    return f"pkg:maven/{group}/{artifact}"


def affected_from_packages(packages_by_app: dict[str, str], group: str, artifact: str) -> list[str]:
    """packages_by_app maps an app name to the raw packages response body."""
    needle = purl_needle(group, artifact)
    return [app for app, body in packages_by_app.items() if needle in body]


@dataclass
class AppPolicy:
    name: str
    policy: dict | None
    valid: bool


@dataclass
class IntakePlan:
    ok: bool
    comment: str
    platform: list[AppPolicy] = field(default_factory=list)
    skipped: list[AppPolicy] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)
    error: str = ""


def plan_apps(found: list[AppPolicy]) -> IntakePlan:
    if not found:
        return IntakePlan(ok=False, comment="No applications in Trusted Profile Analyzer.", error="empty blast radius")
    platform: list[AppPolicy] = []
    skipped: list[AppPolicy] = []
    invalid: list[str] = []
    for app in found:
        if not app.valid or not app.policy:
            invalid.append(app.name)
            continue
        owner = app.policy.get("remediation_owner")
        if owner in ("platform", "ao"):  # ao = legacy alias
            platform.append(app)
        elif owner == "renovate":
            skipped.append(app)
        else:
            invalid.append(app.name)
    lines = ["Platform applications:"]
    if platform:
        for app in platform:
            lines.append(f"- {app.name} approval={app.policy.get('approval', '')}")
    else:
        lines.append("- (none)")
    if skipped:
        lines.append("Skipped Renovate-owned applications:")
        for app in skipped:
            lines.append(f"- {app.name}")
    if invalid:
        lines.append("Policy missing or invalid:")
        for name in invalid:
            lines.append(f"- {name}")
    ok = bool(platform) or (bool(skipped) and not invalid and not platform)
    # A renovate-only hit is a successful skip. Invalid-only, or a mix that
    # produced no platform app and no clean skip, fails the run.
    if invalid and not platform:
        ok = False
    if not platform and not skipped:
        ok = False
    error = "" if ok else "no platform application to remediate"
    return IntakePlan(ok=ok, comment="\n".join(lines), platform=platform, skipped=skipped, invalid=invalid, error=error)


def factory_url(
    factory_base: str,
    gitlab_web: str = "",
    group: str = "",
    app: str = "",
    branch: str = "",
    **_kwargs: str,
) -> str:
    """Dev Spaces factory URL that opens the app repo on the MR branch."""
    base = (factory_base or "").rstrip("/")
    web = (gitlab_web or "").rstrip("/")
    if not base or not web or not group or not app:
        return ""
    repo_url = f"{web}/{group}/{app}"
    if branch:
        return f"{base}/#{repo_url}/-/tree/{branch}"
    return f"{base}/#{repo_url}"


def automerges(risk_class: str) -> bool:
    """A LOW risk application's request is merged by GitLab once its pipeline succeeds
    (Renovate sets auto-merge when it opens it); every other one is merged by a person."""
    return (risk_class or "").strip().upper() == "LOW"


def _automerge_wait(risk_class: str) -> list[dict]:
    """How long Renovate waits for the request's pipeline before setting GitLab's auto-merge, which
    GitLab refuses until a pipeline runs. Its default (5 checks, 250 ms x attempt^2) gives up after
    ~14 s, before Pipelines as Code has started build-pull-request (about a minute after the request
    opens): 10 checks of 1 s x attempt^2 wait up to ~6 min, and stop as soon as it runs."""
    if not automerges(risk_class):
        return []
    return [
        {"name": "RENOVATE_X_GITLAB_AUTO_MERGEABLE_CHECK_ATTEMPS", "value": "10"},
        {"name": "RENOVATE_X_GITLAB_MERGE_REQUEST_DELAY", "value": "1000"},
    ]


def _pr_body(
    risk_class: str,
    approval: str,
    factory: str = "",
    app: str = "",
    branch: str = "{{{branchName}}}",
) -> str:
    """Note Renovate renders once per upgrade.

    prBodyTemplate only inserts named sections (header, notes, footer). The
    upgrade fields are available in prBodyNotes, which is that notes section.
    The risk class is already known from the application policy, so it is
    written literally.
    """
    risk_raw = risk_class or "NONE"
    risk_icons = {"HIGH": "🔴 HIGH", "CRITICAL": "🔴 CRITICAL", "LOW": "🟢 LOW", "NONE": "⚪ NONE"}
    risk = risk_icons.get(risk_raw.upper(), risk_raw)
    recorded = approval or "unspecified"
    merge = (
        "GitLab merges the request once the pipeline succeeds (risk class LOW)."
        if automerges(risk_class)
        else "A person merges the request."
    )
    parts = [
        "Lightwell rebuild of {{{depName}}} from {{{currentVersion}}} to {{{newVersion}}}.\n\n"
        "Renovate changed the dependency version. The pipeline measures that change. "
        f"{merge}\n\n"
        "<!-- lw:validation:start -->\n"
        "| Check | Status | Details |\n"
        "|---|---|---|\n"
        f"| Acme Inc. Risk Class | {risk} | Recorded from .lightwell/policy.json ({recorded}). |\n"
        "<!-- lw:validation:end -->\n\n"
        "<!-- lw:action:start -->\n"
        "<!-- lw:action:end -->\n\n"
        "```json\n"
        '{"artifact_id": "{{{depName}}}", "new_version": "{{{newVersion}}}", '
        '"old_version": "{{{currentVersion}}}"}\n'
        "```\n"
    ]
    if factory:
        parts.append(
            "\n---\n_To review or edit this change with OpenCode, "
            f"[open in Dev Spaces]({factory})._\n"
        )
    return "".join(parts)


def renovate_job(
    *,
    app: str,
    gitlab_group: str,
    namespace: str,
    gitlab_endpoint: str,
    nexus_host: str,
    nexus_password: str,
    gav: str,
    risk_class: str = "",
    approval: str = "",
    factory_base: str = "",
    gitlab_web: str = "",
) -> dict:
    """RenovateJob that does not extend the upstream preset's registry URL."""
    factory = factory_url(
        factory_base,
        gitlab_web,
        gitlab_group,
        app,
        branch="{{{branchName}}}",
    )
    config = {
        "onboarding": False,
        "requireConfig": "optional",
        "fetchChangeLogs": "off",
        "branchConcurrentLimit": 0,
        "prConcurrentLimit": 0,
        "prHourlyLimit": 0,
        "commitMessagePrefix": "[Lightwell]",
        "commitMessageExtra": "({{{newVersion}}})",
        "hostRules": [
            {
                "matchHost": nexus_host,
                "hostType": "maven",
                "username": "admin",
                "password": nexus_password,
            }
        ],
        "customManagers": [
            {
                "customType": "regex",
                "managerFilePatterns": ["/(^|/)pom\\.xml$/"],
                "matchStringsStrategy": "any",
                "matchStrings": [
                    "<groupId>(?<groupId>[^<]+)</groupId>\\s*<artifactId>(?<artifactId>[^<]+)</artifactId>\\s*<version>(?<currentValue>[^<${}]+)</version>"
                ],
                "depNameTemplate": "{{{groupId}}}:{{{artifactId}}}",
                "datasourceTemplate": "maven",
                "registryUrlTemplate": f"https://{nexus_host}/repository/maven-public",
                # (\.0)* so 20220320 and 20220320.0.0.rhlw-N share compatibility
                # (Renovate will not bump across different compatibility values).
                "versioningTemplate": "regex:^(?<compatibility>.*?)(\\.0)*([.-]rhlw-(?<major>\\d+)(\\.n(?<minor>\\d+))?)?$",
            }
        ],
        "packageRules": [{"matchPackageNames": ["com.acme.*:*"], "enabled": False}],
        "dockerfile": {"enabled": False},
        "github-actions": {"enabled": False},
        "prBodyNotes": [_pr_body(risk_class, approval, factory, app=app, branch="{{{branchName}}}")],
        "prBodyTemplate": "{{{notes}}}",
    }
    if automerges(risk_class):
        # GitLab's "merge when pipeline succeeds", set when the request is opened: the project only
        # merges once build-pull-request is green, so a failed validation is never merged
        config.update({"automerge": True, "automergeType": "pr", "platformAutomerge": True})
    encoded = json.dumps(config)
    if "github>lightwell" in encoded or "packages.redhat.com" in encoded:
        raise RuntimeError("Renovate config still points at the upstream registry")
    slug = re.sub(r"[^a-z0-9-]", "-", app.lower()).strip("-")[:40]
    return {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {
            "name": f"lw-{slug}",
            "namespace": namespace,
            "annotations": {"lightwell.intake/gav": gav},
        },
        "spec": {
            "backoffLimit": 2,
            "ttlSecondsAfterFinished": 300,
            "template": {
                "spec": {
                    "serviceAccountName": "renovate-runner",
                    "restartPolicy": "Never",
                    "containers": [
                        {
                            "name": "renovate",
                            "image": "ghcr.io/renovatebot/renovate:44.145.1",
                            "env": [
                                {"name": "RENOVATE_PLATFORM", "value": "gitlab"},
                                {"name": "RENOVATE_ENDPOINT", "value": gitlab_endpoint},
                                {
                                    "name": "RENOVATE_TOKEN",
                                    "valueFrom": {
                                        "secretKeyRef": {
                                            "name": "renovate-token",
                                            "key": "RENOVATE_TOKEN",
                                        }
                                    },
                                },
                                {
                                    "name": "RENOVATE_REPOSITORIES",
                                    "value": json.dumps([f"{gitlab_group}/{app}"]),
                                },
                                {"name": "RENOVATE_CONFIG", "value": encoded},
                                {"name": "LOG_LEVEL", "value": "info"},
                                *_automerge_wait(risk_class),
                            ],
                        }
                    ],
                },
            },
        },
    }


def _request(method: str, url: str, body: dict | None = None, headers: dict | None = None, form: str | None = None):
    data = None
    hdrs = dict(headers or {})
    if form is not None:
        data = form.encode()
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif body is not None:
        data = json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    ctx = ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=60) as resp:
            raw = resp.read().decode()
            return resp.status, raw
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def gitlab_policy(gitlab_url: str, token: str, project_path: str) -> tuple[dict | None, bool]:
    enc = urllib.parse.quote(project_path, safe="")
    file_enc = urllib.parse.quote(".lightwell/policy.json", safe="")
    url = f"{gitlab_url.rstrip('/')}/api/v4/projects/{enc}/repository/files/{file_enc}/raw?ref=main"
    status, raw = _request("GET", url, headers={"PRIVATE-TOKEN": token})
    if status == 404:
        return None, False
    if status != 200:
        return None, False
    try:
        return json.loads(raw), True
    except json.JSONDecodeError:
        return None, False


def tpa_access_token(token_url: str, client_id: str, client_secret: str) -> str:
    form = urllib.parse.urlencode(
        {"grant_type": "client_credentials", "client_id": client_id, "client_secret": client_secret}
    )
    status, raw = _request("POST", token_url, form=form)
    if status != 200:
        raise RuntimeError(f"TPA token request failed: HTTP {status}")
    token = json.loads(raw).get("access_token") or ""
    if not token:
        raise RuntimeError("TPA token response had no access_token")
    return token


def tpa_affected(tpa_url: str, token: str, group: str, artifact: str, app_names: list[str]) -> list[str]:
    headers = {"Authorization": f"Bearer {token}"}
    bodies: dict[str, str] = {}
    for app in app_names:
        query = urllib.parse.urlencode({"q": f"name={app}", "sort": "ingested:desc", "limit": "1"})
        status, raw = _request("GET", f"{tpa_url.rstrip('/')}/api/v3/sbom?{query}", headers=headers)
        if status != 200:
            continue
        payload = json.loads(raw)
        items = payload.get("items") or payload.get("result") or []
        if isinstance(items, dict):
            items = items.get("items") or []
        if not items:
            continue
        sbom_id = items[0].get("id") or items[0].get("sbom_id")
        if not sbom_id:
            continue
        pkg_q = urllib.parse.urlencode({"q": artifact})
        pstatus, praw = _request(
            "GET",
            f"{tpa_url.rstrip('/')}/api/v3/sbom/{sbom_id}/packages?{pkg_q}",
            headers=headers,
        )
        if pstatus == 200:
            bodies[app] = praw
    return affected_from_packages(bodies, group, artifact)


def snow_create(snow_url: str, payload: dict) -> str:
    status, raw = _request("POST", f"{snow_url.rstrip('/')}/api/v1/incidents", payload)
    if status not in (200, 201):
        raise RuntimeError(f"snow create failed: HTTP {status} {raw}")
    return json.loads(raw)["result"]["number"]


def snow_comment(snow_url: str, number: str, text: str) -> None:
    status, raw = _request(
        "POST",
        f"{snow_url.rstrip('/')}/api/v1/incidents/{number}/comments",
        {"comment": text, "created_by": "lightwell-intake"},
    )
    if status not in (200, 201):
        raise RuntimeError(f"snow comment failed: HTTP {status} {raw}")


def brief_configmap_key(group: str, artifact: str, version: str) -> str:
    """ConfigMap data key for a backport brief (ADR-091 / ADR-093)."""
    return f"{group}_{artifact}_{version}.md"


def state_dir() -> Path:
    return Path(os.environ.get("STATE_DIR", "/workspace/state"))


def load_state() -> dict[str, Any]:
    path = state_dir() / "intake.json"
    if not path.is_file():
        raise RuntimeError(f"intake state missing: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any]) -> None:
    d = state_dir()
    d.mkdir(parents=True, exist_ok=True)
    path = d / "intake.json"
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"state → {path}")


def write_result(name: str, value: str) -> None:
    """Tekton result file when RESULTS_DIR is set."""
    root = os.environ.get("RESULTS_DIR", "")
    if not root:
        return
    path = Path(root) / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def kube_read_backport_brief(namespace: str, key: str) -> str | None:
    base = os.environ.get("KUBERNETES_API", "https://kubernetes.default.svc")
    url = f"{base}/api/v1/namespaces/{namespace}/configmaps/lightwell-backport-briefs"
    status, raw = _kube("GET", url)
    if status != 200:
        return None
    try:
        data = (json.loads(raw).get("data") or {})
    except (json.JSONDecodeError, TypeError, AttributeError):
        return None
    text = data.get(key)
    return text if isinstance(text, str) and text.strip() else None


def kube_write_backport_brief(namespace: str, key: str, body: str) -> None:
    """Create/update lightwell-backport-briefs ConfigMap data[key]."""
    base = os.environ.get("KUBERNETES_API", "https://kubernetes.default.svc")
    name = "lightwell-backport-briefs"
    url = f"{base}/api/v1/namespaces/{namespace}/configmaps/{name}"
    status, existing = _kube("GET", url)
    data: dict[str, str] = {}
    resource_version = None
    if status == 200:
        try:
            cm = json.loads(existing)
            data = dict(cm.get("data") or {})
            resource_version = cm["metadata"]["resourceVersion"]
        except (json.JSONDecodeError, KeyError, TypeError):
            data = {}
    data[key] = body
    manifest: dict[str, Any] = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {
            "name": name,
            "namespace": namespace,
            "labels": {"app.kubernetes.io/name": "lightwell-backport-briefs"},
        },
        "data": data,
    }
    if resource_version:
        manifest["metadata"]["resourceVersion"] = resource_version
        applied, detail = _kube("PUT", url, manifest)
    else:
        applied, detail = _kube(
            "POST", f"{base}/api/v1/namespaces/{namespace}/configmaps", manifest
        )
    if applied not in (200, 201):
        raise RuntimeError(f"brief ConfigMap apply failed: HTTP {applied} {detail}")
    print(f"brief ConfigMap {namespace}/{name} key={key} ({len(body)} bytes)")


def fetch_osv_enrichment(group: str, artifact: str) -> dict[str, Any]:
    """Best-effort OSV query for maven GAV (online fallback when TPA is thin)."""
    payload = {
        "package": {
            "ecosystem": "Maven",
            "name": f"{group}:{artifact}",
        }
    }
    try:
        status, raw = _request("POST", "https://api.osv.dev/v1/query", payload)
    except Exception as exc:  # noqa: BLE001
        print(f"WARN: osv.dev query failed: {exc}", file=sys.stderr)
        return {}
    if status != 200:
        print(f"WARN: osv.dev HTTP {status}", file=sys.stderr)
        return {}
    try:
        vulns = json.loads(raw).get("vulns") or []
    except (json.JSONDecodeError, TypeError, AttributeError):
        return {}
    if not vulns:
        return {}
    v0 = vulns[0] if isinstance(vulns[0], dict) else {}
    aliases = v0.get("aliases") or []
    cves = [a for a in aliases if isinstance(a, str) and a.startswith("CVE-")]
    summary = str(v0.get("summary") or v0.get("details") or "")[:500]
    sev = ""
    for s in v0.get("severity") or []:
        if isinstance(s, dict) and s.get("score"):
            sev = str(s.get("score"))
            break
    return {
        "id": v0.get("id") or "",
        "cve": cves[0] if cves else "",
        "aliases": aliases,
        "summary": summary,
        "severity": sev,
        "vuln_count": len(vulns),
    }


def build_backport_brief(
    *,
    group: str,
    artifact: str,
    version: str,
    affected_apps: list[dict[str, Any]],
    osv: dict[str, Any] | None = None,
) -> str:
    """Library-level brief with TPA blast apps + optional OSV enrichment (ADR-093)."""
    gav = f"{group}:{artifact}:{version}"
    osv = osv or {}
    cve = str(osv.get("cve") or "see TPA / OSV advisory")
    osv_id = str(osv.get("id") or "")
    summary = str(osv.get("summary") or "").strip()
    severity = str(osv.get("severity") or "")
    lines = [
        f"# Backport brief — `{gav}`",
        "",
        "Generated at **intake** after Trusted Profile Analyzer blast-radius "
        "(ADR-093). Publish-time fixtures still override when present.",
        "",
        "## Coordinates",
        "",
        "| Field | Value |",
        "|-------|-------|",
        f"| Remediated | `{gav}` |",
        f"| CVE | {cve} |",
    ]
    if osv_id:
        lines.append(f"| OSV | {osv_id} |")
    if severity:
        lines.append(f"| Severity | {severity} |")
    lines.extend(["", "## Advisory summary", ""])
    lines.append(summary or "_No OSV summary available — check TPA advisories for this GAV._")
    lines.extend(
        [
            "",
            "## Affected applications (TPA)",
            "",
            "| Application | remediation_owner | approval | risk |",
            "|-------------|-------------------|----------|------|",
        ]
    )
    if not affected_apps:
        lines.append("| _(none in blast radius)_ | | | |")
    else:
        for app in affected_apps:
            name = app.get("name") or ""
            owner = app.get("remediation_owner") or app.get("owner") or ""
            approval = app.get("approval") or ""
            risk = app.get("riskClass") or app.get("risk") or ""
            lines.append(f"| `{name}` | {owner} | {approval} | {risk} |")
    lines.extend(
        [
            "",
            "## What to re-check",
            "",
            "- Confirm the remediated coordinate is what the app resolves at build time.",
            "- Review call sites for methods / inputs that change behaviour under the rebuild.",
            "- Prefer catching new failure modes at the app boundary rather than asserting "
            "the old unsafe contract in tests.",
            "",
        ]
    )
    return "\n".join(lines)


def snow_list_attachments(snow_url: str, number: str) -> list[dict]:
    status, raw = _request(
        "GET", f"{snow_url.rstrip('/')}/api/v1/incidents/{number}/attachments"
    )
    if status != 200:
        return []
    try:
        result = json.loads(raw).get("result") or []
    except (json.JSONDecodeError, TypeError, AttributeError):
        return []
    return result if isinstance(result, list) else []


def snow_attach_file(
    snow_url: str,
    number: str,
    *,
    file_name: str,
    content: str,
    content_type: str = "text/markdown",
    uploaded_by: str = "lightwell.ao",
) -> str | None:
    """Upload (or reuse) an attachment; return sys_id."""
    for item in snow_list_attachments(snow_url, number):
        if isinstance(item, dict) and item.get("file_name") == file_name and item.get("sys_id"):
            return str(item["sys_id"])
    payload = {
        "file_name": file_name,
        "content_type": content_type,
        "data": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        "uploaded_by": uploaded_by,
    }
    status, raw = _request(
        "POST",
        f"{snow_url.rstrip('/')}/api/v1/incidents/{number}/attachments",
        payload,
    )
    if status not in (200, 201):
        print(f"WARN: snow attach failed: HTTP {status} {raw}", file=sys.stderr)
        return None
    try:
        return str(json.loads(raw)["result"]["sys_id"])
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        print(f"WARN: snow attach response parse failed: {exc}", file=sys.stderr)
        return None


def snow_attach_brief_with_comment(
    snow_url: str,
    number: str,
    *,
    file_name: str,
    content: str,
    created_by: str = "lightwell-intake",
) -> bool:
    sys_id = snow_attach_file(
        snow_url,
        number,
        file_name=file_name,
        content=content,
        uploaded_by=created_by,
    )
    if not sys_id:
        return False
    link = f"/api/v1/incidents/{number}/attachments/{sys_id}"
    snow_comment(
        snow_url,
        number,
        f"Backport brief attached: [{file_name}]({link})",
    )
    return True


def _kube(method: str, url: str, body: dict | None = None) -> tuple[int, str]:
    token_path = "/var/run/secrets/kubernetes.io/serviceaccount/token"
    ca = "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
    with open(token_path, encoding="utf-8") as fh:
        token = fh.read().strip()
    ctx = ssl.create_default_context(cafile=ca) if os.path.exists(ca) else ssl._create_unverified_context()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, context=ctx, timeout=60) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def kube_secret(namespace: str, name: str, key: str) -> str:
    base = os.environ.get("KUBERNETES_API", "https://kubernetes.default.svc")
    status, raw = _kube("GET", f"{base}/api/v1/namespaces/{namespace}/secrets/{name}")
    if status != 200:
        raise RuntimeError(f"secret {namespace}/{name} failed: HTTP {status}")
    encoded = json.loads(raw)["data"][key]
    return base64.b64decode(encoded).decode()


def kube_apply_renovate_job(manifest: dict) -> None:
    """Create a one-shot Renovate Job. Deletes any existing Job with the same
    name first (Jobs are immutable once created)."""
    ns = manifest["metadata"]["namespace"]
    name = manifest["metadata"]["name"]
    base = os.environ.get("KUBERNETES_API", "https://kubernetes.default.svc")
    root = f"{base}/apis/batch/v1/namespaces/{ns}/jobs"
    # Delete existing Job if present (Jobs are immutable; can't PUT).
    status, _ = _kube("GET", f"{root}/{name}")
    if status == 200:
        _kube("DELETE", f"{root}/{name}", {"propagationPolicy": "Background"})
        print(f"  deleted existing Job {ns}/{name}")
        import time
        time.sleep(2)
    applied, detail = _kube("POST", root, manifest)
    if applied not in (200, 201):
        raise RuntimeError(f"Renovate Job create failed: HTTP {applied} {detail}")


def kube_write_snow_map(
    *,
    namespace: str,
    guid: str,
    gav: str,
    parent: str,
    children: dict[str, str],
) -> None:
    """Persist parent/child INC numbers for the lifecycle bridge (ADR-090)."""
    base = os.environ.get("KUBERNETES_API", "https://kubernetes.default.svc")
    name = "lightwell-snow-map"
    url = f"{base}/api/v1/namespaces/{namespace}/configmaps/{name}"
    status, existing = _kube("GET", url)
    payload: dict = {
        "guid": guid,
        "parent": parent,
        "children": children,
        "gav": gav,
        "gavs": {},
    }
    if status == 200:
        try:
            prev = json.loads(
                (json.loads(existing).get("data") or {}).get("map.json") or "{}"
            )
            if isinstance(prev, dict):
                gavs = prev.get("gavs") if isinstance(prev.get("gavs"), dict) else {}
                payload["gavs"] = dict(gavs)
        except (json.JSONDecodeError, TypeError, AttributeError):
            pass
    payload["gavs"][gav] = {"parent": parent, "children": children}
    body = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {
            "name": name,
            "namespace": namespace,
            "labels": {"app.kubernetes.io/name": "lightwell-snow-map"},
        },
        "data": {"map.json": json.dumps(payload, separators=(",", ":"))},
    }
    if status == 200:
        body["metadata"]["resourceVersion"] = json.loads(existing)["metadata"][
            "resourceVersion"
        ]
        applied, detail = _kube("PUT", url, body)
    else:
        applied, detail = _kube(
            "POST", f"{base}/api/v1/namespaces/{namespace}/configmaps", body
        )
    if applied not in (200, 201):
        raise RuntimeError(f"snow-map ConfigMap apply failed: HTTP {applied} {detail}")
    print(f"snow-map {namespace}/{name} parent={parent} children={children}")


@dataclass
class IntakeResult:
    ok: bool
    parent: str
    children: dict[str, str]
    jobs: list[dict]
    comment: str
    error: str = ""


def run_intake(
    *,
    guid: str,
    group: str,
    artifact: str,
    version: str,
    app_names: list[str],
    gitlab_group: str,
    gitlab_url: str,
    gitlab_token: str,
    tpa_url: str,
    tpa_token: str,
    snow_url: str,
    renovate_namespace: str,
    gitlab_endpoint: str,
    nexus_host: str,
    nexus_password: str,
    factory_base: str = "",
) -> IntakeResult:
    gav = f"{group}:{artifact}:{version}"
    parent = snow_create(
        snow_url,
        {
            "short_description": f"[Lightwell] {gav}",
            "description": f"Lightwell rebuild {gav} for tenant {guid}",
            "caller_id": "lightwell-intake",
            "guid": guid,
            "cmdb_ci": artifact,
        },
    )
    affected = tpa_affected(tpa_url, tpa_token, group, artifact, app_names)
    found: list[AppPolicy] = []
    for app in affected:
        policy, valid = gitlab_policy(gitlab_url, gitlab_token, f"{gitlab_group}/{app}")
        found.append(AppPolicy(app, policy, valid))
    decision = plan_apps(found)
    snow_comment(snow_url, parent, decision.comment)
    brief_key = brief_configmap_key(group, artifact, version)
    brief_body = kube_read_backport_brief(f"build-{guid}", brief_key)
    if brief_body:
        try:
            snow_attach_brief_with_comment(
                snow_url, parent, file_name=brief_key, content=brief_body
            )
            print(f"attached backport brief {brief_key} → {parent}")
        except Exception as exc:  # noqa: BLE001 — ticket must still proceed
            print(f"WARN: brief attach on parent failed: {exc}", file=sys.stderr)
    else:
        print(
            f"WARN: no backport brief at build-{guid}/lightwell-backport-briefs "
            f"key={brief_key} (publish should store it)",
            file=sys.stderr,
        )
    if not decision.ok:
        return IntakeResult(False, parent, {}, [], decision.comment, decision.error)
    children: dict[str, str] = {}
    jobs: list[dict] = []
    for app in decision.platform:
        number = snow_create(
            snow_url,
            {
                "short_description": f"[Lightwell] {app.name} {gav}",
                "description": f"Remediate {app.name} for {gav}",
                "caller_id": "lightwell-intake",
                "guid": guid,
                "cmdb_ci": app.name,
                "parent_incident": parent,
            },
        )
        children[app.name] = number
        if brief_body:
            try:
                snow_attach_brief_with_comment(
                    snow_url, number, file_name=brief_key, content=brief_body
                )
            except Exception as exc:  # noqa: BLE001
                print(
                    f"WARN: brief attach on child {number} failed: {exc}",
                    file=sys.stderr,
                )
        jobs.append(
            renovate_job(
                app=app.name,
                gitlab_group=gitlab_group,
                namespace=renovate_namespace,
                gitlab_endpoint=gitlab_endpoint,
                nexus_host=nexus_host,
                nexus_password=nexus_password,
                gav=gav,
                risk_class=str((app.policy or {}).get("riskClass") or ""),
                approval=str((app.policy or {}).get("approval") or ""),
                factory_base=factory_base,
                gitlab_web=gitlab_url,
            )
        )
    return IntakeResult(True, parent, children, jobs, decision.comment)


def _env_ctx() -> dict[str, Any]:
    return {
        "guid": os.environ["GUID"],
        "group": os.environ["GROUP"],
        "artifact": os.environ["ARTIFACT"],
        "version": os.environ["VERSION"],
        "app_names": [a for a in os.environ["APP_NAMES"].split(",") if a],
        "gitlab_group": os.environ["GITLAB_GROUP"],
        "gitlab_url": os.environ["GITLAB_URL"],
        "gitlab_token": os.environ["GITLAB_TOKEN"],
        "tpa_url": os.environ["TPA_URL"],
        "snow_url": os.environ["SNOW_URL"],
        "renovate_namespace": os.environ["RENOVATE_NAMESPACE"],
        "gitlab_endpoint": os.environ["GITLAB_ENDPOINT"],
        "nexus_host": os.environ["NEXUS_HOST"],
        "nexus_password": os.environ.get("NEXUS_ADMIN_PASSWORD")
        or kube_secret(os.environ["NEXUS_SECRET_NAMESPACE"], "nexus-admin-secret", "password"),
        "factory_base": os.environ.get("FACTORY_BASE", ""),
    }


def step_create_parent() -> None:
    ctx = _env_ctx()
    gav = f"{ctx['group']}:{ctx['artifact']}:{ctx['version']}"
    print(f"=== create-parent {gav} ===")
    parent = snow_create(
        ctx["snow_url"],
        {
            "short_description": f"[Lightwell] {gav}",
            "description": f"Lightwell rebuild {gav} for tenant {ctx['guid']}",
            "caller_id": "lightwell-intake",
            "guid": ctx["guid"],
            "cmdb_ci": ctx["artifact"],
        },
    )
    print(f"parent incident {parent}")
    save_state(
        {
            "guid": ctx["guid"],
            "group": ctx["group"],
            "artifact": ctx["artifact"],
            "version": ctx["version"],
            "gav": gav,
            "parent": parent,
            "ok": False,
            "comment": "",
            "error": "",
            "platform": [],
            "skipped": [],
            "invalid": [],
            "children": {},
            "brief_key": brief_configmap_key(ctx["group"], ctx["artifact"], ctx["version"]),
        }
    )
    write_result("parent", parent)


def step_query_tpa() -> None:
    ctx = _env_ctx()
    state = load_state()
    print(f"=== query-tpa parent={state.get('parent')} ===")
    token = tpa_access_token(
        os.environ["KC_TOKEN_URL"],
        os.environ["TPA_CLIENT_ID"],
        os.environ["TPA_CLIENT_SECRET"],
    )
    affected = tpa_affected(
        ctx["tpa_url"], token, ctx["group"], ctx["artifact"], ctx["app_names"]
    )
    print(f"TPA affected: {affected or '(none)'}")
    found: list[AppPolicy] = []
    for app in affected:
        policy, valid = gitlab_policy(
            ctx["gitlab_url"], ctx["gitlab_token"], f"{ctx['gitlab_group']}/{app}"
        )
        found.append(AppPolicy(app, policy, valid))
        print(
            f"  policy {app}: valid={valid} owner={(policy or {}).get('remediation_owner')}"
        )
    decision = plan_apps(found)
    snow_comment(ctx["snow_url"], state["parent"], decision.comment)
    print(decision.comment)
    state["ok"] = decision.ok
    state["comment"] = decision.comment
    state["error"] = decision.error
    state["platform"] = [
        {
            "name": a.name,
            "remediation_owner": (a.policy or {}).get("remediation_owner") or "platform",
            "approval": (a.policy or {}).get("approval") or "",
            "riskClass": (a.policy or {}).get("riskClass") or "",
        }
        for a in decision.platform
    ]
    state["skipped"] = [{"name": a.name} for a in decision.skipped]
    state["invalid"] = list(decision.invalid)
    save_state(state)
    write_result("ok", "true" if decision.ok else "false")
    write_result("comment", decision.comment[:4096])
    if not decision.ok:
        # Do not fail the TaskRun here — generate-brief still attaches on the
        # parent; create-children/renovate no-op; create-renovate exits non-zero.
        print(f"plan not ok: {decision.error}", file=sys.stderr)


def step_generate_brief() -> None:
    ctx = _env_ctx()
    state = load_state()
    brief_key = state.get("brief_key") or brief_configmap_key(
        ctx["group"], ctx["artifact"], ctx["version"]
    )
    ns = f"build-{ctx['guid']}"
    print(f"=== generate-brief key={brief_key} ===")
    brief_body = kube_read_backport_brief(ns, brief_key)
    src = "publish ConfigMap"
    if not brief_body:
        osv = fetch_osv_enrichment(ctx["group"], ctx["artifact"])
        if osv:
            print(
                f"OSV enrichment: id={osv.get('id')} cve={osv.get('cve')} "
                f"vulns={osv.get('vuln_count')}"
            )
        else:
            print("OSV enrichment: (none)")
        apps = list(state.get("platform") or []) + [
            {**s, "remediation_owner": "renovate"} for s in (state.get("skipped") or [])
        ]
        brief_body = build_backport_brief(
            group=ctx["group"],
            artifact=ctx["artifact"],
            version=ctx["version"],
            affected_apps=apps,
            osv=osv,
        )
        src = "intake-generated"
        try:
            kube_write_backport_brief(ns, brief_key, brief_body)
        except Exception as exc:  # noqa: BLE001
            print(f"WARN: brief ConfigMap write failed: {exc}", file=sys.stderr)
    print(f"brief source: {src} ({len(brief_body)} bytes)")
    (state_dir() / "brief.md").write_text(brief_body, encoding="utf-8")
    state["brief_key"] = brief_key
    save_state(state)
    parent = state.get("parent") or ""
    if parent:
        try:
            if snow_attach_brief_with_comment(
                ctx["snow_url"], parent, file_name=brief_key, content=brief_body
            ):
                print(f"attached brief → {parent}")
            else:
                print(f"WARN: brief attach on parent {parent} failed", file=sys.stderr)
        except Exception as exc:  # noqa: BLE001
            print(f"WARN: brief attach on parent failed: {exc}", file=sys.stderr)


def step_create_children() -> None:
    ctx = _env_ctx()
    state = load_state()
    if not state.get("ok"):
        print("skip create-children: plan not ok")
        return
    gav = state["gav"]
    brief_key = state.get("brief_key") or ""
    brief_path = state_dir() / "brief.md"
    brief_body = brief_path.read_text(encoding="utf-8") if brief_path.is_file() else ""
    print(f"=== create-children platform={len(state.get('platform') or [])} ===")
    children: dict[str, str] = {}
    for app in state.get("platform") or []:
        name = app["name"]
        number = snow_create(
            ctx["snow_url"],
            {
                "short_description": f"[Lightwell] {name} {gav}",
                "description": f"Remediate {name} for {gav}",
                "caller_id": "lightwell-intake",
                "guid": ctx["guid"],
                "cmdb_ci": name,
                "parent_incident": state["parent"],
            },
        )
        children[name] = number
        print(f"child {name} → {number}")
        if brief_body and brief_key:
            try:
                snow_attach_brief_with_comment(
                    ctx["snow_url"], number, file_name=brief_key, content=brief_body
                )
            except Exception as exc:  # noqa: BLE001
                print(f"WARN: brief attach on child {number} failed: {exc}", file=sys.stderr)
    state["children"] = children
    save_state(state)
    write_result("children", json.dumps(children))


def step_create_renovate() -> None:
    ctx = _env_ctx()
    state = load_state()
    if not state.get("ok"):
        print("skip create-renovate: plan not ok")
        return
    gav = state["gav"]
    print(f"=== create-renovate children={state.get('children')} ===")
    jobs_created = 0
    for app in state.get("platform") or []:
        job = renovate_job(
            app=app["name"],
            gitlab_group=ctx["gitlab_group"],
            namespace=ctx["renovate_namespace"],
            gitlab_endpoint=ctx["gitlab_endpoint"],
            nexus_host=ctx["nexus_host"],
            nexus_password=ctx["nexus_password"],
            gav=gav,
            risk_class=str(app.get("riskClass") or ""),
            approval=str(app.get("approval") or ""),
            factory_base=ctx["factory_base"],
            gitlab_web=ctx["gitlab_url"],
        )
        kube_apply_renovate_job(job)
        jobs_created += 1
        print(f"RenovateJob {job['metadata']['namespace']}/{job['metadata']['name']}")
    try:
        kube_write_snow_map(
            namespace=f"build-{ctx['guid']}",
            guid=ctx["guid"],
            gav=gav,
            parent=state["parent"],
            children=state.get("children") or {},
        )
    except Exception as exc:  # noqa: BLE001
        print(f"WARN: snow-map write failed: {exc}", file=sys.stderr)
    if state.get("ok") and jobs_created == 0:
        print(
            "WARN: intake Succeeded with zero RenovateJobs — "
            "check TPA blast radius / .lightwell/policy.json "
            "(platform hits should create lw-<app> jobs)",
            file=sys.stderr,
        )
    print(state.get("comment") or "")
    write_result("jobs", str(jobs_created))
    if not state.get("ok"):
        print(state.get("error") or "intake plan failed", file=sys.stderr)
        sys.exit(1)


def main() -> None:
    version = os.environ["VERSION"]
    guid = os.environ["GUID"]
    group = os.environ["GROUP"]
    artifact = os.environ["ARTIFACT"]
    key = event_key(guid, group, artifact, version)
    if not accept_event(version, key, set()):
        print(f"ignore event {key}")
        return

    step = (os.environ.get("INTAKE_STEP") or "all").strip().lower()
    if step != "all":
        dispatch = {
            "create-parent": step_create_parent,
            "query-tpa": step_query_tpa,
            "generate-brief": step_generate_brief,
            "create-children": step_create_children,
            "create-renovate": step_create_renovate,
        }
        fn = dispatch.get(step)
        if not fn:
            print(f"unknown INTAKE_STEP={step}", file=sys.stderr)
            sys.exit(2)
        print(f"intake step={step}")
        fn()
        return

    token = tpa_access_token(
        os.environ["KC_TOKEN_URL"],
        os.environ["TPA_CLIENT_ID"],
        os.environ["TPA_CLIENT_SECRET"],
    )
    result = run_intake(
        guid=guid,
        group=group,
        artifact=artifact,
        version=version,
        app_names=[a for a in os.environ["APP_NAMES"].split(",") if a],
        gitlab_group=os.environ["GITLAB_GROUP"],
        gitlab_url=os.environ["GITLAB_URL"],
        gitlab_token=os.environ["GITLAB_TOKEN"],
        tpa_url=os.environ["TPA_URL"],
        tpa_token=token,
        snow_url=os.environ["SNOW_URL"],
        renovate_namespace=os.environ["RENOVATE_NAMESPACE"],
        gitlab_endpoint=os.environ["GITLAB_ENDPOINT"],
        nexus_host=os.environ["NEXUS_HOST"],
        nexus_password=os.environ.get("NEXUS_ADMIN_PASSWORD")
        or kube_secret(os.environ["NEXUS_SECRET_NAMESPACE"], "nexus-admin-secret", "password"),
        factory_base=os.environ.get("FACTORY_BASE", ""),
    )
    for job in result.jobs:
        kube_apply_renovate_job(job)
        print(f"RenovateJob {job['metadata']['namespace']}/{job['metadata']['name']}")
    if result.ok and result.parent:
        try:
            kube_write_snow_map(
                namespace=f"build-{guid}",
                guid=guid,
                gav=f"{group}:{artifact}:{version}",
                parent=result.parent,
                children=result.children,
            )
        except Exception as exc:  # noqa: BLE001 — map is best-effort for lifecycle
            print(f"WARN: snow-map write failed: {exc}", file=sys.stderr)
    if result.ok and not result.jobs:
        print(
            "WARN: intake Succeeded with zero RenovateJobs — "
            "check TPA blast radius / .lightwell/policy.json "
            "(platform hits should create lw-<app> jobs)",
            file=sys.stderr,
        )
    print(result.comment)
    if not result.ok:
        print(result.error, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
