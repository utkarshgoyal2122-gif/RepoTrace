
"""Phase 6 local persistence and evidence-based export helpers.

Local JSON storage is a development adapter. Replace Store with an authenticated,
database-backed repository in deployments. No client-supplied owner identity is trusted.
"""
from __future__ import annotations
import csv, io, json, os, tempfile
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = "1.0.0"
STORE_PATH = Path(os.getenv("REPOTRACE_STORE_PATH", str(Path(__file__).resolve().parents[1] / "data" / "phase6.json")))

def now():
    return datetime.now(timezone.utc).isoformat()

class LocalStore:
    def __init__(self, path=STORE_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists(): self._write({"repositories": {}, "settings": {}, "history": {}})
    def _read(self):
        try:
            data=json.loads(self.path.read_text("utf-8"))
            if not isinstance(data,dict): raise ValueError()
            data.setdefault("repositories",{}); data.setdefault("settings",{}); data.setdefault("history",{})
            return data
        except (OSError, ValueError, json.JSONDecodeError):
            return {"repositories": {}, "settings": {}, "history": {}}
    def _write(self,data):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(dir=str(self.path.parent),prefix=".repotrace-")
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as f:
                json.dump(data,f,ensure_ascii=False,indent=2)
                f.flush(); os.fsync(f.fileno())
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            os.replace(tmp,self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        finally:
            if os.path.exists(tmp): os.unlink(tmp)
    def list_repositories(self):
        return sorted(self._read()["repositories"].values(),key=lambda x:x.get("saved_at",""),reverse=True)
    def save_repository(self,owner,name,metadata=None):
        d=self._read(); key=f"{owner.lower()}/{name.lower()}"; old=d["repositories"].get(key,{})
        item={**old,"owner":owner,"name":name,"full_name":f"{owner}/{name}","url":f"https://github.com/{owner}/{name}","saved_at":old.get("saved_at",now()),"updated_at":now(),"status":old.get("status","not_analyzed"),"last_analyzed_at":old.get("last_analyzed_at"),"metadata":metadata or old.get("metadata")}
        d["repositories"][key]=item; self._write(d); return item
    def remove_repository(self,owner,name):
        d=self._read(); key=f"{owner.lower()}/{name.lower()}"
        existed=d["repositories"].pop(key,None) is not None
        d["history"].pop(key,None); self._write(d); return existed
    def clear_repositories(self):
        d=self._read()
        count = len(d["repositories"])
        d["repositories"] = {}
        d["history"] = {}
        self._write(d)
        return count
    def update_status(self,owner,name,status,error=None):
        d=self._read(); key=f"{owner.lower()}/{name.lower()}"
        item=d["repositories"].setdefault(key,{"owner":owner,"name":name,"full_name":f"{owner}/{name}","url":f"https://github.com/{owner}/{name}","saved_at":now()})
        item.update({"status":status,"status_updated_at":now(),"last_error":error})
        if status=="complete": item["last_analyzed_at"]=now(); item.pop("last_error",None)
        d["repositories"][key]=item; self._write(d); return item
    def add_history(self,owner,name,status,details=None):
        d=self._read(); key=f"{owner.lower()}/{name.lower()}"
        entries=d["history"].setdefault(key,[])
        entries.append({"id":f"{int(datetime.now(timezone.utc).timestamp()*1000)}-{len(entries)}","status":status,"timestamp":now(),"details":details or {}})
        d["history"][key]=entries[-100:]; self._write(d); return entries[-1]
    def history(self,owner,name): return self._read()["history"].get(f"{owner.lower()}/{name.lower()}",[])
    def get_settings(self): return self._read()["settings"].get("local",{})
    def put_settings(self,settings):
        allowed={"theme","default_dashboard","analysis_per_page","export_format","include_ai_explanations"}
        d=self._read(); old=d["settings"].get("local",{})
        clean={k:v for k,v in settings.items() if k in allowed}
        merged={**old,**clean}; d["settings"]["local"]=merged; self._write(d); return merged

store=LocalStore()

def build_export(owner,name,analysis,health=None,graph=None,forks=None,history=None,comparison=None,explanation=None):
    repo=analysis.get("repository",{})
    return {
      "schema_version":SCHEMA_VERSION,"report_title":f"RepoTrace Repository Report — {repo.get('full_name') or owner+'/'+name}",
      "generated_at":now(),"repository":repo,
      "analysis_metadata":{"source":"GitHub REST API","application":"RepoTrace","modules_included":["overview","repository_dna","commits","contributors"]+[k for k,v in [("health",health),("relationship_graph",graph),("fork_divergence",forks),("historical_analysis",history),("comparison",comparison),("ai_explanation",explanation)] if v is not None],"methodology":"Values are sourced from GitHub API responses or explicitly calculated from returned Git tree and commit data. Missing modules are omitted."},
      "data_coverage":{"tree_truncated":analysis.get("tree",{}).get("truncated"),"commit_page":analysis.get("commits",{}).get("page"),"commit_page_size":analysis.get("commits",{}).get("per_page"),"commit_has_more":analysis.get("commits",{}).get("has_more"),"contributors_note":analysis.get("contributors",{}).get("note"),"generated_at":now()},
      "modules":{"overview":{"metrics":analysis.get("metrics",{}),"readme_summary":analysis.get("metrics",{}).get("readme_summary")},"commits":analysis.get("commits",{}),"contributors":analysis.get("contributors",{}),"repository_dna":{"tree":analysis.get("tree",{}),"file_types":analysis.get("metrics",{}).get("file_types",{}),"languages":analysis.get("metrics",{}).get("languages",{})},**({"health":health} if health is not None else {}),**({"relationship_graph":graph} if graph is not None else {}),**({"fork_divergence":forks} if forks is not None else {}),**({"historical_analysis":history} if history is not None else {}),**({"comparison":comparison} if comparison is not None else {}),**({"ai_explanation":explanation} if explanation is not None else {})},
      "source_references":{"repository":repo.get("html_url"),"commits":[x.get("url") for x in analysis.get("commits",{}).get("items",[]) if x.get("url")]}
    }

def csv_bytes(dataset,analysis,extra=None):
    extra = extra or {}
    out=io.StringIO(newline="")
    if dataset=="report":
        rows=[]
        for key, value in (analysis.get("repository") or {}).items():
            rows.append({"record_type":"repository","field":key,"value":json.dumps(value,ensure_ascii=False) if isinstance(value,(dict,list)) else value})
        for key, value in (analysis.get("metrics") or {}).items():
            rows.append({"record_type":"metric","field":key,"value":json.dumps(value,ensure_ascii=False) if isinstance(value,(dict,list)) else value})
        for language, byte_count in (analysis.get("metrics",{}).get("languages") or {}).items():
            rows.append({"record_type":"language","field":language,"value":byte_count})
        for commit in analysis.get("commits",{}).get("items",[]):
            for field in ("sha","short_sha","message","author","username","date","url"):
                rows.append({"record_type":"commit","field":field,"value":commit.get(field)})
        for contributor in analysis.get("contributors",{}).get("items",[]):
            for field in ("username","commits","additions","deletions","first_contribution","last_contribution","type","url"):
                rows.append({"record_type":"contributor","field":field,"value":contributor.get(field)})
        fields=["record_type","field","value"]
    elif dataset=="commits":
        rows=analysis.get("commits",{}).get("items",[]); fields=["sha","short_sha","message","author","username","date","url"]
    elif dataset=="contributors":
        rows=analysis.get("contributors",{}).get("items",[]); fields=["username","commits","additions","deletions","first_contribution","last_contribution","type","url"]
    elif dataset=="files":
        rows=[x for x in analysis.get("tree",{}).get("entries",[]) if x.get("type")=="blob"]; fields=["path","type","size","sha"]
    elif dataset=="languages":
        rows=[{"language":k,"bytes":v} for k,v in (analysis.get("metrics",{}).get("languages") or {}).items()]; fields=["language","bytes"]
    elif dataset=="repository_metrics":
        metrics=analysis.get("metrics",{}); rows=[{"metric":k,"value":json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v} for k,v in metrics.items()]; fields=["metric","value"]
    elif dataset=="file_history":
        rows=extra.get("items",[]); fields=["path","sha","short_sha","message","author","username","date","status","previous_filename","additions","deletions","changes","html_url"]
    elif dataset=="comparison":
        payload=extra.get("comparison",{})
        rows=[]
        metrics=payload.get("metrics",{}).get("comparison",{})
        for metric, result in metrics.items():
            rows.append({"metric":metric,"status":result.get("status"),"repository_a":(result.get("a") or {}).get("value"),"repository_b":(result.get("b") or {}).get("value"),"higher":result.get("higher")})
        fields=["metric","status","repository_a","repository_b","higher"]
    else: raise ValueError("Unsupported CSV dataset. Choose report, commits, contributors, files, languages, file_history, repository_metrics or comparison.")
    def spreadsheet_safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + value
        return value
    safe_rows = [{k: spreadsheet_safe(v) for k, v in row.items()} for row in rows]
    writer=csv.DictWriter(out,fieldnames=fields,extrasaction="ignore",quoting=csv.QUOTE_MINIMAL)
    writer.writeheader(); writer.writerows(safe_rows)
    return out.getvalue().encode("utf-8-sig")

def pdf_bytes(report):
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
    except ImportError as e: raise RuntimeError("PDF export requires reportlab. Install backend requirements.") from e
    buf=io.BytesIO(); doc=SimpleDocTemplate(buf,pagesize=A4,rightMargin=16*mm,leftMargin=16*mm,topMargin=17*mm,bottomMargin=17*mm)
    styles=getSampleStyleSheet(); styles.add(ParagraphStyle(name="Small",parent=styles["BodyText"],fontSize=8,leading=11))
    story=[]; repo=report.get("repository",{}); modules=report.get("modules",{})
    story += [Paragraph("RepoTrace",styles["Title"]),Paragraph(report.get("report_title","Repository Report"),styles["Heading1"]),Paragraph(f"Generated: {report.get('generated_at')} · Source: GitHub REST API",styles["Small"]),Spacer(1,10)]
    story += [Paragraph("Repository overview",styles["Heading2"])]
    overview=[["Repository",repo.get("full_name","—")],["Description",repo.get("description") or "Not supplied"],["Default branch",repo.get("default_branch") or "—"],["Primary language",repo.get("language") or "Not supplied"],["Stars / forks / watchers",f"{repo.get('stars','—')} / {repo.get('forks','—')} / {repo.get('watchers','—')}"],["Created / updated",f"{repo.get('created_at') or '—'} / {repo.get('updated_at') or '—'}"],["URL",repo.get("html_url") or "—"]]
    story.append(_table(overview,Table,TableStyle,colors))
    metrics=modules.get("overview",{}).get("metrics",{})
    if metrics:
        story.append(Paragraph("Repository metadata & metrics",styles["Heading2"]))
        rows=[["Metric","Value"]]+[[str(k),str(v)[:500]] for k,v in metrics.items() if v is not None and not isinstance(v,(dict,list))]
        story.append(_table(rows,Table,TableStyle,colors))
    langs=modules.get("repository_dna",{}).get("languages",{})
    if langs:
        story.append(Paragraph("Language distribution (bytes)",styles["Heading2"]))
        total=sum(v for v in langs.values() if isinstance(v,(int,float)))
        rows=[["Language","Bytes","Share"]]+[[k,str(v),f"{(v/total*100):.1f}%" if total else "—"] for k,v in sorted(langs.items(),key=lambda x:x[1],reverse=True)]
        story.append(_table(rows,Table,TableStyle,colors))
        try:
            from reportlab.graphics.shapes import Drawing, String
            from reportlab.graphics.charts.barcharts import VerticalBarChart
            chart=VerticalBarChart(); chart.x=45; chart.y=18; chart.height=125; chart.width=430
            chart.data=[ [v for _,v in sorted(langs.items(),key=lambda x:x[1],reverse=True)[:8]] ]
            chart.categoryAxis.categoryNames=[k for k,_ in sorted(langs.items(),key=lambda x:x[1],reverse=True)[:8]]
            chart.categoryAxis.labels.fontSize=7; chart.valueAxis.labels.fontSize=7
            chart.barWidth=22; chart.groupSpacing=8
            drawing=Drawing(500,165); drawing.add(chart); story.append(drawing)
        except Exception:
            pass
    for key,title,cols in [("commits","Commit analytics",["short_sha","author","date","message"]),("contributors","Contributor analytics",["username","commits","additions","deletions"])]:
        rows=modules.get(key,{}).get("items",[])
        if rows:
            story.append(Paragraph(title,styles["Heading2"]))
            data=[cols]+[[str(r.get(c,"") or "")[:180] for c in cols] for r in rows[:100]]
            story.append(_table(data,Table,TableStyle,colors))
    tree=modules.get("repository_dna",{}).get("tree",{})
    if tree:
        story.append(Paragraph("Repository DNA",styles["Heading2"]))
        story.append(Paragraph(f"Tree entries included: {len(tree.get('entries',[]))}; truncated: {tree.get('truncated',False)}",styles["BodyText"]))
    for key,title in [("health","Repository health"),("relationship_graph","Relationship graph summary"),("fork_divergence","Fork divergence"),("historical_analysis","Historical analysis"),("comparison","Repository comparison"),("ai_explanation","AI explanation")]:
        value=modules.get(key)
        if value:
            story.append(Paragraph(title,styles["Heading2"]))
            story.append(Paragraph(_safe_text(json.dumps(value,ensure_ascii=False,default=str)[:6000]),styles["Small"]))
    story += [Spacer(1,8),Paragraph("Methodology & data coverage",styles["Heading2"]),Paragraph(_safe_text(report.get("analysis_metadata",{}).get("methodology","")),styles["Small"]),Paragraph(_safe_text(json.dumps(report.get("data_coverage",{}),ensure_ascii=False)),styles["Small"])]
    doc.build(story); return buf.getvalue()

def _safe_text(s):
    from xml.sax.saxutils import escape
    return escape(str(s))
def _table(rows,Table,TableStyle,colors):
    t=Table(rows,repeatRows=1 if len(rows)>1 else 0,colWidths=None)
    t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#172b4d")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.35,colors.HexColor("#d7deea")),("FONTSIZE",(0,0),(-1,-1),7),("VALIGN",(0,0),(-1,-1),"TOP"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#f3f6fa")]),("LEFTPADDING",(0,0),(-1,-1),5),("RIGHTPADDING",(0,0),(-1,-1),5)]))
    return t
