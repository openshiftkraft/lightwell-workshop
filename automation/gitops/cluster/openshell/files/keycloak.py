#!/usr/bin/env python3
"""OpenShell's shared identities in the lab's Keycloak realm (Job openshell-setup). Idempotent.

- realm roles openshell-admin (Platform Admin) and openshell-user (every user: a default role);
- client openshell-console (the dashboard's oauth2-proxy, code flow + PKCE);
- client openshell-eagleeye (EagleEye and the tenants' setup: a service account, openshell-admin);
every client puts the gateway's audience (openshell-api) in its tokens. The tenants' own clients
(openshell-ci-<guid>) are made by each tenant (bootstrap-tenant, sdlc.adaptPlan.runtime openshell).

Environment: KC_URL, KC_REALM, KC_ADMIN_USER, KC_ADMIN_PASSWORD, CONSOLE_REDIRECT.
Prints one JSON object: {"console": secret, "eagleeye": secret, "subjects": {"eagleeye": sub}}.
The caller stores the secrets in Secrets and never prints them.
"""
import json
import os
import ssl
import urllib.error
import urllib.parse
import urllib.request

KC = os.environ["KC_URL"].rstrip("/")
REALM = os.environ.get("KC_REALM", "sso")
AUDIENCE = os.environ.get("OPENSHELL_AUDIENCE", "openshell-api")
BASE = f"{KC}/admin/realms/{REALM}"
CTX = ssl._create_unverified_context()  # the lab's routes may use the cluster's own CA
_token = None


def token(renew=False):
    global _token
    if _token is None or renew:
        form = urllib.parse.urlencode({
            "grant_type": "password", "client_id": "admin-cli",
            "username": os.environ["KC_ADMIN_USER"], "password": os.environ["KC_ADMIN_PASSWORD"],
        }).encode()
        with urllib.request.urlopen(f"{KC}/realms/master/protocol/openid-connect/token", form,
                                    timeout=30, context=CTX) as r:
            _token = json.load(r)["access_token"]
    return _token


def call(method, path, body=None, retry=True):
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(),
                                 method=method, headers={"Authorization": f"Bearer {token()}",
                                                         "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30, context=CTX) as r:
            data = r.read()
            return json.loads(data) if data else None
    except urllib.error.HTTPError as e:
        if e.code == 401 and retry:
            token(renew=True)
            return call(method, path, body, retry=False)
        if e.code == 409:
            return None
        raise SystemExit(f"{method} {path}: {e.code} {e.read()[:300]!r}")


def role(name, description):
    call("POST", "/roles", {"name": name, "description": description})
    return call("GET", f"/roles/{name}")


def client(client_id, **spec):
    found = call("GET", f"/clients?clientId={client_id}")
    rep = {"clientId": client_id, "protocol": "openid-connect", "enabled": True, **spec}
    if found:
        cid = found[0]["id"]
        call("PUT", f"/clients/{cid}", {**found[0], **rep})
    else:
        call("POST", "/clients", rep)
        cid = call("GET", f"/clients?clientId={client_id}")[0]["id"]
    mappers = call("GET", f"/clients/{cid}/protocol-mappers/models") or []
    if not any(m["name"] == "openshell-audience" for m in mappers):
        call("POST", f"/clients/{cid}/protocol-mappers/models", {
            "name": "openshell-audience", "protocol": "openid-connect",
            "protocolMapper": "oidc-audience-mapper",
            "config": {"included.custom.audience": AUDIENCE, "access.token.claim": "true",
                       "id.token.claim": "false"},
        })
    secret = call("GET", f"/clients/{cid}/client-secret")
    return cid, (secret or {}).get("value")


def main():
    admin = role("openshell-admin", "OpenShell Platform Admin")
    user = role("openshell-user", "OpenShell user (every user of the realm)")
    # every user of the realm, present and future, is an OpenShell user; workspaces say what they see
    call("POST", f"/roles/default-roles-{REALM}/composites", [user])
    out = {"subjects": {}}
    _, out["console"] = client(
        "openshell-console", publicClient=False, standardFlowEnabled=True,
        directAccessGrantsEnabled=False, serviceAccountsEnabled=False,
        redirectUris=[os.environ["CONSOLE_REDIRECT"]], webOrigins=["+"],
        attributes={"pkce.code.challenge.method": "S256", "post.logout.redirect.uris": "+"},
    )
    cid, out["eagleeye"] = client("openshell-eagleeye", publicClient=False, standardFlowEnabled=False,
                                  directAccessGrantsEnabled=False, serviceAccountsEnabled=True)
    sa = call("GET", f"/clients/{cid}/service-account-user")
    call("POST", f"/users/{sa['id']}/role-mappings/realm", [admin])
    out["subjects"]["eagleeye"] = sa["id"]
    # the realm's admin is a Platform Admin too (the workshop's operator)
    for a in call("GET", "/users?username=admin&exact=true") or []:
        call("POST", f"/users/{a['id']}/role-mappings/realm", [admin])
    print(json.dumps(out))


if __name__ == "__main__":
    main()
