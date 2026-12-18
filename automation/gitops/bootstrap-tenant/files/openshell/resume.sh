#!/bin/sh
# Continues the remediation agent's OpenCode session in its sandbox, started again after people
# decided the rules it was blocked on (OpenShell dashboard, Proposals): the same work tree, the same
# conversation, told what changed. Run by the adapt-plan Pipeline with resume=true; what the run
# left is in /sandbox/.eagleeye/state.env (written by the Pipeline when the run ended).
set -u
STATE=/sandbox/.eagleeye/state.env
[ -f "$STATE" ] || { echo "ERROR: nothing to resume: no $STATE" >&2; exit 7; }
set -a; . "$STATE"; set +a # SESSION_ID AGENT WORK_DIR MR_SOURCE_BRANCH PROJECT_PATH MR_IID ISSUE_IID
cd "$WORK_DIR" || { echo "ERROR: nothing to resume: no work tree $WORK_DIR" >&2; exit 7; }
# the clone's remote names the GitLab credential by the placeholder of the run that cloned it; a
# started-again sandbox has new ones: point it at this one's (git's insteadOf, set by the Pipeline,
# turns it into the git credential's placeholder)
if [ -n "${GITLAB_URL:-}" ] && [ -n "${GITLAB_PAT:-}" ] && [ -n "${PROJECT_PATH:-}" ]; then
  git remote set-url origin "$(python3 -c '
import os, urllib.parse as u
p = u.urlparse(os.environ["GITLAB_URL"].rstrip("/"))
host = p.hostname + (":%d" % p.port if p.port else "")
print("%s://oauth2:%s@%s/%s.git" % (p.scheme, u.quote(os.environ["GITLAB_PAT"], safe=""), host, os.environ["PROJECT_PATH"].strip("/")))')"
else
  echo "WARN: cannot refresh the remote's credential (GITLAB_URL, GITLAB_PAT or PROJECT_PATH missing)" >&2
fi
BASE=http://127.0.0.1:4096
TIMEOUT=${ADAPT_PLAN_TIMEOUT_SEC:-1800}
echo "STAGE resume: session $SESSION_ID in $WORK_DIR (branch $(git rev-parse --abbrev-ref HEAD 2>/dev/null))"

# Maven's settings: the tenant's mirror, in $HOME/.m2 (where Maven reads them); its local repository
# in /tmp (gone with the stop: fetched again, through the mirror)
[ ! -L "$HOME/.m2" ] || rm -f "$HOME/.m2" # a link into /tmp, gone with the stop
rm -f "$HOME/.m2/.m2"
mkdir -p /tmp/.m2/repository "$HOME/.m2"
if [ -n "${MAVEN_MIRROR_URL:-}" ]; then
  cat > "$HOME/.m2/settings.xml" <<EOF
<settings xmlns="http://maven.apache.org/SETTINGS/1.2.0">
  <localRepository>/tmp/.m2/repository</localRepository>
  <mirrors><mirror><id>lightwell-nexus</id><url>${MAVEN_MIRROR_URL}</url><mirrorOf>*</mirrorOf></mirror></mirrors>
</settings>
EOF
else
  echo "WARN: no MAVEN_MIRROR_URL: Maven uses its default repositories" >&2
fi

opencode serve --hostname 127.0.0.1 --port 4096 --print-logs --log-level INFO >/tmp/serve.log 2>&1 &
SERVE=$!
trap 'kill $SERVE 2>/dev/null' EXIT
i=0
until curl -sf --max-time 2 "$BASE/global/health" >/dev/null 2>&1; do
  i=$((i + 1))
  [ "$i" -lt 60 ] || { echo "ERROR: opencode serve did not start" >&2; tail -20 /tmp/serve.log >&2; exit 3; }
  sleep 1
done
curl -sf --max-time 10 "$BASE/session/$SESSION_ID" >/dev/null ||
  { echo "ERROR: session $SESSION_ID is not in this sandbox any more" >&2; exit 3; }
echo "STAGE session: Session $SESSION_ID"
sleep 3 # the live reader (agent-stream.py) connects to the new server: it sees the prompt

PROMPT=$(python3 - <<'PY'
import json, os
e = os.environ.get
text = (
    "RESUMED. Your previous turn is NOT done: the change you pushed was never built (Maven could not "
    f"reach its repository) and the merge request !{e('MR_IID')}'s checks FAILED on it.\n"
    "The network was blocked by the sandbox, not broken: a person has since approved the rules the "
    "sandbox proposed, so Maven's repository is reachable now (anything still denied stays denied: "
    "do not work around it).\n"
    f"Do this now, in {e('WORK_DIR')} (branch {e('MR_SOURCE_BRANCH')}):\n"
    "1. Run `mvn -B verify`. Do not skip it and do not conclude before it ran.\n"
    "2. If it fails, fix what fails under src/main and src/test (never pom.xml) and run it again "
    "(max 3 failing rounds).\n"
    f"3. git commit, then `git push origin HEAD` (the Renovate MR !{e('MR_IID')} branch, one MR).\n"
    f"4. Post a short status note on issue #{e('ISSUE_IID')} and MR !{e('MR_IID')}: what you changed and "
    "the `mvn verify` result.\nNever ask a question."
)
print(json.dumps({"agent": e("AGENT") or "adapt-plan", "parts": [{"type": "text", "text": text}]}))
PY
)
HTTP=$(curl -sS --max-time 60 -o /tmp/prompt.out -w '%{http_code}' -X POST "$BASE/session/$SESSION_ID/prompt_async" \
  -H 'Content-Type: application/json' -d "$PROMPT" || true)
echo "STAGE prompt: resume prompt_async HTTP $HTTP"
case "$HTTP" in 200|204) ;; *) cat /tmp/prompt.out >&2; exit 4 ;; esac

# done when the session stays idle (it flickers idle between steps) after it was busy
START=$(date +%s)
SEEN_BUSY=0
IDLE=0
while :; do
  [ $(($(date +%s) - START)) -lt "$TIMEOUT" ] || { echo "ERROR: resume timed out after ${TIMEOUT}s" >&2; exit 5; }
  BUSY=$(curl -sf --max-time 10 "$BASE/session/status" | SESSION_ID="$SESSION_ID" python3 -c '
import json, os, sys
d = json.load(sys.stdin); sid = os.environ["SESSION_ID"]
s = d.get(sid) or (d.get("sessions") or {}).get(sid) or (d.get("data") or {}).get(sid)
print("busy" if s else "idle")' 2>/dev/null || echo busy)
  if [ "$BUSY" = busy ]; then
    [ "$SEEN_BUSY" -eq 1 ] || echo "STAGE agent: session busy"
    SEEN_BUSY=1
    IDLE=0
  elif [ "$SEEN_BUSY" -eq 1 ]; then
    IDLE=$((IDLE + 1))
    [ "$IDLE" -lt 12 ] || break
  fi
  sleep 5
done
echo "STAGE agent: session idle"

# what the agent committed reaches the merge request even if it did not push itself
case "${MR_SOURCE_BRANCH:-}" in
  "" | HEAD | mr-*) echo "WARN: no merge request branch to push to" >&2 ;;
  *)
    echo "STAGE finish: git push origin HEAD:$MR_SOURCE_BRANCH"
    GIT_SSL_NO_VERIFY=true git -c http.sslVerify=false push origin "HEAD:$MR_SOURCE_BRANCH" ||
      { echo "ERROR: git push to $MR_SOURCE_BRANCH failed" >&2; exit 9; }
    ;;
esac
echo "STAGE complete: resumed session $SESSION_ID"
