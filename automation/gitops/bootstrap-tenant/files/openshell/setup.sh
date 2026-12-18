#!/usr/bin/env bash
# The tenant's place on the OpenShell gateway (Job openshell-tenant-setup, container workspace: the
# openshell CLI, as Platform Admin through client openshell-eagleeye). Idempotent; secrets are read
# into the CLI's environment and never printed. The identities, the gateway's CA and the admin
# client's secret come from the identities container (/shared).
# - global settings: OCSF JSON audit on, agents may propose rules, people decide them;
# - workspace <guid>: the tenant's user is an admin (sees its agent's sandboxes, decides proposed
#   rules), its pipelines' client openshell-ci-<guid> a user;
# - profiles (/setup/profile-*.yaml): where each credential may go;
# - providers from the tenant's own Secrets: gitlab (the remIQ agent's token, never root's),
#   lightwell-llm (the model key), lightwell-tpa (TPA's client secret).
set -euo pipefail
cat /etc/pki/tls/certs/ca-bundle.crt /shared/ca.crt > /tmp/bundle.pem
export SSL_CERT_FILE=/tmp/bundle.pem HOME=/tmp
OPENSHELL_OIDC_CLIENT_SECRET=$(cat /shared/admin-secret)
export OPENSHELL_OIDC_CLIENT_SECRET
openshell gateway add "$GATEWAY_URL" --name lab --oidc-issuer "$ISSUER" \
  --oidc-client-id openshell-eagleeye --oidc-audience openshell-api >/dev/null
export OPENSHELL_GATEWAY=lab
secret() { oc get secret -n "$1" "$2" -o jsonpath="{.data.$3}" | base64 -d; }

openshell settings set --global --key ocsf_json_enabled --value true --yes >/dev/null
openshell settings set --global --key agent_policy_proposals_enabled --value true --yes >/dev/null
openshell settings set --global --key proposal_approval_mode --value manual --yes >/dev/null
echo "settings: OCSF audit, proposals decided by people"

export OPENSHELL_WORKSPACE=$GUID
openshell workspace get "$GUID" >/dev/null 2>&1 || openshell workspace create --name "$GUID" >/dev/null
# shellcheck disable=SC1091
. /shared/members   # user=<subject> ci=<subject>
# a role change is a remove + add
for m in "$user:admin" "$ci:user"; do
  s=${m%:*} r=${m##*:}
  [ -n "$s" ] || continue
  openshell workspace member remove --workspace "$GUID" --subject "$s" >/dev/null 2>&1 || true
  openshell workspace member add --workspace "$GUID" --subject "$s" --role "$r" >/dev/null
done
echo "workspace $GUID: $USERNAME (admin), openshell-ci-$GUID (user)"

for p in /setup/profile-*.yaml; do
  id=$(sed -n 's/^id: *//p' "$p")
  if rv=$(openshell profile export "$id" -o yaml 2>/dev/null | sed -n 's/^resource_version: *//p') && [ -n "$rv" ]; then
    # an update names the version it replaces
    { echo "resource_version: $rv"; grep -v '^resource_version:' "$p"; } > /tmp/profile.yaml
    openshell profile update "$id" -f /tmp/profile.yaml >/dev/null
  else
    openshell profile import -f "$p" >/dev/null
  fi
  echo "profile $id"
done

# provider <name> <type> <ENV_KEY>... : create or update a provider from the variables named
provider() {
  local name=$1 type=$2; shift 2
  local args=()
  for k in "$@"; do args+=(--credential "$k"); done
  if openshell provider get "$name" >/dev/null 2>&1; then
    openshell provider update "$name" "${args[@]}" >/dev/null
  else
    openshell provider create --name "$name" --type "$type" "${args[@]}" >/dev/null
  fi
  echo "provider $name"
}
(
  GITLAB_PAT=$(secret "$SDLC_NS" gitlab-remiq-agent-pat token)
  [ -n "$GITLAB_PAT" ] || { echo "no remIQ agent token in $SDLC_NS yet" >&2; exit 1; }
  export GITLAB_PAT GITLAB_GIT_TOKEN=$GITLAB_PAT
  provider gitlab gitlab GITLAB_PAT GITLAB_GIT_TOKEN
)
( OPENAI_API_KEY=$(secret "$SDLC_NS" "$LLM_SECRET" api_key); export OPENAI_API_KEY
  provider lightwell-llm lightwell-llm OPENAI_API_KEY )
( TPA_CLIENT_SECRET=$(secret "$BUILD_NS" oidc-cli client-secret); export TPA_CLIENT_SECRET
  provider lightwell-tpa lightwell-tpa TPA_CLIENT_SECRET )
echo "done"
