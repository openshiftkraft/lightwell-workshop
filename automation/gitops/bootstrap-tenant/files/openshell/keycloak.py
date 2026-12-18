#!/usr/bin/env python3
"""The tenant's identities on OpenShell, in the lab's Keycloak realm (Job openshell-tenant-setup).
Idempotent. The realm roles and the shared clients come from the cluster (cluster/openshell).

- client openshell-ci-<guid>: the tenant's pipelines start their agent's sandboxes with it (a
  service account with the openshell-user role; workspace <guid> only);
- the subjects (Keycloak user ids) of that client and of the tenant's user, for the workspace's
  members.

Environment: KC_URL, KC_REALM, KC_ADMIN_USER, KC_ADMIN_PASSWORD, GUID, USERNAME.
Prints one JSON object: {"secret": ..., "ci": subject, "user": subject}. The caller stores the
secret in a Secret and never prints it.
"""
import json
import os
import ssl
import sys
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
        sys.exit(f"{method} {path}: {e.code} {e.read()[:300]!r}")


def main():
    user_role = call("GET", "/roles/openshell-user")
    if not user_role:
        sys.exit("no realm role openshell-user yet (cluster/openshell sets it up)")
    client_id = f"openshell-ci-{os.environ['GUID']}"
    found = call("GET", f"/clients?clientId={client_id}")
    rep = {"clientId": client_id, "protocol": "openid-connect", "enabled": True, "publicClient": False,
           "standardFlowEnabled": False, "directAccessGrantsEnabled": False, "serviceAccountsEnabled": True}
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
    sa = call("GET", f"/clients/{cid}/service-account-user")
    call("POST", f"/users/{sa['id']}/role-mappings/realm", [user_role])
    users = call("GET", f"/users?username={urllib.parse.quote(os.environ['USERNAME'])}&exact=true") or []
    print(json.dumps({"secret": (call("GET", f"/clients/{cid}/client-secret") or {}).get("value"),
                      "ci": sa["id"], "user": users[0]["id"] if users else ""}))


if __name__ == "__main__":
    main()
