"""Phase 3 read-only Git history services. Uses GitHub's Git database APIs; no code execution."""
import asyncio, base64, difflib, time
from urllib.parse import quote
from .github_client import GitHubClient

_CACHE = {}
_CACHE_TTL = 180
_CACHE_LOCK = asyncio.Lock()
MAX_CONTENT_BYTES = 1_000_000

async def cached(key, factory):
    now=time.monotonic()
    async with _CACHE_LOCK:
        item=_CACHE.get(key)
        if item and now-item[0] < _CACHE_TTL: return item[1]
    value=await factory()
    async with _CACHE_LOCK: _CACHE[key]=(time.monotonic(), value)
    return value

def _repo_key(owner,name): return f"{owner.lower()}/{name.lower()}"

async def get_file_history(owner,name,path,page=1,per_page=30):
    gh=GitHubClient(); key=("file-history",_repo_key(owner,name),path,page,per_page)
    async def load():
        commits=await gh.get(f"repos/{owner}/{name}/commits",{"path":path,"page":page,"per_page":per_page})
        out=[]
        for c in commits:
            commit=c.get("commit",{}); author=commit.get("author") or {}; gh_author=c.get("author") or {}
            # Per-commit detail identifies rename/deletion and file-level stats when available.
            try:
                detail=await gh.get(f"repos/{owner}/{name}/commits/{c.get('sha')}")
                matches=[f for f in detail.get("files",[]) if f.get("filename")==path or f.get("previous_filename")==path]
                f=matches[0] if matches else {}
            except Exception: f={}
            out.append({"sha":c.get("sha"),"short_sha":(c.get("sha") or "")[:7],"message":(commit.get("message") or "").splitlines()[0],"author":gh_author.get("login") or author.get("name") or "Unknown","username":gh_author.get("login"),"avatar":gh_author.get("avatar_url"),"date":author.get("date"),"status":f.get("status") or "unknown","previous_filename":f.get("previous_filename"),"additions":f.get("additions"),"deletions":f.get("deletions"),"changes":f.get("changes"),"patch_available":bool(f.get("patch")),"html_url":c.get("html_url")})
        return {"path":path,"items":out,"page":page,"per_page":per_page,"has_more":len(commits)>=per_page,"note":"File-level stats are supplied only when GitHub returns commit file metadata."}
    return await cached(key,load)

async def get_file_revision(owner,name,path,ref):
    gh=GitHubClient(); encoded="/".join(quote(p,safe="") for p in path.split("/"))
    try: data=await gh.get(f"repos/{owner}/{name}/contents/{encoded}",{"ref":ref})
    except LookupError: return {"path":path,"ref":ref,"type":"missing","content":None,"reason":"This path does not exist at the selected revision (it may have been deleted or renamed)."}
    if isinstance(data,list): return {"path":path,"ref":ref,"type":"directory","content":None,"reason":"The selected path is a directory."}
    if data.get("type")!="file": return {"path":path,"ref":ref,"type":data.get("type"),"content":None,"reason":"This revision does not contain a regular file at the selected path."}
    if data.get("encoding")!="base64": return {"path":path,"ref":ref,"type":"file","content":None,"reason":"GitHub did not provide base64 file content."}
    raw=base64.b64decode(data.get("content","") or "")
    if len(raw)>MAX_CONTENT_BYTES: return {"path":path,"ref":ref,"type":"file","size":len(raw),"content":None,"reason":f"File exceeds the {MAX_CONTENT_BYTES:,}-byte preview limit."}
    if b"\x00" in raw: return {"path":path,"ref":ref,"type":"binary","size":len(raw),"content":None,"reason":"Binary file preview is not supported."}
    try: content=raw.decode("utf-8")
    except UnicodeDecodeError: return {"path":path,"ref":ref,"type":"binary","size":len(raw),"content":None,"reason":"File is not valid UTF-8 text."}
    return {"path":path,"ref":ref,"type":"file","size":len(raw),"content":content,"sha":data.get("sha"),"html_url":data.get("html_url")}

async def compare_file_revisions(owner,name,path,base_ref,head_ref):
    base=await get_file_revision(owner,name,path,base_ref)
    head=await get_file_revision(owner,name,path,head_ref)
    if base.get("content") is None or head.get("content") is None:
        return {"path":path,"base":base,"head":head,"diff":None,"complete":False,"note":"A text diff is unavailable because one or both revisions are missing, binary, oversized or not UTF-8 text."}
    diff="\n".join(difflib.unified_diff(base["content"].splitlines(),head["content"].splitlines(),fromfile=f"{path}@{base_ref[:7]}",tofile=f"{path}@{head_ref[:7]}",lineterm=""))
    return {"path":path,"base":{"ref":base_ref,"type":base.get("type")},"head":{"ref":head_ref,"type":head.get("type")},"diff":diff,"complete":True}

async def get_forks(owner,name,page=1,per_page=30):
    gh=GitHubClient(); key=("forks",_repo_key(owner,name),page,per_page)
    async def load():
        root=await gh.get(f"repos/{owner}/{name}")
        forks=await gh.get(f"repos/{owner}/{name}/forks",{"per_page":per_page,"page":page,"sort":"newest"})
        items=[]
        for f in forks:
            parent=f.get("parent") or {}
            verified=parent.get("full_name","").lower()==root.get("full_name",f"{owner}/{name}").lower()
            item={"full_name":f.get("full_name"),"owner":(f.get("owner") or {}).get("login"),"name":f.get("name"),"html_url":f.get("html_url"),"default_branch":f.get("default_branch"),"created_at":f.get("created_at"),"updated_at":f.get("updated_at"),"parent":parent.get("full_name"),"relationship_verified":verified,"comparison":None,"error":None}
            if verified:
                base=root.get("default_branch") or "main"; head=f.get("default_branch") or "main"; head_ref=f"{f.get('owner',{}).get('login')}:{head}"
                try:
                    cmp=await gh.get(f"repos/{owner}/{name}/compare/{quote(base,safe='')}...{quote(head_ref,safe=':')}")
                    item["comparison"]={"status":cmp.get("status"),"ahead_by":cmp.get("ahead_by"),"behind_by":cmp.get("behind_by"),"total_commits":cmp.get("total_commits"),"merge_base_sha":(cmp.get("merge_base") or {}).get("sha"),"unique_commits":[{"sha":x.get("sha"),"message":(x.get("commit",{}).get("message") or "").splitlines()[0]} for x in (cmp.get("commits") or [])[:100]]}
                except Exception as exc: item["error"]=str(exc)
            items.append(item)
        return {"repository":root.get("full_name"),"items":items,"page":page,"per_page":per_page,"has_more":len(forks)>=per_page,"note":"Divergence is computed only when GitHub confirms the fork's parent is this repository and provides a compare result. Ahead/behind are relative to the root default branch."}
    return await cached(key,load)

async def get_refs(owner,name):
    gh=GitHubClient(); key=("refs",_repo_key(owner,name))
    async def load():
        try: branches=await gh.get(f"repos/{owner}/{name}/branches",{"per_page":100})
        except RuntimeError: branches=[]  # Empty repositories may return HTTP 409.
        try: tags=await gh.get(f"repos/{owner}/{name}/tags",{"per_page":100})
        except RuntimeError: tags=[]
        return {"branches":[{"name":x.get("name"),"sha":x.get("commit",{}).get("sha"),"protected":x.get("protected")} for x in branches],"tags":[{"name":x.get("name"),"sha":x.get("commit",{}).get("sha")} for x in tags]}
    return await cached(key,load)

async def resolve_snapshot_date(owner,name,date_value):
    gh=GitHubClient(); key=("snapshot-date",_repo_key(owner,name),date_value)
    async def load():
        commits=await gh.get(f"repos/{owner}/{name}/commits",{"until":f"{date_value}T23:59:59Z","per_page":1,"page":1})
        if not commits: return {"date":date_value,"found":False,"sha":None,"message":"No commit was found on or before this date."}
        c=commits[0]
        return {"date":date_value,"found":True,"sha":c.get("sha"),"message":(c.get("commit",{}).get("message") or "").splitlines()[0],"commit_date":(c.get("commit",{}).get("author") or {}).get("date"),"note":"Resolved to the latest commit at or before the selected UTC date; this is a commit snapshot, not a continuous-time filesystem state."}
    return await cached(key,load)

async def get_snapshot(owner,name,ref):
    gh=GitHubClient(); key=("snapshot",_repo_key(owner,name),ref)
    async def load():
        data=await gh.get(f"repos/{owner}/{name}/git/trees/{quote(ref,safe='')}",{"recursive":"1"})
        entries=data.get("tree",[]); files=[x for x in entries if x.get("type")=="blob"]; dirs=[x for x in entries if x.get("type")=="tree"]
        ext={}
        for x in files:
            base=x.get("path","").rsplit("/",1)[-1]; suffix=base.rsplit(".",1)[-1].lower() if "." in base else "(no extension)"; ext[suffix]=ext.get(suffix,0)+1
        commit=None
        try:
            c=await gh.get(f"repos/{owner}/{name}/commits/{quote(ref,safe='')}")
            commit={"sha":c.get("sha"),"message":c.get("commit",{}).get("message"),"author":c.get("commit",{}).get("author"),"html_url":c.get("html_url")}
        except Exception: pass
        return {"ref":ref,"commit":commit,"tree":{"entries":[{"path":x.get("path"),"type":x.get("type"),"size":x.get("size"),"sha":x.get("sha")} for x in entries[:20000]],"truncated":bool(data.get("truncated"))},"metrics":{"file_count":len(files),"directory_count":len(dirs),"file_types":ext},"note":"Counts and language composition describe this exact Git tree. GitHub's tree API may mark large recursive trees as truncated."}
    return await cached(key,load)

async def compare_snapshots(owner,name,base,head):
    gh=GitHubClient(); key=("snapshot-compare",_repo_key(owner,name),base,head)
    async def load():
        a=await get_snapshot(owner,name,base); b=await get_snapshot(owner,name,head)
        if a["tree"]["truncated"] or b["tree"]["truncated"]: return {"base":base,"head":head,"complete":False,"added":[],"removed":[],"modified":[],"note":"At least one tree was truncated; a complete path comparison cannot be guaranteed."}
        old={x["path"]:x for x in a["tree"]["entries"] if x["type"]=="blob"}; new={x["path"]:x for x in b["tree"]["entries"] if x["type"]=="blob"}
        added=sorted(set(new)-set(old)); removed=sorted(set(old)-set(new)); modified=sorted(p for p in set(old)&set(new) if old[p].get("sha")!=new[p].get("sha"))
        return {"base":base,"head":head,"complete":True,"added":added,"removed":removed,"modified":modified,"counts":{"added":len(added),"removed":len(removed),"modified":len(modified)}}
    return await cached(key,load)
