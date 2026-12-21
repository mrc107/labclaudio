#!/usr/bin/env python3
"""Tiny local service for the record tracker's "Etichette" button.

    "$VENV"/bin/python labels_server.py          # VENV = venvs.base()/arrivals; listens on http://127.0.0.1:8766 (this Mac only)

The Arrivi page (Apps Script, in your browser) POSTs the Discogs release IDs it just added; this runs the same
`arrivals.py run --ids ...` you would run by hand, with the label size chosen in [labels] format (89x36 by default) and without the slow
..., then makes the BPM label PDF too (render_bpm.py, same order), opens both in Preview and tells the page.

    GET  /ping                  -> {"ok": true}           (the page uses it to show "servizio acceso")
    POST /labels  {"ids": ["123", ...], "dry_run": false} -> {"ok", "out", "pdf"}
    GET  /pdf, /pdf-bpm         -> today's info / BPM labels PDF
    GET  /missing?ids=1,2       -> {"missing": [tracks with no BPM], "unknown": [...]}  (arrivals.py gaps, read-only)
    POST /bpm/analyze           body = WAV clip from the page -> {"bpm", "confidence", "alternatives"}  (~/coding/bpm-listen)
    POST /bpm/save {id,pos,bpm,source?} -> bpm_overrides.csv, the records file and the Discogs BPM field, source "tap", "mic", "manual" or "checked" (confirmed or corrected after a warning)
                                  (arrivals.py set-bpm: backups, atomic; a more precise BPM already on record is kept)
    GET  /, /collection, /make  -> the app (ui/app.html, one page: New arrivals, Collection, Make labels); /make?ids=..&src=.. still works
    GET  /classic, /classic/collection, /classic/make -> the previous plain pages (kept as a fallback)
    GET  /collection            -> (classic) standalone page: the whole collection, newest additions first, tick boxes -> /make
    GET  /bpm/tracks?ids=a,b    -> {"tracks": [...]}  BPM editor list (current BPM + source per track)
    GET  /bpm/check?bpm=124&styles=Dub,Techno -> {"ok", "kind"?, "guides", "style", "suggestion"?}  is a tapped / typed BPM plausible for its styles?
    GET  /bpm/guide             -> {"styles": [{"style", "guides", "tracks"}]}  the learned tempo guide, most tracks first
                                   ?styles=a,b -> {"style", "guides", "per_style": [{"style", "guides"}]} for one track
    GET  /collection/outside?ids=a,b -> {"outside": [...]}  releases not in the Discogs collection (cache, else Discogs)
    POST /collection/add {ids}  -> {"job"}: add them to the collection (never a 2nd copy) + write their BPMs; poll /bpm/push?job=
    GET  /api/collection/all[?refresh=1] -> the whole collection from a local cache (for search), or {"state": "building", "done", "pages"}
    GET  /api/collection?page=N -> {"items": [...], "page", "pages", "total"}  (100 per page; BPM state from the records file)
    POST /rpm/save {id,sides:{"A":"45","B":"33"}} -> writes rpm_sides.csv (which side of a "33/45" release is which speed; backup, atomic)
    The /make page checks /missing first and offers to record and compute the missing BPMs before generating labels.

Safety: bound to 127.0.0.1 only, and only requests whose Origin is an Apps Script page (<name>-script.googleusercontent.com
or script.google.com) are answered. `run` itself already backs up and writes atomically (see README).
"""
import csv
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import arrivals as A                          # noqa: E402  ROOT, SHEET, BATCHES
import tempo_profile as TP                    # noqa: E402  learned tempo guide per style
import label_store as LS                      # noqa: E402  stored labels (labels_store/<format>/<id>.pdf)
import rpm_sides as RS                        # noqa: E402  side speeds of "33/45" releases (wide89/release)
import labclaudio_config as C                 # noqa: E402
import venvs                                  # noqa: E402  Python environments outside the repo
PORT = C.get("service", "port")
BPM_LISTEN = C.path("paths", "bpm_listen")    # folder with bpm_listen.py and its own .venv: librosa stays out of this one
MAX_CLIP = 12 * 1024 * 1024                          # a 25 s mono 16-bit clip is about 2.5 MB
FORMAT = C.label_format()
GENERATOR = FORMAT["generator"]
VERSION = (A.ROOT / "VERSION").read_text().strip() if (A.ROOT / "VERSION").exists() else "dev"
API_VERSION = 1                                        # bump only for a breaking change to the routes in docs/integration.md
CAPABILITIES = ["labels", "missing-bpm", "bpm-record", "rpm-sides", "collection", "bpm-discogs"]
EXTRA_ORIGINS = set(C.get("integration", "allowed_origins"))
LOCK = threading.Lock()                       # one batch at a time
SCRIPT_HOSTS = {h.lower() for h in C.get("integration", "script_hosts")}
# Apps Script pages run on script.google.com or in a sandbox "<name>-script.googleusercontent.com" (any other
# googleusercontent host, e.g. image hosting, is refused). The sandbox name is not derivable from the deployment id, so
# Opt-in only: with script_hosts empty (the default) every Apps Script origin is refused, because anyone can host a page there.
# Pin the one host you use in labclaudio.toml [integration] script_hosts; "*" allows any Apps Script page for reads (not for /collection/add).
OK_ORIGIN = re.compile(r"^(https://script\.google\.com|https://[a-z0-9-]+-script\.googleusercontent\.com|http://(127\.0\.0\.1|localhost):%d)$" % PORT)
SITE_ORIGINS = set(C.get("integration", "site_origins"))     # hub sites (labclaudio.toml): may only read GET /ping (version display)

MAKE_PAGE = r"""<!doctype html><meta charset=utf-8><title>Labels</title>
<style>body{font:15px -apple-system,system-ui,sans-serif;margin:32px;max-width:720px;color:#222}
button{font:inherit;padding:8px 16px;cursor:pointer;margin:4px 6px 4px 0}pre{background:#f4f4f4;padding:12px;white-space:pre-wrap}
.card{border:1px solid #ccc;border-radius:8px;padding:16px;margin:12px 0}.big{font-size:22px;font-weight:600}
#meter{height:8px;background:#eee;border-radius:4px;overflow:hidden;margin:8px 0}#bar{height:100%;width:0;background:#2a7}
.muted{color:#777}.rel{margin:10px 0;padding-top:8px;border-top:1px solid #eee}.rel select{margin:0 14px 0 4px}input[type=number]{font:inherit;width:90px;padding:6px}select{font:inherit;padding:6px;max-width:100%}</style>
<h2>Labels</h2><p>Discogs releases: <b id=ids></b></p>
<div id=check class=muted>Checking the tracks' BPMs… (new releases can take a few minutes)</div>
<div id=ask hidden class=card><div id=asktxt></div>
 <button id=yes>Record and compute</button><button id=skipall>Print anyway</button></div>
<div id=spd hidden class=card><div><b>Which speed is each side?</b></div>
 <div class=muted>These releases list both 33 and 45 rpm. The 33 rpm range is drawn only for sides that play at 45.</div>
 <div id=spdlist></div><button id=spdsave>Save and continue</button><button id=spdskip>Skip (no 33 rpm range for these)</button></div>
<div id=listen hidden class=card>
 <div class=muted id=prog></div><div class=big id=what></div><div id=det class=muted></div>
 <p id=instr><b>Put the record on and start the turntable</b> (normal speed and pitch), then press Record.</p>
 <p>Input: <select id=dev></select></p>
 <div id=meter><div id=bar></div></div>
 <div id=res></div>
 <button id=rec>Record 25 s</button><button id=skip>Skip this track</button>
</div>
<p><button id=go hidden>Make labels</button></p><pre id=log hidden></pre>
<script>
const $=id=>document.getElementById(id), ids=new URLSearchParams(location.search).get("ids")||"", src=new URLSearchParams(location.search).get("src")||"";
$("ids").textContent=ids||"(none)";
let queue=[], qi=0, ctx=null, stream=null, proc=null, chunks=[], peak=0;
const SECS=25;
function wav(chunks,rate){let n=chunks.reduce((a,c)=>a+c.length,0),b=new ArrayBuffer(44+n*2),v=new DataView(b);
 const w=(o,s)=>[...s].forEach((c,i)=>v.setUint8(o+i,c.charCodeAt(0)));
 w(0,"RIFF");v.setUint32(4,36+n*2,true);w(8,"WAVEfmt ");v.setUint32(16,16,true);v.setUint16(20,1,true);v.setUint16(22,1,true);
 v.setUint32(24,rate,true);v.setUint32(28,rate*2,true);v.setUint16(32,2,true);v.setUint16(34,16,true);w(36,"data");v.setUint32(40,n*2,true);
 let o=44;for(const c of chunks)for(const x of c){v.setInt16(o,Math.max(-1,Math.min(1,x))*32767,true);o+=2;}return new Blob([b],{type:"audio/wav"});}
async function devices(){
 try{(await navigator.mediaDevices.getUserMedia({audio:true})).getTracks().forEach(t=>t.stop());}catch(e){$("res").textContent="Microphone not available: "+e.message;return false;}
 const list=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==="audioinput"),sel=$("dev"),last=localStorage.getItem("bpmDevice");
 sel.innerHTML="";list.forEach(d=>{const o=document.createElement("option");o.value=d.deviceId;o.textContent=d.label||"Input";if(d.deviceId===last)o.selected=true;sel.appendChild(o);});
 sel.onchange=()=>localStorage.setItem("bpmDevice",sel.value);return true;}
function showTrack(){
 const t=queue[qi];$("prog").textContent=`Track ${qi+1} of ${queue.length}`;
 $("what").textContent=`${t.pos||"(single)"} · ${t.artist} – ${t.release}`;
 $("det").textContent=`${t.track}${t.rpm?" · "+t.rpm+" rpm":""}${t.catno?" · "+t.catno:""}`;
 $("res").textContent="";$("rec").disabled=false;$("rec").textContent=`Record ${SECS} s`;$("bar").style.width="0";}
function next(){qi++;if(qi>=queue.length){$("listen").hidden=true;$("go").hidden=false;$("check").hidden=false;$("check").textContent="BPMs done: you can make the labels now.\n"+notes.join("\n");$("check").style.whiteSpace="pre-wrap";}else showTrack();}
const notes=[];
async function save(bpm,source){const t=queue[qi];
 const r=await fetch("/bpm/save",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({id:t.discogs_id,pos:t.pos,bpm:bpm,source:source||"mic"})});
 const j=await r.json();if(!j.ok){$("res").textContent="Not saved: "+(j.error||"");return;}
 notes.push(`${t.pos||"-"} ${t.artist}: ${bpm} BPM · records: ${j.records||"-"} · Discogs: ${j.discogs||"-"}`);next();}
function choices(j){
 const box=$("res");box.innerHTML="";
 const line=document.createElement("div");line.className="big";
 line.textContent=j.bpm==null?("No result: "+j.confidence):`${j.bpm} BPM  ·  confidence ${j.confidence}`;box.appendChild(line);
 if(j.bpm!=null){const al=document.createElement("div");al.className="muted";al.textContent=`If it is wrong try ${j.alternatives.join(" / ")}`;box.appendChild(al);
  const use=document.createElement("button");use.textContent=`Use ${j.bpm}`;use.onclick=()=>save(j.bpm,"mic");box.appendChild(use);}
 const man=document.createElement("span");man.innerHTML=` or type it yourself: <input type=number id=man min=40 max=300 step=0.1> `;box.appendChild(man);
 const ok=document.createElement("button");ok.textContent="Save";ok.onclick=()=>{const v=parseFloat($("man").value);if(v>=40&&v<=300)save(v,"manual");};box.appendChild(ok);}
async function record(){
 $("rec").disabled=true;$("res").textContent="";chunks=[];peak=0;
 try{stream=await navigator.mediaDevices.getUserMedia({audio:{deviceId:$("dev").value?{exact:$("dev").value}:undefined,
   echoCancellation:false,noiseSuppression:false,autoGainControl:false,channelCount:1}});}catch(e){$("res").textContent="Microphone error: "+e.message;$("rec").disabled=false;return;}
 ctx=new AudioContext();const src=ctx.createMediaStreamSource(stream);proc=ctx.createScriptProcessor(4096,1,1);
 proc.onaudioprocess=e=>{const d=new Float32Array(e.inputBuffer.getChannelData(0));chunks.push(d);let m=0;for(const x of d)m=Math.max(m,Math.abs(x));peak=Math.max(peak,m);$("bar").style.width=Math.min(100,m*200)+"%";};
 src.connect(proc);proc.connect(ctx.destination);
 let left=SECS;const tick=setInterval(()=>{$("rec").textContent=`Recording… ${left--} s`;},1000);
 await new Promise(r=>setTimeout(r,SECS*1000));clearInterval(tick);
 proc.disconnect();src.disconnect();stream.getTracks().forEach(t=>t.stop());const rate=ctx.sampleRate;ctx.close();
 if(peak<0.01){$("res").textContent="Almost no signal: check the input and the volume, then try again.";$("rec").disabled=false;$("rec").textContent="Try again";return;}
 $("rec").textContent="Computing…";
 try{const r=await fetch("/bpm/analyze",{method:"POST",headers:{"Content-Type":"audio/wav"},body:wav(chunks,rate)});const j=await r.json();
  if(j.error){$("res").textContent="Error: "+j.error;}else choices(j);}catch(e){$("res").textContent="Error: "+e;}
 $("rec").disabled=false;$("rec").textContent="Try again";}
$("rec").onclick=record;$("skip").onclick=next;
$("yes").onclick=async()=>{if(!await devices())return;$("ask").hidden=true;$("listen").hidden=false;showTrack();};
$("skipall").onclick=()=>{$("ask").hidden=true;$("go").hidden=false;};
const go=$("go"),log=$("log");
go.onclick=async()=>{go.disabled=true;log.hidden=false;log.textContent="working… (a few minutes for the BPMs)";
 try{const r=await fetch("/labels",{method:"POST",headers:{"Content-Type":"application/json"},
  body:JSON.stringify({ids:ids.split(","),section:src==="collection"?"latest":""})});const j=await r.json();
  log.textContent=(j.pdf?"PDFs opened in Preview.\n\n":"")+(j.out||"")+(!j.pdf&&j.ok?"\n\nNo PDF: the ticked releases are not in records.":"");
 }catch(e){log.textContent="Error: "+e;}go.disabled=false;};
function afterSpeeds(){
 if(!queue.length){$("check").hidden=true;go.hidden=false;return;}
 $("check").hidden=true;$("asktxt").textContent=`The BPM is missing for ${queue.length} ${queue.length==1?"track":"tracks"} (${new Set(queue.map(t=>t.discogs_id)).size} releases). Record and compute them now?`;$("ask").hidden=false;}
function askSpeeds(list){
 const box=$("spdlist");box.innerHTML="";
 for(const r of list){const d=document.createElement("div");d.className="rel";d.dataset.id=r.discogs_id;
  const t=document.createElement("div");t.textContent=`${r.artist} – ${r.release}`;d.appendChild(t);
  for(const s of r.sides){const l=document.createElement("label");l.append(`Side ${s}: `);const sel=document.createElement("select");sel.dataset.side=s;
   for(const [v,txt] of [["","(not set)"],["33","33 rpm"],["45","45 rpm"]]){const o=document.createElement("option");o.value=v;o.textContent=txt;if((r.current||{})[s]===v)o.selected=true;sel.appendChild(o);}
   l.appendChild(sel);d.appendChild(l);}
  box.appendChild(d);}
 $("spd").hidden=false;}
$("spdskip").onclick=()=>{$("spd").hidden=true;afterSpeeds();};
$("spdsave").onclick=async()=>{$("spdsave").disabled=true;
 for(const d of document.querySelectorAll("#spdlist .rel")){const sides={};d.querySelectorAll("select").forEach(s=>{if(s.value)sides[s.dataset.side]=s.value;});
  if(!Object.keys(sides).length)continue;
  const j=await (await fetch("/rpm/save",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({id:d.dataset.id,sides})})).json();
  if(!j.ok){alert("Not saved: "+(j.error||""));$("spdsave").disabled=false;return;}}
 $("spd").hidden=true;afterSpeeds();};
(async()=>{
 if(!ids){$("check").textContent="No release given.";return;}
 try{const j=await (await fetch("/missing?ids="+encodeURIComponent(ids))).json();
  if(j.error){$("check").textContent="BPM check failed ("+j.error+"): you can still make the labels.";go.hidden=false;return;}
  queue=j.missing||[];
  if((j.speeds||[]).length){$("check").hidden=true;askSpeeds(j.speeds);return;}
  afterSpeeds();
 }catch(e){$("check").textContent="BPM check failed: "+e;go.hidden=false;}
})();
</script>"""


HOME_PAGE = r"""<!doctype html><meta charset=utf-8><title>labClaudio · soundClaudio</title>
<style>body{font:15px -apple-system,system-ui,sans-serif;margin:32px;max-width:720px;color:#222}
textarea{font:inherit;width:100%;height:90px;padding:8px}button{font:inherit;padding:8px 16px;cursor:pointer}</style>
<style>.nav{margin:0 0 18px}.nav a{margin-right:6px}</style>
<p class=nav><a href="/">New arrivals</a> · <a href="/collection">Collection</a></p>
<h2>New arrivals</h2><p>Paste Discogs release IDs or URLs (one per line or separated by commas) to make their labels.</p>
<textarea id=t placeholder="12345678, 87654321 or a discogs.com/release/... link"></textarea>
<p><button id=go>Open label maker</button></p>
<script>document.getElementById("go").onclick=()=>{const ids=[];
for(const tok of document.getElementById("t").value.split(/[\s,;]+/)){const m=tok.match(/release\/(\d+)/)||tok.match(/^(\d+)$/);if(m&&!ids.includes(m[1]))ids.push(m[1]);}
if(ids.length)location.href="/make?ids="+ids.join(",");};
</script>"""


COLLECTION_PAGE = r"""<!doctype html><meta charset=utf-8><title>Collection · labClaudio · soundClaudio</title>
<style>body{font:14px -apple-system,system-ui,sans-serif;margin:24px;max-width:1100px;color:#222}.nav a{margin-right:6px}
table{border-collapse:collapse;width:100%}td,th{padding:5px 8px;border-bottom:1px solid #eee;text-align:left;vertical-align:top}th{font-size:12px;color:#555;position:sticky;top:0;background:#fff}
button{font:inherit;padding:7px 14px;cursor:pointer;margin:2px 6px 2px 0}input[type=search]{font:inherit;padding:6px;width:260px}
.bar{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:10px 0;position:sticky;top:0;background:#fff;padding:6px 0;z-index:2}
.muted{color:#777}.ok{color:#1e7e34}.warn{color:#b3261e}tr.sel td{background:#f3f8ff}</style>
<p class=nav><a href="/">New arrivals</a> · <b>Collection</b></p>
<h2>Collection</h2>
<p class=muted>Your Discogs collection, newest additions first. Tick the releases to label. Their missing BPMs are asked first (microphone or typed); a BPM from a more precise
method replaces a less precise one and is written to the Discogs BPM field and to the records file. Rekordbox analysis is the most precise: tracks that have it are never searched again.</p>
<div class=bar><button id=make disabled>Make labels for ticked (0)</button><input id=q type=search placeholder="filter the loaded list">
 <button id=all>Tick shown</button><button id=none>Untick all</button><span id=info class=muted></span></div>
<table><thead><tr><th></th><th>Added</th><th>Artist</th><th>Title</th><th>Year</th><th>Label</th><th>Cat#</th><th>BPM</th></tr></thead><tbody id=rows></tbody></table>
<p><button id=more hidden>Load more</button></p>
<script>
const $=id=>document.getElementById(id), sel=new Set(); let items=[], page=0, pages=1, total=0;
const esc=s=>String(s??"").replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function bpmCell(i){
 if(!i.recorded)return '<span class=muted title="not in the records file yet">–</span>';
 if(!i.tracks)return '<span class=muted title="no tracks">0</span>';
 // red (no BPM) -> green (every track has one and all come from Rekordbox); a full set from less precise methods stops short of green
 let f=i.with_bpm/i.tracks; if(f===1&&!i.best)f=0.8; if(f<1&&f>0.8)f=0.8;
 const col=`hsl(${Math.round(f*120)},65%,38%)`, why=i.best?"all from Rekordbox":(i.with_bpm<i.tracks?"BPM missing on some tracks":"all set; least precise method: "+(i.worst||"?"));
 return `<b style="color:${col}" title="${esc(why)}">${i.with_bpm}/${i.tracks}</b>`;}
function draw(){
 const f=$("q").value.trim().toLowerCase(), shown=items.filter(i=>!f||(i.artist+" "+i.title+" "+i.label+" "+i.catno).toLowerCase().includes(f));
 $("rows").innerHTML=shown.map(i=>`<tr class="${sel.has(i.id)?"sel":""}"><td><input type=checkbox data-id="${i.id}" ${sel.has(i.id)?"checked":""}></td>
  <td>${esc(i.added)}</td><td><b>${esc(i.artist)}</b></td><td>${esc(i.title)}</td><td>${esc(i.year)}</td><td>${esc(i.label)}</td><td>${esc(i.catno)}</td><td>${bpmCell(i)}</td></tr>`).join("");
 $("make").textContent=`Make labels for ticked (${sel.size})`;$("make").disabled=!sel.size;
 $("info").textContent=`${items.length} of ${total} loaded`;$("more").hidden=page>=pages;}
async function load(){
 $("more").disabled=true;$("info").textContent="loading from Discogs…";
 try{const j=await (await fetch("/api/collection?page="+(page+1))).json();
  if(j.error){$("info").textContent="Discogs: "+j.error;$("more").disabled=false;return;}
  page=j.page;pages=j.pages;total=j.total;items=items.concat(j.items);}catch(e){$("info").textContent="Error: "+e;}
 $("more").disabled=false;draw();}
$("rows").onchange=e=>{const id=e.target.dataset.id;if(!id)return;e.target.checked?sel.add(id):sel.delete(id);draw();};
$("q").oninput=draw;$("more").onclick=load;
$("all").onclick=()=>{document.querySelectorAll("#rows input").forEach(c=>sel.add(c.dataset.id));draw();};
$("none").onclick=()=>{sel.clear();draw();};
$("make").onclick=()=>{if(sel.size)location.href="/make?src=collection&ids="+[...sel].join(",");};
load();
</script>"""


def shelf_info():
    """discogs_id -> (print_order, 'cube·pos') from shelf/shelf_plan.csv; empty when the plan is missing."""
    import csv
    try:
        with open(A.SHELF_PLAN, newline="", encoding="utf-8") as fh:
            return {r["discogs_id"]: (int(r["print_order"] or 10**9), f'{r["cube"]}{r["unit"]}·{r["pos_in_cube"]}') for r in csv.DictReader(fh)}
    except (OSError, KeyError, ValueError):
        return {}


def enrich(data):
    """Collection page + what only this Mac knows: the shelf spot (print order) and whether a finished label is on file."""
    shelf, store = shelf_info(), LS.Store(A.ROOT, FORMAT["name"])
    items = []
    for it in data.get("items", []):
        o, sp = shelf.get(it["id"], (10**9, ""))
        items.append(dict(it, order=o, shelf=sp, store="stored" if store.pdf(it["id"]).exists() else "none"))
    return dict(data, items=items)


ART_DIR = HERE / "art_cache"                   # Discogs cover thumbnails, fetched once per release
ART_LOCK = threading.Lock()                   # Discogs calls are paced: one cover at a time


def shelves_data():
    """The shelf map: cubes (unit, column, row, sections, release ids) + every release with its tracks and BPMs. Local files only."""
    import csv
    plan = list(csv.DictReader(open(A.SHELF_PLAN, newline="", encoding="utf-8")))
    recs = {}
    rec = A.newest_records()
    for r in csv.DictReader(open(rec, newline="", encoding="utf-8")):
        d = recs.setdefault(r["discogs_id"], {"genres": r["genres"], "tracks": []})
        d["tracks"].append({"pos": r["pos"].strip(), "track": r["track"], "artist": r["track_artist"], "bpm": r["bpm"], "source": r["bpm_source"]})
    cubes, rels = {}, {}
    for x in plan:
        k = f'{x["unit"]}{x["col"]}.{x["row"]}'
        c = cubes.setdefault(k, {"code": k, "unit": x["unit"], "col": int(x["col"]), "row": int(x["row"]), "cube": x["cube"], "sections": {}, "ids": []})
        c["sections"][x["section"]] = c["sections"].get(x["section"], 0) + 1
        c["ids"].append(x["discogs_id"])
        rels[x["discogs_id"]] = {"id": x["discogs_id"], "cube": k, "artist": x["artist"], "release": x["release"], "label": x["label"],
                                 "catno": x["catno"], "year": x["year"], "country": x["country"], "styles": x["styles"],
                                 "added": x["date_added"], "order": int(x["print_order"] or 0), "section": x["section"],
                                 "genres": recs.get(x["discogs_id"], {}).get("genres", ""), "tracks": recs.get(x["discogs_id"], {}).get("tracks", [])}
    for c in cubes.values():
        c["sections"] = [{"name": n, "count": v} for n, v in c["sections"].items()]
    return {"cubes": list(cubes.values()), "releases": rels}


def release_json(rid):
    """Discogs release, cached in art_cache/<id>.json (covers and clips both need it). Call with ART_LOCK held."""
    j = ART_DIR / f"{rid}.json"
    if j.exists():
        return json.loads(j.read_text())
    d = A.discogs(f"/releases/{rid}")
    tmp = j.with_suffix(".tmp"); tmp.write_text(json.dumps(d)); tmp.replace(j)
    return d


def _norm(t):
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\(\d+\)$", "", str(t).lower())).strip()


def _slug(t):
    return re.sub(r"[^a-z0-9]+", "-", _norm(t)).strip("-")


class LookupIncomplete(Exception):
    """Some page could not be reached, so "no Bandcamp" is not certain: the answer must not be cached."""


def _gone(e):
    """HTTP 404/410: the page does not exist (a definite answer), unlike a timeout or a rate limit."""
    return getattr(e, "code", None) in (404, 410)


def bandcamp_album(d):
    """Bandcamp embed URL for this Discogs release, or "". Looks only at the Bandcamp sites listed on the release's artist and
    label pages on Discogs (bandcamp.com search sits behind a bot check, so it is not used) and matches the album by title.
    Raises LookupIncomplete when nothing was found but a Discogs or Bandcamp page failed (timeout, rate limit)."""
    failed = []
    import urllib.request
    get = lambda u: urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": A.UA}), timeout=20, context=A.CTX).read().decode("utf-8", "replace")
    sites = []
    for ent in d.get("artists", []) + d.get("labels", []):
        if not ent.get("resource_url") or ent.get("name", "").lower().startswith(("various", "not on label")):
            continue
        try:
            with ART_LOCK:
                prof = A.discogs(ent["resource_url"].replace(A.API, ""))
        except Exception as e:
            print(f"bandcamp lookup: {ent.get('resource_url')}: {e}", flush=True)
            if not _gone(e):
                failed.append(ent.get("resource_url"))
            continue
        for u in prof.get("urls", []):
            m = re.match(r"https?://([a-z0-9-]+)\.bandcamp\.com", u.strip(), re.I)
            if m and m.group(1).lower() not in sites:
                sites.append(m.group(1).lower())
    want = _slug(d.get("title", ""))
    if not want:
        return ""
    for site in sites[:4]:
        try:
            page = get(f"https://{site}.bandcamp.com/music")
        except Exception as e:
            if not _gone(e):                  # a site that no longer exists is a real "no", not a failure
                failed.append(site)
            continue
        for path in dict.fromkeys(re.findall(r'(/album/[a-z0-9-]+)', page)):
            slug = path.split("/")[-1]
            if slug == want or slug.startswith(want + "-") or (len(want) > 5 and want in slug):
                try:
                    alb = re.search(r'EmbeddedPlayer/(?:v=2/)?album=(\d+)', get(f"https://{site}.bandcamp.com{path}"))
                except Exception as e:
                    alb = None
                    if not _gone(e):
                        failed.append(site + path)
                if alb:
                    return f"https://bandcamp.com/EmbeddedPlayer/album={alb.group(1)}/size=large/bgcol=ffffff/linkcol=d9482b/artwork=none/tracklist=true/transparent=true/"
    if failed:
        raise LookupIncomplete(", ".join(failed[:3]))
    return ""


def clips_for(rid):
    """{"bandcamp": embed url or "", "videos": [{id, title, duration}]} - Bandcamp first, Discogs YouTube videos as the fallback."""
    ART_DIR.mkdir(exist_ok=True)
    f = ART_DIR / f"{rid}.clips.json"
    if f.exists():
        return json.loads(f.read_text())
    with ART_LOCK:
        d = release_json(rid)
    vids = []
    for v in d.get("videos", []):
        m = re.search(r"(?:v=|youtu\.be/)([\w-]{11})", v.get("uri", ""))
        if m:
            vids.append({"id": m.group(1), "title": v.get("title", ""), "duration": v.get("duration", 0)})
    try:
        bc, sure = bandcamp_album(d), True
    except Exception as e:                    # incomplete lookup or a bug: show the videos now, ask Bandcamp again next time
        print(f"bandcamp {rid}: {e.__class__.__name__}: {e}", flush=True)
        bc, sure = "", False
    out = {"bandcamp": bc, "videos": vids}
    if sure:
        tmp = f.with_name(f"{f.name}.{threading.get_ident()}.tmp")   # one temp file per thread: two requests never share it
        tmp.write_text(json.dumps(out))
        tmp.replace(f)                        # atomic: a reader sees the old file or the whole new one
    return out


def cover_for(rid):
    """Path of the cached cover thumbnail (fetched from Discogs on first use), or None."""
    import urllib.request
    ART_DIR.mkdir(exist_ok=True)
    f = ART_DIR / f"{rid}.jpg"
    if f.exists():
        return f
    miss = ART_DIR / f"{rid}.none"
    if miss.exists():
        return None
    with ART_LOCK:
        if f.exists():
            return f
        try:
            d = release_json(rid)
            im = next((i for i in d.get("images", []) if i.get("type") == "primary"), (d.get("images") or [{}])[0])
            url = im.get("uri150") or d.get("thumb") or ""
            if not url:
                miss.write_text("")
                return None
            req = urllib.request.Request(url, headers={"User-Agent": A.UA})
            with urllib.request.urlopen(req, timeout=20, context=A.CTX) as r:
                data = r.read()
            tmp = f.with_suffix(".tmp"); tmp.write_bytes(data); tmp.replace(f)
            return f
        except Exception as e:
            print(f"cover {rid}: {e.__class__.__name__}: {e}", flush=True)
            return None


def ui_page():
    return (HERE / "ui" / "app.html").read_bytes()


def ensure_docker():
    """Labels render in Docker; boot Colima if it is stopped. Returns an error message, or "" when ready."""
    up = lambda: subprocess.run(["docker", "info"], capture_output=True).returncode == 0
    if up():
        return ""
    p = subprocess.run(["colima", "start"], capture_output=True, text=True, timeout=600)
    return "" if up() else "Docker will not start (colima start):\n" + (p.stdout + p.stderr).strip()


def batch_dir():
    return HERE / "batches" / dt.date.today().isoformat() / "selection"   # the ticked releases


def todays_pdf():
    return batch_dir() / A.PDF_NAME


def bpm_pdf():
    return batch_dir() / f"labels_{FORMAT['name']}_bpm.pdf"


def render_bpm_labels():
    """Same Docker image and mounts as arrivals.render_labels, with render_bpm.py (BPM label, same order)."""
    b = batch_dir()
    rel = b.relative_to(A.ROOT)
    with open(b / "tracks.csv", newline="", encoding="utf-8") as fh:
        with_bpm = {r["discogs_id"] for r in csv.DictReader(fh) if (r.get("bpm") or "").strip()}
    ids = [i for i in (b / "order.txt").read_text().split() if i in with_bpm]
    if not ids:                                   # a BPM label with only empty circles is useless: make none
        return subprocess.CompletedProcess([], 1, "No BPM known for the selected tracks: no BPM labels made.\n", "")
    (b / "order_bpm.txt").write_text("\n".join(ids) + "\n")        # only the releases that have a BPM (written in place: Docker mount)
    if C.get("labels", "renderer") == "native":
        env = dict(os.environ, LABEL_W=str(FORMAT["width"]), LABEL_H=str(FORMAT["height"]), LABELS_RELEASE=FORMAT["release_dir"],
                   BPM_GEN=FORMAT["bpm_generator"])
        return subprocess.run([sys.executable, "arrivals/render_bpm.py", f"{rel}/tracks.csv", str(A.SHEET.relative_to(A.ROOT)),
                               f"{rel}/collection.csv", f"{rel}/order_bpm.txt", str(bpm_pdf().relative_to(A.ROOT))],
                              capture_output=True, text=True, cwd=A.ROOT, env=env)
    cmd = ["docker", "run", "--rm", "-v", f"{A.ROOT}:/labels", "-w", "/labels",
           "-e", f"LABEL_W={FORMAT['width']}", "-e", f"LABEL_H={FORMAT['height']}", "-e", f"LABELS_RELEASE={FORMAT['release_dir']}",
           "-e", f"BPM_GEN={FORMAT['bpm_generator']}", C.get("labels", "docker_image"),
           "python3", "arrivals/render_bpm.py", f"{rel}/tracks.csv", str(A.SHEET.relative_to(A.ROOT)),
           f"{rel}/collection.csv", f"{rel}/order_bpm.txt", str(bpm_pdf().relative_to(A.ROOT))]
    return subprocess.run(cmd, capture_output=True, text=True)


COLL_CACHE = HERE / "collection_cache.json"   # the whole collection (all pages), for search; git-ignored, rebuilt from Discogs
COLL_MAX_AGE = 6 * 3600                       # older than this: still served, refreshed in the background
COLL_RETRY_AFTER = 300                        # after a failed build, no automatic retry for 5 minutes (?refresh=1 retries now)
COLL_BUILD = {"running": False, "done": 0, "pages": 0, "error": "", "failed_at": 0}
COLL_BUILD_LOCK = threading.Lock()


def build_collection_cache():
    """Fetch every page of the collection (read-only, paced by arrivals.discogs) and write it to COLL_CACHE atomically."""
    items, seen, page, pages = [], set(), 1, 1
    while page <= pages:
        d = A.collection_page(page)
        pages = d.get("pages", 1)
        COLL_BUILD.update(done=page, pages=pages)
        for it in d.get("items", []):             # several copies of a release: listed once (the newest addition, pages come newest first)
            if it["id"] not in seen:
                seen.add(it["id"]); items.append(it)
        page += 1
    tmp = COLL_CACHE.with_name(COLL_CACHE.name + ".tmp")
    tmp.write_text(json.dumps({"items": items, "total": len(items), "fetched_at": dt.datetime.now().timestamp()}, ensure_ascii=False))
    os.replace(tmp, COLL_CACHE)


def start_collection_build(force=False):
    """One background build at a time; progress in COLL_BUILD. After a failure, wait COLL_RETRY_AFTER unless forced."""
    with COLL_BUILD_LOCK:
        if COLL_BUILD["running"]:
            return
        if not force and COLL_BUILD["error"] and dt.datetime.now().timestamp() - COLL_BUILD["failed_at"] < COLL_RETRY_AFTER:
            return
        COLL_BUILD.update(running=True, done=0, pages=0, error="")

    def run():
        try:
            build_collection_cache()
        except Exception as e:
            COLL_BUILD.update(error=f"{e.__class__.__name__}: {e}", failed_at=dt.datetime.now().timestamp())
        finally:
            COLL_BUILD["running"] = False
    threading.Thread(target=run, daemon=True).start()


def bpm_summary():
    rec = A.newest_records()
    return A.BS.summary(csv.DictReader(open(rec, newline="", encoding="utf-8"))) if rec else {}


def collection_all(refresh=False):
    """The whole collection for search: the cache with today's BPM state, shelf spot and label status.
    No cache yet -> {"state": "building", "done", "pages"} while it is fetched (about 1 s per 100 releases)."""
    try:
        d = json.loads(COLL_CACHE.read_text(encoding="utf-8"))
    except Exception:
        d = None
    if d is None or refresh or dt.datetime.now().timestamp() - d.get("fetched_at", 0) > COLL_MAX_AGE:
        start_collection_build(force=refresh)
    if d is None:
        return {"state": "building", "done": COLL_BUILD["done"], "pages": COLL_BUILD["pages"], "error": COLL_BUILD["error"]}
    info = bpm_summary()
    items, seen = [], set()
    for it in d.get("items", []):
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        st = info.get(str(it["id"]))
        items.append(dict(it, recorded=st is not None, tracks=st["n"] if st else 0, with_bpm=st["have"] if st else 0,
                          worst=st["worst"] if st else None, best=bool(st) and A.BS.rank(st["worst"]) >= A.BS.BEST))
    return dict(enrich({"items": items}), state="ready", total=len(items), fetched_at=d.get("fetched_at", 0),
                refreshing=COLL_BUILD["running"], error=COLL_BUILD["error"])


_COLL = {}                                    # page -> (time, data): Discogs pages are slow (1 request a second), keep them 10 minutes


def collection(page):
    import time
    hit = _COLL.get(page)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    data = A.collection_page(max(1, page))
    _COLL[page] = (time.time(), data)
    return data


DLOCK = threading.Lock()                      # Discogs writes one after the other (each rewrites the whole field text)


JOBS = {}                                     # Discogs writes started by /bpm/save: job id -> {"state": queued|done|local|failed, "msg"}
_JOB_N = [0]


def push_discogs_bg(job, did, pos):
    with DLOCK:
        try:
            p = subprocess.run([sys.executable, str(HERE / "arrivals.py"), "push-bpm", "--id", did, "--pos", pos],
                               capture_output=True, text=True, cwd=HERE, timeout=300)
            msg = json.loads(p.stdout.strip().splitlines()[-1]).get("discogs", "") if p.returncode == 0 else (p.stderr.strip().splitlines() or ["error"])[-1]
        except Exception as e:
            p, msg = None, f"{e.__class__.__name__}: {e}"
        ok = p is not None and p.returncode == 0 and msg.startswith(("written", "already up to date"))   # "nothing to write" is not a success: Discogs has no BPM
        local = p is not None and p.returncode == 0 and msg.startswith("not in your Discogs collection")   # by design: kept on this Mac
        JOBS[job] = {"state": "done" if ok else "local" if local else "failed", "msg": msg}
        print(f"discogs push {did} {pos}: {msg}", flush=True)


def clean_ids(values):
    """Release ids that are fully digits (after strip); anything else ("12a34", "", None) is dropped."""
    out = []
    for v in values or []:
        s = str(v).strip() if v is not None else ""
        if s.isdigit() and s.isascii() and s not in out:
            out.append(s)
    return out


def outside_collection(ids):
    """Which of these release ids are not in the Discogs collection. Uses the whole-collection cache when there is one (no
    Discogs call; collect() checks again right before adding), else asks Discogs per release."""
    try:
        have = {str(i["id"]) for i in json.loads(COLL_CACHE.read_text(encoding="utf-8")).get("items", [])}
        return [i for i in ids if i not in have]
    except Exception:
        return [i for i in ids if not A.instances_of(i)]


RECENT_ADDED = {}                             # release id -> when this service saw it added (Discogs can be slow to show a new copy)
RECENT_SECS = 600


def recently_added(rid, now=None):
    """True when this service added the release in the last 10 minutes: a quick "Try again" must not add a second copy."""
    now = now or time.time()
    for k in [k for k, v in RECENT_ADDED.items() if now - v > RECENT_SECS]:
        RECENT_ADDED.pop(k, None)
    return rid in RECENT_ADDED


def quick_results(streamed, quick):
    """The "already" lines made for recently added ids (they came first in the streamed list)."""
    return [r for r in streamed if r.get("id") in quick and r.get("discogs") == "added a moment ago"]


def collect_bg(job, ids):
    """Background: add the confirmed releases to the collection and write their BPMs (arrivals.py collect).
    The command prints one JSON line per finished release; they appear in JOBS[job]["results"] while it runs."""
    with DLOCK, tempfile.TemporaryFile("w+") as errf:      # stderr goes to a file so a full pipe can never block the child
        JOBS[job] = {"state": "running", "msg": "", "results": [], "total": len(ids)}
        quick = [i for i in ids if recently_added(i)]          # added a moment ago: report "already", never ask Discogs again
        for i in quick:
            JOBS[job]["results"].append({"id": i, "collection": "already", "discogs": "added a moment ago"})
        ids = [i for i in ids if i not in quick]
        if not ids:
            JOBS[job] = {"state": "done", "msg": "", "results": list(JOBS[job]["results"])}
            return
        try:
            p = subprocess.Popen([sys.executable, str(HERE / "arrivals.py"), "collect", "--ids", ",".join(ids)],
                                 stdout=subprocess.PIPE, stderr=errf, text=True, cwd=HERE)
            killer = threading.Timer(max(900, 20 * len(ids)), lambda: p.kill())   # about 15 s a release in the worst case
            killer.start()
            final = None
            try:
                for line in p.stdout:
                    try:
                        j = json.loads(line)
                    except ValueError:
                        continue
                    if "result" in j:
                        JOBS[job]["results"].append(j["result"])
                        if j["result"].get("collection") == "added":
                            RECENT_ADDED[str(j["result"].get("id"))] = time.time()
                    elif "results" in j:
                        final = quick_results(JOBS[job]["results"], quick) + list(j["results"])
                p.wait()
                errf.seek(0)
                err = errf.read()
                timed_out = not killer.is_alive() and p.returncode < 0
            finally:
                killer.cancel()
            if timed_out:
                raise subprocess.TimeoutExpired(p.args, 0)
            if p.returncode:
                raise RuntimeError((err.strip().splitlines() or ["error"])[-1])
            if final is None:
                raise RuntimeError("no result from the collect command")
            JOBS[job] = {"state": "done", "msg": "", "results": final}
        except subprocess.TimeoutExpired:
            JOBS[job] = {"state": "failed", "msg": "TimeoutExpired: some releases may already be added, check the collection before trying again", "results": []}
        except Exception as e:
            JOBS[job] = {"state": "failed", "msg": f"{e.__class__.__name__}: {e}", "results": []}
        print(f"collect {ids}: {JOBS[job]['state']} {JOBS[job]['msg']}", flush=True)
    start_collection_build(force=True)           # the cache now misses the added releases


class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *a):          # one line per request, on stderr (shows in the Terminal)
        sys.stderr.write("%s %s  origin=%s\n" % (self.command, self.path, self.headers.get("Origin", "-")))

    def origin_ok(self, strict=False):
        return self.allowed(self.headers.get("Origin", ""), strict)

    @staticmethod
    def allowed(origin, strict=False):
        """strict (used for adding to the collection): a googleusercontent sandbox must be pinned in script_hosts."""
        if origin in EXTRA_ORIGINS:
            return True
        m = OK_ORIGIN.match(origin)
        if not m:
            return False
        host = origin.split("://", 1)[1]
        if host.endswith(".googleusercontent.com"):
            return host in SCRIPT_HOSTS or ("*" in SCRIPT_HOSTS and not strict)
        if host == "script.google.com":
            return bool(SCRIPT_HOSTS)           # Apps Script origins are opt-in: any web page can be hosted there
        return True

    def ping_only(self, origin):
        """The live site may read GET /ping (preflight included) and nothing else."""
        asked = self.headers.get("Access-Control-Request-Method", "GET") if self.command == "OPTIONS" else self.command
        return origin in SITE_ORIGINS and urlparse(self.path).path == "/ping" and asked == "GET"

    def send(self, body, ctype="application/json", code=200):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")   # a label PDF or BPM list must never come from an earlier run's cache
        o = self.headers.get("Origin", "")
        if self.allowed(o) or self.ping_only(o):
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):                      # CORS + Private Network Access preflight
        o = self.headers.get("Origin", "")
        site = self.ping_only(o)
        if not (self.origin_ok() or site):
            return self.send({"error": "origin not allowed"}, code=403)
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", o)
        self.send_header("Access-Control-Allow-Methods", "GET" if site else "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Vary", "Origin")
        self.end_headers()

    def _guard(self, fn):
        """Every request gets an answer. A setup problem (no Discogs token/username) ends in sys.exit() inside arrivals.py, and
        SystemExit is not an Exception: without this the thread died silently and the page only saw "Failed to fetch"."""
        try:
            return fn()
        except SystemExit as e:
            msg, code = (str(e.code) if e.code not in (None, 0) else "the request was stopped"), 503
        except Exception as e:                 # anything a route did not catch itself
            msg, code = f"{e.__class__.__name__}: {e}", 500
        sys.stderr.write(f"{self.command} {self.path} -> {code}: {msg}\n")
        try:
            self._headers_buffer = []          # drop a half-built response so only one status line goes out
            self.send({"error": msg, "setup": code == 503}, code=code)
        except Exception:                      # headers were already sent: nothing more we can do for this request
            pass

    def do_GET(self):
        return self._guard(self._get)

    def do_POST(self):
        return self._guard(self._post)

    def _get(self):
        path = urlparse(self.path).path
        if path == "/ping":
            return self.send({"ok": True, "app": venvs.APP, "aliases": venvs.APP_ALIASES, "version": VERSION, "api": API_VERSION,
                              "capabilities": CAPABILITIES, "generator": GENERATOR})
        if path == "/missing":
            return self.missing()
        if path == "/bpm/tracks":              # BPM editor: every track of ?ids= with the BPM the label would print
            ids = set(clean_ids((parse_qs(urlparse(self.path).query).get("ids") or [""])[0].split(",")))
            try:
                return self.send({"tracks": A.effective_tracks(A.rows_for_ids(ids, no_mb=True), A.load_overrides())})
            except Exception as e:
                return self.send({"error": f"{e.__class__.__name__}: {e}"}, code=502)
        if path == "/bpm/check":               # before saving a tapped / typed BPM: does it fit the styles' learned tempo?
            q = parse_qs(urlparse(self.path).query)
            try:
                bpm = float((q.get("bpm") or [""])[0])
                if not 0 < bpm < 1000 or bpm != bpm:
                    raise ValueError
            except ValueError:
                return self.send({"error": "invalid bpm"}, code=400)
            styles = [s.strip() for s in (q.get("styles") or [""])[0].split(",") if s.strip()]
            return self.send(TP.check(bpm, styles, A.profile()))
        if path == "/bpm/guide":               # the learned tempo guide (?styles=a,b: just the guides of one track)
            p = A.profile()
            st = (parse_qs(urlparse(self.path).query).get("styles") or [""])[0]
            if st:
                styles = [s.strip() for s in st.split(",") if s.strip()]
                return self.send({"style": TP.main_style(p, styles), "guides": TP.guides(p, styles), "per_style": TP.per_style(p, styles)})
            return self.send({"styles": sorted(({"style": s, "guides": v["guides"], "tracks": v["tracks"]} for s, v in p.items()),
                                               key=lambda x: (-x["tracks"], x["style"]))})
        if path == "/collection/outside":      # which of ?ids= are not in the Discogs collection
            ids = clean_ids((parse_qs(urlparse(self.path).query).get("ids") or [""])[0].split(","))
            try:
                return self.send({"outside": outside_collection(ids)})
            except Exception as e:
                return self.send({"error": f"{e.__class__.__name__}: {e}"}, code=502)
        if path == "/bpm/push":                # state of a background Discogs write (job id from /bpm/save)
            job = (parse_qs(urlparse(self.path).query).get("job") or [""])[0]
            return self.send(JOBS.get(job, {"state": "unknown", "msg": "no such job (the service may have restarted)"}))
        if path == "/shelves":
            return self.send((HERE / "ui" / "shelves.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/shelves/data":
            try:
                return self.send(shelves_data())
            except Exception as e:
                return self.send({"error": f"{e.__class__.__name__}: {e}"}, code=500)
        if path == "/shelves/clips":
            rid = re.sub(r"\D", "", (parse_qs(urlparse(self.path).query).get("id") or [""])[0])
            try:
                return self.send(clips_for(rid) if rid else {"bandcamp": "", "videos": []})
            except Exception as e:
                return self.send({"error": f"{e.__class__.__name__}: {e}", "bandcamp": "", "videos": []}, code=502)
        if path == "/shelves/art":
            rid = re.sub(r"\D", "", (parse_qs(urlparse(self.path).query).get("id") or [""])[0])
            f = cover_for(rid) if rid else None
            if not f:
                return self.send({"error": "no cover"}, code=404)
            return self.send(f.read_bytes(), "image/jpeg")
        if path == "/ui/tap.js":                 # tap tempo maths for the BPM step (also used by the tests)
            return self.send((HERE / "ui" / "tap.js").read_bytes(), "text/javascript; charset=utf-8")
        if path in ("/", "/index.html", "/collection", "/make") and (HERE / "ui" / "app.html").exists():
            return self.send(ui_page(), "text/html; charset=utf-8")
        if path in ("/", "/index.html", "/classic"):
            return self.send(HOME_PAGE.replace('href="/"', 'href="/classic"').replace('href="/collection"', 'href="/classic/collection"').replace('"/make?ids="', '"/classic/make?ids="').encode(), "text/html; charset=utf-8")
        if path in ("/collection", "/classic/collection"):
            return self.send(COLLECTION_PAGE.replace('href="/"', 'href="/classic"').replace('"/make?src=collection&ids="', '"/classic/make?src=collection&ids="').encode(), "text/html; charset=utf-8")
        if path == "/api/collection/all":
            q = parse_qs(urlparse(self.path).query)
            try:
                return self.send(collection_all(refresh=(q.get("refresh") or [""])[0] == "1"))
            except Exception as e:
                return self.send({"error": f"{e.__class__.__name__}: {e}"}, code=502)
        if path == "/api/collection":
            q = parse_qs(urlparse(self.path).query)
            try:
                return self.send(enrich(collection(int((q.get("page") or ["1"])[0]))))
            except Exception as e:
                return self.send({"error": f"{e.__class__.__name__}: {e}"}, code=502)
        if path in ("/make", "/classic/make"):
            return self.send(MAKE_PAGE.encode(), "text/html; charset=utf-8")
        if path == "/pdf":                     # opened by the user in the browser (no Origin header)
            pdf = todays_pdf()
            if pdf.exists():
                return self.send(pdf.read_bytes(), "application/pdf")
            return self.send({"error": "no PDF yet today"}, code=404)
        if path == "/pdf-bpm":
            return self.send(bpm_pdf().read_bytes(), "application/pdf") if bpm_pdf().exists() else self.send({"error": "no BPM PDF yet today"}, code=404)
        self.send({"error": "not found"}, code=404)

    def missing(self):
        """Tracks of the ticked releases that have no BPM yet (arrivals.py gaps, read-only)."""
        q = parse_qs(urlparse(self.path).query)
        ids = sorted({re.sub(r"\D", "", i) for i in ",".join(q.get("ids", [])).split(",")} - {""})
        if not ids:
            return self.send({"missing": [], "unknown": []})
        cmd = [sys.executable, str(HERE / "arrivals.py"), "gaps", "--ids", ",".join(ids)]
        if q.get("no_mb"):
            cmd.append("--no-mb")
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, cwd=HERE, timeout=max(900, 20 * len(ids)))   # about 15 s a release in the worst case
            return self.send(json.loads(p.stdout.strip().splitlines()[-1]) if p.returncode == 0 else
                             {"error": (p.stderr.strip().splitlines() or ["error"])[-1]}, code=200)
        except Exception as e:
            return self.send({"error": f"{e.__class__.__name__}: {e}"})

    def bpm_analyze(self):
        """Body = a WAV clip recorded in the page. bpm-listen (own venv) turns it into a BPM guess; the clip is deleted."""
        n = int(self.headers.get("Content-Length") or 0)
        if not 1000 < n <= MAX_CLIP:
            return self.send({"error": "clip too small or too large"}, code=400)
        data = self.rfile.read(n)
        py = venvs.python("bpm-listen", BPM_LISTEN)
        if not py.exists():
            return self.send({"error": f"bpm-listen not set up ({py.parent.parent} missing): run ./setup.sh --apply"}, code=500)
        with tempfile.TemporaryDirectory() as d:
            clip = Path(d) / "clip.wav"
            clip.write_bytes(data)
            p = subprocess.run([str(py), str(BPM_LISTEN / "bpm_listen.py"), "analyze", str(clip), "--json"],
                               capture_output=True, text=True, timeout=180)
        lines = [l for l in p.stdout.strip().splitlines() if l.startswith("{")]
        if p.returncode != 0 or not lines:
            return self.send({"error": (p.stderr.strip().splitlines() or ["analisi fallita"])[-1]}, code=500)
        return self.send(json.loads(lines[-1]))

    def bpm_save(self):
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        did, pos, bpm = re.sub(r"\D", "", str(req.get("id", ""))), str(req.get("pos", "")), req.get("bpm")
        if not did or not isinstance(bpm, (int, float)) or isinstance(bpm, bool):
            return self.send({"ok": False, "error": "invalid id or bpm"}, code=400)
        source = req.get("source") if req.get("source") in ("mic", "manual", "checked", "tap") else "mic"
        with LOCK:
            p = subprocess.run([sys.executable, str(HERE / "arrivals.py"), "set-bpm", "--id", did, "--pos", pos,
                                "--bpm", str(bpm), "--source", source, "--no-discogs"], capture_output=True, text=True, cwd=HERE, timeout=120)
        if p.returncode != 0:
            return self.send({"ok": False, "error": (p.stderr.strip().splitlines() or ["error"])[-1]}, code=400)
        _JOB_N[0] += 1
        job = f"{did}-{pos}-{_JOB_N[0]}"
        JOBS[job] = {"state": "queued", "msg": ""}
        threading.Thread(target=push_discogs_bg, args=(job, did, pos), daemon=True).start()   # slow part: after the answer
        try:
            out = json.loads(p.stdout.strip().splitlines()[-1])
        except Exception:
            out = {"ok": True}
        out.update(discogs="queued", job=job)
        return self.send(out)

    def rpm_save(self):
        """{id, sides: {"A": "45", "B": "33"}} -> rpm_sides.csv (merged with what is there; backup of the old file, atomic write)."""
        req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        did, sides = re.sub(r"\D", "", str(req.get("id", ""))), req.get("sides")
        ok = isinstance(sides, dict) and sides and all(re.fullmatch(r"[A-Za-z*]", str(k)) and v in RS.SPEEDS for k, v in sides.items())
        if not did or not ok:
            return self.send({"ok": False, "error": "invalid id or sides"}, code=400)
        path = A.ROOT / RS.FILE
        data = RS.read(str(path))
        data.setdefault(did, {}).update({k.upper(): v for k, v in sides.items()})
        with LOCK:
            RS.write(str(path), data)
        return self.send({"ok": True})

    def _post(self):
        path = urlparse(self.path).path
        if path not in ("/labels", "/bpm/analyze", "/bpm/save", "/rpm/save", "/collection/add"):
            return self.send({"error": "not found"}, code=404)
        if not self.origin_ok(strict=(path == "/collection/add")):
            return self.send({"error": "origin not allowed"}, code=403)
        if path == "/bpm/analyze":
            return self.bpm_analyze()
        if path == "/bpm/save":
            return self.bpm_save()
        if path == "/rpm/save":
            return self.rpm_save()
        if path == "/collection/add":         # only after the user confirmed on the page
            try:
                req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                ids = sorted(clean_ids(req.get("ids", [])))
            except Exception:
                return self.send({"ok": False, "error": "bad request body"}, code=400)
            if not ids:
                return self.send({"ok": False, "error": "no release ids"}, code=400)
            _JOB_N[0] += 1
            job = f"collect-{_JOB_N[0]}"
            JOBS[job] = {"state": "queued", "msg": "", "results": []}
            threading.Thread(target=collect_bg, args=(job, ids), daemon=True).start()
            return self.send({"ok": True, "job": job})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            ids = sorted({re.sub(r"\D", "", str(i)) for i in req.get("ids", [])} - {""})
            if not ids:
                return self.send({"ok": False, "out": "no release given", "pdf": False})
            since = (dt.date.today() - dt.timedelta(days=60)).isoformat()
            cmd = [sys.executable, str(HERE / "arrivals.py"), "run", "--since", since,
                   "--ids", ",".join(ids), "--generator", GENERATOR]
            if req.get("section") == "latest":
                cmd.append("--latest")            # from the Collection page: owned for a while, never labelled -> Latest labels cube
            if req.get("no_mb"):
                cmd.append("--no-mb")             # skip the slow MusicBrainz BPM lookups
            if req.get("dry_run"):
                cmd.append("--dry-run")
            with LOCK:
                err = "" if req.get("dry_run") or C.get("labels", "renderer") == "native" else ensure_docker()
                if err:
                    return self.send({"ok": False, "out": err, "pdf": False})
                before = todays_pdf().stat().st_mtime if todays_pdf().exists() else 0
                p = subprocess.run(cmd, capture_output=True, text=True, cwd=HERE, timeout=1800)
                out = (p.stdout + p.stderr).strip()
                fresh = todays_pdf().exists() and todays_pdf().stat().st_mtime > before
                bpm = False
                if fresh and p.returncode == 0 and not req.get("dry_run") and not FORMAT["bpm_separate"]:
                    subprocess.run(["open", str(todays_pdf())])   # Preview: this format has no separate BPM label
                elif fresh and p.returncode == 0 and not req.get("dry_run"):
                    b = render_bpm_labels()
                    out += "\n" + (b.stdout + b.stderr).strip()
                    bpm = b.returncode == 0 and bpm_pdf().exists()
                    subprocess.run(["open", str(todays_pdf())] + ([str(bpm_pdf())] if bpm else []))   # Preview
            self.send({"ok": p.returncode == 0, "out": out, "pdf": fresh, "bpm_pdf": bpm})
        except Exception as e:
            self.send({"ok": False, "out": f"{e.__class__.__name__}: {e}", "pdf": False}, code=500)


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"labels service: http://127.0.0.1:{PORT}  (Ctrl-C to stop)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
