from app.repository_insights import health_report, parse_relationships

def test_health_formula_renormalizes_available_weights_and_keeps_missing_distinct():
    report=health_report({}, {}, {'items':[{'date':'2026-12-20T00:00:00Z'}]}, {'items':[]}, {'files':[{'path':'README.md'}], 'open_issues':None,'open_prs':None,'branch_count':None})
    # Commit sample (5), recent maintenance (100), contributors (0), docs (100),
    # tests/config/dependencies (0); unavailable issue/PR/branch weights excluded.
    expected=round((5*20+100*15+0*10+100*10)/75)
    assert report['score']==expected
    assert report['available_weight']==75
    assert report['metrics'][3]['score'] is None
    assert report['metrics'][3]['status']=='unavailable'
    assert report['metrics'][6]['score']==100

def test_python_and_javascript_internal_edges_and_circular_imports():
    files=[
      {'path':'pkg/a.py','content':'from pkg import b\n'},
      {'path':'pkg/b.py','content':'import pkg.a\n'},
      {'path':'web/main.ts','content':"import {x} from './util'; export * from './util';"},
      {'path':'web/util.ts','content':'export const x = 1;'},
    ]
    graph=parse_relationships(files)
    assert any(e['source']=='pkg/a.py' and e['target']=='pkg/b.py' for e in graph['edges'])
    assert any(e['source']=='pkg/b.py' and e['target']=='pkg/a.py' for e in graph['edges'])
    assert any(e['source']=='web/main.ts' and e['target']=='web/util.ts' for e in graph['edges'])

def test_unsupported_and_invalid_python_are_reported_not_crashing():
    graph=parse_relationships([{'path':'x.py','content':'def broken(:\n'}, {'path':'data.bin','content':'abc'}])
    assert graph['stats']['source_files']==1
    assert graph['stats']['unsupported_extensions']['bin']==1
    assert graph['stats']['unsupported_extensions']['python syntax parse failures']==1

def test_java_and_cpp_local_relationships():
    graph=parse_relationships([
      {'path':'src/a.cpp','content':'#include "b.hpp"\n'},
      {'path':'src/b.hpp','content':'#pragma once\n'},
      {'path':'src/A.java','content':'import src.B;\n'},
      {'path':'src/B.java','content':'class B {}'},
    ])
    assert any(e['type']=='include' and e['target']=='src/b.hpp' for e in graph['edges'])
    assert any(e['type']=='import' and e['target']=='src/B.java' for e in graph['edges'])
