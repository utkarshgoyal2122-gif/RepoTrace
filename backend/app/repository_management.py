"""Phase 6 local persistence and evidence-based export helpers.

Local JSON storage is a development adapter. Replace Store with an authenticated,
database-backed repository in deployments. No client-supplied owner identity is trusted.
"""
from __future__ import annotations
import csv
import io
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

SCHEMA_VERSION = "1.0.0"
STORE_PATH = Path(
    os.getenv("REPOTRACE_STORE_PATH", str(Path(__file__).resolve().parents[1] / "data" / "phase6.json"))
)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _format_utc_date(iso_str: str | None) -> str:
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt = dt.astimezone(timezone.utc)
        return dt.strftime("%b %d, %Y")
    except Exception:
        return "—"


def _format_epoch_date(ts: int | float | None) -> str:
    if ts is None:
        return "—"
    try:
        dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
        return dt.strftime("%b %d, %Y")
    except Exception:
        return "—"


class LocalStore:
    def __init__(self, path=STORE_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write({"repositories": {}, "settings": {}, "history": {}})

    def _read(self):
        try:
            data = json.loads(self.path.read_text("utf-8"))
            if not isinstance(data, dict):
                raise ValueError()
            data.setdefault("repositories", {})
            data.setdefault("settings", {})
            data.setdefault("history", {})
            return data
        except (OSError, ValueError, json.JSONDecodeError):
            return {"repositories": {}, "settings": {}, "history": {}}

    def _write(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=".repotrace-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def list_repositories(self):
        return sorted(self._read()["repositories"].values(), key=lambda x: x.get("saved_at", ""), reverse=True)

    def save_repository(self, owner, name, metadata=None):
        d = self._read()
        key = f"{owner.lower()}/{name.lower()}"
        old = d["repositories"].get(key, {})
        item = {
            **old,
            "owner": owner,
            "name": name,
            "full_name": f"{owner}/{name}",
            "url": f"https://github.com/{owner}/{name}",
            "saved_at": old.get("saved_at", now()),
            "updated_at": now(),
            "status": old.get("status", "not_analyzed"),
            "last_analyzed_at": old.get("last_analyzed_at"),
            "metadata": metadata if metadata is not None else old.get("metadata"),
        }
        d["repositories"][key] = item
        self._write(d)
        return item

    def remove_repository(self, owner, name):
        d = self._read()
        key = f"{owner.lower()}/{name.lower()}"
        existed = d["repositories"].pop(key, None) is not None
        d["history"].pop(key, None)
        self._write(d)
        return existed

    def update_status(self, owner, name, status, error=None):
        d = self._read()
        key = f"{owner.lower()}/{name.lower()}"
        item = d["repositories"].setdefault(
            key,
            {
                "owner": owner,
                "name": name,
                "full_name": f"{owner}/{name}",
                "url": f"https://github.com/{owner}/{name}",
                "saved_at": now(),
            },
        )
        item.update({"status": status, "status_updated_at": now(), "last_error": error})
        if status == "complete":
            item["last_analyzed_at"] = now()
            item.pop("last_error", None)
        d["repositories"][key] = item
        self._write(d)
        return item

    def add_history(self, owner, name, status, details=None):
        d = self._read()
        key = f"{owner.lower()}/{name.lower()}"
        entries = d["history"].setdefault(key, [])
        entries.append(
            {
                "id": f"{int(datetime.now(timezone.utc).timestamp() * 1000)}-{len(entries)}",
                "status": status,
                "timestamp": now(),
                "details": details or {},
            }
        )
        d["history"][key] = entries[-100:]
        self._write(d)
        return entries[-1]

    def history(self, owner, name):
        return self._read()["history"].get(f"{owner.lower()}/{name.lower()}", [])

    def get_settings(self):
        return self._read()["settings"].get("local", {})

    def put_settings(self, settings):
        allowed = {"theme", "default_dashboard", "analysis_per_page", "export_format", "include_ai_explanations"}
        d = self._read()
        old = d["settings"].get("local", {})
        clean = {k: v for k, v in settings.items() if k in allowed}
        merged = {**old, **clean}
        d["settings"]["local"] = merged
        self._write(d)
        return merged


store = LocalStore()


def build_export(
    owner,
    name,
    analysis,
    health=None,
    graph=None,
    forks=None,
    history=None,
    comparison=None,
    explanation=None,
):
    repo = analysis.get("repository", {}) or {}
    metrics = analysis.get("metrics", {}) or {}
    contributors_block = analysis.get("contributors", {}) or {}
    contributors = contributors_block.get("items") or []
    tree = analysis.get("tree", {}) or {}
    languages = metrics.get("languages") or {}
    total_lang_bytes = sum(v for v in languages.values() if isinstance(v, (int, float)))
    language_breakdown = [
        {
            "language": lang,
            "bytes": val,
            "percentage": round((val / total_lang_bytes) * 100, 1) if total_lang_bytes else 0.0,
        }
        for lang, val in sorted(languages.items(), key=lambda x: x[1], reverse=True)
    ]

    repo_name = repo.get("name") or name
    full_name = repo.get("full_name") or f"{owner}/{name}"
    raw_desc = (repo.get("description") or "").strip()
    description = raw_desc if raw_desc else None

    readme_available = bool(metrics.get("readme_available"))
    readme_summary = metrics.get("readme_summary") if readme_available else None

    # Strictly ordered report sections matching Issue 4 specification:
    # 1. Repository Name
    # 2. Repository Description (skipped if absent)
    # 3. README Summary
    # 4. Repository Overview (NO Recent Commit Activity, NO duplicate README Summary)
    # 5. Contributor Analysis
    # 6. Core Relationship Graph
    report_sections: dict = {
        "repository_name": {
            "name": repo_name,
            "owner": repo.get("owner") or owner,
            "full_name": full_name,
            "html_url": repo.get("html_url") or f"https://github.com/{owner}/{name}",
        }
    }
    if description:
        report_sections["repository_description"] = description

    report_sections["readme_summary"] = {
        "available": readme_available,
        "summary": readme_summary,
    }

    report_sections["repository_overview"] = {
        "stars": repo.get("stars", 0),
        "forks": repo.get("forks", 0),
        "watchers": repo.get("watchers", 0),
        "open_issues": repo.get("open_issues", 0),
        "primary_language": repo.get("language"),
        "default_branch": repo.get("default_branch"),
        "visibility": repo.get("visibility") or "public",
        "created_at": repo.get("created_at"),
        "updated_at": repo.get("updated_at"),
        "file_count": metrics.get("file_count", 0),
        "directory_count": metrics.get("directory_count", 0),
        "tree_truncated": bool(metrics.get("tree_truncated") or tree.get("truncated")),
        "languages": language_breakdown,
        "file_types": dict(sorted((metrics.get("file_types") or {}).items(), key=lambda x: x[1], reverse=True)[:15]),
        "largest_files": (metrics.get("largest_files") or [])[:10],
    }

    total_contrib_commits = sum(int(c.get("commits") or 0) for c in contributors)
    report_sections["contributor_analysis"] = {
        "total_contributors_returned": len(contributors),
        "total_attributed_commits": total_contrib_commits,
        "note": contributors_block.get("note"),
        "contributors": [
            {
                "rank": idx + 1,
                "username": c.get("username") or "Anonymous",
                "commits": int(c.get("commits") or 0),
                "share_pct": round((int(c.get("commits") or 0) / total_contrib_commits) * 100, 1)
                if total_contrib_commits
                else 0.0,
                "additions": c.get("additions"),
                "deletions": c.get("deletions"),
                "first_contribution": c.get("first_contribution"),
                "last_contribution": c.get("last_contribution"),
                "type": c.get("type"),
                "url": c.get("url"),
            }
            for idx, c in enumerate(contributors)
        ],
    }

    graph_section: dict = {"available": bool(graph)}
    if graph:
        arch = graph.get("architecture") or {}
        graph_section.update(
            {
                "architecture": arch,
                "stats": graph.get("stats") or {},
                "limitations": graph.get("limitations") or [],
            }
        )
    report_sections["core_relationship_graph"] = graph_section

    overview_metrics_clean = {
        k: v for k, v in metrics.items() if k not in ("readme_summary", "readme_available")
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "report_title": f"RepoTrace Repository Report — {full_name}",
        "generated_at": now(),
        "repository": repo,
        "report_sections": report_sections,
        "analysis_metadata": {
            "source": "GitHub REST API",
            "application": "RepoTrace",
            "section_order": list(report_sections.keys()),
            "modules_included": ["overview", "repository_dna", "contributors"]
            + [k for k, v in [("relationship_graph", graph), ("health", health), ("fork_divergence", forks)] if v is not None],
            "methodology": "Values are sourced directly from GitHub REST API metadata, recursive Git tree structure, contributor statistics, and static source import parsing. Missing or unavailable values are explicitly labeled and never fabricated.",
        },
        "data_coverage": {
            "tree_truncated": tree.get("truncated"),
            "contributors_returned": len(contributors),
            "contributors_note": contributors_block.get("note"),
            "generated_at": now(),
        },
        "modules": {
            "overview": {"metrics": overview_metrics_clean},
            "readme": {"available": readme_available, "summary": readme_summary},
            "contributors": contributors_block,
            "repository_dna": {
                "tree": tree,
                "file_types": metrics.get("file_types", {}),
                "languages": languages,
            },
            **({"relationship_graph": graph} if graph is not None else {}),
            **({"health": health} if health is not None else {}),
            **({"fork_divergence": forks} if forks is not None else {}),
            **({"historical_analysis": history} if history is not None else {}),
        },
        "source_references": {
            "repository": repo.get("html_url"),
        },
    }


def csv_bytes(dataset, analysis, extra=None):
    extra = extra or {}
    out = io.StringIO(newline="")

    if dataset == "report":
        report = extra.get("report") or build_export(
            analysis.get("repository", {}).get("owner", "owner"),
            analysis.get("repository", {}).get("name", "repository"),
            analysis,
            graph=extra.get("graph"),
        )
        sec = report.get("report_sections", {})
        fields = ["section", "category", "item", "value", "details"]
        rows = []

        # 1. Repository Name
        rn = sec.get("repository_name", {})
        rows.append(
            {
                "section": "1. Repository Name",
                "category": "Identity",
                "item": "Repository Name",
                "value": rn.get("name", ""),
                "details": rn.get("full_name", ""),
            }
        )
        rows.append(
            {
                "section": "1. Repository Name",
                "category": "Identity",
                "item": "GitHub URL",
                "value": rn.get("html_url", ""),
                "details": "",
            }
        )

        # 2. Repository Description (skipped if absent)
        if sec.get("repository_description"):
            rows.append(
                {
                    "section": "2. Repository Description",
                    "category": "Description",
                    "item": "Description",
                    "value": sec["repository_description"],
                    "details": "",
                }
            )

        # 3. README Summary
        rd = sec.get("readme_summary", {})
        rows.append(
            {
                "section": "3. README Summary",
                "category": "Documentation",
                "item": "README Available",
                "value": "Yes" if rd.get("available") else "No",
                "details": rd.get("summary") or "No README available from GitHub API.",
            }
        )

        # 4. Repository Overview (NO Recent Commit Activity, NO duplicate README)
        ov = sec.get("repository_overview", {})
        for label, key in [
            ("Stars", "stars"),
            ("Forks", "forks"),
            ("Watchers", "watchers"),
            ("Open Issues", "open_issues"),
            ("Primary Language", "primary_language"),
            ("Default Branch", "default_branch"),
            ("Visibility", "visibility"),
            ("Created (UTC)", "created_at"),
            ("Last Updated (UTC)", "updated_at"),
            ("Total Files", "file_count"),
            ("Total Directories", "directory_count"),
            ("Tree Truncated", "tree_truncated"),
        ]:
            val = ov.get(key)
            if key in ("created_at", "updated_at"):
                val = _format_utc_date(val)
            rows.append(
                {
                    "section": "4. Repository Overview",
                    "category": "Overview Metric",
                    "item": label,
                    "value": "" if val is None else val,
                    "details": "",
                }
            )
        for lang in ov.get("languages") or []:
            rows.append(
                {
                    "section": "4. Repository Overview",
                    "category": "Language Distribution",
                    "item": lang["language"],
                    "value": f"{lang['percentage']}%",
                    "details": f"{lang['bytes']} bytes",
                }
            )
        for ext, count in (ov.get("file_types") or {}).items():
            rows.append(
                {
                    "section": "4. Repository Overview",
                    "category": "File Types",
                    "item": f".{ext}" if not str(ext).startswith("(") else str(ext),
                    "value": count,
                    "details": "files",
                }
            )
        for lf in ov.get("largest_files") or []:
            rows.append(
                {
                    "section": "4. Repository Overview",
                    "category": "Largest Files",
                    "item": lf.get("path", ""),
                    "value": f"{round((lf.get('size') or 0) / 1024, 1)} KB",
                    "details": f"{lf.get('size', 0)} bytes",
                }
            )

        # 5. Contributor Analysis
        ca = sec.get("contributor_analysis", {})
        for c in ca.get("contributors") or []:
            add_del = (
                f"+{c['additions']} / -{c['deletions']}"
                if c.get("additions") is not None and c.get("deletions") is not None
                else "line totals unavailable"
            )
            rows.append(
                {
                    "section": "5. Contributor Analysis",
                    "category": f"Rank #{c['rank']}",
                    "item": c["username"],
                    "value": f"{c['commits']} commits ({c['share_pct']}%)",
                    "details": add_del,
                }
            )
        if not (ca.get("contributors") or []):
            rows.append(
                {
                    "section": "5. Contributor Analysis",
                    "category": "Summary",
                    "item": "Contributors",
                    "value": 0,
                    "details": ca.get("note") or "No contributor data returned.",
                }
            )

        # 6. Core Relationship Graph
        cg = sec.get("core_relationship_graph", {})
        arch = cg.get("architecture") or {}
        for g in arch.get("groups") or []:
            key_names = ", ".join(f["label"] for f in g.get("key_files") or [])
            rows.append(
                {
                    "section": "6. Core Relationship Graph",
                    "category": f"Module ({g.get('role', 'Module')})",
                    "item": g.get("label", ""),
                    "value": f"{g.get('file_count', 0)} files",
                    "details": f"Key files: {key_names}" if key_names else "",
                }
            )
        label_by_id = {g["id"]: g["label"] for g in (arch.get("groups") or [])}
        for edge in arch.get("module_edges") or []:
            src = label_by_id.get(edge["source"], edge["source"])
            dst = label_by_id.get(edge["target"], edge["target"])
            rows.append(
                {
                    "section": "6. Core Relationship Graph",
                    "category": "Module Dependency",
                    "item": f"{src} -> {dst}",
                    "value": f"{edge['count']} {edge.get('type', 'import')}(s)",
                    "details": "; ".join(edge.get("samples") or []),
                }
            )
    elif dataset == "commits":
        rows = analysis.get("commits", {}).get("items", [])
        fields = ["sha", "short_sha", "message", "author", "username", "date", "url"]
    elif dataset == "contributors":
        rows = analysis.get("contributors", {}).get("items", [])
        fields = ["username", "commits", "additions", "deletions", "first_contribution", "last_contribution", "type", "url"]
    elif dataset == "files":
        rows = [x for x in analysis.get("tree", {}).get("entries", []) if x.get("type") == "blob"]
        fields = ["path", "type", "size", "sha"]
    elif dataset == "languages":
        rows = [{"language": k, "bytes": v} for k, v in (analysis.get("metrics", {}).get("languages") or {}).items()]
        fields = ["language", "bytes"]
    elif dataset == "repository_metrics":
        metrics = analysis.get("metrics", {})
        rows = [
            {"metric": k, "value": json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}
            for k, v in metrics.items()
        ]
        fields = ["metric", "value"]
    elif dataset == "file_history":
        rows = extra.get("items", [])
        fields = ["path", "sha", "short_sha", "message", "author", "username", "date", "status", "previous_filename", "additions", "deletions", "changes", "html_url"]
    elif dataset == "comparison":
        payload = extra.get("comparison", {})
        rows = []
        metrics = payload.get("metrics", {}).get("comparison", {})
        for metric, result in metrics.items():
            rows.append(
                {
                    "metric": metric,
                    "status": result.get("status"),
                    "repository_a": (result.get("a") or {}).get("value"),
                    "repository_b": (result.get("b") or {}).get("value"),
                    "higher": result.get("higher"),
                }
            )
        fields = ["metric", "status", "repository_a", "repository_b", "higher"]
    else:
        raise ValueError(
            "Unsupported CSV dataset. Choose report, commits, contributors, files, languages, file_history, repository_metrics or comparison."
        )

    def spreadsheet_safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + value
        return value

    safe_rows = [{k: spreadsheet_safe(v) for k, v in row.items()} for row in rows]
    writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore", quoting=csv.QUOTE_MINIMAL)
    writer.writeheader()
    writer.writerows(safe_rows)
    return out.getvalue().encode("utf-8-sig")


def _safe_text(value) -> str:
    return escape(str(value if value is not None else ""))


def _truncate(text: str, max_len: int) -> str:
    s = str(text or "")
    return s if len(s) <= max_len else s[: max_len - 1].rstrip() + "…"


def _build_contributor_chart_drawing(contributors: list[dict], width: float = 490.0):
    from reportlab.graphics.shapes import Drawing, Line, Rect, String
    from reportlab.lib import colors

    top = contributors[:8]
    if not top:
        return None

    row_h = 20
    pad_top = 26
    pad_bot = 14
    height = pad_top + len(top) * row_h + pad_bot
    d = Drawing(width, height)

    # Subtle slate card backdrop
    d.add(Rect(0, 0, width, height, rx=6, ry=6, fillColor=colors.HexColor("#0B111C"), strokeColor=colors.HexColor("#1E2C3E"), strokeWidth=0.75))
    d.add(String(14, height - 16, "TOP CONTRIBUTORS BY COMMIT SHARE", fontName="Helvetica-Bold", fontSize=7.5, fillColor=colors.HexColor("#22D3EE")))

    max_commits = max((int(c.get("commits") or 0) for c in top), default=1) or 1
    label_x = 14
    bar_x = 132
    bar_max_w = width - bar_x - 86

    for idx, c in enumerate(top):
        y_center = height - pad_top - idx * row_h - row_h / 2
        uname = _truncate(c.get("username") or "Anonymous", 18)
        commits = int(c.get("commits") or 0)
        share = c.get("share_pct", 0.0)
        bar_w = max(4.0, (commits / max_commits) * bar_max_w)

        d.add(String(label_x, y_center - 3, uname, fontName="Helvetica", fontSize=8, fillColor=colors.HexColor("#DCE8F4")))
        d.add(Rect(bar_x, y_center - 4.5, bar_max_w, 9, rx=3, ry=3, fillColor=colors.HexColor("#162030"), strokeColor=None))
        bar_color = colors.HexColor("#22D3EE") if idx == 0 else (colors.HexColor("#2DD4BF") if idx < 3 else colors.HexColor("#6556D9"))
        d.add(Rect(bar_x, y_center - 4.5, bar_w, 9, rx=3, ry=3, fillColor=bar_color, strokeColor=None))
        d.add(
            String(
                bar_x + bar_max_w + 8,
                y_center - 3,
                f"{commits:,} ({share:.1f}%)",
                fontName="Helvetica-Bold",
                fontSize=7.5,
                fillColor=colors.HexColor("#B7C8D9"),
            )
        )
    return d


def _build_dark_architecture_drawing(arch: dict, width: float = 490.0):
    from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, Rect, String
    from reportlab.lib import colors

    groups = (arch or {}).get("groups") or []
    root = (arch or {}).get("root") or {}
    mod_edges = (arch or {}).get("module_edges") or []

    if not groups:
        return None

    tone_palette = {
        "cyan": (colors.HexColor("#22D3EE"), colors.HexColor("#0A1D28")),
        "mint": (colors.HexColor("#2DD4BF"), colors.HexColor("#0A2020")),
        "indigo": (colors.HexColor("#818CF8"), colors.HexColor("#13152A")),
        "slate": (colors.HexColor("#94A3B8"), colors.HexColor("#121822")),
    }

    cols = 2 if len(groups) <= 4 else 3
    if len(groups) == 1:
        cols = 1
    rows_count = (len(groups) + cols - 1) // cols

    pad_x = 14
    gap_x = 12
    gap_y = 14
    card_w = (width - 2 * pad_x - (cols - 1) * gap_x) / cols
    max_files_in_row = [
        max((len(g.get("key_files") or []) + (1 if g.get("extra_files") else 0) for g in groups[r * cols : (r + 1) * cols]), default=1)
        for r in range(rows_count)
    ]
    row_heights = [max(68, 34 + cnt * 11 + 8) for cnt in max_files_in_row]

    header_h = 68
    legend_h = 26
    total_h = header_h + sum(row_heights) + max(0, rows_count - 1) * gap_y + legend_h + 16

    d = Drawing(width, total_h)
    # Midnight Obsidian dark background
    d.add(Rect(0, 0, width, total_h, rx=8, ry=8, fillColor=colors.HexColor("#05070B"), strokeColor=colors.HexColor("#1F2E42"), strokeWidth=1))

    # Subtle grid accents
    for gx in range(28, int(width), 36):
        d.add(Line(gx, 0, gx, total_h, strokeColor=colors.HexColor("#0D1522"), strokeWidth=0.4))
    for gy in range(28, int(total_h), 36):
        d.add(Line(0, gy, width, gy, strokeColor=colors.HexColor("#0D1522"), strokeWidth=0.4))

    # Root node at top center
    root_w = min(240, width - 60)
    root_h = 34
    root_x = (width - root_w) / 2
    root_y = total_h - 16 - root_h
    d.add(Rect(root_x, root_y, root_w, root_h, rx=6, ry=6, fillColor=colors.HexColor("#0C1926"), strokeColor=colors.HexColor("#22D3EE"), strokeWidth=1.2))
    d.add(String(width / 2, root_y + 19, _truncate(root.get("full_name") or root.get("label") or "Repository", 36), textAnchor="middle", fontName="Helvetica-Bold", fontSize=8.5, fillColor=colors.HexColor("#F1F8FC")))
    root_meta = f"{root.get('default_branch', 'main')}  ·  {root.get('file_count', 0)} files  ·  {len(groups)} modules"
    d.add(String(width / 2, root_y + 7, root_meta, textAnchor="middle", fontName="Helvetica", fontSize=6.8, fillColor=colors.HexColor("#7DD3FC")))

    # Compute card boxes
    card_boxes: dict[str, tuple[float, float, float, float]] = {}
    y_cursor = root_y - 22
    for r in range(rows_count):
        rh = row_heights[r]
        y_top = y_cursor
        y_bottom = y_top - rh
        row_items = groups[r * cols : (r + 1) * cols]
        row_total_w = len(row_items) * card_w + (len(row_items) - 1) * gap_x
        start_x = (width - row_total_w) / 2
        for c_idx, g in enumerate(row_items):
            x = start_x + c_idx * (card_w + gap_x)
            card_boxes[g["id"]] = (x, y_bottom, card_w, rh)
        y_cursor = y_bottom - gap_y

    # Structural trunk lines from root to row 0 cards
    trunk_y = root_y - 10
    d.add(Line(width / 2, root_y, width / 2, trunk_y, strokeColor=colors.HexColor("#1E4E63"), strokeWidth=1))
    first_row_centers = [card_boxes[g["id"]][0] + card_boxes[g["id"]][2] / 2 for g in groups[:cols]]
    if first_row_centers:
        d.add(Line(min(first_row_centers), trunk_y, max(first_row_centers), trunk_y, strokeColor=colors.HexColor("#1E4E63"), strokeWidth=1))
        for cx in first_row_centers:
            g0 = groups[0]
            top_y0 = card_boxes[g0["id"]][1] + card_boxes[g0["id"]][3]
            d.add(Line(cx, trunk_y, cx, top_y0, strokeColor=colors.HexColor("#1E4E63"), strokeWidth=1))

    # Draw cards
    for g in groups:
        x, y, cw, ch = card_boxes[g["id"]]
        accent, fill = tone_palette.get(g.get("tone"), tone_palette["cyan"])
        d.add(Rect(x, y, cw, ch, rx=6, ry=6, fillColor=fill, strokeColor=accent, strokeWidth=0.9))
        # Top header bar inside card
        d.add(Rect(x, y + ch - 22, cw, 22, rx=5, ry=5, fillColor=colors.HexColor("#0C1320"), strokeColor=None))
        d.add(Line(x, y + ch - 22, x + cw, y + ch - 22, strokeColor=accent, strokeWidth=0.5))

        max_title_chars = max(14, int(cw / 5.4))
        d.add(String(x + 7, y + ch - 10, _truncate(g.get("label", ""), max_title_chars), fontName="Helvetica-Bold", fontSize=7.4, fillColor=colors.HexColor("#F1F8FC")))
        sub_txt = f"{g.get('role', 'Module')} · {g.get('file_count', 0)} files"
        d.add(String(x + 7, y + ch - 19, _truncate(sub_txt, max_title_chars + 6), fontName="Helvetica", fontSize=6.0, fillColor=accent))

        # Key files list inside card
        fy = y + ch - 32
        max_file_chars = max(16, int((cw - 24) / 4.2))
        for kf in g.get("key_files") or []:
            d.add(Circle(x + 9, fy + 2.2, 1.8, fillColor=accent, strokeColor=None))
            d.add(String(x + 15, fy, _truncate(kf.get("rel_path") or kf.get("label") or "", max_file_chars), fontName="Helvetica", fontSize=6.3, fillColor=colors.HexColor("#CBD8E6")))
            fy -= 11
        if g.get("extra_files"):
            d.add(String(x + 15, fy, f"+ {g['extra_files']} more files", fontName="Helvetica-Oblique", fontSize=5.9, fillColor=colors.HexColor("#7F93A8")))

    # Draw verified cross-module dependency connectors
    for edge in mod_edges[:10]:
        sb = card_boxes.get(edge["source"])
        tb = card_boxes.get(edge["target"])
        if not sb or not tb:
            continue
        sx, sy = sb[0] + sb[2] / 2, sb[1] + sb[3] / 2
        tx, ty = tb[0] + tb[2] / 2, tb[1] + tb[3] / 2
        # Anchor near card perimeter
        dx, dy = tx - sx, ty - sy
        if abs(dx) > abs(dy):
            p1x = sb[0] + sb[2] if dx > 0 else sb[0]
            p1y = sy
            p2x = tb[0] if dx > 0 else tb[0] + tb[2]
            p2y = ty
        else:
            p1x = sx
            p1y = sb[1] + sb[3] if dy > 0 else sb[1]
            p2x = tx
            p2y = tb[1] if dy > 0 else tb[1] + tb[3]

        edge_color = colors.HexColor("#2DD4BF") if edge.get("type") == "include" else colors.HexColor("#22D3EE")
        d.add(Line(p1x, p1y, p2x, p2y, strokeColor=edge_color, strokeWidth=1.15))
        # Arrowhead at destination
        import math
        ang = math.atan2(p2y - p1y, p2x - p1x)
        alen = 5.5
        a1x = p2x - alen * math.cos(ang - 0.45)
        a1y = p2y - alen * math.sin(ang - 0.45)
        a2x = p2x - alen * math.cos(ang + 0.45)
        a2y = p2y - alen * math.sin(ang + 0.45)
        d.add(Polygon([p2x, p2y, a1x, a1y, a2x, a2y], fillColor=edge_color, strokeColor=None))

    # Legend bar at bottom
    ly = 10
    d.add(Circle(16, ly + 2.5, 2.5, fillColor=colors.HexColor("#22D3EE"), strokeColor=None))
    d.add(String(23, ly, "Frontend / Core / Import Edge", fontName="Helvetica", fontSize=6.4, fillColor=colors.HexColor("#9CB0C4")))
    d.add(Circle(155, ly + 2.5, 2.5, fillColor=colors.HexColor("#2DD4BF"), strokeColor=None))
    d.add(String(162, ly, "Backend / Include Edge", fontName="Helvetica", fontSize=6.4, fillColor=colors.HexColor("#9CB0C4")))
    d.add(Circle(268, ly + 2.5, 2.5, fillColor=colors.HexColor("#818CF8"), strokeColor=None))
    d.add(String(275, ly, "Config / Data", fontName="Helvetica", fontSize=6.4, fillColor=colors.HexColor("#9CB0C4")))
    d.add(
        String(
            width - 14,
            ly,
            f"Cross-module edges: {len(mod_edges)}",
            textAnchor="end",
            fontName="Helvetica-Bold",
            fontSize=6.4,
            fillColor=colors.HexColor("#22D3EE"),
        )
    )
    return d


def pdf_bytes(report):
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_LEFT, TA_RIGHT
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.pdfgen import canvas as pdf_canvas
        from reportlab.platypus import (
            HRFlowable,
            KeepTogether,
            Paragraph,
            SimpleDocTemplate,
            Spacer,
            Table,
            TableStyle,
        )
    except ImportError as e:
        raise RuntimeError("PDF export requires reportlab. Install backend requirements.") from e

    repo = report.get("repository", {}) or {}
    sections = report.get("report_sections") or {}
    # Fallback construction if caller passed a minimal report dict
    if not sections:
        modules = report.get("modules", {}) or {}
        metrics = modules.get("overview", {}).get("metrics", {}) or {}
        rd_mod = modules.get("readme", {}) or {}
        sections = {
            "repository_name": {
                "name": repo.get("name") or repo.get("full_name") or "Repository",
                "owner": repo.get("owner") or "",
                "full_name": repo.get("full_name") or "Repository",
                "html_url": repo.get("html_url") or "",
            },
            **({"repository_description": repo["description"].strip()} if (repo.get("description") or "").strip() else {}),
            "readme_summary": {
                "available": bool(rd_mod.get("available") or metrics.get("readme_available")),
                "summary": rd_mod.get("summary") or metrics.get("readme_summary"),
            },
            "repository_overview": {
                "stars": repo.get("stars", 0),
                "forks": repo.get("forks", 0),
                "watchers": repo.get("watchers", 0),
                "open_issues": repo.get("open_issues", 0),
                "primary_language": repo.get("language"),
                "default_branch": repo.get("default_branch"),
                "visibility": repo.get("visibility") or "public",
                "created_at": repo.get("created_at"),
                "updated_at": repo.get("updated_at"),
                "file_count": metrics.get("file_count", 0),
                "directory_count": metrics.get("directory_count", 0),
                "tree_truncated": bool(metrics.get("tree_truncated")),
                "languages": [
                    {"language": k, "bytes": v, "percentage": 0.0}
                    for k, v in sorted((modules.get("repository_dna", {}).get("languages") or {}).items(), key=lambda x: x[1], reverse=True)
                ],
                "file_types": metrics.get("file_types") or {},
                "largest_files": metrics.get("largest_files") or [],
            },
            "contributor_analysis": {
                "total_contributors_returned": len(modules.get("contributors", {}).get("items", [])),
                "contributors": [
                    {
                        "rank": i + 1,
                        "username": c.get("username") or "Anonymous",
                        "commits": int(c.get("commits") or 0),
                        "share_pct": 0.0,
                        "additions": c.get("additions"),
                        "deletions": c.get("deletions"),
                        "first_contribution": c.get("first_contribution"),
                        "last_contribution": c.get("last_contribution"),
                    }
                    for i, c in enumerate(modules.get("contributors", {}).get("items", []))
                ],
                "note": modules.get("contributors", {}).get("note"),
            },
            "core_relationship_graph": {
                "available": bool(modules.get("relationship_graph")),
                "architecture": (modules.get("relationship_graph") or {}).get("architecture") or {},
                "stats": (modules.get("relationship_graph") or {}).get("stats") or {},
            },
        }

    rn = sections.get("repository_name", {})
    full_name = rn.get("full_name") or repo.get("full_name") or "Repository"
    repo_name = rn.get("name") or full_name
    repo_url = rn.get("html_url") or repo.get("html_url") or ""
    generated_label = _format_utc_date(report.get("generated_at"))

    class NumberedCanvas(pdf_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            num_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self._draw_chrome(num_pages)
                super().showPage()
            super().save()

        def _draw_chrome(self, page_count: int):
            page_w, page_h = A4
            self.saveState()
            # Subtle header rule on pages 2+
            if self._pageNumber > 1:
                self.setStrokeColor(colors.HexColor("#CBD5E1"))
                self.setLineWidth(0.5)
                self.line(16 * mm, page_h - 13 * mm, page_w - 16 * mm, page_h - 13 * mm)
                self.setFont("Helvetica-Bold", 7.5)
                self.setFillColor(colors.HexColor("#0F172A"))
                self.drawString(16 * mm, page_h - 11 * mm, "REPOTRACE")
                self.setFont("Helvetica", 7.5)
                self.setFillColor(colors.HexColor("#64748B"))
                self.drawRightString(page_w - 16 * mm, page_h - 11 * mm, _truncate(full_name, 55))

            # Consistent footer + page numbering on every page
            self.setStrokeColor(colors.HexColor("#CBD5E1"))
            self.setLineWidth(0.5)
            self.line(16 * mm, 14 * mm, page_w - 16 * mm, 14 * mm)
            self.setFont("Helvetica", 7.5)
            self.setFillColor(colors.HexColor("#64748B"))
            self.drawString(16 * mm, 9.5 * mm, f"RepoTrace Technical Report  ·  {_truncate(full_name, 48)}  ·  Generated {generated_label} (UTC)")
            self.setFont("Helvetica-Bold", 7.5)
            self.setFillColor(colors.HexColor("#0F172A"))
            self.drawRightString(page_w - 16 * mm, 9.5 * mm, f"Page {self._pageNumber} of {page_count}")
            self.restoreState()

    buf = io.BytesIO()
    page_w, _ = A4
    margin_x = 16 * mm
    content_w = page_w - 2 * margin_x

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        rightMargin=margin_x,
        leftMargin=margin_x,
        topMargin=18 * mm,
        bottomMargin=19 * mm,
        title=f"RepoTrace Report - {full_name}",
        author="RepoTrace",
    )

    base_styles = getSampleStyleSheet()
    s_kicker = ParagraphStyle(
        "RTKicker",
        parent=base_styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=7.5,
        leading=10,
        textColor=colors.HexColor("#22D3EE"),
        spaceAfter=3,
    )
    s_cover_title = ParagraphStyle(
        "RTCoverTitle",
        parent=base_styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=21,
        leading=25,
        textColor=colors.HexColor("#F8FAFC"),
        alignment=TA_LEFT,
        spaceAfter=4,
    )
    s_cover_sub = ParagraphStyle(
        "RTCoverSub",
        parent=base_styles["Normal"],
        fontName="Helvetica",
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#94A3B8"),
        spaceAfter=0,
    )
    s_cover_desc = ParagraphStyle(
        "RTCoverDesc",
        parent=base_styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=14,
        textColor=colors.HexColor("#CBD5E1"),
        spaceBefore=6,
        spaceAfter=0,
    )
    s_h2 = ParagraphStyle(
        "RTH2",
        parent=base_styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=12.5,
        leading=16,
        textColor=colors.HexColor("#0B1120"),
        spaceBefore=12,
        spaceAfter=5,
        keepWithNext=True,
    )
    s_h3 = ParagraphStyle(
        "RTH3",
        parent=base_styles["Heading3"],
        fontName="Helvetica-Bold",
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#1E293B"),
        spaceBefore=8,
        spaceAfter=4,
        keepWithNext=True,
    )
    s_body = ParagraphStyle(
        "RTBody",
        parent=base_styles["BodyText"],
        fontName="Helvetica",
        fontSize=9,
        leading=13.5,
        textColor=colors.HexColor("#1E293B"),
        spaceAfter=5,
    )
    s_muted = ParagraphStyle(
        "RTMuted",
        parent=base_styles["BodyText"],
        fontName="Helvetica",
        fontSize=7.8,
        leading=11,
        textColor=colors.HexColor("#64748B"),
        spaceAfter=4,
    )
    s_th = ParagraphStyle(
        "RTTh",
        parent=base_styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8,
        leading=10.5,
        textColor=colors.white,
    )
    s_td = ParagraphStyle(
        "RTTd",
        parent=base_styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#0F172A"),
    )
    s_td_right = ParagraphStyle("RTTdRight", parent=s_td, alignment=TA_RIGHT)
    s_kpi_lbl = ParagraphStyle(
        "RTKpiLbl",
        parent=base_styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=6.8,
        leading=9,
        textColor=colors.HexColor("#64748B"),
    )
    s_kpi_val = ParagraphStyle(
        "RTKpiVal",
        parent=base_styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=12.5,
        leading=15,
        textColor=colors.HexColor("#0B1120"),
    )

    def make_section_header(num_label: str, title: str):
        return KeepTogether(
            [
                Paragraph(f"<font color='#0891B2'><b>{num_label}</b></font>  {escape(title)}", s_h2),
                HRFlowable(width="100%", thickness=0.8, color=colors.HexColor("#22D3EE"), spaceBefore=0, spaceAfter=7),
            ]
        )

    def make_table(headers: list[str], rows: list[list], col_widths: list[float], right_cols: set[int] | None = None):
        right_cols = right_cols or set()
        data = [[Paragraph(_safe_text(h), s_th) for h in headers]]
        for r in rows:
            data.append(
                [
                    Paragraph(_safe_text(cell), s_td_right if ci in right_cols else s_td)
                    for ci, cell in enumerate(r)
                ]
            )
        t = Table(data, colWidths=col_widths, repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0B1220")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
                    ("LINEBELOW", (0, 0), (-1, 0), 1.1, colors.HexColor("#22D3EE")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                    ("LEFTPADDING", (0, 0), (-1, -1), 6),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        return t

    story = []

    # =========================================================================
    # 1. REPOSITORY NAME  &  2. REPOSITORY DESCRIPTION (Cover Banner)
    # =========================================================================
    cover_elements = [
        Paragraph("REPOTRACE  ·  TECHNICAL REPOSITORY INTELLIGENCE REPORT", s_kicker),
        Paragraph(_safe_text(repo_name), s_cover_title),
        Paragraph(
            f"<b>{_safe_text(full_name)}</b>"
            + (f"  ·  {_safe_text(repo_url)}" if repo_url else "")
            + f"<br/>Generated: {generated_label} (UTC)  ·  Data Source: GitHub REST API",
            s_cover_sub,
        ),
    ]
    desc_text = (sections.get("repository_description") or "").strip()
    if desc_text:
        cover_elements.append(Paragraph(_safe_text(desc_text), s_cover_desc))

    cover_table = Table([[cover_elements]], colWidths=[content_w])
    cover_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#05070B")),
                ("LINEABOVE", (0, 0), (-1, 0), 2.5, colors.HexColor("#22D3EE")),
                ("LINEBELOW", (0, 0), (-1, -1), 1.5, colors.HexColor("#2DD4BF")),
                ("TOPPADDING", (0, 0), (-1, -1), 14),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 14),
                ("LEFTPADDING", (0, 0), (-1, -1), 14),
                ("RIGHTPADDING", (0, 0), (-1, -1), 14),
            ]
        )
    )
    story.append(cover_table)
    story.append(Spacer(1, 10))

    # =========================================================================
    # 3. README SUMMARY (Separate section; never fabricated)
    # =========================================================================
    sec_num = 3 if desc_text else 2
    story.append(make_section_header(f"0{sec_num}", "README Summary"))
    rd = sections.get("readme_summary", {}) or {}
    if rd.get("available") and rd.get("summary"):
        readme_box = Table([[Paragraph(_safe_text(rd["summary"]), s_body)]], colWidths=[content_w])
        readme_box.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F5F9")),
                    ("LINEBEFORE", (0, 0), (0, -1), 3.0, colors.HexColor("#22D3EE")),
                    ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                    ("TOPPADDING", (0, 0), (-1, -1), 8),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ]
            )
        )
        story.append(readme_box)
    else:
        story.append(Paragraph("No README file was available from the GitHub API for this repository.", s_muted))
    story.append(Spacer(1, 6))

    # =========================================================================
    # 4. REPOSITORY OVERVIEW (Excludes Recent Commit Activity & duplicate README)
    # =========================================================================
    sec_num += 1
    ov = sections.get("repository_overview", {}) or {}
    story.append(make_section_header(f"0{sec_num}", "Repository Overview"))

    kpi_items = [
        ("STARS", f"{int(ov.get('stars') or 0):,}"),
        ("FORKS", f"{int(ov.get('forks') or 0):,}"),
        ("WATCHERS", f"{int(ov.get('watchers') or 0):,}"),
        ("PRIMARY LANGUAGE", ov.get("primary_language") or "—"),
        ("CREATED (UTC)", _format_utc_date(ov.get("created_at"))),
        ("LAST UPDATED (UTC)", _format_utc_date(ov.get("updated_at"))),
    ]
    kpi_cell_w = content_w / 3.0
    kpi_rows = []
    for row_start in (0, 3):
        row_cells = []
        for lbl, val in kpi_items[row_start : row_start + 3]:
            row_cells.append([Paragraph(lbl, s_kpi_lbl), Spacer(1, 2), Paragraph(_safe_text(val), s_kpi_val)])
        kpi_rows.append(row_cells)
    kpi_table = Table(kpi_rows, colWidths=[kpi_cell_w, kpi_cell_w, kpi_cell_w])
    kpi_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("LINEABOVE", (0, 0), (-1, 0), 1.4, colors.HexColor("#22D3EE")),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(kpi_table)
    story.append(Spacer(1, 8))

    struct_rows = [
        ["Default Branch", ov.get("default_branch") or "—", "Visibility", (ov.get("visibility") or "public").title()],
        ["Open Issues", f"{int(ov.get('open_issues') or 0):,}", "Total Files", f"{int(ov.get('file_count') or 0):,}"],
        ["Directories", f"{int(ov.get('directory_count') or 0):,}", "Git Tree Status", "Truncated (partial)" if ov.get("tree_truncated") else "Complete"],
    ]
    story.append(
        make_table(
            ["Attribute", "Value", "Attribute", "Value"],
            struct_rows,
            [content_w * 0.22, content_w * 0.28, content_w * 0.22, content_w * 0.28],
        )
    )
    story.append(Spacer(1, 6))

    langs = ov.get("languages") or []
    if langs:
        story.append(Paragraph("Language Composition", s_h3))
        total_b = sum(int(x.get("bytes") or 0) for x in langs) or 1
        lang_rows = [
            [x["language"], f"{int(x.get('bytes') or 0):,}", f"{(int(x.get('bytes') or 0) / total_b) * 100:.1f}%"]
            for x in langs[:10]
        ]
        story.append(
            make_table(
                ["Language", "Size (Bytes)", "Share"],
                lang_rows,
                [content_w * 0.50, content_w * 0.28, content_w * 0.22],
                right_cols={1, 2},
            )
        )
        story.append(Spacer(1, 6))

    ftypes = ov.get("file_types") or {}
    if ftypes:
        story.append(Paragraph("Top File Types", s_h3))
        total_f = max(int(ov.get("file_count") or 0), sum(ftypes.values()) or 1)
        ft_rows = [
            [f".{k}" if not str(k).startswith("(") else str(k), f"{v:,}", f"{(v / total_f) * 100:.1f}%"]
            for k, v in list(ftypes.items())[:8]
        ]
        story.append(
            make_table(
                ["Extension", "Files", "Share"],
                ft_rows,
                [content_w * 0.50, content_w * 0.28, content_w * 0.22],
                right_cols={1, 2},
            )
        )
        story.append(Spacer(1, 6))

    # =========================================================================
    # 5. CONTRIBUTOR ANALYSIS
    # =========================================================================
    sec_num += 1
    ca = sections.get("contributor_analysis", {}) or {}
    contribs = ca.get("contributors") or []
    story.append(make_section_header(f"0{sec_num}", "Contributor Analysis"))

    if contribs:
        total_c = sum(int(c.get("commits") or 0) for c in contribs)
        for c in contribs:
            if not c.get("share_pct") and total_c:
                c["share_pct"] = round((int(c.get("commits") or 0) / total_c) * 100, 1)
        top_user = contribs[0]
        story.append(
            Paragraph(
                f"<b>{len(contribs):,}</b> contributor(s) returned by GitHub accounting for <b>{total_c:,}</b> attributed commits. "
                f"Top contributor: <b>{_safe_text(top_user['username'])}</b> ({int(top_user['commits']):,} commits, {top_user['share_pct']:.1f}%).",
                s_body,
            )
        )
        chart = _build_contributor_chart_drawing(contribs, width=content_w)
        if chart:
            story.append(chart)
            story.append(Spacer(1, 8))

        contrib_rows = []
        for c in contribs[:50]:
            adds = f"+{int(c['additions']):,}" if c.get("additions") is not None else "—"
            dels = f"-{int(c['deletions']):,}" if c.get("deletions") is not None else "—"
            first_d = _format_epoch_date(c.get("first_contribution"))
            last_d = _format_epoch_date(c.get("last_contribution"))
            window = f"{first_d} – {last_d}" if first_d != "—" or last_d != "—" else "—"
            contrib_rows.append(
                [
                    f"#{c.get('rank', '')}",
                    c.get("username") or "Anonymous",
                    f"{int(c.get('commits') or 0):,}",
                    f"{float(c.get('share_pct') or 0.0):.1f}%",
                    f"{adds} / {dels}",
                    window,
                ]
            )
        story.append(
            make_table(
                ["Rank", "Contributor", "Commits", "Share", "Additions / Deletions", "Active Window (UTC)"],
                contrib_rows,
                [content_w * 0.08, content_w * 0.24, content_w * 0.12, content_w * 0.10, content_w * 0.22, content_w * 0.24],
                right_cols={2, 3},
            )
        )
        if len(contribs) > 50:
            story.append(Paragraph(f"Showing top 50 of {len(contribs)} returned contributors.", s_muted))
        if ca.get("note"):
            story.append(Paragraph(_safe_text(ca["note"]), s_muted))
    else:
        story.append(Paragraph("Contributor statistics were not available from GitHub at export time.", s_muted))
    story.append(Spacer(1, 6))

    # =========================================================================
    # 6. CORE RELATIONSHIP GRAPH (Dark-theme GitDiagram vector visualization)
    # =========================================================================
    sec_num += 1
    cg = sections.get("core_relationship_graph", {}) or {}
    arch = cg.get("architecture") or {}
    g_stats = cg.get("stats") or {}
    story.append(make_section_header(f"0{sec_num}", "Core Relationship Graph"))

    if arch.get("groups"):
        summary = arch.get("summary") or {}
        story.append(
            Paragraph(
                f"Architectural relationship map derived from the repository's actual Git tree and static source import analysis: "
                f"<b>{summary.get('group_count', len(arch['groups']))}</b> module container(s), "
                f"<b>{summary.get('total_files', 0):,}</b> indexed files, "
                f"<b>{summary.get('static_import_edges', g_stats.get('edges', 0)):,}</b> static import/include edge(s), and "
                f"<b>{summary.get('cross_module_edges', len(arch.get('module_edges') or [])):,}</b> cross-module connection(s).",
                s_body,
            )
        )
        diagram = _build_dark_architecture_drawing(arch, width=content_w)
        if diagram:
            story.append(KeepTogether([diagram, Spacer(1, 8)]))

        mod_edges = arch.get("module_edges") or []
        if mod_edges:
            label_map = {g["id"]: g["label"] for g in arch["groups"]}
            story.append(Paragraph("Verified Cross-Module Connections", s_h3))
            edge_rows = [
                [
                    label_map.get(e["source"], e["source"]),
                    label_map.get(e["target"], e["target"]),
                    e.get("type", "import"),
                    str(e.get("count", 0)),
                    ", ".join(e.get("samples") or [])[:120],
                ]
                for e in mod_edges[:20]
            ]
            story.append(
                make_table(
                    ["Source Module", "Target Module", "Type", "Links", "Sample File Connections"],
                    edge_rows,
                    [content_w * 0.21, content_w * 0.21, content_w * 0.11, content_w * 0.08, content_w * 0.39],
                    right_cols={3},
                )
            )
        else:
            story.append(
                Paragraph(
                    "Modules are connected structurally under the repository root; no cross-module static import edges were detected within the scanned source files.",
                    s_muted,
                )
            )
    else:
        story.append(Paragraph("Core relationship graph data was not available for this repository.", s_muted))

    story.append(Spacer(1, 8))
    story.append(
        Paragraph(
            f"<b>Methodology:</b> {_safe_text(report.get('analysis_metadata', {}).get('methodology', ''))}",
            s_muted,
        )
    )

    doc.build(story, canvasmaker=NumberedCanvas)
    return buf.getvalue()
