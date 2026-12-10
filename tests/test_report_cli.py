import io
import json
import re
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np

from tab_rescue import analyze as an
from tab_rescue import cli, embed, report
from tab_rescue.cluster import cluster_items
from tab_rescue.discover import discover, classify_chromium
from . import fixtures as fx
from .fixtures import make_item


# The page opened as a file (no review server): what the template's state section defines.
FILE_MODE = ("const SERVER = null; let meta = {}; let rev = 0, undoCount = 0, saving = false, dirty = false, "
             "checkpointNext = false; function queueSave() {}\n")


def synthetic_html() -> tuple[str, dict]:
    items = [make_item(u, t) for t, u in fx.TOPIC_A + fx.TOPIC_B]
    items.append(make_item("https://evil.example/</script><script>alert(1)</script>", "</script><img src=https://evil.example/x.png>"))
    items.append(make_item("https://example.com/dup", "Dup"))
    items.append(make_item("https://example.com/dup", "Dup"))
    an.analyze(items)
    clusters, method = cluster_items(items)
    summary = an.summarize(items)
    payload = report.build_payload(items, clusters, summary, method, report.scan_id(items))
    return report.render_html(payload), payload


class HtmlTests(unittest.TestCase):
    def test_repeat_scan_skips_filed_choices_without_releasing_cleanup(self):
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        template = report.TEMPLATE.read_text()
        identity = template[template.index("  function cur(it)"):template.index("  const isNoise")]
        done = template[template.index("  function done("):template.index("  function stats(")]
        pending = template[template.index("  const asking"):template.index("  const PHRASE")]
        js = """
const assert=require("node:assert/strict");
let dec={};
const choice={r:"reference",t:"Tools",related_projects:["forge"]};
const items=[{i:"old",u:"https://example.com",s:{r:"drop",z:1},
 reconciliation:{status:"changed-context",source_fingerprint:"new-location"},
 ap:{r:"reference",choice,source_fingerprint:"old-location",
  decision:{route:"reference",target:"Tools",field:"",note:"My reason",related_projects:["forge"]}}}];
""" + identity + done + pending + """
const it=items[0];
assert.equal(cur(it),choice); // saved user choice, not stale noise/model suggestion
assert.equal(matchesFiledDecision(it),true);
assert.equal(done(it),true);
assert.deepEqual(pending([0]),[]);
assert.equal(isApplied(it),false); // source-context cleanup gate remains strict
assert.equal(canClose(it),false);
dec.old={ask:1}; // an old ask flag must not resurrect a filed item as a single question
assert.equal(asking(it),false);
dec.old={moved:1,acc:1,context:"old-location",r:"reference",t:"Tools",
 note:"My reason",related_projects:["forge"]};
assert.equal(isAccepted(it),false);
assert.equal(matchesFiledDecision(it),true);
assert.equal(changed(it),false); // don't claim the destination changed
assert.deepEqual(pending([0]),[]);
dec.old.note="A genuinely new note";
assert.equal(matchesFiledDecision(it),false);
assert.deepEqual(pending([0]),[0]);
assert.equal(dec.old.note,"A genuinely new note"); // preserve un-applied edits
dec.old={moved:1,r:"learn",f:"Music Theory",note:"Study this"};
assert.equal(cur(it).r,"learn");
assert.equal(matchesFiledDecision(it),false);
dec.old={base:{r:"reference",t:"Career"}};
assert.equal(cur(it).t,"Career"); // preserve captured un-applied choices as well
assert.equal(done(it),false);
dec.old={star_sort:"pending"};
assert.equal(matchesFiledDecision(it),false);
assert.deepEqual(pending([0]),[]); // separate pending GitHub workflow
assert.equal(canClose(it),false);
dec={};
it.ap.choice={r:"keep"};it.ap.r="keep";it.ap.decision={route:"keep",target:"",field:"",note:""};
assert.equal(cur(it).r,"keep");
assert.equal(done(it),true);
assert.equal(canClose(it),false); // never replace keep-open with fresh drop proposal
it.ap.review_required="Conflicting earlier learning choices";
assert.equal(matchesFiledDecision(it),false);
delete it.ap;
assert.equal(done(it),false); // a cached proposal alone is not filed history
"""
        result = subprocess.run([node, "-"], input=FILE_MODE + js, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_star_sort_handoff_preserves_choices_and_blocks_cleanup(self):
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        template = report.TEMPLATE.read_text()
        identity = template[template.index("  function cur(it)"):template.index("  const isNoise")]
        handoff = template[template.index("  function starSortPayload("):template.index("  function renderGithub(")]
        restore = template[template.index("  function restoreProgress("):template.index("  function progressDialog(")]
        export = template[template.index("  function exportDecisions("):template.index("  function dialog(")]
        pending = template[template.index("  function pending("):template.index("  const PHRASE")]
        js = """
const assert = require("node:assert/strict");
const DATA={scanId:"scan"}, STORE="test";
let dec={}, history=[], downloads=[], modal, renders=0;
const ctx={status:"new",source_fingerprint:"fp",sources:[{folder:"original"}]};
const items=[
 {i:"one",k:"b",n:"https://github.com/Owner/Repo",u:"https://github.com/Owner/Repo",s:{r:"reference",t:"Tools"}},
 {i:"two",k:"b",n:"https://github.com/owner/repo/issues/1",u:"https://github.com/owner/repo/issues/1#comment",s:{r:"reference",t:"Tools"}},
 {i:"three",k:"t",n:"https://github.com/Other/Project",u:"https://github.com/Other/Project",s:{r:"integrate",t:"forge"}},
 {i:"four",k:"b",u:"https://example.com",s:{r:"reference",t:"Tools"}},
].map(it=>({...it,reconciliation:ctx,t:it.i}));
const el=(tag,cls,text)=>({tag,cls,textContent:text});
const btn=(text,cls,click)=>({textContent:text,click});
const dialog=(title,nodes)=>{modal={title,nodes};};
const $=()=>({classList:{remove(){}}});
const remember=()=>history.push(JSON.stringify(dec));
const save=()=>true,render=()=>{renders++;},refreshChrome=()=>{};
const window={confirm:()=>true};
const skipped=new Set(), asking=()=>false;
const done=it=>isAccepted(it)||isApplied(it);
function downloadJson(value,filename){downloads.push(value);return filename;}
""" + identity + handoff + restore + pending + export + """
dec.one={acc:sig(items[0].s),note:"My reason",related_projects:["forge"]};
items[0].ap={r:"reference",decision:decisionValue(items[0])};
assert.equal(canClose(items[0]),false); // an applied decision alone is not evidence of arrival
items[0].cl=[1,"destination verified"];
assert.equal(canClose(items[0]),true);
const original=JSON.stringify(decisionValue(items[0]));
const accepted=dec.one.acc;
const packet=starSortPayload([0,1,1,2,3]);
assert.equal(packet.repositories.length,2);
assert.equal(packet.repositories[0].sources.length,2);
assert.equal(packet.repositories[0].sources[1].url,items[1].u);
assert.equal(packet.repositories[0].sources[0].decision.note,"My reason");
assert.deepEqual(packet.repositories[0].sources[0].decision.related_projects,["forge"]);
assert.equal(Object.hasOwn(packet,"decisions"),false);
for(const u of ["https://github.com/settings/profile","https://github.com/topics/python",
 "https://github.com.evil/a/b","https://evil@github.com/a/b","https://github.com/a","https://github.com/a/.git"]){
 assert.equal(githubRepository({u}),null,u);
}
assert.equal(githubRepository({u:"https://github.com/Owner/Repo.git/"}),"Owner/Repo");
let removed;
starSortDialog([0,1,2,3],ids=>{removed=ids;});
assert.equal(downloads.length,0); // confirmation is mandatory
assert.equal(dec.one.star_sort,undefined);
modal.nodes[2].click();
assert.equal(history.length,1);
assert.equal(downloads.length,1);
assert.deepEqual(removed,[0,1]); // project choice does not leave project review
assert.equal(dec.one.acc,accepted); // old approval retained, but not usable as Reference
assert.equal(JSON.stringify(decisionValue(items[0])),original);
assert.equal(isAccepted(items[0]),false);
assert.equal(isApplied(items[0]),false);
assert.equal(canClose(items[0]),false);
assert.deepEqual(pending([0,1,2,3]),[2,3]);
exportDecisions();
assert.equal(downloads.length,1); // queued references do not leak into apply export
dec.three={...dec.three,acc:sig(items[2].s)};
assert.equal(isAccepted(items[2]),true); // project work remains exportable
assert.equal(canClose(items[2]),false);
const snapshot=JSON.parse(JSON.stringify(dec));
restoreProgress({format:"tab-rescue-progress",version:1,scanId:"scan",state:snapshot,
 sources:{one:"fp",two:"fp",three:"fp"},skipped:[]});
assert.equal(starQueued(items[0]),true);
dec=JSON.parse(history[0]);
assert.equal(dec.one.star_sort,undefined);
assert.equal(isApplied(items[0]),true); // undo restores the exact former state
assert.equal(dec.one.note,"My reason");
dec=snapshot; history=[];
const pendingBefore=JSON.stringify(dec), downloadsBefore=downloads.length;
reexportStarSort(); // recovery works after reload has discarded undo history
assert.equal(downloads.length,downloadsBefore+1);
assert.equal(downloads.at(-1).repositories[0].sources[0].decision.note,"My reason");
assert.equal(downloads.at(-1).repositories[0].sources[1].url,items[1].u);
assert.equal(JSON.stringify(dec),pendingBefore);
assert.equal(history.length,0);
assert.match(modal.title,/not verified/);
returnStarSort([0]);
assert.equal(starQueued(items[0]),false);
assert.equal(starQueued(items[1]),true); // return only the chosen links
assert.equal(dec.one.note,"My reason");
assert.equal(history.length,1);
"""
        result = subprocess.run([node, "-"], input=FILE_MODE + js, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_learning_groups_and_activity_filters_preserve_approvals(self):
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        template = report.TEMPLATE.read_text()
        identity = template[template.index("  function cur(it)"):template.index("  const isNoise")]
        destinations = template[template.index("  function referenceTarget("):template.index("  const hay")]
        grouping = template[template.index("  function groups()"):template.index("  function done(")]
        main = template[template.index("  function renderMain("):template.index("  function renderStart(")]
        js = """
const assert=require("node:assert/strict");
const DATA={learningSubjects:{"Web Fundamentals":"Computer Science","Software Craft":"Computer Science"}};
const MODLABEL={}, projLabel={}, CTX={};
const SECTIONS=[["learn","Learning","Linked records"]];
const sectionOf=r=>r==="practice"?"learn":r;
const items=[
  {i:"one",s:{r:"learn",f:"Web Fundamentals",x:"Explain HTTP"}},
  {i:"two",s:{r:"practice",f:"Software Craft",x:"Implement HTTP"}},
  {i:"three",s:{r:"learn",f:"Music Theory",x:"Explain swing"}},
].map(it=>({...it,reconciliation:{status:"new",source_fingerprint:"source"}}));
let dec={one:{base:{...items[0].s}},two:{moved:1,acc:1,r:"practice",f:"Software Craft",note:"My drill"}};
const isNoise=()=>false;
""" + identity + destinations + grouping + """
dec.one.acc=sig(cur(items[0]));
const before=JSON.stringify(dec), values=items.map(it=>decisionValue(it));
assert.equal(groups().size,2);
const cs=groups().get("learn|Computer Science");
assert.deepEqual(cs.idx,[0,1]);
assert.equal(cs.r,"learn");
assert.equal(cs.f,"Computer Science");
assert.equal(isAccepted(items[0]),true);
assert.equal(isAccepted(items[1]),true);
assert.equal(isAccepted(items[2]),false);
class Node {
  constructor(tag,cls,text){this.tag=tag;this.className=cls;this.textContent=text;this.children=[];this.handlers={};this.style={};}
  appendChild(n){this.children.push(n);n.parent=this;return n;}
  setAttribute(k,v){this[k]=v;}
  addEventListener(k,v){this.handlers[k]=v;}
  remove(){if(this.parent)this.parent.children=this.parent.children.filter(n=>n!==this);}
}
const el=(...args)=>new Node(...args);
function btn(text,cls,fn){const n=el("button",cls,text);n.handlers.click=fn;return n;}
let view="learning",filterText="",rowsShown=[],noiseCat="",accepted;
const main=el("main"), nodes={main};
const $=id=>id==="list"?main.children.find(n=>n.id==="list"):nodes[id];
const hay=["http","implement http","swing"],CHUNK=200;
const makeRow=i=>el("row",null,String(i));
const acceptMany=idx=>{accepted=idx;},render=()=>{},renderStart=()=>{},renderClose=()=>{};
""" + main + """
renderMain({}, "start");
assert.deepEqual(rowsShown,[0,1,2]);
const filters=main.children.find(n=>n.className==="chips");
const [activity,subject]=filters.children;
subject.value="Computer Science";subject.handlers.change();
assert.deepEqual(rowsShown,[0,1]);
activity.value="practice";activity.handlers.change();
assert.deepEqual(rowsShown,[1]);
main.children.find(n=>n.id==="viewhead").children.at(-1).handlers.click();
assert.deepEqual(accepted,[1]); // bulk acceptance respects both filters
assert.equal(JSON.stringify(dec),before);
assert.deepEqual(items.map(it=>decisionValue(it)),values);
"""
        result = subprocess.run([node, "-"], input=FILE_MODE + js, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_reference_shelves_preserve_review_choices(self):
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        template = report.TEMPLATE.read_text()
        identity = template[template.index("  function cur(it)"):template.index("  const isNoise")]
        destinations = template[template.index("  function referenceTarget("):template.index("  const hay")]
        grouping = template[template.index("  function groups()"):template.index("  function done(")]
        js = """
const assert = require("node:assert/strict");
const DATA={referenceFolders:{"Design":"Design & Creativity","Books":"Books","Books / Wishlist":"Books / Wishlist"}};
const MODLABEL={}, projLabel={};
const items=["Assets","Inspiration","Tools"].map((t,i)=>({i:String(i),s:{r:"reference",t:"Design / "+t},
  reconciliation:{status:"new",source_fingerprint:"source"}}));
let dec={"0":{acc:1,moved:1,r:"reference",t:"Design / Assets",note:"Keep attribution",related_projects:["forge"]}};
const isNoise=()=>false;
""" + identity + destinations + grouping + """
dec["1"]={base:{...items[1].s},acc:sig(items[1].s)};
const before=JSON.stringify(dec);
const original=items.map(it=>JSON.stringify(decisionValue(it)));
const g=[...groups().values()];
assert.equal(g.length,1);
assert.equal(g[0].name,"Design & Creativity");
assert.equal(g[0].t,"Design & Creativity");
assert.deepEqual(g[0].idx,[0,1,2]);
assert.equal(isAccepted(items[0]),true);
assert.equal(isAccepted(items[1]),true);
assert.equal(isAccepted(items[2]),false);
assert.equal(JSON.stringify(dec),before);
assert.deepEqual(items.map(it=>JSON.stringify(decisionValue(it))),original);
assert.equal(referenceTarget("Books / Wishlist"),"Books / Wishlist");
assert.equal(referenceTarget("Books / Publishing"),"Books");
assert.equal(referenceTarget("Design & Creativity"),"Design & Creativity");
assert.equal(referenceTarget("Designing"),"Designing");
assert.equal(destKey({r:"integrate",t:"Design / Assets"}),"integrate|Design / Assets");
assert.equal(destName({r:"learn",f:"Music Theory"}),"Music Theory");
"""
        result = subprocess.run([node, "-"], input=FILE_MODE + js, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_guided_row_move_keeps_question_and_unticked_choices(self):
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        template = report.TEMPLATE.read_text()
        group = template[template.index("  function groupQuestion("):template.index("  function singleQuestion(")]
        move = template[template.index("  function moveMany("):template.index("  function bulkDestinationDialog(")]
        js = """
const assert = require("node:assert/strict");
let dec = {}, rendered = 0, remembered = 0, saved = 0, bulkActionId = 0, opened;
const items = Array.from({length:8}, (_,i) => ({i:String(i),t:"Link "+i,u:"https://example.org/"+i,k:"b",
  s:{r:"learn",f:"Systems Thinking"},reconciliation:{source_fingerprint:"source"}}));
class Node {
  constructor(tag, cls, text) {
    this.tag=tag; this.className=cls; this.textContent=text; this.children=[]; this.handlers={};
    this.style={setProperty(){}}; this.dataset={}; this.classList={add(){},toggle(){}};
  }
  appendChild(n) { this.children.push(n); n.parent=this; return n; }
  insertBefore(n,before) { this.children.splice(this.children.indexOf(before),0,n); n.parent=this; }
  prepend(n) { this.children.unshift(n); n.parent=this; }
  remove() { this.parent.children.splice(this.parent.children.indexOf(this),1); }
  setAttribute() {}
  addEventListener(event,fn) { this.handlers[event]=fn; }
}
const el=(...args)=>new Node(...args);
function btn(text,cls,fn) { const n=el("button",cls,text); n.handlers.click=fn; return n; }
const cur=it=>dec[it.i]?.moved ? dec[it.i] : it.s;
const githubRepository=it=>it.github ? "Owner/Repo" : null;
const starQueued=it=>dec[it.i]?.star_sort==="pending";
const relatedFor=it=>dec[it.i]?.related_projects||[];
const pending=idx=>idx.filter(i=>!dec[items[i].i]?.ask && (!dec[items[i].i]?.acc ||
 (items[i].reconciliation.status==="changed-context" && dec[items[i].i].context!==items[i].reconciliation.source_fingerprint)));
const secColor=()=>""; const sectionOf=r=>r;
const SECTIONS=[["learn","Knowledge quests"]];
const PHRASE={learn:(g,n)=>[`Read ${n} in ${g.f}?`,"Study these links."]};
const changed=()=>false, noteFor=it=>dec[it.i]?.note||"";
const itemSub=()=>el("div"), relevanceEditor=()=>el("div");
const destName=c=>c.f||c.t||c.r;
const bulkOptions=()=>[["Fields",[[{r:"learn",f:"Music Theory"},"Music Theory"]]]];
const remember=()=>remembered++, save=()=>saved++, render=()=>rendered++;
const refreshChrome=()=>{}, setNote=(it,text)=>{dec[it.i]={...dec[it.i],note:text};};
const $=()=>({scrollTop:0});
const acceptance=it=>({acc:1,context:it.reconciliation.source_fingerprint}), skipped=new Set();
const moveTo=(i,d)=>{dec[items[i].i]={...d,acc:1,moved:1};};
const bulkDestinationDialog=(idx,onMoved)=>{opened={idx,onMoved};};
""" + move + group + """
const box=el("div");
groupQuestion(box,{r:"learn",g:{f:"Systems Thinking"},idx:[0,1,2,3,4,5,6,7],key:"systems"},60);
const list=box.children.find(n=>n.className==="qlist");
const first=list.children[1], second=list.children[2], third=list.children[3];
const checkbox=third.children[0].children[0];
checkbox.checked=false; checkbox.handlers.change();
const editor=first.children.find(n=>n.className==="qedit");
editor.children[0].handlers.click();
assert.deepEqual(opened.idx,[0]); // per-row change never uses all selected checkboxes
moveMany(opened.idx,{r:"learn",f:"Music Theory"},false,opened.onMoved);
assert.equal(rendered,0); // do not re-sort and replace the current guided question
assert.equal(remembered,1);
assert.equal(saved,1);
assert.equal(dec["0"].f,"Music Theory");
assert.equal(Object.keys(dec).length,1); // seven other destinations/approvals untouched
assert.equal(list.children.includes(first),false);
assert.equal(list.children[1],second);
assert.equal(checkbox.checked,false); // original DOM and unticked choice survive
assert.equal(box.children.find(n=>n.tag==="h2").textContent,"Read 7 in Systems Thinking?");
const tools=box.children.find(n=>n.className==="selection-bar");
assert.equal(tools.children[0].textContent,"6 of 7 selected");
assert.match(box.children.find(n=>n.textContent?.startsWith("Moved and accepted")).textContent,/1 link to Music Theory/);
tools.children.at(-1).handlers.click();
assert.deepEqual(opened.idx,[1,3,4,5,6,7]); // subsequent bulk action excludes moved and unticked
// Finishing the current group, not a row edit, is allowed to advance.
const answer=box.children.find(n=>n.className==="answer");
answer.children[0].handlers.click();
assert.equal(rendered,1);
assert.equal(dec["2"].ask,1);
assert.equal(dec["2"].acc,undefined);
assert.equal(dec["0"].f,"Music Theory");
assert.equal(dec["1"].acc,1);
dec={}; rendered=0;
const lastBox=el("div");
groupQuestion(lastBox,{r:"learn",g:{f:"Systems Thinking"},idx:[0],key:"systems"},1);
lastBox.children.find(n=>n.className==="qlist").children[1].children.find(n=>n.className==="qedit").children[0].handlers.click();
moveMany(opened.idx,{r:"learn",f:"Music Theory"},false,opened.onMoved);
assert.equal(rendered,1); // no empty question after its final row is explicitly moved
dec={}; rendered=0; items[0].github=true;
let githubSent;
const starSortDialog=(idx,onSent)=>{githubSent={idx,onSent};};
const githubBox=el("div");
groupQuestion(githubBox,{r:"learn",g:{f:"Systems Thinking"},idx:[0,1],key:"systems"},1);
const githubTools=githubBox.children.find(n=>n.className==="selection-bar");
const githubButton=githubTools.children.find(n=>n.textContent==="Send GitHub to star-sort (1)");
githubButton.handlers.click();
assert.deepEqual(githubSent.idx,[0]); // selected non-GitHub links are never sent
assert.deepEqual(dec,{});
githubSent.onSent([0]);
assert.equal(rendered,0);
assert.equal(githubBox.children.find(n=>n.className==="qlist").children.length,2);
assert.match(githubBox.children.find(n=>n.textContent?.startsWith("Queued 1 GitHub")).textContent,/not verified/);
assert.equal(githubTools.children[0].textContent,"1 of 1 selected");
dec={}; rendered=0;
items[0].u="https://github.com/Owner/Repo";
const searchBox=el("div");
groupQuestion(searchBox,{r:"learn",g:{f:"Systems Thinking"},idx:[0,1,2],key:"systems"},1);
const searchTools=searchBox.children.find(n=>n.className==="selection-bar");
const search=searchTools.children.find(n=>n.tag==="input");
const searchRows=searchBox.children.find(n=>n.className==="qlist").children.slice(1);
const action=text=>searchTools.children.find(n=>n.textContent===text);
search.value="GITHUB.COM"; search.handlers.input();
assert.deepEqual(searchRows.map(n=>n.hidden),[false,true,true]);
assert.match(searchTools.children[0].textContent,/3 of 3 selected.*1 matches.*2 selected hidden/);
action("Select only matches").handlers.click();
assert.deepEqual(searchRows.map(n=>n.children[0].children[0].checked),[true,false,false]);
assert.deepEqual(dec,{}); // filtering/selection never accepts or edits a route
searchTools.children.find(n=>n.textContent==="Send GitHub to star-sort (1)").handlers.click();
assert.deepEqual(githubSent.idx,[0]);
search.value="Link 1";search.handlers.input(); // also matches titles
action("Tick shown").handlers.click();
assert.deepEqual(searchRows.map(n=>n.children[0].children[0].checked),[true,true,false]);
action("Untick shown").handlers.click();
assert.deepEqual(searchRows.map(n=>n.children[0].children[0].checked),[true,false,false]);
search.value="no matches";search.handlers.input();
action("Select only matches").handlers.click();
assert.deepEqual(searchRows.map(n=>n.children[0].children[0].checked),[false,false,false]);
assert.equal(searchTools.children.find(n=>n.textContent==="Send GitHub to star-sort (0)").disabled,true);
search.value="";search.handlers.input();
assert.deepEqual(searchRows.map(n=>n.hidden),[false,false,false]);
assert.deepEqual(searchRows.map(n=>n.children[0].children[0].checked),[false,false,false]);
assert.equal(rendered,0); // no navigation or loss of the current question
// Identical Reference bookmarks share a checkbox and edit, never distinct decisions.
dec={};rendered=0;
for(const i of [0,1,2]) items[i]={...items[i],github:false,n:"https://duplicate.example",
 u:"https://duplicate.example",t:"Duplicate",f:"Same folder",s:{r:"reference",t:"Tools"}};
dec["2"]={note:"A different purpose"};
PHRASE.reference=(g,n)=>[`Keep ${n} bookmarks?`,"Reference"];
const duplicates=el("div");
groupQuestion(duplicates,{r:"reference",g:{t:"Tools"},idx:[0,1,2,3],key:"tools"},1);
const duplicateList=duplicates.children.find(n=>n.className==="qlist");
assert.equal(duplicateList.children.length,4); // header + grouped pair + distinct note + Learning
const duplicateRow=duplicateList.children[1], duplicateCheck=duplicateRow.children[0].children[0];
assert.match(duplicateRow.children[1].children.find(n=>n.className==="badge mode").textContent,/2 identical copies/);
duplicateCheck.checked=false;duplicateCheck.handlers.change();
const duplicateTools=duplicates.children.find(n=>n.className==="selection-bar");
duplicateTools.children.find(n=>n.textContent?.startsWith("Move selected")).handlers.click();
assert.deepEqual(opened.idx,[2,3]); // one checkbox controls both duplicate sources
const duplicateEdit=duplicateRow.children.find(n=>n.className==="qedit");
duplicateEdit.children[1].value="Shared note";duplicateEdit.children[1].handlers.input();
assert.equal(dec["0"].note,"Shared note");assert.equal(dec["1"].note,"Shared note");
assert.equal(dec["2"].note,"A different purpose");
duplicateEdit.children[0].handlers.click();
assert.deepEqual(opened.idx,[0,1]);
moveMany(opened.idx,{r:"learn",f:"Music Theory"},false,opened.onMoved);
assert.equal(duplicateList.children.length,3); // remove the grouped row once, not the next row
assert.equal(dec["0"].f,"Music Theory");assert.equal(dec["1"].f,"Music Theory");
assert.equal(dec["2"].f,undefined);
assert.equal(rendered,0);
dec={};
const acceptCopies=el("div");
groupQuestion(acceptCopies,{r:"reference",g:{t:"Tools"},idx:[0,1],key:"tools"},1);
acceptCopies.children.find(n=>n.className==="answer").children[0].handlers.click();
assert.equal(dec["0"].acc,1);assert.equal(dec["1"].acc,1); // retain both source IDs for export
dec={};items[1].s={r:"reference",t:"Technology"};
const differentChoices=el("div");
groupQuestion(differentChoices,{r:"reference",g:{t:"Tools"},idx:[0,1],key:"tools"},1);
assert.equal(differentChoices.children.find(n=>n.className==="qlist").children.length,3);
// Pending recovery is available on the question even with no undo history.
dec={0:{star_sort:"pending",note:"Retain me"}};
let redownloads=0,returned;
const reexportStarSort=()=>{redownloads++;};
const returnStarSort=idx=>{returned=idx;};
const recoverBox=el("div");
groupQuestion(recoverBox,{r:"learn",g:{f:"Systems Thinking"},idx:[3],key:"systems"},1);
const recovery=recoverBox.children.find(n=>n.className==="star-recovery");
assert.equal(recovery.hidden,false);
recovery.children.find(n=>n.textContent==="Re-download pending GitHub intake").handlers.click();
assert.equal(redownloads,1);
recovery.children.find(n=>n.textContent==="Return pending GitHub links to review").handlers.click();
assert.deepEqual(returned,[0]);
assert.equal(dec["0"].note,"Retain me");
// Older manual moves need to be accepted again when the source context changes.
dec={}; rendered=0;
for(const i of [0,1]) {
 items[i].reconciliation.status="changed-context";
 dec[String(i)]={r:"reference",t:"Tools",moved:1,acc:1,context:"old-source",
  note:"My reason "+i,related_projects:["forge"]};
}
const reconfirm=el("div");
groupQuestion(reconfirm,{r:"reference",g:{t:"Tools"},idx:[0,1],key:"tools"},1);
const reconfirmRows=reconfirm.children.find(n=>n.className==="qlist").children;
const leaveOne=reconfirmRows[2].children[0].children[0];
leaveOne.checked=false;leaveOne.handlers.change();
const confirmButton=reconfirm.children.find(n=>n.className==="answer").children[0];
assert.equal(confirmButton.textContent,"Yes, bookmark 1"); // not "and move 2" again
confirmButton.handlers.click();
assert.equal(dec["0"].context,"source");
assert.equal(dec["0"].acc,1);
assert.equal(dec["0"].t,"Tools");
assert.equal(dec["0"].note,"My reason 0");
assert.deepEqual(dec["0"].related_projects,["forge"]);
assert.equal(dec["1"].acc,undefined);
assert.equal(dec["1"].ask,1);
assert.equal(dec["1"].context,"old-source"); // unticked choice isn't silently confirmed
assert.equal(dec["1"].note,"My reason 1");
assert.deepEqual(pending([0,1]),[]);
assert.equal(rendered,1);
"""
        result = subprocess.run([node, "-"], input=FILE_MODE + js, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_json_downloads_use_unique_dated_filenames(self):
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        template = report.TEMPLATE.read_text()
        download = template[template.index("  function downloadJson("):template.index("  function exportProgress()")]
        js = """
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const RealDate = Date;
Date = class extends RealDate { constructor() { super("2026-11-17T16:25:06.120Z"); } };
const links = [], blobs = [], revoked = [];
const URL = {
  createObjectURL(blob) { blobs.push(blob); return `blob:${blobs.length}`; },
  revokeObjectURL(url) { revoked.push(url); },
};
const document = {
  createElement() { return {click() { links.push({filename:this.download, url:this.href}); }, remove() {}}; },
  body:{appendChild() {}},
};
const setTimeout = (fn) => fn();
""" + download + """
async function check() {
  const filenames = new Set(), payload = {scanId:"scan", decisions:[{id:"one", note:"Keep my edits"}]};
  for (const kind of ["decisions", "feedback", "progress"]) {
    for (let i = 0; i < 2; i++) {
      const filename = downloadJson(payload, `tab-rescue-${kind}.json`);
      assert.match(filename, new RegExp(`^tab-rescue-${kind}-2026-11-17T16-25-06-120Z-[a-f0-9-]+\\\\.json$`));
      assert.equal(links.at(-1).filename, filename);
      assert.equal(filenames.has(filename), false); // unique even in the same millisecond
      filenames.add(filename);
      assert.deepEqual(JSON.parse(await blobs.at(-1).text()), payload);
      assert.equal(revoked.at(-1), links.at(-1).url);
    }
  }
}
check().catch((e) => { console.error(e); process.exitCode = 1; });
"""
        result = subprocess.run([node, "-"], input=FILE_MODE + js, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_progress_storage_quota_and_backup_recovery(self):
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        template = report.TEMPLATE.read_text()
        persistence = template[template.index("  function save()"):template.index("  function cur(it)")]
        current = template[template.index("  function cur(it)"):template.index("  function githubRepository(")]
        history = template[template.index("  const HIST ="):template.index("  const asking")]
        backup = template[template.index("  function exportProgress()"):template.index("  function feedbackDialog()")]
        js = """
const assert = require("node:assert/strict");
const STORE = "review-test", DATA = {scanId:"scan"};
const items = [{i:"one", s:{r:"reference", t:"Music"}, reconciliation:{source_fingerprint:"source"}},
  {i:"two", s:{r:"learn", f:"Music Theory"}, reconciliation:{source_fingerprint:"other"}}];
let dec = {one:{note:"Unaccepted note", related_projects:["forge"]}, two:{ask:1}};
const skipped = new Set(["question-one"]), store = new Map(), writes = [];
let deny = false, downloaded, modal, rendered = 0;
const localStorage = {
  getItem(key) { return store.get(key) || null; },
  removeItem(key) { if (deny) throw Error("Storage unavailable"); store.delete(key); },
  setItem(key, value) {
    writes.push(key);
    if (deny || [...store].filter(([k]) => k !== key).reduce((n, [,v]) => n + v.length, 0) + value.length > 2000)
      throw Error("QuotaExceededError");
    store.set(key, value);
  },
};
function dialog(title, nodes) { modal = {title, nodes}; }
function el(tag, cls, text) { return {tag, text}; }
function btn(text, cls, click) { return {text, click}; }
function downloadJson(value, filename) { downloaded = {value:structuredClone(value), filename}; }
function render() { rendered++; }
const $ = () => ({scrollTop:0});
const window = {confirm() { return true; }};
""" + current + persistence + history + backup + """
store.set(STORE + ":hist", "x".repeat(1900));
store.set("unrelated", "keep");
assert.equal(save(), true); // a quota failure reclaims only obsolete undo storage
assert.equal(store.has(STORE + ":hist"), false);
assert.equal(store.get("unrelated"), "keep");
assert.equal(JSON.parse(store.get(STORE)).one.note, "Unaccepted note");
const count = writes.length;
remember();
assert.equal(writes.length, count); // undo must never compete with current decisions
dec.one.note = "Latest edit";
back();
assert.equal(dec.one.note, "Unaccepted note");
assert.deepEqual([...skipped], ["question-one"]);
// The session retains 60 undos without persisting 60 copies of the decisions.
for (let i = 0; i < 65; i++) remember();
assert.equal(hist.length, 60);
assert.equal(store.has(STORE + ":hist"), false);
const persisted = store.get(STORE);
deny = true;
dec.one.note = "Unsaved note";
assert.equal(save(), false);
assert.equal(modal.title, "Progress could not be saved");
assert.equal(store.get(STORE), persisted);
modal.nodes[1].click(); // the failure dialog can rescue all in-memory state
assert.equal(downloaded.filename, "tab-rescue-progress.json");
const snapshot = downloaded.value;
assert.equal(Object.hasOwn(snapshot, "decisions"), false);
assert.equal(snapshot.state.one.note, "Unsaved note");
assert.deepEqual(snapshot.state.one.related_projects, ["forge"]);
assert.equal(snapshot.state.two.ask, 1);
assert.deepEqual(snapshot.skipped, ["question-one"]);
deny = false;
dec = {}; skipped.clear();
restoreProgress(snapshot);
assert.equal(dec.one.note, "Unsaved note");
assert.equal(JSON.parse(store.get(STORE)).two.ask, 1);
assert.deepEqual([...skipped], ["question-one"]);
const before = JSON.stringify(dec);
assert.throws(() => restoreProgress({...snapshot, scanId:"different"}), /this scan/);
assert.throws(() => restoreProgress({...snapshot, sources:{one:"changed", two:"other"}}), /source context/);
assert.throws(() => restoreProgress({...snapshot, state:{one:{related_projects:3}}}), /invalid edits/);
assert.equal(JSON.stringify(dec), before);
window.confirm = () => false;
restoreProgress({...snapshot, state:{}});
assert.equal(JSON.stringify(dec), before);
"""
        result = subprocess.run([node, "-"], input=FILE_MODE + js, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_project_picker_and_bulk_move(self):
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        template = report.TEMPLATE.read_text()
        identity = template[template.index("  function cur(it)"):template.index("  const isNoise")]
        persistence = template[template.index("  function save()"):template.index("  function cur(it)")]
        picker = template[template.index("  let projectPickerId"):template.index("  function groupQuestion")]
        options = template[template.index("  const isVideo"):template.index("  function openMove")]
        move = template[template.index("  function moveTo("):template.index("  function toggleAccept")]
        feedback = template[template.index("  function feedbackPayload"):template.index("  function downloadJson")]
        js = """
const assert = require("node:assert/strict");
let dec = {}, saves = 0, remembered = 0, rendered = 0, snapshots = [];
const CTX = {projects:[{id:"forge"}, {id:"swing-society-web", label:"Dance school"}, {id:"pr-goblin"}],
  fields:["Music Theory"], modules:{m3:"Marketing"}, areas:{dump:"https://youtube.com/playlist"}};
const DATA = {scanId:"scan"}, STORE = "review-test", MODLABEL = {m3:"M3 Marketing"};
const projLabel = {"swing-society-web":"Dance school"};
const localStorage = {setItem() { saves++; }};
const groups = () => new Map();
const isNoise = (it) => !!it.s?.z;
const items = ["one","two","three"].map((i) => ({i, n:"example.org/" + i, k:"b", u:"https://example.org/" + i,
  s:{r:"reference", t:"Dance / Promotion"},
  reconciliation:{status:"new", source_fingerprint:"source"}}));
function el(tag, cls, text) {
  return {tag, className:cls, textContent:text, children:[], handlers:{}, value:"",
    appendChild(child) { this.children.push(child); },
    setAttribute() {},
    focus() {},
    addEventListener(event, handler) { this.handlers[event] = handler; }};
}
let modal;
function btn(text, cls, handler) {
  const node = el("button", cls, text);
  node.handlers.click = handler; return node;
}
function dialog(title, nodes) { modal = {title, nodes}; }
const $ = () => ({classList:{remove() {}}});
function remember() { remembered++; snapshots.push(JSON.stringify(dec)); }
function render() { rendered++; }
function repaint() {}
function refreshChrome() {}
""" + persistence + identity + picker + options + move + feedback + """
let selected;
const box = projectPicker(["forge"], (value) => { selected = value; }, {exclude:"pr-goblin"});
const [search,list] = box.children;
assert.equal(list.children.length, 2);
const forge = list.children[0].children[0], swing = list.children[1].children[0];
assert.equal(forge.type, "checkbox");
assert.equal(forge.checked, true);
swing.checked = true; swing.handlers.change();
assert.deepEqual(selected, ["forge","swing-society-web"]);
search.value = "dance school"; search.handlers.input();
assert.equal(list.children[0].hidden, true);
assert.equal(list.children[1].hidden, false);
assert.equal(forge.checked, true); // filtering does not discard selection
search.value = "no such project"; search.handlers.input();
assert.equal(box.children[2].hidden, false);
search.value = ""; search.handlers.input();
assert.equal(box.children[2].hidden, true);
const radio = projectPicker([], (value) => { selected = value; }, {multiple:false});
const first = radio.children[1].children[0].children[0];
const second = radio.children[1].children[1].children[0];
first.checked = true; first.handlers.change();
second.checked = true; second.handlers.change();
assert.equal(first.checked, false);
assert.equal(selected.length, 1);
assert.equal(first.name, second.name);
dec.one = {note:"Promote local events", related_projects:["forge","swing-society-web"]};
moveMany([0,2], {r:"integrate", t:"swing-society-web"});
assert.equal(remembered, 1);
assert.equal(rendered, 1);
assert.equal(dec.one.t, "swing-society-web");
assert.equal(dec.three.t, "swing-society-web");
assert.equal(dec.two, undefined); // unticked item remains untouched
assert.equal(dec.one.note, "Promote local events");
assert.deepEqual(decisionValue(items[0]).related_projects, ["forge"]);
assert.equal(isAccepted(items[0]), true);
assert.equal(isAccepted(items[2]), true);
assert.equal(dec.one.context, "source");
const before = JSON.stringify(dec);
assert.throws(() => moveMany([1], {r:"integrate", t:"unknown"}), /available bulk destination/);
moveMany([], {r:"integrate", t:"forge"});
assert.equal(JSON.stringify(dec), before);
assert.equal(remembered, 1);
items[0].s = {r:"video", t:"dump", x:"Old video step"};
moveMany([0,2], {r:"drop"});
assert.equal(remembered, 2); // one undo record for the entire batch
assert.equal(cur(items[0]).r, "drop");
assert.equal(cur(items[2]).r, "drop");
assert.equal(dec.two, undefined);
assert.equal(isAccepted(items[0]), true);
assert.equal(isAccepted(items[2]), true);
assert.equal(dec.one.note, "Promote local events");
assert.equal(decisionValue(items[0]).target, "");
assert.equal(decisionValue(items[0]).next_step, "");
assert.equal(dec.one.context, "source");
dec = JSON.parse(snapshots.pop());
assert.equal(JSON.stringify(dec), before); // batch undo restores both moves and notes
moveMany([], {r:"drop"});
assert.equal(remembered, 2);
moveMany([0,2], {r:"learn", f:"Music Theory"});
assert.equal(decisionValue(items[0]).mode, "depth");
assert.equal(decisionValue(items[0]).field, "Music Theory");
assert.equal(dec.one.action, dec.three.action);
assert.throws(() => moveMany([1], {r:"learn", f:"Unknown"}));
assert.throws(() => moveMany([1], {r:"venture-os", t:"m99"}));
moveMany([0,2], {r:"venture-os", t:"m3"});
assert.equal(decisionValue(items[0]).route, "venture-os");
assert.equal(decisionValue(items[0]).target, "m3");
assert.equal(decisionValue(items[0]).field, "");
assert.equal(decisionValue(items[0]).mode, "");
// Feedback records corrections without changing or approving decisions.
const feedbackBefore = JSON.stringify(dec), snapshotCount = remembered;
let packet = feedbackPayload("General marketing belongs in M3");
assert.equal(JSON.stringify(dec), feedbackBefore);
assert.equal(remembered, snapshotCount);
assert.equal(Object.hasOwn(packet, "decisions"), false);
assert.deepEqual(packet.protected, ["one","three"]);
assert.deepEqual(packet.candidates.map((it) => it.id), ["two"]);
// The searchable dialog changes nothing until its explicit move confirmation.
dec = {};
const untouched = JSON.stringify(dec);
bulkDestinationDialog([0,1]);
assert.equal(JSON.stringify(dec), untouched);
const destinationPicker = modal.nodes[1], confirm = modal.nodes[2];
assert.equal(confirm.disabled, true);
const destinationSearch = destinationPicker.children[0];
destinationSearch.value = "music theory"; destinationSearch.handlers.input();
const visible = destinationPicker.children[1].children
  .flatMap((section) => section.children.slice(1)).filter((row) => !row.hidden);
assert.equal(visible.length, 2); // read and practise
visible[0].handlers.click();
assert.equal(confirm.disabled, false);
assert.equal(JSON.stringify(dec), untouched);
confirm.handlers.click();
assert.equal(decisionValue(items[0]).field, "Music Theory");
assert.equal(decisionValue(items[1]).field, "Music Theory");
assert.equal(dec.three, undefined);
bulkDestinationDialog([2]);
const moduleSearch = modal.nodes[1].children[0];
moduleSearch.value = "m3"; moduleSearch.handlers.input();
const moduleRows = modal.nodes[1].children[1].children
  .flatMap((section) => section.children.slice(1)).filter((row) => !row.hidden);
assert.equal(moduleRows.length, 1);
moduleRows[0].handlers.click(); modal.nodes[2].handlers.click();
assert.equal(decisionValue(items[2]).target, "m3");
moveMany([2], {r:"learn", f:"New Study"}, true);
assert.equal(decisionValue(items[2]).mode, "breadth");
assert.throws(() => moveMany([2], {r:"integrate", t:"new-project"}, true));
assert.equal(packet.examples[0].action, packet.examples[1].action);
// A row edited after a feedback export keeps its proposal when the cache is rebuilt.
dec = {two:{note:"Keep my wording"}};
save();
const original = items[1].s;
items[1].s = {r:"learn", f:"Music Theory", m:"depth"};
assert.deepEqual(cur(items[1]), original);
assert.equal(isAccepted(items[1]), false);
dec.two.acc = sig(cur(items[1]));
assert.equal(isAccepted(items[1]), true);
assert.equal(decisionValue(items[1]).route, "reference");
// Protect every form of interaction, plus previous apply state and other copies.
dec = {one:{note:"note only"}, two:{related_projects:[]}, three:{ask:1}};
assert.equal(feedbackPayload("").candidates.length, 0);
dec = {};
items[0].ap = {r:"reference"};
items[1].sourceWarnings = ["partial source"];
items[2].s = {r:"drop", z:1};
assert.equal(feedbackPayload("").candidates.length, 0);
delete items[0].ap; delete items[1].sourceWarnings;
items[2].s = original;
items[2].n = items[0].n;
dec = {one:{note:"protect all copies of this URL key"}};
packet = feedbackPayload("");
assert.deepEqual(packet.candidates.map((it) => it.id), ["two"]);
const copyRelevance = relevanceEditor(items[0], [items[0],items[1]]);
const forgeChoice = copyRelevance.children[1].children[1].children
  .find(n=>n.children[1].textContent==="forge").children[0];
forgeChoice.checked=true;forgeChoice.handlers.change();
assert.deepEqual(dec.one.related_projects,["forge"]);
assert.deepEqual(dec.two.related_projects,["forge"]);
assert.equal(dec.one.note,"protect all copies of this URL key");
assert.equal(dec.three,undefined);
"""
        result = subprocess.run([node, "-"], input=FILE_MODE + js, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_review_decision_identity_and_closure_behavior(self):
        import shutil, subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        template = report.TEMPLATE.read_text()
        logic = template[template.index("  function cur(it)"):template.index("  const isNoise")]
        js = """
const assert = require("node:assert/strict");
let dec = {};
""" + logic + """
const it = {i:"one", u:"https://example.org", s:{r:"learn", f:"Psychology", m:"depth"},
  reconciliation:{status:"previously-handled", source_fingerprint:"current"},
  ap:{r:"learn", source_fingerprint:"current", decision:{route:"learn", target:"", field:"Psychology", note:""}}};
assert.equal(isApplied(it), true);
it.s.f = "Systems Thinking";
assert.equal(isApplied(it), false);
it.s.f = "Psychology";
dec.one = {note:"New note"};
assert.equal(isApplied(it), false);
dec.one = {related_projects:["webapp"]};
assert.equal(isApplied(it), false);
dec = {};
assert.equal(canClose(it), false); // not verified yet
it.cl = [1, "destination verified"];
assert.equal(canClose(it), true);
it.sourceWarnings = ["partial source"];
assert.equal(canClose(it), false);
it.sourceWarnings = [];
it.pin = 1;
assert.equal(canClose(it), false);
delete it.pin;
it.s.r = "keep"; it.ap.r = "keep"; it.ap.decision.route = "keep";
assert.equal(canClose(it), false);
it.reconciliation.status = "changed-context";
it.ap.source_fingerprint = "old";
assert.equal(isApplied(it), false);
dec.one = {acc:sig(it.s), context:"old"};
assert.equal(isAccepted(it), false);
dec.one = acceptance(it);
assert.equal(isAccepted(it), true);
"""
        result = subprocess.run([node, "-"], input=FILE_MODE + js, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_remote_resource_loads(self):
        full, payload = synthetic_html()
        # check the page code itself; user data lives (escaped) in the JSON literal
        html = full.replace(report.safe_json_for_html(payload), "null")
        self.assertNotRegex(html, r'(?i)\b(src|href|action|poster|data|srcset)\s*=\s*["\']?\s*(https?:)?//')
        self.assertNotRegex(html, r"(?i)\burl\(\s*[\"']?(https?:)?//")
        self.assertNotRegex(html, r"(?i)@import")
        self.assertNotRegex(html, r"(?i)<(link|iframe|embed|object|img|video|audio|source)\b")
        self.assertNotRegex(html, r"(?i)\b(XMLHttpRequest|WebSocket|sendBeacon|importScripts)\b")
        # one fetch, inside api(), only used with same-origin /api/ paths (the local review server)
        self.assertEqual(len(re.findall(r"\bfetch\(", html)), 1)
        self.assertEqual(re.findall(r"\bapi\(\s*\"[A-Z]+\",\s*(\S+?)[,)]", html),
                         [p for p in re.findall(r"\bapi\(\s*\"[A-Z]+\",\s*(\S+?)[,)]", html) if p.startswith('"/api/')])
        self.assertIn("connect-src 'self'", html)
        # ... and no markup tag anywhere (data included) loads a remote src/href
        self.assertNotRegex(full, r'(?i)<[^>]*\b(src|href)\s*=\s*["\']?https?:')
        self.assertIn("default-src 'none'", html)
        # the only script is inline
        self.assertEqual(len(re.findall(r"(?i)<script\b", html)), 1)
        self.assertNotRegex(html, r'(?i)<script[^>]*\bsrc=')

    def test_payload_cannot_break_out_of_script(self):
        html, payload = synthetic_html()
        self.assertEqual(len(re.findall(r"(?i)</script", html)), 1)        # only the real closing tag
        self.assertNotIn("<img src=https://evil.example", html)
        m = re.search(r"const DATA = (.*?);\n\(function", html, re.S)
        data = json.loads(m.group(1))
        self.assertEqual(data["items"][12]["u"], payload["items"][12]["u"])  # round-trips exactly
        self.assertIn("</script>", data["items"][12]["u"])

    def test_payload_shape(self):
        _, payload = synthetic_html()
        self.assertEqual(len(payload["items"]), 15)
        self.assertEqual(sum(c["size"] for c in payload["clusters"]), 15)
        self.assertTrue(all("i" in it and "c" in it and "r" in it for it in payload["items"]))
        self.assertEqual(payload["summary"]["tab_duplicate_extras"], 1)

    def test_js_syntax(self):
        import shutil, subprocess, glob
        node = shutil.which("node") or next(iter(sorted(glob.glob(str(Path.home() / ".local/share/fnm/node-versions/*/installation/bin/node")))), None)
        if not node:
            self.skipTest("node not available")
        html, _ = synthetic_html()
        js = re.search(r"<script>(.*?)</script>", html, re.S).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "page.js"
            p.write_text(js, encoding="utf-8")
            r = subprocess.run([node, "--check", str(p)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)


class DiscoverTests(unittest.TestCase):
    def test_discover_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".config/mozilla/firefox/abc.default").mkdir(parents=True)
            (home / ".config/mozilla/firefox/abc.default/places.sqlite").write_bytes(b"")
            (home / ".config/mozilla/firefox/Crash Reports").mkdir()
            (home / ".config/chromium/Default").mkdir(parents=True)
            (home / ".config/chromium/Default/Bookmarks").write_text("{}")
            (home / ".config/chromium/Profile 1/Sessions").mkdir(parents=True)
            (home / ".config/chromium/Cache").mkdir()
            (home / ".config/BraveSoftware/Brave-Browser/Default/Sessions").mkdir(parents=True)
            (home / ".var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser/Default/Bookmarks").parent.mkdir(parents=True)
            (home / ".var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser/Default/Bookmarks").write_text("{}")
            ff, ch = discover(home)
        self.assertEqual([p.name for p in ff], ["abc.default"])
        self.assertEqual(sorted((b, p.name) for b, p in ch),
                         [("brave", "Default"), ("brave", "Default"), ("chromium", "Default"), ("chromium", "Profile 1")])

    def test_classify(self):
        self.assertEqual(classify_chromium(Path("/h/.config/google-chrome/Default")), "chrome")
        self.assertEqual(classify_chromium(Path("/h/.config/chromium/Default")), "chromium")


class EndToEndTests(unittest.TestCase):
    def test_assistant_handoff_cli_never_selects_a_backend_or_applies(self):
        from .test_route import ctx, inventory
        from tab_rescue import route as rt
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "out"
            out.mkdir()
            c, cfg = ctx(root), dict(rt.DEFAULTS)
            inv = {"scan_id": "scan", "items": inventory(), "clusters": [], "summary": {},
                   "sources": [], "cluster_method": "tfidf"}
            rt.write_json(out / "inventory.json", inv)
            with patch.object(cli, "_context", return_value=(cfg, None, c)), patch.object(rt, "backend") as backend:
                args = cli.build_parser().parse_args(["route-export", "--out", str(out), "--limit", "1"])
                self.assertEqual(cli.run_handoff(args, out=io.StringIO()), 0)
                packet = rt.read_json(next((out / "agent-routing").glob("*.request.json")))
                response = {"request_id": packet["request_id"], "routes": [
                    {"i": 0, **rt.clean({"route": "reference", "target": "Tools", "why": "Reusable reference"}, c)}]}
                response_path = out / "response.json"
                rt.write_json(response_path, response)
                args = cli.build_parser().parse_args(["route-import", str(response_path), "--out", str(out),
                                                      "--model-label", "gpt-6.1-sol"])
                self.assertEqual(cli.run_handoff(args, out=io.StringIO()), 0)
                backend.assert_not_called()
                response["routes"][0]["route"] = "invalid"
                rt.write_json(response_path, response)
                with patch("sys.stderr", new=io.StringIO()):
                    self.assertEqual(cli.run_handoff(args, out=io.StringIO()), 2)
            self.assertTrue((out / "review.html").exists())
            self.assertFalse((out / "applied.json").exists())
            self.assertFalse((root / "webapp/TAB-INBOX.md").exists())

    def test_rescan_archives_previous_inventory_routes_and_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            items = [make_item("https://example.org/original", "Original")]
            an.analyze(items)
            report.write_outputs(out, items, [], {}, "tfidf", [])
            routes, applied = '{"saved": {}}', '{"accepted": {}}'
            (out / "routes.json").write_text(routes)
            (out / "applied.json").write_text(applied)
            before = (out / "inventory.json").read_bytes()
            original_html = (out / "review.html").read_bytes()
            items.append(make_item("https://example.org/new", "New"))
            an.analyze(items)
            report.write_outputs(out, items, [], {}, "tfidf", [])
            archives = list((out / "history").iterdir())
            self.assertEqual(len(archives), 1)
            self.assertEqual((archives[0] / "inventory.json").read_bytes(), before)
            self.assertEqual((archives[0] / "review.html").read_bytes(), original_html)
            self.assertEqual((archives[0] / "routes.json").read_text(), routes)
            self.assertEqual((out / "applied.json").read_text(), applied)
            rec = json.loads((out / "reconciliation.json").read_text())
            self.assertEqual(rec["summary"]["new"], 1)
            self.assertEqual(rec["summary"]["seen-untriaged"], 1)

    def test_collect_exposes_unreadable_sources_instead_of_silent_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "Default"
            profile.mkdir()
            (profile / "Bookmarks").write_text("{broken")
            with patch("sys.stderr", new=io.StringIO()) as stderr:
                items, sources = cli.collect([], [("chromium", profile)])
            self.assertEqual(items, [])
            self.assertEqual(sources[0]["read_status"], "needs-review")
            self.assertTrue(sources[0]["warnings"])
            self.assertIn("Cannot read Chromium bookmarks", stderr.getvalue())

    def test_apply_rejects_decisions_from_another_scan_before_context_or_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "inventory.json").write_text(json.dumps({"scan_id": "current"}))
            decisions = out / "decisions.json"
            decisions.write_text(json.dumps({"scanId": "old", "decisions": []}))
            args = cli.build_parser().parse_args(["apply", str(decisions), "--out", str(out)])
            with patch("sys.stderr", new=io.StringIO()), patch.object(cli, "_context") as context:
                self.assertEqual(cli.run_apply(args), 2)
            context.assert_not_called()
            self.assertFalse((out / "applied.json").exists())

    def test_apply_needs_the_exact_decisions_file(self):
        # No guessing the newest download: the run retrospective's wrong-file risk.
        with self.assertRaises(SystemExit):
            cli.build_parser().parse_args(["apply"])
        self.assertEqual(cli.build_parser().parse_args(["apply", "x.json"]).decisions, "x.json")

    def test_feedback_cannot_be_applied_as_an_empty_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "inventory.json").write_text(json.dumps({"scan_id": "current"}))
            feedback = out / "tab-rescue-feedback.json"
            feedback.write_text(json.dumps({"format": "tab-rescue-feedback", "scanId": "current", "examples": []}))
            args = cli.build_parser().parse_args(["apply", str(feedback), "--out", str(out)])
            with patch("sys.stderr", new=io.StringIO()) as stderr, patch.object(cli, "_context") as context:
                self.assertEqual(cli.run_apply(args), 2)
            self.assertIn("feedback cannot be applied", stderr.getvalue())
            context.assert_not_called()
            self.assertFalse((out / "applied.json").exists())

    def test_scan_identity_changes_with_title_folder_and_pinned_state(self):
        items = [make_item("https://example.org/a", "Original")]
        an.analyze(items)
        sid = report.scan_id(items)
        items[0].title = "New purpose"
        self.assertNotEqual(report.scan_id(items), sid)
        sid = report.scan_id(items)
        items[0].folder = "webapp"
        self.assertNotEqual(report.scan_id(items), sid)
        sid = report.scan_id(items)
        items[0].pinned = True
        self.assertNotEqual(report.scan_id(items), sid)

    def test_apply_rejects_changed_duplicate_context_with_same_scan_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            item = make_item("https://example.org/a", "A")
            an.analyze([item])
            it = item.to_dict()
            (out / "inventory.json").write_text(json.dumps({"scan_id": "current", "items": [it]}))
            d = {"id": it["id"], "norm": it["norm_url"], "kind": it["kind"], "url": it["url"],
                 "source_fingerprint": "outdated"}
            decisions = out / "decisions.json"
            decisions.write_text(json.dumps({"scanId": "current", "decisions": [d]}))
            args = cli.build_parser().parse_args(["apply", str(decisions), "--out", str(out)])
            with patch("sys.stderr", new=io.StringIO()), patch.object(cli, "_context") as context:
                self.assertEqual(cli.run_apply(args), 2)
            context.assert_not_called()
            self.assertFalse((out / "applied.json").exists())

    def test_scan_cli_writes_outputs_and_never_touches_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            ff = tmp / "ff" / "x.default"
            (ff / "sessionstore-backups").mkdir(parents=True)
            (ff / "sessionstore-backups" / "recovery.jsonlz4").write_bytes(fx.mozlz4_bytes(fx.firefox_session(1_800_000_000_000)))
            fx.build_places(ff / "places.sqlite")
            ch = tmp / "chromium" / "Default"
            (ch / "Sessions").mkdir(parents=True)
            (ch / "Sessions" / "Session_1").write_bytes(fx.snss_session())
            (ch / "Bookmarks").write_text(json.dumps(fx.chromium_bookmarks()))
            snapshot = {p: p.read_bytes() for p in tmp.rglob("*") if p.is_file()}
            out = tmp / "out"
            buf = io.StringIO()
            args = cli.build_parser().parse_args(["scan", "--firefox", str(ff), "--chromium", str(ch), "--no-embed", "--out", str(out)])
            self.assertEqual(cli.run_scan(args, out=buf), 0)
            after = {p: p.read_bytes() for p in tmp.rglob("*") if p.is_file() and out not in p.parents}
            self.assertEqual(snapshot, after)                      # sources byte-identical, nothing added
            self.assertEqual(sorted(p.name for p in ch.parent.iterdir()), ["Default"])
            inv = json.loads((out / "inventory.json").read_text())
            self.assertEqual(inv["summary"]["tabs"], 4 + 3)
            self.assertEqual(inv["summary"]["bookmarks"], 2 + 4)
            self.assertTrue((out / "review.html").stat().st_size > 1000)
            text = buf.getvalue()
            self.assertIn("duplicates:", text)
            self.assertIn("clusters:", text)
            self.assertNotIn("example", text)                      # summary prints counts, never URLs/titles

    def test_no_profiles_is_an_error(self):
        args = cli.build_parser().parse_args(["scan", "--out", "unused"])
        self.assertEqual(cli.run_scan(args), 2)


class _FakeOllama(BaseHTTPRequestHandler):
    calls = 0
    def log_message(self, *a):
        pass
    def do_GET(self):
        body = json.dumps({"models": [{"name": "nomic-embed-text:latest"}]}).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        n = int(self.headers["Content-Length"])
        req = json.loads(self.rfile.read(n))
        type(self).calls += 1
        assert req["model"] == "nomic-embed-text"
        assert all(s.startswith("clustering: ") for s in req["input"])
        vecs = [[float(len(s) % 7), float(len(s) % 3), 1.0] for s in req["input"]]
        body = json.dumps({"embeddings": vecs}).encode()
        self.send_response(200); self.end_headers(); self.wfile.write(body)


class EmbedTests(unittest.TestCase):
    def test_cache_and_prefix(self):
        srv = HTTPServer(("127.0.0.1", 0), _FakeOllama)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        try:
            self.assertTrue(embed.model_available(base))
            with tempfile.TemporaryDirectory() as tmp:
                cache = Path(tmp) / "embed-cache.json"
                texts = ["alpha", "beta beta", "alpha", "gamma gamma gamma"]
                _FakeOllama.calls = 0
                m1 = embed.embed_texts(texts, cache, base, batch=2)
                first_calls = _FakeOllama.calls
                self.assertEqual(m1.shape, (4, 3))
                self.assertTrue(np.allclose(np.linalg.norm(m1, axis=1), 1, atol=1e-3))
                self.assertTrue(np.allclose(m1[0], m1[2]))
                m2 = embed.embed_texts(texts, cache, base, batch=2)
                self.assertEqual(_FakeOllama.calls, first_calls)    # second run is served from the cache
                self.assertTrue(np.allclose(m1, m2, atol=1e-3))
                data = json.loads(cache.read_text())
                self.assertEqual(len(data["vectors"]), 3)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_refuses_remote_endpoint(self):
        with self.assertRaises(ValueError):
            embed.model_available("http://example.com:11434")
        with self.assertRaises(ValueError):
            embed.embed_texts(["x"], None, "https://api.example.com")


if __name__ == "__main__":
    unittest.main()
