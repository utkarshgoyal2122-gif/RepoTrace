import re
from dataclasses import dataclass
from urllib.parse import urlparse, unquote

import httpx
from .config import settings

class InvalidRepositoryURL(ValueError): pass

@dataclass
class ParsedRepository:
    owner: str
    name: str
    canonical_url: str
    ref_type: str | None = None
    ref_value: str | None = None

def normalize_github_url(raw_url: str) -> ParsedRepository:
    value = raw_url.strip()
    if not value: raise InvalidRepositoryURL("Enter a GitHub repository URL.")
    if value.startswith("github.com/"): value = "https://" + value
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() not in {"github.com", "www.github.com"}:
        raise InvalidRepositoryURL("Please enter a URL from github.com.")
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2: raise InvalidRepositoryURL("A repository URL must include an owner and repository name.")
    owner, repo = parts[0], parts[1]
    if repo.endswith(".git"): repo = repo[:-4]
    valid = re.compile(r"^[A-Za-z0-9_.-]+$")
    if not valid.fullmatch(owner) or not valid.fullmatch(repo) or owner in {".", ".."} or repo in {".", ".."}:
        raise InvalidRepositoryURL("The owner or repository name contains invalid characters.")
    ref_type = ref_value = None
    if len(parts) > 2:
        if len(parts) >= 4 and parts[2] in {"tree", "blob", "commit"}:
            ref_type, ref_value = parts[2], "/".join(parts[3:]) or None
            if not ref_value: raise InvalidRepositoryURL("The branch, file, or commit reference is incomplete.")
        else: raise InvalidRepositoryURL("That GitHub URL is not a supported repository, branch, or commit URL.")
    return ParsedRepository(owner, repo, f"https://github.com/{owner}/{repo}", ref_type, ref_value)

class GitHubClient:
    def __init__(self):
        self.headers = {"Accept":"application/vnd.github+json", "X-GitHub-Api-Version":"2022-11-28", "User-Agent":"RepoTrace/0.2"}
        if settings.github_token: self.headers["Authorization"] = f"Bearer {settings.github_token}"
        self.base = settings.github_api_base.rstrip("/")

    async def get(self, path, params=None, raw=False):
        # Paths are assembled from route parameters and GitHub-provided refs.
        # Reject traversal and URL authority/query injection before constructing a URL.
        decoded = unquote(str(path))
        if (not decoded or decoded.startswith(("/", "\\\\")) or "\\\\" in decoded
                or any(part in {".", ".."} for part in decoded.split("/"))
                or any(ord(ch) < 32 for ch in decoded) or "?" in decoded or "#" in decoded
                or "://" in decoded):
            raise ValueError("Invalid GitHub API resource path.")
        async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=6), follow_redirects=False) as client:
            response = await client.get(f"{self.base}/{path.lstrip('/')}", headers=self.headers, params=params)
        if response.status_code == 404: raise LookupError("Repository resource not found or not publicly accessible.")
        if response.status_code == 403:
            remaining = response.headers.get("X-RateLimit-Remaining")
            reset = response.headers.get("X-RateLimit-Reset")
            if remaining == "0": raise RuntimeError(f"GitHub API rate limit reached. Reset timestamp: {reset or 'unknown'}.")
            raise PermissionError("GitHub denied this request. The resource may be unavailable or rate-limited.")
        if response.status_code == 401: raise PermissionError("GitHub authentication configuration is invalid.")
        if response.status_code >= 500: raise ConnectionError("GitHub is temporarily unavailable.")
        if response.status_code not in (200, 204): raise RuntimeError(f"GitHub returned HTTP {response.status_code}.")
        return response.content if raw else response.json()

async def fetch_public_repository(owner, name):
    return await GitHubClient().get(f"repos/{owner}/{name}")

async def fetch_analysis(owner, name, page=1, per_page=30, commit_query=None, author=None, since=None, until=None, sort="newest"):
    gh = GitHubClient()
    repo = await gh.get(f"repos/{owner}/{name}")
    branch = repo.get("default_branch") or "main"
    tree_data = await gh.get(f"repos/{owner}/{name}/git/trees/{branch}", {"recursive":"1"})
    tree = tree_data.get("tree", [])
    truncated = bool(tree_data.get("truncated"))
    files = [x for x in tree if x.get("type") == "blob"]
    dirs = [x for x in tree if x.get("type") == "tree"]
    languages = await gh.get(f"repos/{owner}/{name}/languages")
    commits_params = {"per_page": min(max(per_page, 1), 100), "page": max(page,1)}
    if author: commits_params["author"] = author
    if since: commits_params["since"] = since
    if until: commits_params["until"] = until
    commits = await gh.get(f"repos/{owner}/{name}/commits", commits_params)
    # Search and sorting are applied to the fetched page; GitHub's API provides date order.
    if commit_query:
        q = commit_query.lower()
        commits = [c for c in commits if q in (c.get("commit",{}).get("message","")+" "+c.get("sha","")+" "+c.get("commit",{}).get("author",{}).get("name","")).lower()]
    if sort == "oldest": commits.reverse()
    contributors = await gh.get(f"repos/{owner}/{name}/contributors", {"per_page":100, "page":1})
    try:
        contributor_stats = await gh.get(f"repos/{owner}/{name}/stats/contributors")
        if not isinstance(contributor_stats, list): contributor_stats = []
    except Exception:
        contributor_stats = []
    # File metadata is locally calculated from Git tree objects; content is never executed.
    ext_counts, dir_counts, largest = {}, {}, []
    for item in files:
        path = item.get("path", "")
        ext = path.rsplit("/",1)[-1].rsplit(".",1)[-1].lower() if "." in path.rsplit("/",1)[-1] else "(no extension)"
        ext_counts[ext] = ext_counts.get(ext,0)+1
        parent = path.rsplit("/",1)[0] if "/" in path else "/"
        dir_counts[parent] = dir_counts.get(parent,0)+1
        largest.append({"path":path,"size":item.get("size",0)})
    largest.sort(key=lambda x:x["size"], reverse=True)
    readme = None
    for candidate in ("README.md","README.rst","README","readme.md"):
        try:
            blob = await gh.get(f"repos/{owner}/{name}/readme")
            import base64
            readme = base64.b64decode(blob.get("content","")).decode("utf-8", errors="replace")[:12000]
            break
        except Exception:
            pass
    commits_out=[]
    for c in commits:
        ca=c.get("commit",{}).get("author",{}) or {}
        commits_out.append({"sha":c.get("sha",""),"short_sha":(c.get("sha","") or "")[:7],"message":c.get("commit",{}).get("message","").splitlines()[0],"author":ca.get("name") or (c.get("author") or {}).get("login") or "Unknown","username":(c.get("author") or {}).get("login"),"avatar":(c.get("author") or {}).get("avatar_url"),"date":ca.get("date"),"url":c.get("html_url")})
    contrib_out=[]
    stats_by_login = {}
    for item in contributor_stats:
        login = (item.get("author") or {}).get("login")
        weeks = item.get("weeks") or []
        if login:
            active = [w for w in weeks if (w.get("c",0) or w.get("a",0) or w.get("d",0))]
            stats_by_login[login] = {"additions":sum(w.get("a",0) for w in weeks),"deletions":sum(w.get("d",0) for w in weeks),"first_contribution":min((w.get("w") for w in active), default=None),"last_contribution":max((w.get("w") for w in active), default=None)}
    for c in contributors if isinstance(contributors,list) else []:
        extra = stats_by_login.get(c.get("login"), {})
        contrib_out.append({"username":c.get("login"),"avatar":c.get("avatar_url"),"commits":c.get("contributions",0),"url":c.get("html_url"),"type":c.get("type"),**extra})
    # README summary is deliberately deterministic and transparent, not AI-generated.
    readme_summary = None
    if readme:
        lines=[x.strip() for x in readme.splitlines() if x.strip() and not x.strip().startswith("#") and not x.strip().startswith("!")]
        readme_summary=" ".join(lines[:3])[:500] if lines else "README is present but has no introductory prose."
    return {
      "repository": {"owner":repo.get("owner",{}).get("login",owner),"name":repo.get("name",name),"full_name":repo.get("full_name",f"{owner}/{name}"),"description":repo.get("description"),"html_url":repo.get("html_url"),"language":repo.get("language"),"default_branch":branch,"visibility":repo.get("visibility") or "public","private":repo.get("private",False),"stars":repo.get("stargazers_count",0),"forks":repo.get("forks_count",0),"watchers":repo.get("subscribers_count",0),"open_issues":repo.get("open_issues_count",0),"created_at":repo.get("created_at"),"updated_at":repo.get("updated_at")},
      "metrics":{"file_count":len(files),"directory_count":len(dirs),"tree_truncated":truncated,"languages":languages,"file_types":ext_counts,"directories":dir_counts,"largest_files":largest[:10],"readme_summary":readme_summary,"readme_available":bool(readme)},
      "tree":{"entries":[{"path":x.get("path"),"type":x.get("type"),"size":x.get("size"),"sha":x.get("sha")} for x in tree[:20000]],"truncated":truncated},
      "commits":{"items":commits_out,"page":page,"per_page":per_page,"has_more":len(commits)>=per_page},
      "contributors":{"items":contrib_out,"note":"GitHub contributor statistics; may be incomplete for very large repositories or anonymous contributors."}
    }

async def fetch_commit_detail(owner,name,sha):
    return await GitHubClient().get(f"repos/{owner}/{name}/commits/{sha}")
