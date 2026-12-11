"""The sole LOCAL writer uses GitHub Contents compare-and-swap, never git push."""

import base64
import binascii
from datetime import datetime
import hashlib
import json
import os
import re
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, build_opener

from .lifecycle import SHA, StaleSnapshot, digest, eligible, locate, ref_match, when
from .nar import NoRedirect

REPO = "RYOkeiba/keiba"
BRANCH = "main"
PATH = "monitor/public/local_races.json"
META = "monitor/public/local_cycle_heartbeat.json"
WITNESS = "monitor/public/local_cycle_receipts.json"
MAX = 7_000_000


class ContentsWriteConflict(RuntimeError):
    """A bounded diagnostic for a non-retriable Contents conflict."""


def _conflict_details(error):
    """Classify the GitHub message without logging body, URL, or credentials."""
    request_id=(error.headers or {}).get("X-GitHub-Request-Id", "")
    if not isinstance(request_id,str) or not re.fullmatch(r"[0-9A-Fa-f]{1,12}(?::[0-9A-Fa-f]{1,12}){1,5}",request_id):
        request_id=None
    reason="unclassified"
    try:
        raw=error.read(4097)
        body=json.loads(raw) if isinstance(raw,bytes) and len(raw)<=4096 else {}
    except (AttributeError,OSError,TypeError,ValueError):
        body={}
    if isinstance(body,dict):
        messages=[body.get("message")]
        errors=body.get("errors")
        if isinstance(errors,list):
            for item in errors[:12]:
                if isinstance(item,dict):
                    messages.extend(item.get(k) for k in ("message","code"))
                elif isinstance(item,str):
                    messages.append(item)
        text=" ".join(m for m in messages if isinstance(m,str)).casefold()
        rules=(
            ("pull_request_required",r"changes must be made through a pull request|require[^.\n]{0,60}pull request"),
            ("verified_signature_required",r"verified signature|signed commit required"),
            ("required_checks",r"required status check|required check[^.\n]{0,40}expected"),
            ("branch_protection_or_ruleset",r"\bgh006\b|\bgh013\b|protected branch|branch protection|repository rule|ruleset"),
            ("integration_permission",r"resource not accessible|permission denied|push access|not authorized|forbidden"),
            ("stale_blob_reported",r"does not match|sha[^.\n]{0,36}(?:missing|required)|expected sha|stale sha"),
            ("ref_conflict",r"not a fast forward|branch was updated|reference update failed|cannot update.*(?:branch|ref)"),
        )
        for label,pattern in rules:
            if re.search(pattern,text):
                reason=label
                break
    return {"status":error.code,"github_reason":reason,"request_id":request_id}


def attest_commit_shape(observed, sha):
    """Accept the native Actions Contents API signature/attribution and ledger-only write."""
    parents = observed.get("parents", [])
    record = observed.get("commit") or {}
    verify = record.get("verification") or {}
    files = observed.get("files", [])
    if (observed.get("sha") != sha or len(parents) != 1 or not SHA.fullmatch(parents[0].get("sha",""))
            or (observed.get("author") or {}).get("login") != "github-actions[bot]"
            or (observed.get("committer") or {}).get("login") != "web-flow"
            or verify.get("verified") is not True or verify.get("reason") != "valid"
            or len(files) != 1 or files[0].get("filename") != PATH or files[0].get("status") != "modified"
            or not SHA.fullmatch(files[0].get("sha",""))):
        raise ValueError("first-write commit signature, Actions attribution or LOCAL ledger path is unverified")
    return record, parents[0]["sha"], files[0]["sha"]


def lock_message(race_id, run, attempt):
    if not re.fullmatch(r"[0-9]{8}-(?:[a-z]+|nar-[0-9]{1,2})-[1-9][0-9]?r", race_id):
        raise ValueError("unknown race identity format")
    return f"LOCAL paper lock {race_id} [Actions {run}.{attempt}]"


class GitHubLedger:
    def __init__(self, token, live=False, opener=None):
        if not token:
            raise ValueError("GitHub token missing")
        if os.environ.get("GITHUB_REPOSITORY", "").casefold() != REPO.casefold():
            raise ValueError("unexpected Actions repository")
        self.token, self.live = token, live
        self.web = opener or build_opener(NoRedirect())
        self.run, self.attempt = os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"]
        if not all(re.fullmatch(r"[1-9][0-9]*", key) for key in (self.run,self.attempt)):
            raise ValueError("invalid Actions run ID")
        self.api = "https://api.github.com/repos/" + REPO
        self._meta = {}
        self.last_ledger_write = None

    def request(self, path, value=None):
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("invalid GitHub resource")
        if value is not None and not self.live:
            raise ValueError("write is disabled")
        body = None if value is None else json.dumps(value, allow_nan=False).encode()
        req = Request(self.api + path, method="GET" if body is None else "PUT", data=body,
                      headers={"Authorization": "Bearer " + self.token, "Accept": "application/vnd.github+json",
                               "Content-Type": "application/json", "X-GitHub-Api-Version": "2022-11-28",
                               "User-Agent": "RYOkeiba LOCAL paper results"})
        with self.web.open(req, timeout=20) as res:
            raw = res.read(MAX+1)
            if len(raw) > MAX:
                raise ValueError("GitHub content too large")
            return json.loads(raw)

    @staticmethod
    def ledger_bytes(data):
        return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n").encode()

    def file_raw(self, path, ref=BRANCH):
        payload = self.request("/contents/" + path + "?" + urlencode({"ref":ref}))
        sha = payload.get("sha","")
        if not SHA.fullmatch(sha):
            raise ValueError("invalid GitHub content blob")
        if payload.get("encoding") != "base64":
            # Contents API can omit inline bytes on larger files; the Git blob
            # still names the exact immutable payload and supplies base64.
            payload = self.request("/git/blobs/" + sha)
            if payload.get("sha") != sha or payload.get("encoding") != "base64":
                raise ValueError("invalid exact Git blob response")
        return base64.b64decode("".join(payload["content"].split()), validate=True), sha

    def file(self, path, ref=BRANCH):
        raw, sha = self.file_raw(path,ref)
        return json.loads(raw), sha

    def read(self):
        return self.file(PATH)

    def put(self, path, data, version, message):
        if path not in (PATH, META, WITNESS):
            raise ValueError("refusing write outside LOCAL ledger and heartbeat")
        pack = {"branch": BRANCH, "message": message,
                "content": base64.b64encode(self.ledger_bytes(data)).decode()}
        if version:
            pack["sha"] = version
        try:
            return self.request("/contents/" + path, pack)
        except HTTPError as exc:
            if exc.code not in (409,422):
                raise
            details=_conflict_details(exc)
            readback="unavailable"
            try:
                _,current=self.file(path)
                readback="blob_changed" if current!=version else "blob_unchanged"
            except HTTPError as check:
                if check.code==404:
                    readback="path_not_found"
            except (OSError,ValueError,TypeError,KeyError):
                pass
            details.update(target={PATH:"ledger",META:"heartbeat",WITNESS:"witness"}[path],
                           readback=readback,retryable=readback=="blob_changed")
            diagnostic=json.dumps(details,sort_keys=True,separators=(",",":"))
            print("LOCAL Contents conflict " + diagnostic,flush=True)
            if details["retryable"]:
                raise StaleSnapshot("GitHub blob changed") from None
            raise ContentsWriteConflict(diagnostic) from None

    def write(self, data, version, message):
        result = self.put(PATH, data, version, message)
        commit, blob = (result.get("commit") or {}).get("sha",""), (result.get("content") or {}).get("sha","")
        if not SHA.fullmatch(commit) or not SHA.fullmatch(blob):
            raise ValueError("ledger write response lacks commit and blob")
        raw, checked = self.file_raw(PATH,commit)
        if checked != blob or raw != self.ledger_bytes(data):
            raise ValueError("ledger write response does not match its exact Git object")
        self.last_ledger_write = {"commit_sha":commit, "blob_sha":blob, "sha256":hashlib.sha256(raw).hexdigest()}
        return result

    def observe_publication(self):
        raw, blob = self.file_raw(PATH,BRANCH)
        checksum = hashlib.sha256(raw).hexdigest()
        witness = self.last_ledger_write
        if witness and (witness["blob_sha"] != blob or witness["sha256"] != checksum):
            # The active main ledger was superseded by a different write.
            witness = None
        return {"blob_sha":blob,"sha256":checksum,"write_receipt":witness}

    def heartbeat(self, value):
        try:
            _, version = self.file(META)
        except HTTPError as exc:
            if exc.code != 404:
                raise
            version = None
        return self.put(META, value, version, "LOCAL paper cycle heartbeat")

    def attest(self, race, receipt):
        rid = race["race_id"]
        witness = {"ticket_plan": race["ticket_plan"], "post_time": race["post_time"], "lock_receipt": receipt}
        for _ in range(3):
            try:
                doc, sha = self.file(WITNESS)
            except HTTPError as exc:
                if exc.code != 404:
                    raise
                doc, sha = {"version": 1, "races": {}}, None
            if doc["version"] != 1 or not isinstance(doc["races"], dict):
                raise ValueError("invalid LOCAL witness manifest")
            if rid in doc["races"]:
                if doc["races"][rid] == witness:
                    return
                raise ValueError("conflicting existing witness")
            doc["races"][rid] = witness
            try:
                self.put(WITNESS, doc, sha, f"LOCAL paper first-write witness {rid}")
                actual, _ = self.file(WITNESS)
                if actual["races"].get(rid) != witness:
                    raise ValueError("witness main readback mismatch")
                return
            except StaleSnapshot:
                continue
        raise StaleSnapshot("witness manifest contention")

    def recover_receipt(self, race):
        provenance = race["ticket_plan"].get("actions")
        if not provenance:
            return None
        run, attempt = str(provenance["run_id"]), str(provenance["run_attempt"])
        if not all(re.fullmatch(r"[1-9][0-9]*", key) for key in (run,attempt)):
            raise ValueError("invalid recovery run ID")
        marker = lock_message(race["race_id"],run,attempt)
        q = urlencode({"sha": BRANCH, "path": PATH, "per_page": 100})
        candidates = [row for row in self.request("/commits?" + q) if row.get("commit",{}).get("message") == marker]
        if len(candidates) != 1:
            raise ValueError("no unique reachable first-write commit in 100 most recent ledger updates")
        row = candidates[0]
        return self.read_receipt(race, {"sha": row["sha"], "committer": row["commit"]["committer"]})

    def run_meta(self, run, attempt):
        key = (run, attempt)
        if key not in self._meta:
            m = self.request(f"/actions/runs/{run}/attempts/{attempt}")
            if (str(m.get("id")) != str(run) or str(m.get("run_attempt")) != str(attempt)
                    or m.get("head_branch") != BRANCH or m.get("path","").split("@",1)[0] != ".github/workflows/local-paper-cycle.yml"
                    or m.get("event") not in ("schedule", "workflow_dispatch")):
                raise ValueError("wrong Actions run identity")
            when(m["run_started_at"])
            self._meta[key] = m
        return self._meta[key]

    def read_receipt(self, race, response_commit):
        rid = race["race_id"]
        sha = response_commit.get("sha", "")
        if not SHA.fullmatch(sha):
            raise ValueError("invalid API response SHA")
        observed = self.request("/commits/" + sha)
        record, parent, changed_blob = attest_commit_shape(observed, sha)
        marker = re.fullmatch(r"LOCAL paper lock " + re.escape(rid) + r" \[Actions ([1-9]\d*)\.([1-9]\d*)\]", record["message"])
        if not marker:
            raise ValueError("Unexpected Actions lock commit message")
        run, attempt = marker.groups()
        if race["ticket_plan"].get("actions") != {"run_id": run, "run_attempt": attempt}:
            raise ValueError("lock provenance disagrees with verified source")
        meta = self.run_meta(run, attempt)
        recorded = record["committer"]["date"]
        if response_commit.get("committer", {}).get("date") != recorded:
            raise ValueError("API response and commit time mismatch")
        previous = locate(self.file(PATH, parent)[0], rid)[1]
        committed_file, committed_blob = self.file(PATH, sha)
        if committed_blob != changed_blob:
            raise ValueError("signed commit path blob differs from Contents readback")
        committed = locate(committed_file, rid)[1]
        main = locate(self.read()[0], rid)[1]
        if main.get("ticket_plan") != committed.get("ticket_plan") or committed.get("ticket_plan") != race.get("ticket_plan"):
            raise ValueError("main readback differs from first-write lock")
        # Direct Contents write names main explicitly and checks SHA, parent and current plan separately.
        receipt = {"source": "github_api_commit", "commit": sha, "parent": parent, "recorded_at": recorded,
                   "run_id": run, "run_attempt": attempt, "run_started_at": meta["run_started_at"],
                   "plan_sha256": digest(main["ticket_plan"]),
                   "server_attribution": {"author":"github-actions[bot]", "committer":"web-flow",
                                          "verification":"valid", "path":PATH, "blob":changed_blob}}
        return receipt, previous, committed
