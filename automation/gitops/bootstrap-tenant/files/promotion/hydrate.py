#!/usr/bin/env python3
"""Hydration of a tenant's acme-deployment for GitOps Promoter (Task hydrate-deployment).

  hydrate.py fetch    the dry commit of main, its chart (/work/src) and the apps to render
  hydrate.py commit   one commit per app and environment from /work/out/<app>/<env>/all.yaml

main stays the dry source: the chart and each app's image tag (the apps' push builds commit
"promote <app> to <sha>" there). For each app a commit changed (from its title; every app
otherwise), the chart is rendered per environment (helm, in the Task) and committed to
environment/<app>/<env>-next (TARGET=next, what GitOps Promoter proposes) or, on the first setup,
to environment/<app>/<env> itself (TARGET=live). /work/proposals.json lists what was proposed
(branch head and image per app and environment), for the Conforma step.

Environment: GITLAB_URL, GITLAB_TOKEN, PROJECT (group/acme-deployment), GUID, DOMAIN,
DRY_SHA (empty: main's head), APPS (space separated; empty: from the commit), TARGET.
"""
import hashlib
import io
import json
import os
import re
import ssl
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request

CTX = ssl._create_unverified_context()  # the lab's GitLab route may use the cluster's own CA
BASE = os.environ["GITLAB_URL"].rstrip("/")
API = BASE + "/api/v4/projects/" + urllib.parse.quote(os.environ["PROJECT"], safe="")
q = lambda s: urllib.parse.quote(s, safe="")


def call(method, path, body=None, raw=False):
    req = urllib.request.Request(API + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"PRIVATE-TOKEN": os.environ["GITLAB_TOKEN"],
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, context=CTX, timeout=60) as r:
            b = r.read()
            return b if raw else (json.loads(b) if b else {})
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        sys.exit(f"{method} {path}: {e.code} {e.read()[:300]!r}")


def fetch():
    dry = os.environ.get("DRY_SHA") or call("GET", "/repository/branches/main")["commit"]["id"]
    c = call("GET", "/repository/commits/" + dry)
    with tarfile.open(fileobj=io.BytesIO(call("GET", "/repository/archive.tar.gz?sha=" + dry, raw=True))) as t:
        for m in t.getmembers():
            parts = m.name.split("/", 1)
            if len(parts) == 2 and parts[1]:
                m.name = parts[1]
                t.extract(m, "/work/src")
    values = open("/work/src/values.yaml").read()
    # the chart's apps: the keys under "apps:" (two-space indent)
    block = values.split("\napps:", 1)[1] if "\napps:" in values else ""
    every = re.findall(r"^  ([a-z0-9][a-z0-9-]*):\s*$", block, re.M)
    named = [a for a in re.findall(r"promote\s+([a-z0-9][a-z0-9-]*)\s+to\s+", c["title"], re.I) if a in every]
    apps = os.environ.get("APPS", "").split() or named or every
    tags = {}
    for a in apps:
        m = re.search(r"^  %s:\s*$(?:\n    .*)*?\n    imageTag:\s*\"?([^\"\n]*)\"?" % re.escape(a), block, re.M)
        tags[a] = m.group(1) if m else ""
    meta = {k: c.get(k) for k in ("title", "message", "author_name", "author_email", "committed_date")}
    json.dump({"dry": dry, "apps": apps, "tags": tags, "commit": meta}, open("/work/plan.json", "w"))
    open("/work/apps", "w").write(" ".join(apps))
    print(f"dry {dry[:8]} ({c['title']}): {' '.join(apps)}")


def commit():
    plan = json.load(open("/work/plan.json"))
    dry, c = plan["dry"], plan["commit"]
    target = os.environ.get("TARGET", "next")
    meta = {"drySha": dry, "repoURL": f"{BASE}/{os.environ['PROJECT']}",
            "author": f"{c.get('author_name') or ''} <{c.get('author_email') or ''}>".strip(" <>"),
            "date": c.get("committed_date"), "subject": c.get("title"),
            "body": (c.get("message") or "").partition("\n")[2].strip()}
    registry = f"nexus-oci-{os.environ['GUID']}.{os.environ['DOMAIN']}/oci"
    proposals = []
    for app in plan["apps"]:
        image = f"{registry}/{app}:{plan['tags'].get(app, '')}"
        for env in ("qa", "prod"):
            live = f"environment/{app}/{env}"
            if call("GET", "/repository/branches/" + q(live)) is None:
                call("POST", "/repository/branches", {"branch": live, "ref": "main"})
            branch = live
            if target == "next":
                # the proposal starts from the live branch, so the two share history
                branch = live + "-next"
                if call("GET", "/repository/branches/" + q(branch)) is not None:
                    call("DELETE", "/repository/branches/" + q(branch))
                call("POST", "/repository/branches", {"branch": branch, "ref": live})
            manifests = open(f"/work/out/{app}/{env}/all.yaml").read()
            release = {"drySha": dry, "images": {app: image},
                       "manifestsHash": hashlib.sha256(manifests.encode()).hexdigest()}
            files = {
                "manifests/all.yaml": manifests,
                "release.json": json.dumps(release, indent=2) + "\n",
                "hydrator.metadata": json.dumps({k: v for k, v in meta.items() if v}, indent=2) + "\n",
                "README.md": f"# {app} in {env.upper()}: generated, do not edit\n\nRendered from `main` "
                             f"{dry[:8]} ({c.get('title')}). Promoted by GitOps Promoter "
                             f"(`{live}-next` -> `{live}`); deployed by Argo CD.\n",
            }
            actions = []
            for path, content in files.items():
                exists = call("GET", f"/repository/files/{q(path)}?ref={q(branch)}") is not None
                actions.append({"action": "update" if exists else "create", "file_path": path, "content": content})
            head = call("POST", "/repository/commits", {
                "branch": branch, "actions": actions,
                "commit_message": f"hydrate {app} {env} from {dry[:8]}: {c.get('title')}"})["id"]
            proposals.append({"app": app, "env": env, "branch": branch, "sha": head, "image": image})
            print(f"{branch}: {app} {env} from {dry[:8]} -> {head[:8]}")
    json.dump({"target": target, "proposals": proposals}, open("/work/proposals.json", "w"))


if __name__ == "__main__":
    {"fetch": fetch, "commit": commit}[sys.argv[1]]()
