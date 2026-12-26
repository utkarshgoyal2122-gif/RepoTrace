import ast
import posixpath
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone

SOURCE_EXT = {
    '.py': 'python',
    '.js': 'javascript',
    '.jsx': 'javascript',
    '.mjs': 'javascript',
    '.cjs': 'javascript',
    '.ts': 'typescript',
    '.tsx': 'typescript',
    '.java': 'java',
    '.c': 'c',
    '.h': 'c',
    '.cc': 'cpp',
    '.cpp': 'cpp',
    '.cxx': 'cpp',
    '.hpp': 'cpp',
    '.hh': 'cpp',
}
GRAPH_MAX_FILES = 500
GRAPH_MAX_EDGES = 4000

_EXT_LANG_MAP = {
    **SOURCE_EXT,
    '.go': 'go',
    '.rs': 'rust',
    '.rb': 'ruby',
    '.php': 'php',
    '.cs': 'csharp',
    '.swift': 'swift',
    '.kt': 'kotlin',
    '.vue': 'vue',
    '.svelte': 'svelte',
    '.html': 'html',
    '.css': 'css',
    '.scss': 'scss',
    '.json': 'json',
    '.yml': 'yaml',
    '.yaml': 'yaml',
    '.toml': 'toml',
    '.md': 'markdown',
    '.sql': 'sql',
    '.sh': 'shell',
    '.dockerfile': 'docker',
}

_SKIP_DIRS = {
    'node_modules',
    'dist',
    'build',
    'out',
    '.next',
    '.nuxt',
    'vendor',
    '__pycache__',
    '.venv',
    'venv',
    'target',
    'coverage',
    '.git',
}

_ENTRY_BASENAMES = {
    'main.py', 'app.py', 'server.py', 'index.py', 'manage.py', 'wsgi.py', 'asgi.py', 'cli.py', '__init__.py',
    'main.js', 'main.jsx', 'main.ts', 'main.tsx', 'app.js', 'app.jsx', 'app.ts', 'app.tsx',
    'index.js', 'index.jsx', 'index.ts', 'index.tsx', 'server.js', 'server.ts',
    'main.go', 'main.rs', 'lib.rs', 'main.cpp', 'main.c', 'program.cs',
    'package.json', 'requirements.txt', 'pyproject.toml', 'cargo.toml', 'go.mod', 'pom.xml',
    'dockerfile', 'docker-compose.yml', 'docker-compose.yaml', 'makefile', 'vite.config.js',
    'vite.config.ts', 'next.config.js', 'next.config.mjs', 'tsconfig.json', 'readme.md',
}


def age_days(value):
    if not value:
        return None
    try:
        return max(0, (datetime.now(timezone.utc) - datetime.fromisoformat(value.replace('Z', '+00:00'))).days)
    except Exception:
        return None


def health_report(repo, metrics, commits, contributors, evidence):
    paths = [x.get('path', '').lower() for x in evidence.get('files', [])]

    def has(patterns):
        return any(re.search(p, n) for p in patterns for n in paths)

    recent = min(
        (age_days(c.get('date')) for c in commits.get('items', []) if age_days(c.get('date')) is not None),
        default=None,
    )
    count = len(contributors.get('items', [])) if contributors.get('items') is not None else None
    doc = has([r'(^|/)readme(\.|$)', r'(^|/)docs?(/|$)', r'(^|/)contributing(\.|$)', r'(^|/)license(\.|$)'])
    tests = has([r'(^|/)(tests?|__tests__)(/|$)', r'(^|/)test_[^/]+\.py$', r'\.(test|spec)\.'])
    config = has([r'(^|/)(pyproject\.toml|setup\.py|package\.json|pom\.xml|build\.gradle|makefile|cmakelists\.txt|go\.mod|requirements\.txt)$'])
    deps = has([r'(^|/)(requirements[^/]*\.txt|poetry\.lock|pipfile|package(-lock)?\.json|yarn\.lock|pnpm-lock\.yaml|pom\.xml|build\.gradle|cargo\.toml|go\.mod)$'])
    checks = [
        ('commit_activity', 'Commit activity', 20, min(100, len(commits.get('items', [])) * 5), 'Fetched commit page', f"{len(commits.get('items', []))} commits in current page; sample-limited."),
        ('maintenance', 'Recent maintenance', 15, (100 if recent <= 30 else 75 if recent <= 90 else 50 if recent <= 180 else 25 if recent <= 365 else 0) if recent is not None else None, 'Newest sampled commit', f'{recent} days since newest sampled commit.' if recent is not None else 'Commit dates unavailable.'),
        ('contributors', 'Contributor distribution', 10, min(100, count * 20) if count is not None else None, 'GitHub contributors endpoint', f'{count} contributors returned.' if count is not None else 'Contributor data unavailable.'),
        ('issues', 'Open issues', 10, (100 if evidence.get('open_issues') == 0 else 75 if evidence.get('open_issues', 0) <= 5 else 50 if evidence.get('open_issues', 0) <= 20 else 25) if evidence.get('open_issues') is not None else None, 'GitHub repository metadata', 'Open issue count; includes pull requests in GitHub issue total.'),
        ('pull_requests', 'Open pull requests', 10, (100 if evidence.get('open_prs') == 0 else 75 if evidence.get('open_prs', 0) <= 5 else 50 if evidence.get('open_prs', 0) <= 20 else 25) if evidence.get('open_prs') is not None else None, 'GitHub search API', f"{evidence.get('open_prs')} open pull requests." if evidence.get('open_prs') is not None else 'Pull request data unavailable.'),
        ('branches', 'Branches', 5, min(100, evidence['branch_count'] * 20) if evidence.get('branch_count') is not None else None, 'GitHub branches endpoint', f"{evidence.get('branch_count')} branches found." if evidence.get('branch_count') is not None else 'Branch data unavailable.'),
        ('documentation', 'Documentation', 10, 100 if doc else 0, 'Repository tree', 'README/docs/contributing/license marker detected.' if doc else 'No recognized documentation marker in scanned tree.'),
        ('tests', 'Test presence', 10, 100 if tests else 0, 'Repository tree', 'Conventional test paths detected.' if tests else 'No conventional test paths detected; alternate conventions may exist.'),
        ('configuration', 'Project configuration', 5, 100 if config else 0, 'Repository tree', 'Recognized build/project configuration found.' if config else 'No recognized configuration file found.'),
        ('dependencies', 'Dependency metadata', 5, 100 if deps else 0, 'Repository tree', 'Dependency manifest/lockfile found.' if deps else 'No recognized dependency manifest/lockfile found.'),
    ]
    avail = [x for x in checks if x[3] is not None]
    weight = sum(x[2] for x in avail)
    score = round(sum(x[2] * x[3] for x in avail) / weight) if weight else None
    return {
        'score': score,
        'available_weight': weight,
        'total_weight': 100,
        'method': 'Weighted mean of available 0–100 indicators. Missing dimensions are excluded and remaining weights renormalized. A measured zero is distinct from unavailable (null). Commit and contributor metrics are sample-limited; open issue count is not a backlog-quality judgement.',
        'metrics': [
            {
                'key': k,
                'name': n,
                'weight': w,
                'score': s,
                'evidence': src,
                'finding': f,
                'formula': {
                    'commit_activity': 'min(100, returned commit count × 5); current page only',
                    'maintenance': '100 ≤30d; 75 ≤90d; 50 ≤180d; 25 ≤365d; otherwise 0',
                    'contributors': 'min(100, returned contributor count × 20)',
                    'issues': '100 for 0; 75 for 1–5; 50 for 6–20; 25 for >20',
                    'pull_requests': '100 for 0; 75 for 1–5; 50 for 6–20; 25 for >20',
                    'branches': 'min(100, discovered branch count × 20)',
                    'documentation': '100 if README/docs/contributing/license marker found, else 0',
                    'tests': '100 if conventional test path found, else 0',
                    'configuration': '100 if recognized project/build config found, else 0',
                    'dependencies': '100 if recognized dependency manifest/lockfile found, else 0',
                }[k],
                'status': 'unavailable' if s is None else 'measured',
            }
            for k, n, w, s, src, f in checks
        ],
        'suggestions': [
            {'key': 'documentation', 'text': 'Add a README covering purpose, installation, usage and contribution guidance.'} if not doc else None,
            {'key': 'tests', 'text': 'Add a test suite and document how to run it.'} if not tests else None,
            {'key': 'configuration', 'text': 'Add a standard project/build configuration file.'} if not config else None,
            {'key': 'dependencies', 'text': 'Declare dependencies in a manifest and consider a lockfile.'} if not deps else None,
            {'key': 'maintenance', 'text': 'Review the project maintenance expectations; inactivity alone does not prove abandonment.'} if recent is not None and recent > 180 else None,
        ],
    }


def select_priority_source_files(files: list[dict], limit: int) -> list[dict]:
    candidates = []
    for item in files:
        p = item.get('path', '')
        parts = [seg.lower() for seg in p.split('/')]
        if any(seg in _SKIP_DIRS for seg in parts[:-1]):
            continue
        fname = parts[-1] if parts else ''
        if fname.endswith(('.min.js', '.bundle.js')):
            continue
        ext = '.' + fname.rsplit('.', 1)[-1] if '.' in fname else ''
        if ext in SOURCE_EXT:
            is_test = any(seg in {'test', 'tests', '__tests__', 'spec'} for seg in parts) or fname.startswith('test_') or '.test.' in fname or '.spec.' in fname
            is_entry = fname in _ENTRY_BASENAMES
            depth = len(parts)
            priority = (1 if is_test else 0, 0 if is_entry else 1, depth, len(p))
            candidates.append((priority, item))
    candidates.sort(key=lambda x: x[0])
    return [item for _, item in candidates[:max(0, limit)]]


def parse_relationships(files):
    nodes = []
    edges = []
    unsupported = Counter()
    for f in files:
        p = f['path']
        ext = '.' + p.rsplit('.', 1)[-1].lower() if '.' in p.rsplit('/', 1)[-1] else ''
        lang = SOURCE_EXT.get(ext)
        if lang:
            nodes.append({'id': p, 'label': p.rsplit('/', 1)[-1], 'path': p, 'language': lang})
        else:
            unsupported[(ext[1:] if ext.startswith('.') else ext) or '(no extension)'] += 1
    known = {n['id'] for n in nodes}
    lang_by = {n['id']: n['language'] for n in nodes}

    def add(src, dst, typ, detail):
        if dst in known and dst != src and len(edges) < GRAPH_MAX_EDGES:
            edges.append({'source': src, 'target': dst, 'type': typ, 'detail': detail})

    js_pattern = re.compile(
        r"(?:import\s+(?:[^;]*?\s+from\s+)?|export\s+[^;]*?\s+from\s+|require\s*\()\s*['\"]([^'\"]+)['\"]"
    )

    for f in files:
        src = f['path']
        text = f.get('content', '')
        if src not in known or not text:
            continue
        lang = lang_by[src]
        if lang == 'python':
            try:
                for x in ast.walk(ast.parse(text)):
                    mod = (x.names[0].name if x.names else '') if isinstance(x, ast.Import) else (x.module or '') if isinstance(x, ast.ImportFrom) else None
                    if mod is None:
                        continue
                    if isinstance(x, ast.Import):
                        for alias in x.names:
                            name = alias.name
                            stem = name.replace('.', '/')
                            dst = next((p for p in (stem + '.py', stem + '/__init__.py') if p in known), None)
                            if not dst:
                                suffix_py = '/' + stem + '.py'
                                suffix_init = '/' + stem + '/__init__.py'
                                dst = next((p for p in known if p.endswith(suffix_py) or p.endswith(suffix_init)), None)
                            if dst:
                                add(src, dst, 'import', 'import ' + name)
                    else:
                        rel_mod = mod
                        if x.level:
                            base = src.split('/')[:-1]
                            for _ in range(max(0, x.level - 1)):
                                if base:
                                    base.pop()
                            rel_mod = '.'.join(base + ([mod] if mod else []))
                        if not rel_mod:
                            continue
                        stem = rel_mod.replace('.', '/')
                        dst = next((p for p in (stem + '.py', stem + '/__init__.py') if p in known), None)
                        if not dst:
                            suffix_py = '/' + stem + '.py'
                            suffix_init = '/' + stem + '/__init__.py'
                            dst = next((p for p in known if p.endswith(suffix_py) or p.endswith(suffix_init)), None)
                        if dst:
                            add(src, dst, 'import', 'from ' + rel_mod + ' import …')
                        else:
                            for alias in x.names:
                                target = stem + '/' + alias.name
                                dst = next((p for p in (target + '.py', target + '/__init__.py') if p in known), None)
                                if not dst:
                                    suffix_py = '/' + target + '.py'
                                    suffix_init = '/' + target + '/__init__.py'
                                    dst = next((p for p in known if p.endswith(suffix_py) or p.endswith(suffix_init)), None)
                                if dst:
                                    add(src, dst, 'import', 'from ' + rel_mod + ' import ' + alias.name)
            except (SyntaxError, ValueError):
                unsupported['python syntax parse failures'] += 1
        elif lang in ('javascript', 'typescript'):
            for m in js_pattern.finditer(text):
                spec = m.group(1)
                if not spec.startswith('.'):
                    continue
                base = posixpath.normpath('/'.join(src.split('/')[:-1] + spec.split('/')))
                dst = next(
                    (
                        p
                        for p in [
                            base,
                            *(base + e for e in ('.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx')),
                            base + '/index.js',
                            base + '/index.jsx',
                            base + '/index.ts',
                            base + '/index.tsx',
                        ]
                        if p in known
                    ),
                    None,
                )
                if dst:
                    add(src, dst, 'import', spec)
        elif lang == 'java':
            for m in re.finditer(r'^\s*import\s+(?:static\s+)?([\w.]+)(?:\.\*)?\s*;', text, re.M):
                q = m.group(1)
                dst = next((p for p in known if p.endswith('/' + q.replace('.', '/') + '.java') or p == q.replace('.', '/') + '.java'), None)
                if dst:
                    add(src, dst, 'import', q)
        elif lang in ('c', 'cpp'):
            for m in re.finditer(r'^\s*#\s*include\s*"([^"]+)"', text, re.M):
                q = m.group(1)
                base = posixpath.normpath('/'.join(src.split('/')[:-1] + [q]))
                dst = next((p for p in (base, q) if p in known), None)
                if dst:
                    add(src, dst, 'include', q)
    dedup = {(e['source'], e['target'], e['type'], e['detail']): e for e in edges}
    edges = list(dedup.values())
    return {
        'nodes': nodes,
        'edges': edges,
        'stats': {
            'files_scanned': len(files),
            'source_files': len(nodes),
            'edges': len(edges),
            'max_files': GRAPH_MAX_FILES,
            'max_edges': GRAPH_MAX_EDGES,
            'unsupported_extensions': dict(unsupported),
            'languages': dict(Counter(n['language'] for n in nodes)),
        },
        'limitations': [
            'External package imports are not graph nodes.',
            'Python uses stdlib AST; invalid syntax is skipped.',
            'JavaScript/TypeScript use conservative static specifier matching; dynamic imports, aliases and complex resolution may be missed.',
            'Java resolves explicit imports only when a matching source path exists.',
            'C/C++ resolves quoted local includes only; angle-bracket system headers are excluded.',
            'Exports are represented through directed re-export/import edges, not separate symbol nodes.',
            'Repository source is never executed.',
        ],
    }


def _classify_module_role(group_path: str, file_paths: list[str]) -> tuple[str, str]:
    low = group_path.lower()
    if group_path == '(root)':
        return 'Entry & Config', 'indigo'
    if any(k in low for k in ('frontend', 'client', 'web', 'ui', 'pages', 'components', 'views', 'public')):
        return 'Frontend / UI', 'cyan'
    if any(k in low for k in ('backend', 'server', 'api', 'routes', 'controllers', 'services', 'endpoints')):
        return 'Backend / API', 'mint'
    if any(k in low for k in ('test', 'tests', '__tests__', 'spec', 'e2e')):
        return 'Tests & QA', 'slate'
    if any(k in low for k in ('doc', 'docs', 'guide', 'examples', 'demo')):
        return 'Documentation', 'slate'
    if any(k in low for k in ('config', 'scripts', 'ci', '.github', 'infra', 'deploy', 'docker', 'helm')):
        return 'Config & Ops', 'indigo'
    if any(k in low for k in ('data', 'db', 'models', 'schema', 'migrations', 'store', 'storage')):
        return 'Data & Models', 'indigo'
    if any(k in low for k in ('lib', 'pkg', 'utils', 'shared', 'common', 'core', 'internal', 'src', 'app')):
        ui_count = sum(1 for p in file_paths if p.lower().endswith(('.jsx', '.tsx', '.vue', '.svelte', '.css', '.html')))
        if ui_count and ui_count >= len(file_paths) * 0.4:
            return 'Frontend / UI', 'cyan'
        return 'Core Source', 'mint'
    return 'Module', 'cyan'


def _file_language(path: str) -> str:
    fname = path.rsplit('/', 1)[-1].lower()
    if fname == 'dockerfile':
        return 'docker'
    if fname == 'makefile':
        return 'make'
    ext = '.' + fname.rsplit('.', 1)[-1] if '.' in fname else ''
    return _EXT_LANG_MAP.get(ext, ext.lstrip('.') or 'file')


def build_architecture_graph(
    repo: dict,
    tree_entries: list[dict],
    parsed_graph: dict,
    languages: dict | None = None,
) -> dict:
    blobs = [
        x for x in (tree_entries or [])
        if x.get('type') == 'blob' and x.get('path')
        and not any(seg.lower() in _SKIP_DIRS for seg in x.get('path', '').split('/')[:-1])
    ]
    dirs = [x for x in (tree_entries or []) if x.get('type') == 'tree']

    parsed_edges = parsed_graph.get('edges') or []
    in_deg = Counter(e['target'] for e in parsed_edges)
    out_deg = Counter(e['source'] for e in parsed_edges)

    top_buckets: dict[str, list[dict]] = defaultdict(list)
    for item in blobs:
        p = item['path']
        top = p.split('/', 1)[0] if '/' in p else '(root)'
        top_buckets[top].append(item)

    non_root_dirs = [k for k in top_buckets if k != '(root)']
    if len(non_root_dirs) == 1:
        sole = non_root_dirs[0]
        sub_buckets: dict[str, list[dict]] = defaultdict(list)
        if '(root)' in top_buckets:
            sub_buckets['(root)'] = top_buckets['(root)']
        for item in top_buckets[sole]:
            parts = item['path'].split('/')
            key = f"{parts[0]}/{parts[1]}" if len(parts) >= 3 else sole
            sub_buckets[key].append(item)
        buckets = sub_buckets if len(sub_buckets) > 1 else top_buckets
    else:
        buckets = top_buckets

    if len(buckets) <= 4:
        expanded: dict[str, list[dict]] = {}
        for gkey, items in buckets.items():
            if gkey == '(root)' or len(items) < 2:
                expanded[gkey] = items
                continue
            children: dict[str, list[dict]] = defaultdict(list)
            for item in items:
                parts = item['path'].split('/')
                sub = f"{parts[0]}/{parts[1]}" if len(parts) >= 3 else gkey
                children[sub].append(item)
            if 2 <= len(children) <= 4 and len(expanded) + len(children) <= 8:
                for ck, cv in children.items():
                    expanded[ck] = cv
            else:
                expanded[gkey] = items
        buckets = expanded

    def group_rank(gkey: str, items: list[dict]):
        paths = [x['path'] for x in items]
        role, _ = _classify_module_role(gkey, paths)
        conn = sum(in_deg[p] + out_deg[p] for p in paths)
        role_order = {
            'Frontend / UI': 0,
            'Core Source': 1,
            'Backend / API': 2,
            'Data & Models': 3,
            'Module': 4,
            'Entry & Config': 5,
            'Config & Ops': 6,
            'Tests & QA': 7,
            'Documentation': 8,
        }.get(role, 5)
        return (role_order, -conn, -len(items), gkey)

    sorted_groups = sorted(buckets.items(), key=lambda kv: group_rank(kv[0], kv[1]))
    if len(sorted_groups) > 8:
        kept = sorted_groups[:7]
        overflow_items = [it for _, its in sorted_groups[7:] for it in its]
        kept.append(('other', overflow_items))
        sorted_groups = kept

    file_to_group: dict[str, str] = {}
    groups_out = []

    for gkey, items in sorted_groups:
        gid = f"group:{gkey}"
        paths = [x['path'] for x in items]
        for p in paths:
            file_to_group[p] = gid

        role, tone = _classify_module_role(gkey, paths)
        lang_counts = Counter(_file_language(p) for p in paths)
        top_langs = [lang for lang, _ in lang_counts.most_common(3)]

        def file_rank(it: dict):
            p = it['path']
            fname = p.rsplit('/', 1)[-1].lower()
            conn = in_deg[p] + out_deg[p]
            is_entry = fname in _ENTRY_BASENAMES
            is_source = ('.' + fname.rsplit('.', 1)[-1] if '.' in fname else '') in SOURCE_EXT
            return (0 if conn > 0 else 1, -conn, 0 if is_entry else 1, 0 if is_source else 1, p.count('/'), -(it.get('size') or 0), p)

        ranked_files = sorted(items, key=file_rank)
        selected_files = ranked_files[:5]

        key_files = []
        for it in selected_files:
            p = it['path']
            fname = p.rsplit('/', 1)[-1]
            rel = p[len(gkey) + 1:] if gkey not in ('(root)', 'other') and p.startswith(gkey + '/') else p
            key_files.append({
                'id': p,
                'path': p,
                'label': fname,
                'rel_path': rel,
                'language': _file_language(p),
                'size': it.get('size') or 0,
                'in_degree': in_deg[p],
                'out_degree': out_deg[p],
                'is_entry': fname.lower() in _ENTRY_BASENAMES,
            })

        group_in = sum(1 for e in parsed_edges if file_to_group.get(e['target']) == gid)
        group_out = sum(1 for e in parsed_edges if file_to_group.get(e['source']) == gid)

        groups_out.append({
            'id': gid,
            'key': gkey,
            'label': 'Root & Config' if gkey == '(root)' else ('Other Modules' if gkey == 'other' else gkey),
            'path': '' if gkey in ('(root)', 'other') else gkey,
            'role': role,
            'tone': tone,
            'file_count': len(items),
            'extra_files': max(0, len(items) - len(key_files)),
            'languages': top_langs,
            'key_files': key_files,
            'internal_edges': 0,
            'in_degree': group_in,
            'out_degree': group_out,
        })

    mod_edge_map: dict[tuple[str, str, str], dict] = {}
    intra_counts = Counter()
    for e in parsed_edges:
        sg = file_to_group.get(e['source'])
        tg = file_to_group.get(e['target'])
        if not sg or not tg:
            continue
        if sg == tg:
            intra_counts[sg] += 1
            continue
        ekey = (sg, tg, e.get('type', 'import'))
        if ekey not in mod_edge_map:
            mod_edge_map[ekey] = {
                'source': sg,
                'target': tg,
                'type': e.get('type', 'import'),
                'count': 0,
                'samples': [],
            }
        mod_edge_map[ekey]['count'] += 1
        if len(mod_edge_map[ekey]['samples']) < 4:
            mod_edge_map[ekey]['samples'].append(f"{e['source'].rsplit('/', 1)[-1]} → {e['target'].rsplit('/', 1)[-1]}")

    for g in groups_out:
        g['internal_edges'] = intra_counts[g['id']]

    module_edges = sorted(mod_edge_map.values(), key=lambda x: (-x['count'], x['source'], x['target']))

    displayed_file_ids = {f['id'] for g in groups_out for f in g['key_files']}
    visible_file_edges = [
        e for e in parsed_edges
        if e['source'] in displayed_file_ids and e['target'] in displayed_file_ids
    ][:80]

    root_name = repo.get('name') or repo.get('full_name') or 'Repository'
    root_full = repo.get('full_name') or root_name
    root_node = {
        'id': 'root',
        'label': root_name,
        'full_name': root_full,
        'primary_language': repo.get('language') or (max(languages, key=languages.get) if languages else None),
        'default_branch': repo.get('default_branch') or 'main',
        'file_count': len(blobs),
        'directory_count': len(dirs),
    }

    return {
        'layout_mode': 'gitdiagram',
        'root': root_node,
        'groups': groups_out,
        'module_edges': module_edges,
        'file_edges': visible_file_edges,
        'summary': {
            'group_count': len(groups_out),
            'total_files': len(blobs),
            'total_directories': len(dirs),
            'static_import_edges': len(parsed_edges),
            'cross_module_edges': len(module_edges),
            'intra_module_edges': sum(intra_counts.values()),
        },
    }
