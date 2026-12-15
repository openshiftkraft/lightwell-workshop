#!/usr/bin/env python3
"""QA and PROD by GitOps Promoter for a tenant: what needs GitLab or a first run (Job
promotion-setup, templates/apps/promotion-setup-job.yaml). Idempotent: every step checks first.

1. acme-deployment's chart renders environments (values env, only): a copy seeded before the
   chart had them is taught them in place (its image tags are kept; the default render is the same)
2. GitOps Promoter's access: a project access token (Secret gitops-promoter-gitlab) and its
   GitRepository (it names the project's id)
3. the environment branches, first rendered by hydrate-deployment: environment/<app>/<env>, then
   their -next proposals (the same render: nothing to promote)
4. acme-apps-<guid>, which deployed every app before, is retired without deleting what it deployed
   (the PROD Applications, next wave, take those resources over: same names)
5. push webhooks on acme-deployment: hydration (main only), GitOps Promoter, Argo CD

Environment: GUID, NAMESPACE (build-<guid>), GITLAB_URL, GITLAB_NAMESPACE (its Secret
root-user-personal-token: root's token, never printed),
PROJECT (group/acme-deployment), HYDRATE_URL, PROMOTER_URL, ARGOCD_URL, ARGOCD_NAMESPACE.
"""
import base64
import datetime
import json
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

CTX = ssl._create_unverified_context()
BASE = os.environ["GITLAB_URL"].rstrip("/")
NS = os.environ["NAMESPACE"]
GUID = os.environ["GUID"]
q = lambda s: urllib.parse.quote(s, safe="")
P = "/projects/" + q(os.environ["PROJECT"])


def oc(*args, stdin=None, check=True):
    r = subprocess.run(["oc", *args], input=stdin, capture_output=True, text=True)
    if check and r.returncode:
        sys.exit(f"oc {args[0]} {args[1] if len(args) > 1 else ''}: {r.stderr.strip()[:300]}")
    return r


TOKEN = base64.b64decode(oc("get", "secret", "root-user-personal-token", "-n", os.environ["GITLAB_NAMESPACE"],
                            "-o", "jsonpath={.data.token}").stdout).decode()


def call(method, path, body=None, raw=False):
    req = urllib.request.Request(BASE + "/api/v4" + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"PRIVATE-TOKEN": TOKEN,
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, context=CTX, timeout=60) as r:
            b = r.read()
            return b.decode() if raw else (json.loads(b) if b else {})
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        sys.exit(f"{method} {path}: {e.code} {e.read()[:300]!r}")


def raw(path, ref="main"):
    return call("GET", f"{P}/repository/files/{q(path)}/raw?ref={q(ref)}", raw=True)


def apps():
    block = raw("values.yaml").split("\napps:", 1)[1]
    return re.findall(r"^  ([a-z0-9][a-z0-9-]*):\s*$", block, re.M)


ENV = '{{- $env := .Values.env | default "prod" }}\n'
RANGE = "{{- range $name, $app := .Values.apps }}"
ONLY = "{{- if or (not $.Values.only) (eq $.Values.only $name) }}"


def chart():
    """Names <app>-<env>, label tier: <env>, Route <app>[-<env>]-<guid> (PROD keeps its host), one
    app when only is set; with the defaults (env prod, only empty) the render is unchanged."""
    actions = []
    for path in ("templates/deployment.yaml", "templates/service.yaml", "templates/route.yaml"):
        src = raw(path)
        if ".Values.env" in src:
            continue
        if src.count(RANGE) != 1 or not src.rstrip().endswith("{{- end }}"):
            sys.exit(f"{path}: not the chart this setup knows; add env and only to it by hand")
        new = src.replace(RANGE, RANGE + "\n" + ONLY)
        new = new.rstrip()[: -len("{{- end }}")] + "{{- end }}\n{{- end }}\n"
        new = ENV + new.replace("-prod\n", "-{{ $env }}\n").replace("tier: prod", "tier: {{ $env }}")
        new = new.replace("host: {{ $name }}-{{ $.Values.guid }}",
                          'host: {{ $name }}{{ if ne $env "prod" }}-{{ $env }}{{ end }}-{{ $.Values.guid }}')
        actions.append({"action": "update", "file_path": path, "content": new})
    values = raw("values.yaml")
    if not re.search(r"^env:", values, re.M):
        values = values.replace('domain: ""\n', 'domain: ""\n# the environment rendered (prod, qa), and one app only when set (hydration)\nenv: prod\nonly: ""\n', 1)
        actions.append({"action": "update", "file_path": "values.yaml", "content": values})
    if not actions:
        print("1. chart: renders environments")
        return
    # main is protected (Maintainers push): root commits through the API
    call("POST", f"{P}/repository/commits", {
        "branch": "main", "actions": actions,
        "commit_message": "chart: environments (env, only) for QA and PROD\n\nThe default render (env prod) is unchanged."})
    print("1. chart: environments added (" + ", ".join(a["file_path"] for a in actions) + ")")


def promoter_access(project_id):
    if oc("get", "secret", "gitops-promoter-gitlab", "-n", NS, check=False).returncode:
        expires = (datetime.date.today() + datetime.timedelta(days=360)).isoformat()
        tok = call("POST", f"{P}/access_tokens", {"name": "gitops-promoter", "scopes": ["api", "write_repository"],
                                                  "access_level": 40, "expires_at": expires})["token"]
        secret = {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "gitops-promoter-gitlab", "namespace": NS},
                  "data": {"token": base64.b64encode(tok.encode()).decode()}}
        oc("apply", "-f", "-", stdin=json.dumps(secret))
        del tok, secret
        print("2. GitOps Promoter: project access token made (Secret gitops-promoter-gitlab)")
    group, name = os.environ["PROJECT"].rsplit("/", 1)
    repo = {"apiVersion": "promoter.argoproj.io/v1alpha1", "kind": "GitRepository",
            "metadata": {"name": "acme-deployment", "namespace": NS},
            "spec": {"gitlab": {"namespace": group, "name": name, "projectId": int(project_id)},
                     "scmProviderRef": {"name": "gitlab"}}}
    oc("apply", "-f", "-", stdin=json.dumps(repo))
    print(f"2. GitOps Promoter: GitRepository acme-deployment (project {project_id})")


def branches_ready(names):
    return all(raw("manifests/all.yaml", f"environment/{a}/{env}") is not None
               for a in names for env in ("qa", "prod"))


def render(target, names):
    run = {"apiVersion": "tekton.dev/v1", "kind": "PipelineRun",
           "metadata": {"generateName": "hydrate-deployment-setup-", "namespace": NS},
           "spec": {"pipelineRef": {"name": "hydrate-deployment"},
                    "taskRunTemplate": {"serviceAccountName": "pipeline"},
                    "params": [{"name": "target", "value": target}, {"name": "apps", "value": " ".join(names)}]}}
    name = oc("create", "-f", "-", "-o", "name", stdin=json.dumps(run)).stdout.strip()
    print(f"3. render ({target}): {name}")
    for _ in range(120):
        cond = json.loads(oc("get", name, "-n", NS, "-o", "json").stdout).get("status", {}).get("conditions", [{}])[0]
        if cond.get("status") == "True":
            return
        if cond.get("status") == "False":
            sys.exit(f"{name}: {cond.get('message', '')[:300]}")
        time.sleep(5)
    sys.exit(f"{name}: not finished after 10 min")


def retire_old():
    old = f"acme-apps-{GUID}"
    ns = os.environ["ARGOCD_NAMESPACE"]
    if oc("get", "application", old, "-n", ns, check=False).returncode:
        return
    # no cascade: what it deployed stays and the PROD Applications take it over
    oc("patch", "application", old, "-n", ns, "--type", "json",
       "-p", '[{"op":"remove","path":"/metadata/finalizers"}]', check=False)
    oc("delete", "application", old, "-n", ns, "--wait=false")
    print(f"4. {old} retired (what it deployed stays, the PROD Applications take it over)")


def hooks(urls):
    have = {h["url"] for h in call("GET", f"{P}/hooks") or []}
    for i, url in enumerate(urls):
        if url in have:
            continue
        body = {"url": url, "push_events": True, "enable_ssl_verification": False}
        if i == 0:
            body["push_events_branch_filter"] = "main"
        call("POST", f"{P}/hooks", body)
        print(f"5. webhook {url}: added")
    print("5. webhooks: hydration, GitOps Promoter, Argo CD")


def main():
    for _ in range(60):
        project = call("GET", P)
        if project and raw("values.yaml") is not None:
            break
        print(f"waiting for {os.environ['PROJECT']} to be seeded")
        time.sleep(10)
    else:
        sys.exit(f"{os.environ['PROJECT']}: not seeded after 10 min")
    chart()
    promoter_access(project["id"])
    names = apps()
    if not branches_ready(names):
        render("live", names)
        if not branches_ready(names):
            sys.exit("environment branches not ready after the first render")
        render("next", names)
    print("3. environment/<app>/{qa,prod}: " + " ".join(names))
    retire_old()
    hooks([os.environ["HYDRATE_URL"], os.environ["PROMOTER_URL"], os.environ["ARGOCD_URL"].rstrip("/") + "/api/webhook"])


if __name__ == "__main__":
    main()
