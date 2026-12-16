#!/usr/bin/env bash
# Publish a Lightwell remediation to the tenant's Nexus and TPA.
# Reproduces the publication flow of the Lightwell Network:
#   1. Uploads a remediated Maven artifact to Nexus (lightwell-remediated repo)
#   2. Publishes OSV advisories to TPA so the base version shows vulnerabilities
#      that are resolved by the remediated version
#
# Usage:
#   ./publish-remediation.sh <groupId:artifactId:version> <rhlw-suffix> [description] [cve-id]
#   ./publish-remediation.sh adapt-plan
#
# Example:
#   ./publish-remediation.sh com.fasterxml.jackson.core:jackson-databind:2.13.5 rhlw-00001 "Jackson Databind"
# Junction fixture (ADR-073 / ADR-087) — note the 0.0 padding; uses the
# hard-stop jar from fixtures/, Showroom _attachments/, or REMEDIATED_JAR
# (never restamped upstream):
#   ./publish-remediation.sh org.json:json:20220320 0.0.rhlw-00003 "org.json nesting" CVE-2022-45688
#   ./publish-remediation.sh adapt-plan   # same GAV — Showroom student path
#
# CVE_IDS=CVE-2022-45688 overrides TPA search when the tenant CVE corpus
# lacks the advisory (q=json matches jackson). A CVE in [description] is
# also preferred when TPA returns unrelated hits.

set -euo pipefail

# When run from a checked-out tree, prefer the sibling builder. Lab content
# uses `curl …/publish-remediation.sh | bash -s -- …`, so BASH_SOURCE is a
# pipe fd with no sibling — fall back to the embedded copy below.
# BASH_SOURCE is unset when piped via curl|bash; guard against set -u.
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]:-}")" 2>/dev/null && pwd || true)
BUILD_OSV_PY=""
if [ -n "${SCRIPT_DIR}" ] && [ -f "${SCRIPT_DIR}/build-osv-advisory.py" ]; then
  BUILD_OSV_PY="${SCRIPT_DIR}/build-osv-advisory.py"
fi

# Showroom / operator alias for the adapt-plan junction (ADR-073 / ADR-087).
if [ "${1:-}" = "adapt-plan" ] || [ "${1:-}" = "--adapt-plan" ]; then
  set -- "org.json:json:20220320" "0.0.rhlw-00003" "org.json nesting" "CVE-2022-45688"
fi

if [ $# -lt 2 ]; then
  echo "Usage: $0 <groupId:artifactId:version> <rhlw-suffix> [description] [cve-id]"
  echo "       $0 adapt-plan"
  echo ""
  echo "Example:"
  echo "  $0 com.fasterxml.jackson.core:jackson-databind:2.13.5 rhlw-00001 \"Jackson Databind\""
  echo "  $0 org.json:json:20220320 0.0.rhlw-00003 \"org.json nesting\" CVE-2022-45688"
  echo "  $0 adapt-plan"
  exit 1
fi

GAV="$1"
RHLW_SUFFIX="$2"
DESCRIPTION="${3:-Lightwell-remediated build}"
CVE_OVERRIDE="${4:-${CVE_IDS:-}}"

# Parse GAV
GROUP_ID=$(echo "${GAV}" | cut -d: -f1)
ARTIFACT_ID=$(echo "${GAV}" | cut -d: -f2)
BASE_VERSION=$(echo "${GAV}" | cut -d: -f3)
RHLW_VERSION="${BASE_VERSION}.${RHLW_SUFFIX}"
GROUP_PATH=$(echo "${GROUP_ID}" | tr '.' '/')

echo "=== Publishing Lightwell Remediation ==="
echo ""
echo "  Package:     ${GROUP_ID}:${ARTIFACT_ID}"
echo "  Base version: ${BASE_VERSION}"
echo "  LW version:  ${RHLW_VERSION}"
echo "  Description: ${DESCRIPTION}"
echo ""

# Discover tenant GUID
# Derived from the logged-in user, which is right in the Showroom terminal.
# Overridable because anyone debugging as cluster-admin would otherwise get
# GUID=admin and every namespace lookup would miss.
#
# Without an `oc login` the terminal falls back to the Showroom pod's own
# service account, which can read nothing outside its namespace. That used to
# produce GUID=system:serviceaccount:... and a namespace lookup that failed
# with its error on /dev/null, so the script died right after "Discovering
# Nexus" with no explanation. Say what is wrong instead.
if [ -z "${GUID:-}" ]; then
  WHOAMI=$(oc whoami 2>/dev/null || true)
  case "${WHOAMI}" in
    user-*) GUID="${WHOAMI#user-}" ;;
    "")
      echo "ERROR: not logged in to OpenShift." >&2
      echo "  Run the login command from Module 2 first:" >&2
      echo "    oc login -u user-<GUID> -p <password> https://kubernetes.default.svc:443 --insecure-skip-tls-verify" >&2
      exit 1 ;;
    *)
      echo "ERROR: logged in as '${WHOAMI}', not as your tenant user." >&2
      echo "  That identity cannot reach your artifact manager. If this says" >&2
      echo "  'system:serviceaccount:...' the terminal never logged in at all." >&2
      echo "  Run the login command from Module 2:" >&2
      echo "    oc login -u user-<GUID> -p <password> https://kubernetes.default.svc:443 --insecure-skip-tls-verify" >&2
      echo "  (or set GUID=<your guid> if you are debugging as cluster-admin)" >&2
      exit 1 ;;
  esac
fi
USERNAME="user-${GUID}"

# ---------------------------------------------------------------------------
# Part 1: Nexus — upload remediated artifact
# ---------------------------------------------------------------------------
echo "--- Discovering Nexus ---"
NEXUS_NS="lightwell-nexus-${GUID}"
NEXUS_HOST=$(oc get route nexus -n "${NEXUS_NS}" -o jsonpath='{.spec.host}' 2>/dev/null \
  || oc get route -n "${NEXUS_NS}" -o jsonpath='{.items[0].spec.host}' 2>/dev/null \
  || true)
if [ -z "${NEXUS_HOST}" ]; then
  echo "ERROR: no route found in namespace ${NEXUS_NS}." >&2
  echo "  Check that you are logged in as user-${GUID} (oc whoami)." >&2
  exit 1
fi
NEXUS_PASS=$(oc get secret nexus-admin-secret -n "${NEXUS_NS}" -o jsonpath='{.data.password}' | base64 -d)
echo "  Nexus host: ${NEXUS_HOST}"
echo "  Nexus namespace: ${NEXUS_NS}"
echo ""

# POM generation is deferred until after JAR sourcing — when the GitLab
# rhlw-seed repo has this version, its POM (with full dependencies and
# license) is used instead of a generated minimal POM.
POM_FILE=$(mktemp)

# Build / select the remediated JAR.
#
# Generic demos: restamp the upstream jar under the .rhlw version (classes
# present so apps still run). ADR-073 junction (org.json nesting hard-stop)
# MUST use a real remediated binary — restamping upstream leaves
# SwiftMessageParserIT green and breaks the adapt-plan demo. Prefer, in order:
#   1) REMEDIATED_JAR=/path/to.jar
#   2) tenant GitLab rhlw-seed repo (Maven layout: groupPath/artifactId/version/)
#   3) remediation-helper/fixtures/<g>-<a>-<rhlw>.jar (when SCRIPT_DIR known)
#   4) same basename next to this script (Showroom _attachments/ sibling)
#   5) ~/.m2/repository/.../<rhlw>/<a>-<rhlw>.jar
#   6) restamp upstream (forbidden for the org.json junction GAV)
echo "--- Resolving remediated JAR ---"
JAR_FILE=$(mktemp)
JAR_SOURCE=""
FIXTURE_NAME="${GROUP_ID}-${ARTIFACT_ID}-${RHLW_VERSION}.jar"
M2_JAR="${HOME}/.m2/repository/${GROUP_PATH}/${ARTIFACT_ID}/${RHLW_VERSION}/${ARTIFACT_ID}-${RHLW_VERSION}.jar"

# Derive the GitLab host from the Nexus route (same apps domain).
APPS_DOMAIN=$(echo "${NEXUS_HOST}" | sed "s/^nexus-lightwell-nexus-${GUID}\.//")
GITLAB_RAW_HOST="gitlab-gitlab.${APPS_DOMAIN}"
# The tenant GitLab group follows the acme-{guid} convention.
GITLAB_GROUP="acme-${GUID}"

# Base URL for raw file downloads from the rhlw-seed repo.
GITLAB_SEED_BASE="https://${GITLAB_RAW_HOST}/${GITLAB_GROUP}/rhlw-seed/-/raw/main"
# Version directory path in the seed repo (Maven layout).
SEED_VERSION_DIR="${GROUP_PATH}/${ARTIFACT_ID}/${RHLW_VERSION}"

# Check whether the rhlw-seed repo has this exact remediation version.
# When it does, we download ALL artifacts (jar, pom, sources, javadoc,
# SBOM, provenance, signatures, checksums, maven-metadata) and upload
# them to Nexus as-is — no generated POM, no restamp, no synthetic metadata.
# This flag controls whether we skip POM/metadata generation later.
SEED_FROM_GITLAB=false

fetch_gitlab_seed() {
  local jar_path="${SEED_VERSION_DIR}/${ARTIFACT_ID}-${RHLW_VERSION}.jar"
  local url="${GITLAB_SEED_BASE}/${jar_path}"
  echo "  Looking for remediated JAR in GitLab rhlw-seed repo..."
  echo "  URL: ${url}"
  if curl -sfk --max-time 120 -o "${JAR_FILE}" "${url}" && [ -s "${JAR_FILE}" ]; then
    JAR_SOURCE="gitlab rhlw-seed ${jar_path}"
    SEED_FROM_GITLAB=true
    return 0
  fi
  echo "  Not found in rhlw-seed repo"
  return 1
}

FIXTURE_JAR=""
if [ -n "${SCRIPT_DIR}" ] && [ -f "${SCRIPT_DIR}/fixtures/${FIXTURE_NAME}" ]; then
  FIXTURE_JAR="${SCRIPT_DIR}/fixtures/${FIXTURE_NAME}"
elif [ -n "${SCRIPT_DIR}" ] && [ -f "${SCRIPT_DIR}/${FIXTURE_NAME}" ]; then
  FIXTURE_JAR="${SCRIPT_DIR}/${FIXTURE_NAME}"
fi
# Junction GAV — restamp is not a remediation (ADR-073 / ADR-087).
IS_ORGJSON_JUNCTION=false
if [ "${GROUP_ID}" = "org.json" ] && [ "${ARTIFACT_ID}" = "json" ] \
   && [ "${BASE_VERSION}" = "20220320" ] && [[ "${RHLW_SUFFIX}" == *rhlw-00003* ]]; then
  IS_ORGJSON_JUNCTION=true
fi

if [ -n "${REMEDIATED_JAR:-}" ] && [ -f "${REMEDIATED_JAR}" ]; then
  cp "${REMEDIATED_JAR}" "${JAR_FILE}"
  JAR_SOURCE="REMEDIATED_JAR=${REMEDIATED_JAR}"
# Preferred source: tenant GitLab rhlw-seed repo (public, always available)
elif fetch_gitlab_seed; then
  :
elif [ -n "${FIXTURE_JAR}" ]; then
  cp "${FIXTURE_JAR}" "${JAR_FILE}"
  JAR_SOURCE="fixture ${FIXTURE_JAR}"
elif [ -f "${M2_JAR}" ]; then
  cp "${M2_JAR}" "${JAR_FILE}"
  JAR_SOURCE="local m2 ${M2_JAR}"
elif [ "${IS_ORGJSON_JUNCTION}" = true ]; then
  echo "ERROR: org.json junction requires the nesting hard-stop jar." >&2
  echo "  Restamping upstream ${BASE_VERSION} leaves SwiftMessageParserIT green." >&2
  echo "  Provide one of:" >&2
  echo "    GitLab rhlw-seed repo: ${GROUP_PATH}/${ARTIFACT_ID}/${RHLW_VERSION}/${ARTIFACT_ID}-${RHLW_VERSION}.jar" >&2
  echo "    REMEDIATED_JAR=/path/to/json-${RHLW_VERSION}.jar" >&2
  echo "    ${SCRIPT_DIR:-.}/fixtures/${FIXTURE_NAME}" >&2
  echo "    ${M2_JAR}" >&2
  rm -f "${JAR_FILE}"
  exit 1
else
  UPSTREAM_JAR="https://${NEXUS_HOST}/repository/maven-public/${GROUP_PATH}/${ARTIFACT_ID}/${BASE_VERSION}/${ARTIFACT_ID}-${BASE_VERSION}.jar"
  if curl -sfk --max-time 120 -o "${JAR_FILE}" "${UPSTREAM_JAR}" && [ -s "${JAR_FILE}" ]; then
    JAR_SOURCE="restamped upstream ${ARTIFACT_ID} ${BASE_VERSION}"
    # Stamp it so the remediated build is distinguishable from the original.
    STAMP_FILE=$(mktemp)
    printf 'Lightwell-Remediation: %s\nLightwell-Base-Version: %s\n' \
      "${RHLW_VERSION}" "${BASE_VERSION}" > "${STAMP_FILE}"
    python3 - "${JAR_FILE}" "${GROUP_ID}" "${ARTIFACT_ID}" "${RHLW_VERSION}" "${STAMP_FILE}" <<'PYEOF' || true
import sys, zipfile
jar_path, group_id, artifact_id, rhlw_version, stamp_path = sys.argv[1:6]
props_path = f"META-INF/maven/{group_id}/{artifact_id}/pom.properties"
with zipfile.ZipFile(jar_path, "r") as zin:
    entries = {i.filename: zin.read(i) for i in zin.infolist()}
if props_path in entries:
    old = entries[props_path].decode("utf-8", "replace")
    new = "\n".join(
        f"version={rhlw_version}" if line.startswith("version=") else line
        for line in old.splitlines()
    ) + "\n"
    entries[props_path] = new.encode("utf-8")
pom_path = f"META-INF/maven/{group_id}/{artifact_id}/pom.xml"
if pom_path in entries:
    old = entries[pom_path].decode("utf-8", "replace")
    import re
    new = re.sub(r"<version>[^<]+</version>", f"<version>{rhlw_version}</version>", old, count=1)
    entries[pom_path] = new.encode("utf-8")
entries["META-INF/lightwell-remediation.txt"] = open(stamp_path, "rb").read()
with zipfile.ZipFile(jar_path, "w", zipfile.ZIP_DEFLATED) as zout:
    for name, data in entries.items():
        zout.writestr(name, data)
PYEOF
    rm -f "${STAMP_FILE}"
  else
    echo "  WARN: could not fetch ${UPSTREAM_JAR}"
    echo "        falling back to a placeholder -- the remediated dependency"
    echo "        will resolve but will not run"
    JAR_SOURCE="placeholder"
    PLACEHOLDER_FILE=$(mktemp)
    echo "remediated-${RHLW_VERSION}" > "${PLACEHOLDER_FILE}"
    jar cf "${JAR_FILE}" "${PLACEHOLDER_FILE}" 2>/dev/null \
      || python3 -c "import zipfile,sys; z=zipfile.ZipFile(sys.argv[1],'w'); z.write(sys.argv[2],'lw-placeholder.txt'); z.close()" "${JAR_FILE}" "${PLACEHOLDER_FILE}"
    rm -f "${PLACEHOLDER_FILE}"
  fi
fi
echo "  JAR source: ${JAR_SOURCE} ($(wc -c < "${JAR_FILE}" | tr -d ' ') bytes)"

# Junction: refuse to publish a jar that lacks the nesting hard-stop marker.
if [ "${IS_ORGJSON_JUNCTION}" = true ]; then
  if ! python3 - "${JAR_FILE}" <<'PY'
import sys, zipfile
path = sys.argv[1]
with zipfile.ZipFile(path) as z:
    data = z.read("org/json/JSONML.class")
if b"Maximum nesting depth" not in data:
    raise SystemExit(1)
PY
  then
    echo "ERROR: ${JAR_FILE} is not the nesting hard-stop build" >&2
    echo "  (org/json/JSONML.class lacks 'Maximum nesting depth')." >&2
    echo "  Refusing to publish a restamped upstream as ${RHLW_VERSION}." >&2
    rm -f "${JAR_FILE}"
    exit 1
  fi
  echo "  Verified nesting hard-stop marker in JSONML.class"
fi
echo "  JAR resolved"

# ---------------------------------------------------------------------------
# Nexus upload — two paths depending on whether the full seed is available.
# ---------------------------------------------------------------------------
REPO="lightwell-remediated"
BASE_URL="https://${NEXUS_HOST}/repository/${REPO}/${GROUP_PATH}/${ARTIFACT_ID}"

# Helper: upload a single file to the Nexus hosted repo via PUT.
nexus_put() {
  local remote_path="$1" local_file="$2" label="$3"
  local http
  http=$(curl -sk -u "admin:${NEXUS_PASS}" -X PUT \
    "${BASE_URL}/${remote_path}" \
    -H "Content-Type: application/octet-stream" \
    --data-binary @"${local_file}" -o /dev/null -w "%{http_code}")
  printf "  %-60s HTTP %s\n" "${label}" "${http}"
}

echo ""
echo "--- Publishing to Nexus (${REPO}) ---"

if [ "${SEED_FROM_GITLAB}" = true ]; then
  # -------------------------------------------------------------------------
  # Full seed path: the rhlw-seed repo has all artifacts for this version
  # (jar, pom, sources, javadoc, SBOM, provenance, signatures, checksums).
  # Download and upload each file to Nexus as-is — no generated POM, no
  # generated metadata, no restamp. This preserves the real Lightwell POM
  # (with dependencies/licenses), GPG signatures, and provenance.
  # -------------------------------------------------------------------------
  echo "  Uploading all artifacts from GitLab rhlw-seed repo..."
  SEED_TMPDIR=$(mktemp -d)

  # List every file in the version directory via the GitLab Tree API.
  TREE_URL="https://${GITLAB_RAW_HOST}/api/v4/projects/${GITLAB_GROUP}%2Frhlw-seed/repository/tree?path=${SEED_VERSION_DIR}&per_page=100"
  SEED_FILES=$(curl -sfk "${TREE_URL}" | python3 -c "
import json, sys
for f in json.load(sys.stdin):
    if f['type'] == 'blob':
        print(f['name'])
" 2>/dev/null || true)

  if [ -z "${SEED_FILES}" ]; then
    echo "  WARN: could not list files in rhlw-seed/${SEED_VERSION_DIR}"
    echo "  Falling back to JAR-only upload"
    SEED_FROM_GITLAB=false
  fi
fi

if [ "${SEED_FROM_GITLAB}" = true ]; then
  # Upload every file from the seed version directory.
  SEED_COUNT=0
  for fname in ${SEED_FILES}; do
    local_path="${SEED_TMPDIR}/${fname}"
    raw_url="${GITLAB_SEED_BASE}/${SEED_VERSION_DIR}/${fname}"
    if curl -sfk --max-time 120 -o "${local_path}" "${raw_url}" && [ -s "${local_path}" ]; then
      nexus_put "${RHLW_VERSION}/${fname}" "${local_path}" "${fname}"
      SEED_COUNT=$((SEED_COUNT + 1))
    else
      echo "  WARN: failed to download ${fname}"
    fi
  done

  # Upload the artifact-level maven-metadata.xml (lists all versions).
  META_RAW_URL="${GITLAB_SEED_BASE}/${GROUP_PATH}/${ARTIFACT_ID}/maven-metadata.xml"
  META_LOCAL="${SEED_TMPDIR}/maven-metadata.xml"
  if curl -sfk --max-time 30 -o "${META_LOCAL}" "${META_RAW_URL}" && [ -s "${META_LOCAL}" ]; then
    nexus_put "maven-metadata.xml" "${META_LOCAL}" "maven-metadata.xml"
    SEED_COUNT=$((SEED_COUNT + 1))
    # Also upload maven-metadata.xml checksums if present.
    for ext in md5 sha1 sha256; do
      CSUM_URL="${META_RAW_URL}.${ext}"
      CSUM_LOCAL="${SEED_TMPDIR}/maven-metadata.xml.${ext}"
      if curl -sfk --max-time 10 -o "${CSUM_LOCAL}" "${CSUM_URL}" && [ -s "${CSUM_LOCAL}" ]; then
        nexus_put "maven-metadata.xml.${ext}" "${CSUM_LOCAL}" "maven-metadata.xml.${ext}"
        SEED_COUNT=$((SEED_COUNT + 1))
      fi
    done
  else
    echo "  WARN: no maven-metadata.xml in rhlw-seed — generating one"
    # Fall back to a generated metadata with just this version.
    cat > "${META_LOCAL}" <<METAEOF
<?xml version="1.0" encoding="UTF-8"?>
<metadata>
  <groupId>${GROUP_ID}</groupId>
  <artifactId>${ARTIFACT_ID}</artifactId>
  <versioning>
    <latest>${RHLW_VERSION}</latest>
    <release>${RHLW_VERSION}</release>
    <versions>
      <version>${RHLW_VERSION}</version>
    </versions>
  </versioning>
</metadata>
METAEOF
    nexus_put "maven-metadata.xml" "${META_LOCAL}" "maven-metadata.xml (generated)"
  fi

  echo "  ${SEED_COUNT} artifacts uploaded from rhlw-seed"
  rm -rf "${SEED_TMPDIR}"

else
  # -------------------------------------------------------------------------
  # Fallback path: no full seed available. Generate a minimal POM (with
  # upstream license walked from parent POMs) and a single-version
  # maven-metadata.xml. Upload POM + JAR + metadata.
  # -------------------------------------------------------------------------
  echo "--- Creating POM (generated) ---"

  # Carry the upstream licence into the remediated POM. A real Lightwell
  # rebuild keeps the original licence; a POM that declares none reads as
  # "the licence was removed" to anything comparing the two.
  LICENSE_BLOCK=$(python3 -c "
import re, ssl, sys, urllib.request
base, group_path, artifact, version = sys.argv[1:5]
ctx = ssl.create_default_context(); ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE

def pom_for(gpath, art, ver):
    url = '%s/%s/%s/%s/%s-%s.pom' % (base, gpath, art, ver, art, ver)
    try:
        with urllib.request.urlopen(url, context=ctx, timeout=30) as f:
            return f.read().decode('utf-8', 'replace')
    except Exception:
        return None

for _ in range(4):
    pom = pom_for(group_path, artifact, version)
    if pom is None:
        break
    m = re.search(r'<licenses>.*?</licenses>', pom, re.S)
    if m:
        print('    ' + m.group(0).strip())
        break
    par = re.search(r'<parent>(.*?)</parent>', pom, re.S)
    if not par:
        break
    def tag(name):
        t = re.search(r'<%s>([^<]+)</%s>' % (name, name), par.group(1))
        return t.group(1).strip() if t else None
    g, a, v = tag('groupId'), tag('artifactId'), tag('version')
    if not (g and a and v):
        break
    group_path, artifact, version = g.replace('.', '/'), a, v
" "https://${NEXUS_HOST}/repository/maven-public" "${GROUP_PATH}" "${ARTIFACT_ID}" "${BASE_VERSION}" 2>/dev/null || true)
  if [ -n "${LICENSE_BLOCK}" ]; then
    echo "  Carrying upstream licence through"
  else
    echo "  WARN: no <licenses> found upstream for ${ARTIFACT_ID} ${BASE_VERSION}"
  fi

  cat > "${POM_FILE}" <<POMEOF
<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0"
         xsi:schemaLocation="http://maven.apache.org/POM/4.0.0 http://maven.apache.org/xsd/maven-4.0.0.xsd"
         xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
    <modelVersion>4.0.0</modelVersion>
    <groupId>${GROUP_ID}</groupId>
    <artifactId>${ARTIFACT_ID}</artifactId>
    <version>${RHLW_VERSION}</version>
    <name>${DESCRIPTION}</name>
    <description>Lightwell-remediated build of ${ARTIFACT_ID} ${BASE_VERSION}</description>
${LICENSE_BLOCK}
</project>
POMEOF
  echo "  POM created"

  echo -n "  Uploading POM... "
  HTTP=$(curl -sk -u "admin:${NEXUS_PASS}" -X PUT \
    "${BASE_URL}/${RHLW_VERSION}/${ARTIFACT_ID}-${RHLW_VERSION}.pom" \
    -H "Content-Type: application/xml" --data-binary @"${POM_FILE}" -o /dev/null -w "%{http_code}")
  echo "HTTP ${HTTP}"

  echo -n "  Uploading JAR... "
  HTTP=$(curl -sk -u "admin:${NEXUS_PASS}" -X PUT \
    "${BASE_URL}/${RHLW_VERSION}/${ARTIFACT_ID}-${RHLW_VERSION}.jar" \
    -H "Content-Type: application/java-archive" --data-binary @"${JAR_FILE}" -o /dev/null -w "%{http_code}")
  echo "HTTP ${HTTP}"

  # Generate and upload a single-version maven-metadata.xml.
  META_FILE=$(mktemp)
  cat > "${META_FILE}" <<METAEOF
<?xml version="1.0" encoding="UTF-8"?>
<metadata>
  <groupId>${GROUP_ID}</groupId>
  <artifactId>${ARTIFACT_ID}</artifactId>
  <versioning>
    <latest>${RHLW_VERSION}</latest>
    <release>${RHLW_VERSION}</release>
    <versions>
      <version>${RHLW_VERSION}</version>
    </versions>
  </versioning>
</metadata>
METAEOF

  echo -n "  Uploading metadata... "
  HTTP=$(curl -sk -u "admin:${NEXUS_PASS}" -X PUT \
    "${BASE_URL}/maven-metadata.xml" \
    -H "Content-Type: application/xml" --data-binary @"${META_FILE}" -o /dev/null -w "%{http_code}")
  echo "HTTP ${HTTP}"

  rm -f "${META_FILE}"
fi

rm -f "${POM_FILE}" "${JAR_FILE}" "${STAMP_FILE:-}" "${PLACEHOLDER_FILE:-}"

echo ""
echo "  ${GROUP_ID}:${ARTIFACT_ID}:${RHLW_VERSION}"
echo "  is now available in https://${NEXUS_HOST}/repository/${REPO}"

# ---------------------------------------------------------------------------
# Part 2: TPA — publish OSV advisories
# ---------------------------------------------------------------------------
echo ""
echo "--- Discovering TPA ---"
TPA_NS="tpa-${GUID}"

# APPS_DOMAIN was derived earlier (JAR sourcing section).
# Prefer the real server Route. tpa-{guid} is the tpa-short-url Route, which
# serves the UI redirect but not /api, so every API call against it returns
# nothing and the script dies on pipefail with no message.
TPA_HOST=$(oc get route -n "tpa-${GUID}" -l app.kubernetes.io/name=server \
  -o jsonpath='{.items[0].spec.host}' 2>/dev/null || true)
if [ -z "${TPA_HOST}" ]; then
  TPA_HOST=$(oc get route -n "tpa-${GUID}" -o jsonpath='{range .items[*]}{.spec.host}{"\n"}{end}' 2>/dev/null \
    | grep -E "^server-" | head -1 || true)
fi
if [ -z "${TPA_HOST}" ]; then
  TPA_HOST="server-tpa-${GUID}.${APPS_DOMAIN}"
fi
KC_HOST="sso.${APPS_DOMAIN}"

echo "  TPA host: ${TPA_HOST}"
echo "  Keycloak: ${KC_HOST}"

# Get the OIDC client secret for TPA
OIDC_SECRET=$(oc get secret oidc-cli -n "${TPA_NS}" -o jsonpath='{.data.client-secret}' 2>/dev/null | base64 -d 2>/dev/null)
if [ -z "${OIDC_SECRET}" ]; then
  echo ""
  echo "  ERROR: Cannot read the TPA OIDC secret (oidc-cli) in namespace ${TPA_NS}."
  echo "  Your user may not have permission to read secrets in that namespace."
  echo "  Ask your cluster administrator to grant read access, or run this script"
  echo "  as a cluster admin."
  echo ""
  echo "  Nexus remediation was published successfully — only TPA advisories were skipped."
  echo ""
  echo "=== Remediation published (Nexus only) ==="
  exit 0
fi

echo -n "  Acquiring token... "
# Not piped straight into python: an unreachable Keycloak returns an empty
# body, python raises, and set -o pipefail turns that into a bare exit 1 with
# nothing printed -- the failure path below never gets a chance to run.
TOKEN_RAW=$(curl -sk --max-time 60 -X POST \
  "https://${KC_HOST}/realms/sso/protocol/openid-connect/token" \
  -d "grant_type=client_credentials" \
  -d "client_id=tpa-cli" \
  -d "client_secret=${OIDC_SECRET}" \
  -d "scope=create:document read:document" || true)
TPA_TOKEN=$(printf '%s' "${TOKEN_RAW}" | python3 -c "
import sys, json
try:
    print(json.load(sys.stdin).get('access_token',''))
except Exception:
    print('')
" 2>/dev/null || true)

if [ -z "${TPA_TOKEN}" ]; then
  echo "FAILED"
  echo ""
  echo "  ERROR: Could not acquire an OIDC token from Keycloak."
  echo "  Check that the Keycloak server is reachable at https://${KC_HOST}"
  echo "  and that the tpa-cli client is configured in the sso realm."
  echo ""
  echo "  Nexus remediation was published successfully — only TPA advisories were skipped."
  echo ""
  echo "=== Remediation published (Nexus only) ==="
  exit 0
fi
echo "OK"

# Query TPA for existing vulnerabilities affecting this package.
#
# Strategy (most precise first):
#   1. POST /api/v3/vulnerability/analyze with the full purl — queries by
#      package identity, not text matching. Returns every CVE that TPA has
#      linked to this exact package version.
#   2. GET  /api/v3/vulnerability?q=<artifactId> — free-text title search.
#   3. GET  /api/v3/vulnerability?q=<description> — retry with product name.

PURL="pkg:maven/${GROUP_ID}/${ARTIFACT_ID}@${BASE_VERSION}"
CVE_META_FILE=$(mktemp)
echo "  Querying by purl: ${PURL}"
ANALYZE_RAW=$(curl -sk --max-time 60 -w '\n%{http_code}' -X POST \
  "https://${TPA_HOST}/api/v3/vulnerability/analyze" \
  -H "Authorization: Bearer ${TPA_TOKEN}" \
  -H "Content-Type: application/json" \
  -d "{\"purls\":[\"${PURL}\"]}" || true)
ANALYZE_CODE=$(printf '%s' "${ANALYZE_RAW}" | tail -1)
if [ "${ANALYZE_CODE}" = "200" ]; then
  VULN_IDS=$(printf '%s' "${ANALYZE_RAW}" | sed '$d' | python3 -c "
import sys, json
data = json.load(sys.stdin)
meta = {}
for key, val in data.items():
    ids = []
    for v in val.get('details', []):
        cve = v.get('identifier', '')
        if not cve.startswith('CVE-'):
            continue
        ids.append(cve)
        best_score = None
        best_severity = ''
        for ps in v.get('purl_statuses', []):
            adv_id = (ps.get('advisory') or {}).get('identifier', '')
            if adv_id.startswith('RHLW-'):
                continue
            for s in sorted(ps.get('scores', []), key=lambda x: x.get('type',''), reverse=True):
                if s.get('value') is not None:
                    best_score = s['value']
                    best_severity = s.get('severity', '')
                    break
            if best_score is not None:
                break
        meta[cve] = {
            'title': (v.get('title') or '')[:80],
            'severity': best_severity,
            'score': best_score,
        }
    print(' '.join(ids))
    break
with open('${CVE_META_FILE}', 'w') as f:
    json.dump(meta, f)
")
  if [ -n "${VULN_IDS}" ]; then
    echo "  Found CVEs via purl analyze"
  fi
fi

if [ -z "${VULN_IDS:-}" ]; then
  echo "  No results from purl analyze — falling back to title search on '${ARTIFACT_ID}'..."
  VULN_RAW=$(curl -sk --max-time 60 -w '\n%{http_code}' \
    "https://${TPA_HOST}/api/v3/vulnerability?q=${ARTIFACT_ID}&limit=100" \
    -H "Authorization: Bearer ${TPA_TOKEN}" || true)
  VULN_CODE=$(printf '%s' "${VULN_RAW}" | tail -1)
  if [ "${VULN_CODE}" != "200" ]; then
    echo ""
    echo "  ERROR: TPA vulnerability query returned HTTP ${VULN_CODE:-000}"
    echo "  URL: https://${TPA_HOST}/api/v3/vulnerability"
    echo "  The Nexus upload above succeeded; only advisory publication is affected."
    exit 1
  fi
  VULN_IDS=$(printf '%s' "${VULN_RAW}" | sed '$d' | python3 -c "
import sys, json
data = json.load(sys.stdin)
ids = [v['identifier'] for v in data.get('items', []) if v.get('identifier','').startswith('CVE-')]
print(' '.join(ids))
")
fi

# TPA free-text search matches the advisory's product name, not the Maven
# artifactId, so hyphenated ids miss: 'commons-text' returns nothing while
# 'Apache Commons Text' returns CVE-2022-42889. Retry with the human-readable
# DESCRIPTION before giving up.
if [ -z "${VULN_IDS}" ] && [ -n "${DESCRIPTION}" ] \
   && [ "${DESCRIPTION}" != "Lightwell-remediated build" ]; then
  echo "  No match on '${ARTIFACT_ID}' — retrying as '${DESCRIPTION}'..."
  DESC_Q=$(python3 -c "import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1]))" "${DESCRIPTION}")
  VULN_RETRY=$(curl -sk --max-time 60 -w '\n%{http_code}' \
    "https://${TPA_HOST}/api/v3/vulnerability?q=${DESC_Q}&limit=100" \
    -H "Authorization: Bearer ${TPA_TOKEN}" || true)
  if [ "$(printf '%s' "${VULN_RETRY}" | tail -1)" = "200" ]; then
    VULN_IDS=$(printf '%s' "${VULN_RETRY}" | sed '$d' | python3 -c "
import sys, json
data = json.load(sys.stdin)
ids = [v['identifier'] for v in data.get('items', []) if v.get('identifier','').startswith('CVE-')]
print(' '.join(ids))
")
  fi
fi

# Prefer an explicit CVE (arg/env) or one named in the description. TPA
# free-text for short artifactIds like "json" returns jackson CVEs first —
# those must not become the Lightwell advisory for org.json.
DESC_CVE=$(printf '%s' "${DESCRIPTION}" | grep -Eo 'CVE-[0-9]{4}-[0-9]+' | head -1 || true)
FORCE_CVE="${CVE_OVERRIDE:-${DESC_CVE}}"
if [ -n "${FORCE_CVE}" ]; then
  FORCE_CVE=$(printf '%s' "${FORCE_CVE}" | tr ',;' '  ')
  echo "  Using explicit CVE(s): ${FORCE_CVE}"
  VULN_IDS="${FORCE_CVE}"
fi

if [ -z "${VULN_IDS}" ]; then
  echo ""
  echo "  No CVEs found for ${ARTIFACT_ID} in TPA — skipping advisory publication."
  echo "  Tip: pass the CVE as a 4th arg or CVE_IDS=… when the corpus lacks it."
  echo ""
  echo "=== Remediation published (Nexus only) ==="
  exit 0
fi

# Convert to array — no cap; publish advisories for every CVE TPA knows about.
read -ra CVE_ARRAY <<< "${VULN_IDS}"
CVE_COUNT=${#CVE_ARRAY[@]}

NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
GAV_HASH=$(echo -n "${GAV}" | sha256sum | cut -c1-10)
NUM_BASE=$(printf "%d" "0x${GAV_HASH:0:5}")
YEAR=$(date +%Y)

echo ""
echo ""
echo "--- Publishing Lightwell OSV advisories ---"
echo "  (GHSA/OSV enrichment + curated sinks when known)"
echo ""

# Detect terminal width via /dev/tty — works even in curl|bash where
# stdin is a pipe and tput/stty on stdin return the default 80. Without a
# terminal (a pipeline task) opening /dev/tty fails: under set -e that must
# not end the script, so the width falls back to the default below.
TERM_WIDTH=$( (stty size </dev/tty) 2>/dev/null | awk '{print $2}' ) || true
if [ -z "${TERM_WIDTH}" ] || [ "${TERM_WIDTH}" -lt 40 ] 2>/dev/null; then
  TERM_WIDTH=160
fi
FIXED_COLS=55
TITLE_WIDTH=$((TERM_WIDTH - FIXED_COLS))
if [ "${TITLE_WIDTH}" -lt 20 ]; then TITLE_WIDTH=20; fi

printf "  %-18s %-16s %-15s %s\n" "ADVISORY" "CVE" "CVSS" "TITLE"
printf "  %-18s %-16s %-15s %s\n" "──────────────────" "────────────────" "───────────────" "$(printf '%*s' "${TITLE_WIDTH}" '' | tr ' ' '─')"

PUBLISHED=0
SKIPPED=0

# Write the embedded builder once per run when the sibling module is absent
# (curl|bash lab path). Keep in sync with build-osv-advisory.py.
EMBED_BUILDER=""
write_embedded_builder() {
  EMBED_BUILDER=$(mktemp)
  cat > "${EMBED_BUILDER}" <<'BUILD_OSV_PY'
#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any

OSV_API = "https://api.osv.dev/v1/vulns"
SINK_CATALOG: dict[str, dict[str, list[str]]] = {
    "org.json:json": {
        "affected_classes": ["org.json.JSONML", "org.json.XML"],
        "affected_methods": [
            "org.json.JSONML.toJSONArray",
            "org.json.JSONML.toJSONObject",
            "org.json.XML.toJSONObject",
        ],
    },
}
LIGHTWELL_REF = {
    "url": "https://access.redhat.com/security/updates/lightwell",
    "type": "WEB",
}


def http_get_json(url: str, timeout: float = 30.0) -> dict[str, Any] | None:
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.load(resp)
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None


def fetch_upstream(cve_id: str) -> dict[str, Any]:
    primary = http_get_json(f"{OSV_API}/{cve_id}") or {}
    merged: dict[str, Any] = dict(primary)
    for alias in list(primary.get("aliases") or []):
        if not str(alias).startswith("GHSA-"):
            continue
        ghsa = http_get_json(f"{OSV_API}/{alias}")
        if not ghsa:
            continue
        if not merged.get("summary") and ghsa.get("summary"):
            merged["summary"] = ghsa["summary"]
        if not merged.get("details") and ghsa.get("details"):
            merged["details"] = ghsa["details"]
        if not merged.get("severity") and ghsa.get("severity"):
            merged["severity"] = ghsa["severity"]
        merged.setdefault("_ghsa", ghsa)
        break
    return merged


def merge_aliases(cve_id: str, upstream: dict[str, Any]) -> list[str]:
    out: list[str] = []
    for item in [cve_id, *(upstream.get("aliases") or [])]:
        if item and item not in out:
            out.append(item)
    ghsa = upstream.get("_ghsa") or {}
    for item in ghsa.get("aliases") or []:
        if item and item not in out:
            out.append(item)
    if ghsa.get("id") and ghsa["id"] not in out:
        out.append(ghsa["id"])
    return out


def merge_severity(upstream: dict[str, Any]) -> list[dict[str, str]]:
    for source in (upstream, upstream.get("_ghsa") or {}):
        sev = source.get("severity")
        if isinstance(sev, list) and sev:
            cleaned = []
            for entry in sev:
                if not isinstance(entry, dict):
                    continue
                typ = entry.get("type") or "CVSS_V3"
                score = entry.get("score")
                if score:
                    cleaned.append({"type": typ, "score": score})
            if cleaned:
                return cleaned
    return [
        {
            "type": "CVSS_V3",
            "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H",
        }
    ]


def merge_references(upstream: dict[str, Any]) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = [dict(LIGHTWELL_REF)]
    seen = {LIGHTWELL_REF["url"]}
    for source in (upstream, upstream.get("_ghsa") or {}):
        for ref in source.get("references") or []:
            if not isinstance(ref, dict):
                continue
            url = ref.get("url")
            if not url or url in seen:
                continue
            seen.add(url)
            entry: dict[str, str] = {"url": url}
            if ref.get("type"):
                entry["type"] = str(ref["type"])
            refs.append(entry)
    return refs


def sink_ecosystem_specific(package_name: str) -> dict[str, Any] | None:
    sinks = SINK_CATALOG.get(package_name)
    if not sinks:
        return None
    methods = list(sinks.get("affected_methods") or [])
    classes = list(sinks.get("affected_classes") or [])
    if not methods and not classes:
        return None
    imports: list[dict[str, Any]] = []
    by_class: dict[str, list[str]] = {}
    for method in methods:
        if "." not in method:
            continue
        cls, _, name = method.rpartition(".")
        by_class.setdefault(cls, []).append(name)
    for cls in classes:
        by_class.setdefault(cls, [])
    for cls, symbols in by_class.items():
        imports.append({"path": cls, "symbols": symbols or ["*"]})
    return {
        "affected_methods": methods,
        "affected_classes": classes,
        "imports": imports,
    }


def upstream_fixed(upstream: dict[str, Any], package_name: str) -> str | None:
    for source in (upstream, upstream.get("_ghsa") or {}):
        for entry in source.get("affected") or []:
            pkg = (entry.get("package") or {}).get("name") or ""
            if pkg != package_name:
                continue
            for rng in entry.get("ranges") or []:
                for event in rng.get("events") or []:
                    if event.get("fixed"):
                        return str(event["fixed"])
    return None


def build_advisory(
    *,
    adv_id: str,
    cve_id: str,
    group_id: str,
    artifact_id: str,
    base_version: str,
    rhlw_version: str,
    description: str,
    published: str,
    modified: str | None = None,
) -> dict[str, Any]:
    package_name = f"{group_id}:{artifact_id}"
    upstream = fetch_upstream(cve_id)
    upstream_summary = (upstream.get("summary") or "").strip()
    upstream_details = (upstream.get("details") or "").strip()
    summary = f"{description} ({package_name}): Lightwell remediation for {cve_id}"
    if upstream_summary:
        summary = f"{summary} — {upstream_summary}"
    details_parts = [
        f"{package_name} {base_version} is affected by {cve_id}. "
        f"The Lightwell-remediated build {rhlw_version} resolves this "
        f"vulnerability while preserving API compatibility."
    ]
    if upstream_details:
        details_parts.append(upstream_details)
    affected_entry: dict[str, Any] = {
        "package": {
            "ecosystem": "Maven",
            "name": package_name,
            "purl": f"pkg:maven/{group_id}/{artifact_id}",
        },
        "ranges": [
            {
                "type": "ECOSYSTEM",
                "events": [
                    {"introduced": "0"},
                    {"fixed": rhlw_version},
                ],
            }
        ],
    }
    eco = sink_ecosystem_specific(package_name)
    if eco:
        affected_entry["ecosystem_specific"] = eco
    return {
        "schema_version": "1.6.8",
        "id": adv_id,
        "published": published,
        "modified": modified or published,
        "severity": merge_severity(upstream),
        "references": merge_references(upstream),
        "summary": summary,
        "details": "\n\n".join(details_parts),
        "aliases": merge_aliases(cve_id, upstream),
        "affected": [affected_entry],
        "credits": [
            {"name": "Red Hat Lightwell", "type": "REMEDIATION_DEVELOPER"}
        ],
        "database_specific": {
            "lightwell": {
                "source": "pnc-build",
                "backport_base_version": base_version,
                "upstream_fixed": upstream_fixed(upstream, package_name),
            }
        },
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--out", required=True)
    p.add_argument("--adv-id", required=True)
    p.add_argument("--cve-id", required=True)
    p.add_argument("--group-id", required=True)
    p.add_argument("--artifact-id", required=True)
    p.add_argument("--base-version", required=True)
    p.add_argument("--rhlw-version", required=True)
    p.add_argument("--description", required=True)
    p.add_argument("--published", required=True)
    p.add_argument("--modified", default="")
    args = p.parse_args()
    doc = build_advisory(
        adv_id=args.adv_id,
        cve_id=args.cve_id,
        group_id=args.group_id,
        artifact_id=args.artifact_id,
        base_version=args.base_version,
        rhlw_version=args.rhlw_version,
        description=args.description,
        published=args.published,
        modified=args.modified or None,
    )
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=2)
        fh.write("\n")
    # Debug diagnostic: aliases, CVSS vector, and sink count from the
    # curated SINK_CATALOG (taint-analysis entry points for rgctl).
    # Printed to stderr so it does not interfere with structured output.
    sinks = (doc["affected"][0].get("ecosystem_specific") or {}).get(
        "affected_methods"
    ) or []
    sev = (doc.get("severity") or [{}])[0].get("score", "?")
    print(
        f"enriched aliases={','.join(doc.get('aliases') or [])} "
        f"severity={sev} sinks={len(sinks)}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
BUILD_OSV_PY
}

build_osv_advisory() {
  # Args forwarded to build-osv-advisory.py
  local builder="${BUILD_OSV_PY}"
  if [ -z "${builder}" ]; then
    if [ -z "${EMBED_BUILDER}" ]; then
      write_embedded_builder
    fi
    builder="${EMBED_BUILDER}"
  fi
  python3 "${builder}" "$@"
}

for i in $(seq 0 $((CVE_COUNT - 1))); do
  CVE_ID="${CVE_ARRAY[$i]}"
  ADV_ID="RHLW-${YEAR}-$((NUM_BASE + i))"
  OSV_FILE=$(mktemp)
  # Summary still carries the Maven coordinate: TPA free-text search and
  # query-tpa.yml match on it. Builder also pulls GHSA severity/aliases/refs
  # and curated sinks (e.g. org.json JSONML) for rgctl deep-look.

  # Look up CVSS and title from the metadata captured during the purl query
  CVE_INFO=$(python3 -c "
import json, sys
try:
    with open('${CVE_META_FILE}') as f:
        meta = json.load(f)
    info = meta.get('${CVE_ID}', {})
    sev = info.get('severity', '')
    score = info.get('score')
    score_s = ('%.1f' % score) if score else '—'
    label = '%s (%s)' % (sev.capitalize(), score_s) if sev else score_s
    print(label + '\t' + info.get('title', ''))
except Exception:
    print('—\t')
" 2>/dev/null || echo "—	")
  CVE_CVSS=$(printf '%s' "${CVE_INFO}" | cut -f1)
  CVE_TITLE=$(printf '%s' "${CVE_INFO}" | cut -f2-)

  # Suppress the builder's stderr diagnostic (aliases/severity/sinks)
  # so it does not appear inline in the advisory table output.
  if ! build_osv_advisory \
      --out "${OSV_FILE}" \
      --adv-id "${ADV_ID}" \
      --cve-id "${CVE_ID}" \
      --group-id "${GROUP_ID}" \
      --artifact-id "${ARTIFACT_ID}" \
      --base-version "${BASE_VERSION}" \
      --rhlw-version "${RHLW_VERSION}" \
      --description "${DESCRIPTION}" \
      --published "${NOW}" \
      --modified "${NOW}" 2>/dev/null; then
    if [ ${#CVE_TITLE} -gt ${TITLE_WIDTH} ]; then CVE_TITLE="${CVE_TITLE:0:$((TITLE_WIDTH - 3))}..."; fi
    printf "  %-18s %-16s %-15s %s\n" "${ADV_ID}" "${CVE_ID}" "(build fail)" "${CVE_TITLE}"
    SKIPPED=$((SKIPPED + 1))
    rm -f "${OSV_FILE}"
    continue
  fi

  HTTP=$(curl -sk -X POST "https://${TPA_HOST}/api/v3/advisory" \
    -H "Authorization: Bearer ${TPA_TOKEN}" \
    -H "Content-Type: application/json" \
    --data-binary @"${OSV_FILE}" -o /dev/null -w "%{http_code}")
  # Re-publish after enrichment: same RHLW id may already exist — try PUT.
  if [ "${HTTP}" = "409" ] || [ "${HTTP}" = "400" ]; then
    HTTP=$(curl -sk -X PUT "https://${TPA_HOST}/api/v3/advisory/${ADV_ID}" \
      -H "Authorization: Bearer ${TPA_TOKEN}" \
      -H "Content-Type: application/json" \
      --data-binary @"${OSV_FILE}" -o /dev/null -w "%{http_code}" || true)
  fi

  if [ ${#CVE_TITLE} -gt ${TITLE_WIDTH} ]; then CVE_TITLE="${CVE_TITLE:0:$((TITLE_WIDTH - 3))}..."; fi
  if [ "${HTTP}" = "201" ] || [ "${HTTP}" = "200" ]; then
    printf "  %-18s %-16s %-15s %s\n" "${ADV_ID}" "${CVE_ID}" "${CVE_CVSS}" "${CVE_TITLE}"
    PUBLISHED=$((PUBLISHED + 1))
  else
    printf "  %-18s %-16s %-15s %s\n" "${ADV_ID}" "${CVE_ID}" "HTTP ${HTTP}" "(failed)"
    SKIPPED=$((SKIPPED + 1))
  fi

  rm -f "${OSV_FILE}"
done

if [ -n "${EMBED_BUILDER}" ]; then
  rm -f "${EMBED_BUILDER}"
fi
rm -f "${CVE_META_FILE}"

# --- Backport brief (library-level; ADR-091) ---------------------------------
# One brief per Lightwell GAV, stored in build-{guid} ConfigMap
# lightwell-backport-briefs for intake + lifecycle to attach onto SNOW.
BRIEF_KEY="${GROUP_ID}_${ARTIFACT_ID}_${RHLW_VERSION}.md"
BRIEF_FILE=$(mktemp)
BRIEF_SRC=""
BRIEF_FIXTURE=""
if [ -n "${SCRIPT_DIR}" ] && [ -f "${SCRIPT_DIR}/fixtures/backport-briefs/${BRIEF_KEY}" ]; then
  BRIEF_FIXTURE="${SCRIPT_DIR}/fixtures/backport-briefs/${BRIEF_KEY}"
elif [ -n "${SCRIPT_DIR}" ] && [ -f "${SCRIPT_DIR}/${BRIEF_KEY}" ]; then
  BRIEF_FIXTURE="${SCRIPT_DIR}/${BRIEF_KEY}"
fi

if [ -n "${BRIEF_FIXTURE}" ]; then
  cp "${BRIEF_FIXTURE}" "${BRIEF_FILE}"
  BRIEF_SRC="fixture ${BRIEF_FIXTURE}"
elif [ "${GROUP_ID}" = "org.json" ] && [ "${ARTIFACT_ID}" = "json" ] \
  && [[ "${RHLW_VERSION}" == *rhlw-00003* ]]; then
  # Curated Chuck/junction brief when curl|bash has no fixtures tree.
  cat >"${BRIEF_FILE}" <<'BRIEF_EOF'
# Backport brief — org.json:json:20220320.0.0.rhlw-00003

Library-level note for Lightwell rebuild of `org.json:json:20220320`
(CVE-2022-45688 / GHSA-pfh2-hfmq-phg5). Written once at publish time; every
affected app reuses this brief (call-site map / adapt-plan / ServiceNow).

## Coordinates

| Field | Value |
|-------|-------|
| Upstream | `org.json:json:20220320` |
| Remediated | `org.json:json:20220320.0.0.rhlw-00003` |
| CVE | CVE-2022-45688 |
| Advisory | GHSA-pfh2-hfmq-phg5 |
| Failure mode fixed | Stack overflow DoS via crafted XML/JSON |

## What changed

- New nesting limit: `DEFAULT_MAXIMUM_NESTING_DEPTH = 512`
- `JSONML.parse` (and related XML/JSONML entry points) track depth while parsing
- Pathological nesting no longer blows the stack; it fails closed at the limit

## Methods / surfaces to re-check

Primary sinks (apps that call these must be reviewed against the new limit):

- `org.json.JSONML.toJSONArray`
- `org.json.JSONML.toJSONObject`
- `org.json.XML.toJSONObject`

Public API surface is otherwise unchanged. Optional overloads may accept an
explicit nesting-depth config; callers that omit it get the default of 512.

## Inputs that parse differently

- Deeply nested XML/JSONML that previously parsed (or threw `StackOverflowError`)
  now fails when depth exceeds 512
- Realistic partner payloads well under the limit continue to parse

## New exception / limit

On overflow of the nesting budget the library raises:

```text
org.json.JSONException: Maximum nesting depth of 512 reached
```

instead of an unbounded `StackOverflowError`.

## App impact

Call sites that assumed unbounded nesting will break. Automated tests that
assert “600 levels of nesting still parse” are asserting **unsafe** behaviour
and must be flipped to expect rejection (or capped input) when pinning the
remediated GAV.

## How to use this brief

1. Map app call sites against the methods above
2. Confirm inputs cannot exceed depth 512 (or catch `JSONException` at the boundary)
3. Update integration tests that encoded the old “must still parse” contract
BRIEF_EOF
  BRIEF_SRC="embedded org.json junction brief"
else
  CVE_LINE="${CVE_OVERRIDE:-${CVE_ARRAY[0]:-unknown}}"
  cat >"${BRIEF_FILE}" <<BRIEF_EOF
# Backport brief — ${GROUP_ID}:${ARTIFACT_ID}:${RHLW_VERSION}

Library-level note for Lightwell rebuild of \`${GROUP_ID}:${ARTIFACT_ID}:${BASE_VERSION}\`.
Generated at publish time (${DESCRIPTION}).

## Coordinates

| Field | Value |
|-------|-------|
| Upstream | \`${GROUP_ID}:${ARTIFACT_ID}:${BASE_VERSION}\` |
| Remediated | \`${GROUP_ID}:${ARTIFACT_ID}:${RHLW_VERSION}\` |
| CVE | ${CVE_LINE} |

## What changed

See the OSV advisory published to Trusted Profile Analyzer for this GAV
(\`RHLW-*\` id for ${CVE_LINE}). Diff upstream vs Lightwell sources for
methods changed, inputs that parse differently, and new exceptions or limits.

## App impact

Map call sites against remediated methods before promoting. Prefer catching
new checked failure modes at the app boundary rather than asserting the old
unsafe contract in tests.
BRIEF_EOF
  BRIEF_SRC="generic template"
fi

BRIEF_NS="build-${GUID}"
BRIEF_CM="lightwell-backport-briefs"
echo ""
echo "=== Storing backport brief (${BRIEF_SRC}) ==="
if oc get configmap "${BRIEF_CM}" -n "${BRIEF_NS}" -o json >"${BRIEF_FILE}.cm.json" 2>/dev/null; then
  python3 - "${BRIEF_FILE}.cm.json" "${BRIEF_KEY}" "${BRIEF_FILE}" <<'PY'
import json, pathlib, sys
cm_path, key, brief_path = sys.argv[1], sys.argv[2], sys.argv[3]
cm = json.loads(pathlib.Path(cm_path).read_text())
cm.setdefault("data", {})[key] = pathlib.Path(brief_path).read_text()
# Drop status so apply stays clean
cm.pop("status", None)
pathlib.Path(cm_path).write_text(json.dumps(cm))
PY
  if oc replace -f "${BRIEF_FILE}.cm.json" >/dev/null; then
    echo "  ConfigMap ${BRIEF_NS}/${BRIEF_CM} key=${BRIEF_KEY}"
  else
    echo "  WARN: failed to update ConfigMap ${BRIEF_CM}" >&2
  fi
  rm -f "${BRIEF_FILE}.cm.json"
elif oc create configmap "${BRIEF_CM}" -n "${BRIEF_NS}" \
    --from-file="${BRIEF_KEY}=${BRIEF_FILE}" >/dev/null; then
  echo "  ConfigMap ${BRIEF_NS}/${BRIEF_CM} key=${BRIEF_KEY}"
else
  echo "  WARN: failed to create ConfigMap ${BRIEF_CM} (brief not stored)" >&2
fi
rm -f "${BRIEF_FILE}"

echo ""
echo "=== Remediation published ==="
echo ""
echo "  Nexus:  ${GROUP_ID}:${ARTIFACT_ID}:${RHLW_VERSION}"
echo "          https://${NEXUS_HOST}/repository/${REPO}"
echo ""
echo "  TPA:    ${PUBLISHED} advisories published, ${SKIPPED} failed"
echo "          https://${TPA_HOST}"
echo ""
echo "  Brief:  ${BRIEF_NS}/${BRIEF_CM} → ${BRIEF_KEY}"
echo ""
