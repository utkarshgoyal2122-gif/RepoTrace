import ast, re, posixpath
from collections import Counter
from datetime import datetime, timezone

SOURCE_EXT={'.py':'python','.js':'javascript','.jsx':'javascript','.mjs':'javascript','.cjs':'javascript','.ts':'typescript','.tsx':'typescript','.java':'java','.c':'c','.h':'c','.cc':'cpp','.cpp':'cpp','.cxx':'cpp','.hpp':'cpp','.hh':'cpp'}
GRAPH_MAX_FILES=500
GRAPH_MAX_EDGES=4000

def age_days(value):
    if not value:return None
    try:return max(0,(datetime.now(timezone.utc)-datetime.fromisoformat(value.replace('Z','+00:00'))).days)
    except Exception:return None

def health_report(repo,metrics,commits,contributors,evidence):
    paths=[x.get('path','').lower() for x in evidence.get('files',[])]
    def has(patterns):return any(re.search(p,n) for p in patterns for n in paths)
    recent=min((age_days(c.get('date')) for c in commits.get('items',[]) if age_days(c.get('date')) is not None),default=None)
    count=len(contributors.get('items',[])) if contributors.get('items') is not None else None
    doc=has([r'(^|/)readme(\.|$)',r'(^|/)docs?(/|$)',r'(^|/)contributing(\.|$)',r'(^|/)license(\.|$)'])
    tests=has([r'(^|/)(tests?|__tests__)(/|$)',r'(^|/)test_[^/]+\.py$',r'\.(test|spec)\.'])
    config=has([r'(^|/)(pyproject\.toml|setup\.py|package\.json|pom\.xml|build\.gradle|makefile|cmakelists\.txt|go\.mod|requirements\.txt)$'])
    deps=has([r'(^|/)(requirements[^/]*\.txt|poetry\.lock|pipfile|package(-lock)?\.json|yarn\.lock|pnpm-lock\.yaml|pom\.xml|build\.gradle|cargo\.toml|go\.mod)$'])
    checks=[
      ('commit_activity','Commit activity',20,min(100,len(commits.get('items',[]))*5),'Fetched commit page',f"{len(commits.get('items',[]))} commits in current page; sample-limited."),
      ('maintenance','Recent maintenance',15,(100 if recent<=30 else 75 if recent<=90 else 50 if recent<=180 else 25 if recent<=365 else 0) if recent is not None else None,'Newest sampled commit',f'{recent} days since newest sampled commit.' if recent is not None else 'Commit dates unavailable.'),
      ('contributors','Contributor distribution',10,min(100,count*20) if count is not None else None,'GitHub contributors endpoint',f'{count} contributors returned.' if count is not None else 'Contributor data unavailable.'),
      ('issues','Open issues',10,(100 if evidence.get('open_issues')==0 else 75 if evidence.get('open_issues',0)<=5 else 50 if evidence.get('open_issues',0)<=20 else 25) if evidence.get('open_issues') is not None else None,'GitHub repository metadata','Open issue count; includes pull requests in GitHub issue total.'),
      ('pull_requests','Open pull requests',10,(100 if evidence.get('open_prs')==0 else 75 if evidence.get('open_prs',0)<=5 else 50 if evidence.get('open_prs',0)<=20 else 25) if evidence.get('open_prs') is not None else None,'GitHub search API',f"{evidence.get('open_prs')} open pull requests." if evidence.get('open_prs') is not None else 'Pull request data unavailable.'),
      ('branches','Branches',5,min(100,evidence['branch_count']*20) if evidence.get('branch_count') is not None else None,'GitHub branches endpoint',f"{evidence.get('branch_count')} branches found." if evidence.get('branch_count') is not None else 'Branch data unavailable.'),
      ('documentation','Documentation',10,100 if doc else 0,'Repository tree','README/docs/contributing/license marker detected.' if doc else 'No recognized documentation marker in scanned tree.'),
      ('tests','Test presence',10,100 if tests else 0,'Repository tree','Conventional test paths detected.' if tests else 'No conventional test paths detected; alternate conventions may exist.'),
      ('configuration','Project configuration',5,100 if config else 0,'Repository tree','Recognized build/project configuration found.' if config else 'No recognized configuration file found.'),
      ('dependencies','Dependency metadata',5,100 if deps else 0,'Repository tree','Dependency manifest/lockfile found.' if deps else 'No recognized dependency manifest/lockfile found.')]
    avail=[x for x in checks if x[3] is not None]; weight=sum(x[2] for x in avail)
    score=round(sum(x[2]*x[3] for x in avail)/weight) if weight else None
    return {'score':score,'available_weight':weight,'total_weight':100,'method':'Weighted mean of available 0–100 indicators. Missing dimensions are excluded and remaining weights renormalized. A measured zero is distinct from unavailable (null). Commit and contributor metrics are sample-limited; open issue count is not a backlog-quality judgement.','metrics':[{'key':k,'name':n,'weight':w,'score':s,'evidence':src,'finding':f,'formula':{'commit_activity':'min(100, returned commit count × 5); current page only','maintenance':'100 ≤30d; 75 ≤90d; 50 ≤180d; 25 ≤365d; otherwise 0','contributors':'min(100, returned contributor count × 20)','issues':'100 for 0; 75 for 1–5; 50 for 6–20; 25 for >20','pull_requests':'100 for 0; 75 for 1–5; 50 for 6–20; 25 for >20','branches':'min(100, discovered branch count × 20)','documentation':'100 if README/docs/contributing/license marker found, else 0','tests':'100 if conventional test path found, else 0','configuration':'100 if recognized project/build config found, else 0','dependencies':'100 if recognized dependency manifest/lockfile found, else 0'}[k],'status':'unavailable' if s is None else 'measured'} for k,n,w,s,src,f in checks], 'suggestions':[{'key':'documentation','text':'Add a README covering purpose, installation, usage and contribution guidance.'} if not doc else None,{'key':'tests','text':'Add a test suite and document how to run it.'} if not tests else None,{'key':'configuration','text':'Add a standard project/build configuration file.'} if not config else None,{'key':'dependencies','text':'Declare dependencies in a manifest and consider a lockfile.'} if not deps else None,{'key':'maintenance','text':'Review the project maintenance expectations; inactivity alone does not prove abandonment.'} if recent is not None and recent>180 else None]}

def parse_relationships(files):
    paths={f['path'] for f in files}; nodes=[]; edges=[]; unsupported=Counter()
    for f in files:
        p=f['path']; ext='.'+p.rsplit('.',1)[-1].lower() if '.' in p.rsplit('/',1)[-1] else ''
        lang=SOURCE_EXT.get(ext)
        if lang:nodes.append({'id':p,'label':p.rsplit('/',1)[-1],'path':p,'language':lang})
        else:unsupported[(ext[1:] if ext.startswith('.') else ext) or '(no extension)']+=1
    known={n['id'] for n in nodes}; lang_by={n['id']:n['language'] for n in nodes}
    def add(src,dst,typ,detail):
        if dst in known and dst!=src and len(edges)<GRAPH_MAX_EDGES:edges.append({'source':src,'target':dst,'type':typ,'detail':detail})
    for f in files:
        src=f['path']; text=f.get('content','')
        if src not in known or not text:continue
        lang=lang_by[src]
        if lang=='python':
            try:
                for x in ast.walk(ast.parse(text)):
                    mod=(x.names[0].name if x.names else '') if isinstance(x,ast.Import) else (x.module or '') if isinstance(x,ast.ImportFrom) else None
                    if not mod:continue
                    if isinstance(x,ast.Import):
                        for alias in x.names:
                            name=alias.name; stem=name.replace('.','/')
                            dst=next((p for p in (stem+'.py',stem+'/__init__.py') if p in known),None)
                            if dst:add(src,dst,'import','import '+name)
                    else:
                        if x.level:
                            base=src.split('/')[:-1]
                            for _ in range(max(0,x.level-1)):
                                if base:base.pop()
                            mod='.'.join(base+([mod] if mod else []))
                        stem=mod.replace('.','/')
                        dst=next((p for p in (stem+'.py',stem+'/__init__.py') if p in known),None)
                        if dst:add(src,dst,'import','from '+mod+' import …')
                        else:
                            for alias in x.names:
                                target=stem+'/'+alias.name
                                dst=next((p for p in (target+'.py',target+'/__init__.py') if p in known),None)
                                if dst:add(src,dst,'import','from '+mod+' import '+alias.name)
            except (SyntaxError,ValueError):unsupported['python syntax parse failures']+=1
        elif lang in ('javascript','typescript'):
            pattern=r'''(?:import\s+(?:[^;]*?\s+from\s+)?|export\s+[^;]*?\s+from\s+|require\s*\()\s*['"]([^'"]+)['"]'''
            for m in re.finditer(pattern,text):
                spec=m.group(1)
                if not spec.startswith('.'):continue
                base=posixpath.normpath('/'.join(src.split('/')[:-1]+spec.split('/'))) 
                dst=next((p for p in [base,*(base+e for e in ('.js','.jsx','.mjs','.cjs','.ts','.tsx')),base+'/index.js',base+'/index.ts'] if p in known),None)
                if dst:add(src,dst,'import',spec)
        elif lang=='java':
            for m in re.finditer(r'^\s*import\s+(?:static\s+)?([\w.]+)(?:\.\*)?\s*;',text,re.M):
                q=m.group(1); dst=next((p for p in known if p.endswith('/'+q.replace('.','/')+'.java') or p==q.replace('.','/')+'.java'),None)
                if dst:add(src,dst,'import',q)
        elif lang in ('c','cpp'):
            for m in re.finditer(r'^\s*#\s*include\s*"([^"]+)"',text,re.M):
                q=m.group(1); base='/'.join(src.split('/')[:-1]+[q]); dst=next((p for p in (base,q) if p in known),None)
                if dst:add(src,dst,'include',q)
    dedup={(e['source'],e['target'],e['type'],e['detail']):e for e in edges}; edges=list(dedup.values())
    return {'nodes':nodes,'edges':edges,'stats':{'files_scanned':len(files),'source_files':len(nodes),'edges':len(edges),'max_files':GRAPH_MAX_FILES,'max_edges':GRAPH_MAX_EDGES,'unsupported_extensions':dict(unsupported),'languages':dict(Counter(n['language'] for n in nodes))},'limitations':['External package imports are not graph nodes.','Python uses stdlib AST; invalid syntax is skipped.','JavaScript/TypeScript use conservative static specifier matching; dynamic imports, aliases and complex resolution may be missed.','Java resolves explicit imports only when a matching source path exists.','C/C++ resolves quoted local includes only; angle-bracket system headers are excluded.','Exports are represented through directed re-export/import edges, not separate symbol nodes.','Repository source is never executed.']}
