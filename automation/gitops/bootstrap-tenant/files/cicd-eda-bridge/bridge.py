#!/usr/bin/env python3
"""Lifecycle bridge: PipelineRun + Argo + MR merge → ServiceNow + plan-issue close.

Tekton-only replacement for the retired AO/EDA lifecycle canvases
(OpenSpec remediation-lifecycle-gaps / ADR-090).

Signals:
  - PaC push PipelineRun terminal → SNOW build comment; close matched plan issues
  - GitLab merged Lightwell MRs → SNOW child Resolved; parent Resolved when all done
  - Argo acme-apps Synced → SNOW deploy comment (informational, no resolve)
  - GitLab opened Lightwell/Renovate MRs → track for lifecycle

Snow resolution is gated on the Lightwell MR being merged, not on ArgoCD
Healthy (ADR-099). This prevents seed builds and unrelated promotes from
prematurely resolving tickets.

Reads intake snow-map ConfigMap lightwell-snow-map in build-{guid}.
Optional EDA POSTs remain behind POST_EDA_EVENTS=true (default false).
"""
from __future__ import annotations

import base64
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

GUID = os.environ["GUID"]
EDA_URL = (os.environ.get("EDA_URL") or "").rstrip("/") + ("/" if os.environ.get("EDA_URL") else "")
BUILD_NS = os.environ.get("BUILD_NAMESPACE", f"build-{GUID}")
ARGO_NS = os.environ.get("ARGO_NAMESPACE", "openshift-gitops")
ACME_APP = os.environ.get("ACME_APP_NAME", f"acme-apps-{GUID}")
# With QA/PROD by GitOps Promoter each app has its own PROD Application: "<argo app>=<gitlab path>"
# pairs, comma separated. Empty: ACME_APP deploys every app (its commit titles name them).
ACME_APPS = [
    tuple(p.strip().split("=", 1))
    for p in os.environ.get("ACME_APPS", "").split(",")
    if "=" in p
] or [(ACME_APP, "")]
APP_PATHS = [
    p.strip()
    for p in os.environ.get(
        "AO_APP_PATHS",
        os.environ.get(
            "APP_PATHS",
            f"acme-{GUID}/wire-transfer-svc,acme-{GUID}/benefits-mgmt-app,acme-{GUID}/report-generator-app",
        ),
    ).split(",")
    if p.strip()
]
POLL_SEC = int(os.environ.get("POLL_SECONDS", "15"))
VERIFY_TLS = os.environ.get("VERIFY_TLS", "false").lower() in ("1", "true", "yes")
POST_EDA_EVENTS = os.environ.get("POST_EDA_EVENTS", "false").lower() in (
    "1",
    "true",
    "yes",
)
# Legacy name — keep reading POST_BUILD_EVENTS as alias for EDA build posts.
POST_BUILD_EVENTS = os.environ.get("POST_BUILD_EVENTS", "false").lower() in (
    "1",
    "true",
    "yes",
) or POST_EDA_EVENTS
SNOW_URL = (os.environ.get("SNOW_URL") or "").rstrip("/")
GITLAB_URL = os.environ.get("GITLAB_URL", "").rstrip("/")
DEPLOY_GITLAB_PATH = os.environ.get(
    "DEPLOY_GITLAB_PATH", f"acme-{GUID}/acme-deployment"
)
SNOW_MAP_NAME = os.environ.get("SNOW_MAP_NAME", "lightwell-snow-map")
BRIEF_CM_NAME = os.environ.get("BRIEF_CM_NAME", "lightwell-backport-briefs")
RENOVATE_NS = os.environ.get("RENOVATE_NAMESPACE", f"user-{GUID}-renovate")

_PROMOTE_RE = re.compile(r"promote\s+([a-z0-9][a-z0-9-]*)\s+to\s+", re.I)
_MARKER_RE = re.compile(
    r"lightwell-adapt:(?P<path>[^:\s]+):(?P<mr>\d+):",
    re.I,
)

ANN_BUILD = "lightwell.io/eda-build-signaled"
ANN_DEPLOY = "lightwell.io/eda-deploy-signaled"
ANN_SNOW_BUILD = "lightwell.io/snow-build-signaled"
ANN_SNOW_DEPLOY = "lightwell.io/snow-deploy-signaled"
ANN_MR_MERGED = "lightwell.io/snow-merged-signaled"

_deploy_signaled: set[str] = set()
_merged_seen: set[str] = set()
_opened_mr_seen: set[str] = set()
_resolved: set[str] = set()
_gitlab_token_cache: str | None = None

SA_TOKEN_PATH = "/var/run/secrets/kubernetes.io/serviceaccount/token"
SA_CA_PATH = "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
APISERVER = os.environ.get("KUBERNETES_SERVICE_HOST", "kubernetes.default.svc")
APIPORT = os.environ.get("KUBERNETES_SERVICE_PORT", "443")


def _ssl_ctx_k8s() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if os.path.exists(SA_CA_PATH):
        ctx.load_verify_locations(SA_CA_PATH)
    return ctx


def _ssl_ctx_out() -> ssl.SSLContext | None:
    if VERIFY_TLS:
        return None
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _token() -> str:
    with open(SA_TOKEN_PATH, encoding="utf-8") as f:
        return f.read().strip()


def k8s_request(
    method: str,
    path: str,
    body: dict | None = None,
) -> tuple[int, Any]:
    url = f"https://{APISERVER}:{APIPORT}{path}"
    data = None
    headers = {
        "Authorization": f"Bearer {_token()}",
        "Accept": "application/json",
    }
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, context=_ssl_ctx_k8s(), timeout=60) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode() if e.fp else ""
        try:
            parsed = json.loads(raw) if raw else {"message": str(e)}
        except json.JSONDecodeError:
            parsed = {"message": raw or str(e)}
        return e.code, parsed


def patch_annotation(api_path: str, key: str, value: str) -> None:
    data = json.dumps({"metadata": {"annotations": {key: value}}}).encode()
    full = f"https://{APISERVER}:{APIPORT}{api_path}"
    req = urllib.request.Request(
        full,
        data=data,
        headers={
            "Authorization": f"Bearer {_token()}",
            "Content-Type": "application/merge-patch+json",
            "Accept": "application/json",
        },
        method="PATCH",
    )
    try:
        with urllib.request.urlopen(req, context=_ssl_ctx_k8s(), timeout=30) as resp:
            print(f"annotated {api_path} {key}={value} HTTP {resp.status}")
    except Exception as e:  # noqa: BLE001
        print(f"annotate failed {api_path}: {e}")


def post_eda(payload: dict) -> bool:
    if not EDA_URL or not POST_EDA_EVENTS:
        return True
    data = json.dumps(payload).encode()
    req = urllib.request.Request(
        EDA_URL,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, context=_ssl_ctx_out(), timeout=30) as resp:
            print(f"EDA POST {payload.get('type')} → HTTP {resp.status}")
            return 200 <= resp.status < 300
    except Exception as e:  # noqa: BLE001
        print(f"EDA POST error: {e}")
        return False


def http_json(
    method: str,
    url: str,
    body: dict | None = None,
    headers: dict | None = None,
) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"Accept": "application/json", **(headers or {})}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, context=_ssl_ctx_out(), timeout=30) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raw = e.read().decode() if e.fp else ""
        try:
            parsed = json.loads(raw) if raw else {"message": str(e)}
        except json.JSONDecodeError:
            parsed = {"message": raw or str(e)}
        return e.code, parsed
    except Exception as e:  # noqa: BLE001
        return 0, {"message": str(e)}


def gitlab_token() -> str:
    global _gitlab_token_cache
    env = os.environ.get("GITLAB_TOKEN", "")
    if env:
        return env
    if _gitlab_token_cache is not None:
        return _gitlab_token_cache
    code, sec = k8s_request(
        "GET", f"/api/v1/namespaces/{BUILD_NS}/secrets/gitlab-pac-token"
    )
    if code != 200:
        print(f"gitlab-pac-token: {code} — GitLab features limited")
        _gitlab_token_cache = ""
        return ""
    raw = (sec.get("data") or {}).get("token") or ""
    try:
        _gitlab_token_cache = base64.b64decode(raw).decode() if raw else ""
    except Exception:  # noqa: BLE001
        _gitlab_token_cache = ""
    return _gitlab_token_cache


def load_snow_map() -> dict[str, Any]:
    code, cm = k8s_request(
        "GET", f"/api/v1/namespaces/{BUILD_NS}/configmaps/{SNOW_MAP_NAME}"
    )
    if code != 200:
        return {}
    data = cm.get("data") or {}
    raw = data.get("map.json") or "{}"
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def snow_comment(number: str, text: str) -> bool:
    if not SNOW_URL or not number:
        return False
    code, _ = http_json(
        "POST",
        f"{SNOW_URL}/api/v1/incidents/{number}/comments",
        {"comment": text, "created_by": "lightwell-lifecycle"},
    )
    ok = code in (200, 201)
    print(f"snow comment {number}: HTTP {code}")
    return ok


def brief_key_from_gav(gav: str) -> str:
    # group:artifact:version → group_artifact_version.md
    parts = (gav or "").split(":")
    if len(parts) >= 3:
        return f"{parts[0]}_{parts[1]}_{':'.join(parts[2:])}.md"
    return ""


def load_backport_brief(snow_map: dict[str, Any]) -> tuple[str, str]:
    """Return (file_name, markdown) from publish-time ConfigMap, or ("", "")."""
    gav = str(snow_map.get("gav") or "")
    key = brief_key_from_gav(gav)
    if not key:
        for g, entry in (snow_map.get("gavs") or {}).items():
            if isinstance(entry, dict) and (entry.get("parent") or entry.get("children")):
                key = brief_key_from_gav(str(g))
                if key:
                    gav = str(g)
                    break
    if not key:
        return "", ""
    code, cm = k8s_request(
        "GET", f"/api/v1/namespaces/{BUILD_NS}/configmaps/{BRIEF_CM_NAME}"
    )
    if code != 200:
        print(f"backport brief ConfigMap missing: HTTP {code}")
        return key, ""
    text = ((cm.get("data") or {}).get(key) or "").strip()
    return key, text


def snow_list_attachments(number: str) -> list[dict[str, Any]]:
    if not SNOW_URL or not number:
        return []
    code, body = http_json(
        "GET", f"{SNOW_URL}/api/v1/incidents/{number}/attachments"
    )
    if code != 200:
        return []
    result = body.get("result") if isinstance(body, dict) else None
    return result if isinstance(result, list) else []


def snow_attach_brief(number: str, file_name: str, content: str) -> tuple[str | None, bool]:
    """Ensure brief is on the ticket; return (sys_id, newly_uploaded)."""
    if not SNOW_URL or not number or not file_name or not content:
        return None, False
    for item in snow_list_attachments(number):
        if (
            isinstance(item, dict)
            and item.get("file_name") == file_name
            and item.get("sys_id")
        ):
            return str(item["sys_id"]), False
    code, body = http_json(
        "POST",
        f"{SNOW_URL}/api/v1/incidents/{number}/attachments",
        {
            "file_name": file_name,
            "content_type": "text/markdown",
            "data": base64.b64encode(content.encode("utf-8")).decode("ascii"),
            "uploaded_by": "lightwell.ao",
        },
    )
    if code not in (200, 201):
        print(f"snow attach {number}/{file_name}: HTTP {code} {body}")
        return None, False
    try:
        sys_id = str((body.get("result") or {}).get("sys_id") or "")
    except AttributeError:
        sys_id = ""
    print(f"snow attach {number}/{file_name}: HTTP {code} sys_id={sys_id}")
    return (sys_id or None), True


def ensure_brief_on_ticket(number: str, file_name: str, content: str) -> None:
    """Attach publish-time brief before resolve (idempotent; comment only on upload)."""
    sys_id, created = snow_attach_brief(number, file_name, content)
    if not sys_id or not created:
        return
    link = f"/api/v1/incidents/{number}/attachments/{sys_id}"
    snow_comment(
        number,
        f"Publish-time backport brief (pre-resolve): [{file_name}]({link})",
    )


def snow_resolve(number: str, notes: str) -> bool:
    if not SNOW_URL or not number:
        return False
    code, _ = http_json(
        "PATCH",
        f"{SNOW_URL}/api/v1/incidents/{number}",
        {
            "state": "Resolved",
            "resolution_notes": notes,
            "resolution_code": "Solved",
            "resolved_by": "lightwell-lifecycle",
        },
    )
    ok = code in (200, 201)
    print(f"snow resolve {number}: HTTP {code}")
    return ok


def child_for_path(snow_map: dict[str, Any], gitlab_path: str) -> tuple[str, str]:
    """Return (child_inc, parent_inc) for a gitlab path."""
    app = gitlab_path.rsplit("/", 1)[-1] if gitlab_path else ""
    children = snow_map.get("children") or {}
    if isinstance(children, dict):
        child = children.get(app) or children.get(gitlab_path) or ""
    else:
        child = ""
    parent = str(snow_map.get("parent") or "")
    # Newer maps may be gav-keyed: { "gavs": { "g:a:v": {parent, children}}}
    if not child:
        for entry in (snow_map.get("gavs") or {}).values():
            if not isinstance(entry, dict):
                continue
            ch = (entry.get("children") or {}).get(app) or ""
            if ch:
                return str(ch), str(entry.get("parent") or parent)
    return str(child), parent


def _check_resolve_parent(snow_map: dict[str, Any]) -> None:
    """Resolve the parent ticket when every child has been resolved."""
    children = snow_map.get("children") or {}
    if not isinstance(children, dict) or not children:
        return
    all_resolved = all(inc in _resolved for inc in children.values() if inc)
    if not all_resolved:
        return
    parent = str(snow_map.get("parent") or "")
    if parent and parent not in _resolved:
        snow_resolve(parent, "All child remediations merged — parent resolved.")
        _resolved.add(parent)


def pr_terminal_status(pr: dict) -> str | None:
    for cond in (pr.get("status") or {}).get("conditions") or []:
        if cond.get("type") == "Succeeded":
            status = cond.get("status")
            reason = cond.get("reason") or ""
            if status == "True":
                return "Succeeded"
            if status == "False":
                if reason in ("Cancelled", "PipelineRunCancelled"):
                    return "Cancelled"
                return "Failed"
    return None


def gitlab_path_from_pr(pr: dict) -> str:
    labels = (pr.get("metadata") or {}).get("labels") or {}
    org = labels.get("pipelinesascode.tekton.dev/url-org", "")
    repo = labels.get(
        "pipelinesascode.tekton.dev/url-repository",
        labels.get("pipelinesascode.tekton.dev/repository", ""),
    )
    if org and repo:
        return f"{org}/{repo}"
    return ""


def is_push_pr(pr: dict) -> bool:
    labels = (pr.get("metadata") or {}).get("labels") or {}
    anns = (pr.get("metadata") or {}).get("annotations") or {}
    event = labels.get("pipelinesascode.tekton.dev/event-type") or anns.get(
        "pipelinesascode.tekton.dev/event-type", ""
    )
    return event == "push" or event == ""


def close_plan_issues_for_project(project_path: str, mr_iid: int | None = None) -> int:
    """Close open lightwell-adapt-plan issues whose marker matches project[/mr]."""
    token = gitlab_token()
    if not GITLAB_URL or not token or not project_path:
        return 0
    proj = urllib.parse.quote(project_path, safe="")
    url = (
        f"{GITLAB_URL}/api/v4/projects/{proj}/issues"
        f"?state=opened&labels=lightwell-adapt-plan&per_page=50"
    )
    code, issues = http_json(
        "GET", url, headers={"PRIVATE-TOKEN": token}
    )
    if code != 200 or not isinstance(issues, list):
        print(f"list plan issues {project_path}: HTTP {code}")
        return 0
    closed = 0
    for issue in issues:
        body = (issue.get("description") or "") + "\n" + (issue.get("title") or "")
        # Also scan notes? marker is in description from plan create.
        m = _MARKER_RE.search(body)
        if not m:
            # Fallback: search first notes via issue body only
            continue
        if m.group("path") != project_path:
            continue
        issue_mr = int(m.group("mr"))
        if mr_iid is not None and issue_mr != int(mr_iid):
            continue
        # If mr_iid not provided, only close when that MR is merged.
        if mr_iid is None:
            mr_code, mr = http_json(
                "GET",
                f"{GITLAB_URL}/api/v4/projects/{proj}/merge_requests/{issue_mr}",
                headers={"PRIVATE-TOKEN": token},
            )
            if mr_code != 200 or (mr.get("state") if isinstance(mr, dict) else "") != "merged":
                continue
            target_mr = issue_mr
        else:
            target_mr = int(mr_iid)
        iid = issue.get("iid")
        note = (
            f"Renovate MR !{target_mr} merged; adapt-plan complete. "
            "Closing this plan issue automatically."
        )
        http_json(
            "POST",
            f"{GITLAB_URL}/api/v4/projects/{proj}/issues/{iid}/notes",
            {"body": note},
            headers={"PRIVATE-TOKEN": token},
        )
        c2, _ = http_json(
            "PUT",
            f"{GITLAB_URL}/api/v4/projects/{proj}/issues/{iid}",
            {"state_event": "close"},
            headers={"PRIVATE-TOKEN": token},
        )
        print(f"plan issue #{iid} close HTTP {c2} (mr !{target_mr})")
        if c2 in (200, 201):
            closed += 1
    return closed


def scan_merged_mrs() -> None:
    token = gitlab_token()
    if not GITLAB_URL or not token:
        return
    snow_map = load_snow_map()
    for path in APP_PATHS:
        proj = urllib.parse.quote(path, safe="")
        url = (
            f"{GITLAB_URL}/api/v4/projects/{proj}/merge_requests"
            f"?state=merged&per_page=10&order_by=updated_at&sort=desc"
        )
        code, mrs = http_json("GET", url, headers={"PRIVATE-TOKEN": token})
        if code != 200 or not isinstance(mrs, list):
            continue
        for mr in mrs:
            iid = mr.get("iid")
            key = f"{path}!{iid}"
            if key in _merged_seen:
                continue
            # Only act on recently updated merges (2h) to avoid storms after prime
            updated = mr.get("merged_at") or mr.get("updated_at") or ""
            # Always try close; snow comment once
            _merged_seen.add(key)
            child, parent = child_for_path(snow_map, path)
            title = (mr.get("title") or "")[:80]
            if child:
                snow_comment(
                    child,
                    f"GitLab MR !{iid} merged.\n{title}\n{mr.get('web_url') or ''}",
                )
                if parent:
                    snow_comment(
                        parent,
                        f"Child {child}: MR !{iid} merged for `{path}`.",
                    )
            if is_lightwell_renovate_mr(mr):
                print(f"Lightwell MR merged for {path}")
                if child and child not in _resolved:
                    brief_name, brief_body = load_backport_brief(snow_map)
                    if brief_name and brief_body:
                        ensure_brief_on_ticket(child, brief_name, brief_body)
                        if parent:
                            ensure_brief_on_ticket(parent, brief_name, brief_body)
                    snow_resolve(
                        child,
                        f"Lightwell MR !{iid} merged for `{path}`.\n"
                        f"{mr.get('web_url') or ''}",
                    )
                    _resolved.add(child)
                    _check_resolve_parent(snow_map)
            closed = close_plan_issues_for_project(path, int(iid))
            if closed:
                print(f"closed {closed} plan issue(s) for {path}!{iid}")


def app_slug(app: str) -> str:
    return re.sub(r"[^a-z0-9-]", "-", app.lower()).strip("-")[:40]


def is_lightwell_renovate_mr(mr: dict[str, Any]) -> bool:
    """Intake RenovateJobs open branches under renovate/ with [Lightwell] titles."""
    branch = str(mr.get("source_branch") or "")
    title = str(mr.get("title") or "")
    if branch.startswith("renovate/"):
        return True
    if title.startswith("[Lightwell]"):
        return True
    author = str(((mr.get("author") or {}).get("username") or "")).lower()
    return "renovate" in author




def _list_lightwell_mrs(path: str, state: str, per_page: int = 20) -> list[dict]:
    token = gitlab_token()
    if not GITLAB_URL or not token:
        return []
    proj = urllib.parse.quote(path, safe="")
    url = (
        f"{GITLAB_URL}/api/v4/projects/{proj}/merge_requests"
        f"?state={state}&per_page={per_page}&order_by=updated_at&sort=desc"
    )
    code, mrs = http_json("GET", url, headers={"PRIVATE-TOKEN": token})
    if code != 200 or not isinstance(mrs, list):
        return []
    return [mr for mr in mrs if is_lightwell_renovate_mr(mr)]


def scan_open_mrs_kill_renovate() -> None:
    """Track opened Lightwell MRs (ADR-092).

    One-shot Renovate Jobs self-clean via ttlSecondsAfterFinished, so there
    is no RenovateJob CR to delete. This function still tracks opened MRs
    so the bridge knows which MRs are Lightwell-originated.
    """
    token = gitlab_token()
    if not GITLAB_URL or not token:
        return
    for path in APP_PATHS:
        opened = _list_lightwell_mrs(path, "opened")
        for mr in opened:
            iid = mr.get("iid")
            key = f"{path}!{iid}"
            if key in _opened_mr_seen:
                continue
            _opened_mr_seen.add(key)
            title = (mr.get("title") or "")[:80]
            print(f"open Lightwell MR {path}!{iid} ({title})")
            break


def scan_pipelineruns() -> None:
    code, data = k8s_request(
        "GET",
        f"/apis/tekton.dev/v1/namespaces/{BUILD_NS}/pipelineruns?limit=100",
    )
    if code != 200:
        print(f"list pipelineruns: {code} {data}")
        return
    snow_map = load_snow_map()
    for pr in data.get("items") or []:
        meta = pr.get("metadata") or {}
        name = meta.get("name", "")
        anns = meta.get("annotations") or {}
        if not is_push_pr(pr):
            continue
        status = pr_terminal_status(pr)
        if not status:
            continue
        path = gitlab_path_from_pr(pr)
        if not path:
            continue

        if POST_BUILD_EVENTS and anns.get(ANN_BUILD) != status:
            ok = post_eda(
                {
                    "type": "pipelinerun_terminal",
                    "guid": GUID,
                    "gitlab_path": path,
                    "status": status,
                    "pipelinerun": name,
                }
            )
            if ok:
                patch_annotation(
                    f"/apis/tekton.dev/v1/namespaces/{BUILD_NS}/pipelineruns/{name}",
                    ANN_BUILD,
                    status,
                )

        if anns.get(ANN_SNOW_BUILD) == status:
            continue
        child, parent = child_for_path(snow_map, path)
        if child:
            snow_comment(
                child,
                f"build-push-to-main {status} (`{name}`).\nApp: `{path}`",
            )
            if parent:
                snow_comment(
                    parent,
                    f"Child {child}: build {status} for `{path}` ({name}).",
                )
        # Fallback plan-issue close when merge hook/poll missed
        if status == "Succeeded":
            close_plan_issues_for_project(path)
        patch_annotation(
            f"/apis/tekton.dev/v1/namespaces/{BUILD_NS}/pipelineruns/{name}",
            ANN_SNOW_BUILD,
            status,
        )


def app_health_sync(app: dict) -> tuple[str, str]:
    st = app.get("status") or {}
    health = ((st.get("health") or {}).get("status")) or ""
    sync = ((st.get("sync") or {}).get("status")) or ""
    return health, sync


def app_deploy_revision(app: dict) -> str:
    st = app.get("status") or {}
    rev = (st.get("sync") or {}).get("revision") or ""
    if rev:
        return str(rev)
    op = st.get("operationState") or {}
    rev = ((op.get("syncResult") or {}).get("revision")) or ""
    if rev:
        return str(rev)
    hist = st.get("history") or []
    if hist:
        rev = (hist[-1] or {}).get("revision") or ""
        if rev:
            return str(rev)
    return str(st.get("reconciledAt") or "unknown")


def gitlab_commit_title(revision: str) -> str:
    token = gitlab_token()
    if not GITLAB_URL or not token or not revision or revision == "unknown":
        return ""
    proj = urllib.parse.quote(DEPLOY_GITLAB_PATH, safe="")
    sha = urllib.parse.quote(revision, safe="")
    url = f"{GITLAB_URL}/api/v4/projects/{proj}/repository/commits/{sha}"
    code, data = http_json("GET", url, headers={"PRIVATE-TOKEN": token})
    if code != 200 or not isinstance(data, dict):
        return ""
    return (data.get("title") or data.get("message") or "").split("\n", 1)[0]


def scan_argo_apps() -> None:
    for name, path in ACME_APPS:
        scan_argo_app(name, path)


def scan_argo_app(ACME_APP: str, app_path: str = "") -> None:
    """Post deploy comments to Snow when ArgoCD syncs a new revision.

    Snow resolution is handled by scan_merged_mrs() when a Lightwell MR
    merges — not here. This function only posts informational deploy
    comments and optional EDA events. app_path: the one app this
    Application deploys (empty: the apps its commit title promotes).
    """
    code, app = k8s_request(
        "GET",
        f"/apis/argoproj.io/v1alpha1/namespaces/{ARGO_NS}/applications/{ACME_APP}",
    )
    if code != 200:
        return
    health, sync = app_health_sync(app)
    if not health or sync != "Synced":
        return
    revision = app_deploy_revision(app)
    signal_key = f"{sync}/{health}@{revision}"

    anns = (app.get("metadata") or {}).get("annotations") or {}
    if signal_key in _deploy_signaled or anns.get(ANN_SNOW_DEPLOY) == signal_key:
        _deploy_signaled.add(signal_key)
        return

    if not anns.get(ANN_SNOW_DEPLOY) and not anns.get(ANN_DEPLOY):
        _deploy_signaled.add(signal_key)
        patch_annotation(
            f"/apis/argoproj.io/v1alpha1/namespaces/{ARGO_NS}/applications/{ACME_APP}",
            ANN_SNOW_DEPLOY,
            signal_key,
        )
        return

    snow_map = load_snow_map()
    if app_path:
        paths = [app_path]
    else:
        title = gitlab_commit_title(revision)
        apps = _PROMOTE_RE.findall(title)
        paths = [p for a in apps for p in APP_PATHS if p.endswith("/" + a)]
    if not paths:
        _deploy_signaled.add(signal_key)
        patch_annotation(
            f"/apis/argoproj.io/v1alpha1/namespaces/{ARGO_NS}/applications/{ACME_APP}",
            ANN_SNOW_DEPLOY,
            signal_key,
        )
        return

    for path in paths:
        child, parent = child_for_path(snow_map, path)
        if child:
            snow_comment(
                child,
                f"Argo deploy {sync}/{health} for `{path}`.\n"
                f"Application: {ACME_APP} @ {revision[:12]}",
            )
            if parent:
                snow_comment(
                    parent,
                    f"Child {child}: deploy {health} for `{path}`.",
                )
        if POST_EDA_EVENTS:
            post_eda(
                {
                    "type": "argo_app_health",
                    "guid": GUID,
                    "gitlab_path": path,
                    "sync": sync,
                    "health": health,
                    "argo_app": ACME_APP,
                    "revision": revision,
                }
            )
    _deploy_signaled.add(signal_key)
    patch_annotation(
        f"/apis/argoproj.io/v1alpha1/namespaces/{ARGO_NS}/applications/{ACME_APP}",
        ANN_SNOW_DEPLOY,
        signal_key,
    )


def prime_argo_app(ACME_APP: str) -> None:
    """Record an Application's current deploy without posting (only later ones are posted)."""
    code, app = k8s_request(
        "GET",
        f"/apis/argoproj.io/v1alpha1/namespaces/{ARGO_NS}/applications/{ACME_APP}",
    )
    if code != 200:
        return
    health, sync = app_health_sync(app)
    if health and sync:
        rev = app_deploy_revision(app)
        key = f"{sync}/{health}@{rev}"
        anns = (app.get("metadata") or {}).get("annotations") or {}
        if not anns.get(ANN_SNOW_DEPLOY):
            _deploy_signaled.add(key)
            patch_annotation(
                f"/apis/argoproj.io/v1alpha1/namespaces/{ARGO_NS}/applications/{ACME_APP}",
                ANN_SNOW_DEPLOY,
                key,
            )
        else:
            _deploy_signaled.add(anns.get(ANN_SNOW_DEPLOY) or key)


def main() -> None:
    print(
        f"lifecycle-bridge starting guid={GUID} snow={SNOW_URL or 'off'} "
        f"eda_posts={POST_EDA_EVENTS} build_ns={BUILD_NS} apps={[a for a, _ in ACME_APPS]} "
        f"renovate_ns={RENOVATE_NS} paths={APP_PATHS}"
    )
    prime = os.environ.get("PRIME_WITHOUT_POST", "true").lower() in (
        "1",
        "true",
        "yes",
    )
    if prime:
        code, data = k8s_request(
            "GET",
            f"/apis/tekton.dev/v1/namespaces/{BUILD_NS}/pipelineruns?limit=100",
        )
        if code == 200:
            for pr in data.get("items") or []:
                status = pr_terminal_status(pr)
                if not status or not is_push_pr(pr):
                    continue
                name = pr["metadata"]["name"]
                anns = pr["metadata"].get("annotations") or {}
                if anns.get(ANN_SNOW_BUILD):
                    continue
                patch_annotation(
                    f"/apis/tekton.dev/v1/namespaces/{BUILD_NS}/pipelineruns/{name}",
                    ANN_SNOW_BUILD,
                    status,
                )
        for argo_app, _ in ACME_APPS:
            prime_argo_app(argo_app)
        # Prime merged-MR set so we only act on future merges
        token = gitlab_token()
        if GITLAB_URL and token:
            for path in APP_PATHS:
                proj = urllib.parse.quote(path, safe="")
                url = (
                    f"{GITLAB_URL}/api/v4/projects/{proj}/merge_requests"
                    f"?state=merged&per_page=20"
                )
                code, mrs = http_json(
                    "GET", url, headers={"PRIVATE-TOKEN": token}
                )
                if code == 200 and isinstance(mrs, list):
                    for mr in mrs:
                        _merged_seen.add(f"{path}!{mr.get('iid')}")
        # Catch up: open Lightwell MRs should already have killed their jobs.
        try:
            scan_open_mrs_kill_renovate()
        except Exception as e:  # noqa: BLE001
            print(f"prime renovate cleanup: {e}")
        print("prime complete — watching for new transitions")

    while True:
        try:
            scan_open_mrs_kill_renovate()
            scan_merged_mrs()
            scan_pipelineruns()
            scan_argo_apps()
        except Exception as e:  # noqa: BLE001
            print(f"loop error: {e}")
        time.sleep(POLL_SEC)


if __name__ == "__main__":
    main()
