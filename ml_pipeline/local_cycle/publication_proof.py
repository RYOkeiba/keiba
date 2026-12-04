"""Validate the GitHub Pages LOCAL ledger as a byte-for-byte mirror."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

LEDGER = "monitor/public/local_races.json"
HEARTBEAT = "monitor/public/local_cycle_heartbeat.json"
MANIFEST = "local_ledger_provenance.json"
RECEIPTS = "local_cycle_receipts_validated.json"
REPO = "RYOkeiba/keiba"
PAGES = "https://ryokeiba.github.io/keiba/"
CYCLE = ".github/workflows/local-paper-cycle.yml"
SHA = re.compile(r"[0-9a-f]{40}\Z")
RUN = re.compile(r"[1-9][0-9]{0,19}\Z")
MAX = 15_000_000


def digest(value):
    return hashlib.sha256(value).hexdigest()


def git(*args, cwd=None, allow=False):
    child = subprocess.run(["git", *args], cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=not allow)
    return child if allow else child.stdout


def head(cwd):
    return git("rev-parse", "HEAD", cwd=cwd).decode().strip()


def source_path(path, source, cwd):
    """Last commit where this path's blob actually changed on main's first-parent chain."""
    for change in git("log","--full-history","--first-parent","--format=%H",source,"--",path,cwd=cwd).decode().split():
        parents = git("rev-list","--parents","-n","1",change,cwd=cwd).decode().split()
        if len(parents)==1 or git("diff","--name-only",parents[1],change,"--",path,cwd=cwd).strip():
            return change
    raise ValueError(f"{path}: no checked-out main history")


def ancestor(a,b,cwd):
    return bool(SHA.fullmatch(a) and SHA.fullmatch(b) and git("merge-base","--is-ancestor",a,b,cwd=cwd,allow=True).returncode==0)


def from_git(path, ref, cwd, optional=False):
    if not SHA.fullmatch(ref):
        raise ValueError("invalid checkout SHA")
    revision = ref + ":" + path
    value = git("rev-parse","--verify",revision,cwd=cwd,allow=True)
    if value.returncode:
        if optional:
            return None, None
        raise ValueError(f"{path}: absent from checked-out commit")
    sha = value.stdout.decode().strip()
    if not SHA.fullmatch(sha):
        raise ValueError("invalid Git blob SHA")
    return git("cat-file","blob",sha,cwd=cwd),sha


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def web_bytes(url, token=None, opener=None):
    parsed=urlsplit(url)
    if parsed.scheme!="https" or parsed.username or parsed.password or parsed.port:
        raise ValueError("unapproved HTTP target")
    if token is not None:
        if parsed.netloc!="api.github.com" or not parsed.path.startswith("/repos/"+REPO+"/"):
            raise ValueError("unapproved API target")
    elif parsed.netloc!=urlsplit(PAGES).netloc or not parsed.path.startswith(urlsplit(PAGES).path):
        raise ValueError("unapproved Pages URL")
    headers={"User-Agent":"RYOkeiba byte-for-byte LOCAL publication proof","Cache-Control":"no-cache","Pragma":"no-cache"}
    if token is not None:
        headers.update(Authorization="Bearer "+token,Accept="application/vnd.github+json",
                       **{"X-GitHub-Api-Version":"2022-11-28"})
    with (opener or build_opener(NoRedirect())).open(Request(url,headers=headers),timeout=10) as result:
        if result.status!=200 or result.geturl()!=url:
            raise ValueError("unexpected publication HTTP response")
        payload=result.read(MAX+1)
        if len(payload)>MAX:
            raise ValueError("oversize publication payload")
        return payload


def api(path, token):
    return json.loads(web_bytes("https://api.github.com/repos/"+REPO+"/"+path,token))


def pages(file, nonce, getter=web_bytes):
    if file not in (MANIFEST,Path(LEDGER).name,Path(HEARTBEAT).name,RECEIPTS):
        raise ValueError("unapproved proof file")
    return getter(PAGES+file+"?"+urlencode({"publication":nonce}))


def native(commit, sha, path, blob):
    sig=(commit.get("commit") or {}).get("verification") or {}
    files=commit.get("files") or []
    return (commit.get("sha")==sha and sig.get("verified") is True and sig.get("reason")=="valid"
            and (commit.get("author") or {}).get("login")=="github-actions[bot]"
            and (commit.get("committer") or {}).get("login")=="web-flow"
            and len(files)==1 and files[0].get("filename")==path and files[0].get("sha")==blob
            and files[0].get("status") in ("modified","added"))


def run_ok(details, run, attempt):
    return (str(details.get("id"))==run and str(details.get("run_attempt"))==attempt
            and details.get("head_branch")=="main"
            and (details.get("path") or "").split("@",1)[0]==CYCLE
            and details.get("event") in ("schedule","workflow_dispatch")
            and details.get("status")=="completed"
            and (details.get("head_repository") or {}).get("full_name","").casefold()==REPO.casefold())


def pulse_run(pulse):
    run, att = str(pulse.get("run_id","")),str(pulse.get("run_attempt",""))
    return (run,att) if pulse.get("writes_enabled") is True and RUN.fullmatch(run) and RUN.fullmatch(att) else None


def cycle_evidence(source, ledger_source, blob, content, cwd, getter):
    """Attribute only an exact write witness; a later no-op is observation, not authorship."""
    linked=observed=None
    if getter is None:
        return linked,observed
    pulses=git("log","--full-history","--first-parent","-n","100","--format=%H",
               source,"--",HEARTBEAT,cwd=cwd).decode().split()
    for pulse_commit in pulses:
        # A writer's heartbeat must be at or after the ledger commit on this same history.
        if not ancestor(ledger_source,pulse_commit,cwd):
            break
        raw,pulse_blob=from_git(HEARTBEAT,pulse_commit,cwd,optional=True)
        if raw is None:
            continue
        try:
            pulse=json.loads(raw)
            ident=pulse_run(pulse)
            observe=pulse.get("ledger_observation") or {}
            if not ident or observe.get("blob_sha")!=blob or observe.get("sha256")!=content:
                continue
            evidence=observe.get("write_receipt") or {}
            is_write=evidence=={"commit_sha":ledger_source,"blob_sha":blob,"sha256":content}
            if observed is not None and not is_write:
                continue
            if not native(getter("commits/"+pulse_commit),pulse_commit,HEARTBEAT,pulse_blob):
                continue
            run,attempt=ident
            if not run_ok(getter(f"actions/runs/{run}/attempts/{attempt}"),run,attempt):
                continue
            if observed is None:
                observed=(run,attempt)
            if is_write and native(getter("commits/"+ledger_source),ledger_source,LEDGER,blob):
                linked=(run,attempt)
                break
        except (ValueError,TypeError,HTTPError,TimeoutError,OSError):
            continue
    return linked,observed


def prepare(cwd, deploy_id, attempt, trigger=None, getter=None):
    if not RUN.fullmatch(deploy_id) or not RUN.fullmatch(attempt) or trigger and not RUN.fullmatch(trigger):
        raise ValueError("invalid deployment identifiers")
    source=head(cwd)
    raw,blob=from_git(LEDGER,source,cwd)
    if (cwd/LEDGER).read_bytes()!=raw:
        raise ValueError("working ledger differs from committed bytes")
    hb,hb_blob=from_git(HEARTBEAT,source,cwd,optional=True)
    if hb is not None and (cwd/HEARTBEAT).read_bytes()!=hb:
        raise ValueError("working heartbeat differs from committed bytes")
    changed=source_path(LEDGER,source,cwd)
    value=digest(raw)
    linked,observed=cycle_evidence(source,changed,blob,value,cwd,getter)
    receipts=(cwd/LEDGER).with_name(RECEIPTS)
    manifest={"bundle_prepared_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "receipts_sha256":digest(receipts.read_bytes()) if receipts.exists() else None,
              "schema_version":1,"ledger_file":Path(LEDGER).name,"ledger_sha256":value,"ledger_bytes":len(raw),
              "ledger_blob_sha":blob,"ledger_source_commit":changed,"source_commit":source,
              "heartbeat_sha256":digest(hb) if hb is not None else None,"heartbeat_blob_sha":hb_blob,
              "source_state":"linked_exact_cycle_write" if linked else "bootstrap_or_unlinked",
              "local_cycle_run_id":linked[0] if linked else None,"local_cycle_run_attempt":linked[1] if linked else None,
              "observed_cycle_run_id":observed[0] if observed else None,
              "observed_cycle_run_attempt":observed[1] if observed else None,
              "trigger_cycle_run_id":trigger or None,
              "deploy_run_id":deploy_id,"deploy_run_attempt":attempt}
    return manifest


def same_payload(raw,expected):
    return len(raw)==expected["ledger_bytes"] and digest(raw)==expected["ledger_sha256"]


def verify_build(cwd, out, expected):
    raw,blob=from_git(LEDGER,expected["source_commit"],cwd)
    if blob!=expected["ledger_blob_sha"] or not same_payload(raw,expected) or (out/Path(LEDGER).name).read_bytes()!=raw:
        raise ValueError("built ledger is not a byte-for-byte copy of main")
    if json.loads((out/MANIFEST).read_bytes())!=expected:
        raise ValueError("built manifest differs")
    proof=out/RECEIPTS
    if (digest(proof.read_bytes()) if proof.exists() else None)!=expected["receipts_sha256"]:
        raise ValueError("built receipt witness differs from prepared artifact")
    hb,hb_sha=from_git(HEARTBEAT,expected["source_commit"],cwd,optional=True)
    output=out/Path(HEARTBEAT).name
    if ((hb is None and output.exists()) or
            (hb is not None and (not output.exists() or output.read_bytes()!=hb or hb_sha!=expected["heartbeat_blob_sha"]
                                 or digest(hb)!=expected["heartbeat_sha256"]))):
        raise ValueError("built heartbeat differs from main")


def verify_candidate(cwd, expected):
    current=head(cwd)
    if not ancestor(expected["source_commit"],current,cwd):
        raise ValueError("deployment snapshot is not on latest main")
    raw,blob=from_git(LEDGER,current,cwd)
    _, hb_blob=from_git(HEARTBEAT,current,cwd,optional=True)
    if (blob!=expected["ledger_blob_sha"] or not same_payload(raw,expected) or hb_blob!=expected["heartbeat_blob_sha"]
            or source_path(LEDGER,current,cwd)!=expected["ledger_source_commit"]):
        raise ValueError("stale deployment snapshot; newer LOCAL ledger or heartbeat exists")


def prior_release(cwd,expected, previous):
    if previous.get("schema_version")!=1:
        raise ValueError("unrecognized deployed release schema")
    old_source=previous.get("ledger_source_commit","")
    new_source=expected["ledger_source_commit"]
    if not ancestor(old_source,new_source,cwd):
        raise ValueError("refusing to downgrade, rewrite or fork the public LOCAL ledger")
    if old_source==new_source and (previous.get("ledger_blob_sha")!=expected["ledger_blob_sha"]
                                   or previous.get("ledger_sha256")!=expected["ledger_sha256"]):
        raise ValueError("same public source commit has conflicting ledger bytes")
    before=(str(previous.get("deploy_run_id","")),str(previous.get("deploy_run_attempt","")))
    after=(expected["deploy_run_id"],expected["deploy_run_attempt"])
    if not all(RUN.fullmatch(k) for k in before):
        raise ValueError("invalid public deployment identity")
    if tuple(map(int,before))>tuple(map(int,after)):
        raise ValueError("refusing an older deployment rerun")


def live_current(expected, token):
    for path, sha in [(LEDGER,expected["ledger_blob_sha"]),(HEARTBEAT,expected["heartbeat_blob_sha"])]:
        try:
            observed=api("contents/"+path+"?ref=main",token)
        except HTTPError as e:
            if e.code!=404 or sha is not None:
                raise
            continue
        if observed.get("sha")!=sha:
            raise ValueError("public proof confirmed its snapshot, but main is already newer")


def verify_served(expected, getter=web_bytes, n=12, sleep=time.sleep):
    run, attempt=expected["deploy_run_id"],expected["deploy_run_attempt"]
    for i in range(n):
        if i:
            sleep(5)
        try:
            nonce=f"{run}-{attempt}-{i}-after"
            live=json.loads(pages(MANIFEST,nonce,getter))
            if live!=expected or not same_payload(pages(Path(LEDGER).name,nonce,getter),expected):
                continue
            for name, field in [(Path(HEARTBEAT).name,"heartbeat_sha256"),(RECEIPTS,"receipts_sha256")]:
                if expected.get(field) is not None and digest(pages(name,nonce,getter))!=expected[field]:
                    break
            else:
                return
        except (ValueError,HTTPError,TimeoutError,OSError):
            continue
    raise ValueError("public Pages did not serve the expected manifest and LOCAL ledger bytes")


def lag_current(cwd, getter=web_bytes):
    source=head(cwd)
    raw,blob=from_git(LEDGER,source,cwd)
    hb,hb_blob=from_git(HEARTBEAT,source,cwd,optional=True)
    nonce=f"{source}-lag"
    try:
        manifest=json.loads(pages(MANIFEST,nonce,getter))
        return (manifest.get("schema_version")==1 and manifest.get("ledger_blob_sha")==blob
                and manifest.get("ledger_sha256")==digest(raw)
                and manifest.get("heartbeat_blob_sha")==hb_blob
                and manifest.get("heartbeat_sha256")== (digest(hb) if hb is not None else None)
                and manifest.get("ledger_source_commit")==source_path(LEDGER,source,cwd)
                and (hb is None or digest(pages(Path(HEARTBEAT).name,nonce,getter))==manifest["heartbeat_sha256"])
                and same_payload(pages(Path(LEDGER).name,nonce,getter),manifest))
    except (KeyError,ValueError,HTTPError,TimeoutError,OSError):
        return False


def main():
    p=argparse.ArgumentParser()
    p.add_argument("command",choices=["prepare","built","before","after","lag"])
    p.add_argument("--dist",type=Path,default=Path("monitor/dist"))
    p.add_argument("--manifest")
    p.add_argument("--github-output",type=Path)
    opts=p.parse_args()
    cwd=Path.cwd()
    token=os.environ.get("GH_TOKEN")
    if opts.command=="prepare":
        trigger=os.environ.get("TRIGGER_LOCAL_RUN")
        raw=prepare(cwd,os.environ["GITHUB_RUN_ID"],os.environ["GITHUB_RUN_ATTEMPT"],trigger,
                    getter=(lambda path: api(path,token)) if token else None)
        rendered=json.dumps(raw,sort_keys=True,separators=(",",":"))
        (cwd/LEDGER).with_name(MANIFEST).write_text(rendered+"\n",encoding="utf8")
        if opts.github_output:
            with opts.github_output.open("a",encoding="utf8") as handle:
                print("manifest="+rendered,file=handle)
        print(rendered)
        return
    if opts.command=="lag":
        print("current" if lag_current(cwd) else "lag_or_unverified")
        return
    expected=json.loads(opts.manifest or os.environ["LOCAL_PROVENANCE"])
    if opts.command=="built":
        verify_build(cwd,opts.dist,expected)
    elif opts.command=="before":
        verify_candidate(cwd,expected)
        try:
            previous=json.loads(pages(MANIFEST,expected["deploy_run_id"]+"-before"))
        except HTTPError as error:
            if error.code!=404:
                raise
        else:
            prior_release(cwd,expected,previous)
    else:
        verify_served(expected)
        if not token:
            raise ValueError("GitHub API token required to check the mirror is still current")
        live_current(expected,token)
    print(json.dumps({"stage":opts.command,"manifest":expected},ensure_ascii=False))


if __name__=="__main__":
    main()
