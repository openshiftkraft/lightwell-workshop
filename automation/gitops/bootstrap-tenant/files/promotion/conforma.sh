#!/usr/bin/env bash
# Conforma gate on PROD (Task hydrate-deployment, step conforma): for each PROD proposal the
# hydration just committed (/work/proposals.json), `ec validate image` checks the image PROD would
# run: signed by Tekton Chains through the cluster's Trusted Artifact Signer (keyless), with its
# attestation. The verdict is a CommitStatus with key conforma on the proposal's commit:
# GitOps Promoter keeps PROD's promotion waiting until it is success.
# Environment: NAMESPACE, RUN_URL, POLICY, CERT_IDENTITY, CERT_ISSUER, RHTAS_NAMESPACE.
set -euo pipefail
cd /work
target=$(jq -r .target proposals.json)
if [ "$target" != next ]; then
  echo "target $target: no proposal to check"
  exit 0
fi
proposals=$(jq -c '.proposals[] | select(.env == "prod")' proposals.json)
[ -n "$proposals" ] || { echo "no PROD proposal"; exit 0; }

rhtas="$RHTAS_NAMESPACE.svc"
curl -sfS "http://cli-server.$rhtas:8080/clients/linux/ec-amd64.gz" | gunzip > /work/ec
chmod +x /work/ec
export HOME=/work
curl -sfS "http://tuf.$rhtas/root.json" -o /work/tuf-root.json
/work/ec sigstore initialize --mirror "http://tuf.$rhtas" --root /work/tuf-root.json >/dev/null
printf '%s' "$POLICY" > /work/policy.yaml

# status <app> <sha> <phase> <description>
status() {
  oc apply -f - >/dev/null <<EOF
apiVersion: promoter.argoproj.io/v1alpha1
kind: CommitStatus
metadata:
  name: $1-prod-conforma
  namespace: $NAMESPACE
  labels:
    promoter.argoproj.io/commit-status: conforma
    lightwell/app: $1
spec:
  gitRepositoryRef: {name: acme-deployment}
  name: conforma
  sha: $2
  phase: $3
  description: "$4"
  url: $RUN_URL
EOF
}

failed=0
while read -r p; do
  app=$(jq -r .app <<<"$p"); sha=$(jq -r .sha <<<"$p"); image=$(jq -r .image <<<"$p")
  status "$app" "$sha" pending "Conforma: checking $app's image"
  echo "== $app: $image"
  if /work/ec validate image --image "$image" --policy /work/policy.yaml \
      --certificate-identity "$CERT_IDENTITY" --certificate-oidc-issuer "$CERT_ISSUER" \
      --rekor-url "http://rekor-server.$rhtas" \
      --output text; then
    status "$app" "$sha" success "Conforma: signed by Tekton Chains, attestation verified"
  else
    status "$app" "$sha" failure "Conforma: $app's image fails the policy (see the run)"
    failed=1
  fi
done <<<"$proposals"
# a failed check holds PROD (its CommitStatus); the run itself still succeeds, QA goes on
[ "$failed" = 0 ] || echo "PROD held for at least one app"
