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
    GET  /, /collection, /print, /make  -> the app (ui/app.html, one page: Collection, Add records, Print, Make labels); /make?ids=..&src=.. still works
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
    GET  /ui/sound.css, /ui/nav.css, /ui/shell.js, /ui/logo.svg, /design, /shelves/setup, /ui/shelf-setup.js -> shared look (DESIGN.md): tokens + motifs, nav bar, logo marks, preview page
    GET  /setup                 -> first-run page (ui/setup.html): Discogs token + label size
    GET  /setup/state           -> {"needs_setup", "has_token", "user", "data", "format"}  (never the token)
    POST /setup/youtube {key} -> {"ok"}: checks a YouTube key and keeps it in the Keychain (search for records without a player)
    POST /setup/token {token, format?, check_only?} -> {"ok", "user"}: checks the token with Discogs; unless check_only, saves it
                                  (config dir discogs.yaml, mode 600) + [discogs] user / [labels] format, and reloads them here (no restart)
    GET  /shelves/data          -> the shelf map; {"cubes": [], "releases": {}, "needs_setup": true} when there is no plan yet
    GET  /shelves/bandcamp?ids=a,b -> {id: {"url": Bandcamp album page or null, "reason", "album": its slug}} (cached, paced; the cart helper's input)
    GET  /shelves/layout        -> shelf_layout.json, or 404 when none (shelf/layout.py has the schema)
    POST /shelves/layout {layout} -> validate, save (backup, atomic), then a preview {cubes, sections, moved_from_current, ...}
    POST /shelves/plan {apply}  -> re-plan with the layout + pins: a dry run unless apply is true (then shelf_plan.csv, backup first)
    POST /shelves/move {ids, cube, apply?} -> a preview (writes nothing), or with apply:true pins.json (moves by hand, kept by every re-plan) + the plan
    POST /shelves/undo          -> pins.json and shelf_plan.csv as they were before the last move (one step)
                                  (shelf POSTs: only this server's own pages, see shelf_post)
    GET  /shelves/digital       -> per release / track: in the Rekordbox library, in which quality (digital.py; cached, exclusions applied)
    POST /shelves/digital/refresh -> re-read Rekordbox (read-only child process) and rebuild the cache; one at a time (409 while running)
    POST /shelves/digital/exclude {ids, exclude} -> digital_exclude.json (backup, atomic): releases that need no digital copy
                                  (digital POSTs: same rule as the shelf POSTs, see digital_post)
    The /make page checks /missing first and offers to record and compute the missing BPMs before generating labels.

Safety: bound to 127.0.0.1 only, and only requests whose Origin is an Apps Script page (<name>-script.googleusercontent.com
or script.google.com) are answered. `run` itself already backs up and writes atomically (see README).
"""
import csv
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import faulthandler

sys.stdout.reconfigure(line_buffering=True)    # under launchd the "!" lines reach the log at once, in order
faulthandler.enable()        # a crash in compiled code (C level) prints where it happened into the log instead of vanishing

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import arrivals as A                          # noqa: E402  ROOT, SHEET, BATCHES
import tempo_profile as TP                    # noqa: E402  learned tempo guide per style
import label_store as LS                      # noqa: E402  stored labels (labels_store/<format>/<id>.pdf)
import rpm_sides as RS                        # noqa: E402  side speeds of "33/45" releases (wide89/release)
import labclaudio_config as C                 # noqa: E402
import demo                                   # noqa: E402  the demo copy (LABCLAUDIO_DEMO=1): what is switched off
import venvs                                  # noqa: E402  Python environments outside the repo
import youtube_find as YT                      # noqa: E402  YouTube search for records without a player
import bandcamp_lookup as BL                  # noqa: E402  Bandcamp album URLs for the cart helper (cache + URL check)
import layout as SL                           # noqa: E402  shelf/layout.py: shelf_layout.json (arrivals.py put shelf/ on sys.path)
import planner as SP                          # noqa: E402  shelf/planner.py: plan any layout, pins, dry run / apply
import pairings as PR                         # noqa: E402  good pairings for "What next?" (pairings.json)
import digital as DG                          # noqa: E402  digital collection: Rekordbox files per release (read-only child process)
PORT = int(os.environ.get("LABCLAUDIO_PORT") or C.get("service", "port"))   # the Mac app may pick the port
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
MAIL_SECRET_FNS = ("api_setMailPassword", "api_testMail", "api_connectMail")


def is_local_client(client_address):
    """True only for a socket peer on this Mac (127.0.0.1 or ::1), judged from the connection, never from a header."""
    try:
        return client_address[0] in ("127.0.0.1", "::1")
    except (TypeError, IndexError):
        return False


SELF_ORIGIN = re.compile(r"^http://(127\.0\.0\.1|localhost):%d$" % PORT)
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


HOME_PAGE = r"""<!doctype html><meta charset=utf-8><title>soundClaudio</title>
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


COLLECTION_PAGE = r"""<!doctype html><meta charset=utf-8><title>Collection · soundClaudio</title>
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
    """discogs_id -> (print_order, 'crate code·position') from shelf/shelf_plan.csv; empty when the plan is missing.
    The crate code is the one the Shelves page shows (unit + column . row, e.g. C1.1); the print order is untouched."""
    import csv
    try:
        with open(A.SHELF_PLAN, newline="", encoding="utf-8") as fh:
            return {r["discogs_id"]: (int(r["print_order"] or 10**9), f'{r["unit"]}{r["col"]}.{r["row"]}·{r["pos_in_cube"]}') for r in csv.DictReader(fh)}
    except (OSError, KeyError, ValueError):
        return {}


def enrich(data):
    """Collection page + what only this Mac knows: the shelf spot (print order) and whether a finished label is on file."""
    shelf, store = shelf_info(), LS.Store(A.DATA, FORMAT["name"])
    items = []
    for it in data.get("items", []):
        o, sp = shelf.get(it["id"], (10**9, ""))
        items.append(dict(it, order=o, shelf=sp, cube=sp.split("·")[0], store="stored" if store.pdf(it["id"]).exists() else "none"))   # cube: the crate code alone, "" when the shelves are not set up
    return dict(data, items=items)


ART_DIR = A.DATA / "arrivals" / "art_cache"                   # Discogs cover thumbnails, fetched once per release
ART_LOCK = threading.Lock()                   # Discogs calls are paced: one cover at a time


def shelves_data():
    """The whole collection: cubes (unit, column, row, sections, release ids) + every release with its tracks and BPMs. Local files only.
    A record that is on no shelf has cube "". needs_setup: no shelves are planned yet (cubes is empty; the records may still be there)."""
    import csv
    plan = list(csv.DictReader(open(A.SHELF_PLAN, newline="", encoding="utf-8"))) if Path(A.SHELF_PLAN).exists() else []      # none, or header only: the first run's starter file
    recs = {}
    rec = A.newest_records()
    for r in (csv.DictReader(open(rec, newline="", encoding="utf-8")) if rec else []):
        d = recs.setdefault(r["discogs_id"], {"genres": r["genres"], "styles": r.get("styles") or "", "country": r.get("country") or "", "rpm": r.get("rpm") or "", "tracks": []})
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
                                 "genres": recs.get(x["discogs_id"], {}).get("genres", ""), "rpm": recs.get(x["discogs_id"], {}).get("rpm", ""), "tracks": recs.get(x["discogs_id"], {}).get("tracks", [])}
    for c in cubes.values():
        c["sections"] = [{"name": n, "count": v} for n, v in c["sections"].items()]
    try:
        owned = json.loads(COLL_CACHE.read_text(encoding="utf-8")).get("items") or []
    except (OSError, ValueError, AttributeError):        # the collection was not read from Discogs yet
        owned = []
    for it in owned:
        i = str(it.get("id") or "")
        if i and i not in rels:
            m = recs.get(i, {})
            rels[i] = {"id": i, "cube": "", "artist": it.get("artist") or "", "release": it.get("title") or "", "label": it.get("label") or "", "catno": it.get("catno") or "",
                       "year": str(it.get("year") or ""), "country": m.get("country", ""), "styles": m.get("styles", ""), "added": it.get("added") or "", "order": 10**9, "section": "",
                       "genres": m.get("genres", ""), "rpm": m.get("rpm", ""), "tracks": m.get("tracks", [])}
    return {"cubes": list(cubes.values()), "releases": rels, "needs_setup": not plan}


# ---------------------------------------------------------------- shelf planner (layout, plan, pins, undo)
SHELF_LOCK = threading.Lock()                 # one shelf write at a time
MAX_SHELF_BODY = 64 * 1024


def _undo_file():
    return Path(A.DATA) / "shelf" / "shelf_undo.json"


def _set_aside(p):
    """Rename p to p.undone_<time> (never delete what the user may want back). Returns the new path or None."""
    p = Path(p)
    if not p.exists():
        return None
    dst = Path(f"{p}.undone_{dt.datetime.now():%Y%m%d_%H%M%S}")
    n = 1
    while dst.exists():
        n += 1
        dst = Path(f"{p}.undone_{dt.datetime.now():%Y%m%d_%H%M%S}_{n}")
    os.replace(p, dst)
    return dst


def _restore(backup, target):
    """Put a backup back: the current file is first copied to <target>.prerestore_<time> (a suffix the recorded .bak_
    names never use, so it cannot collide with them), then the backup's bytes are written atomically."""
    target = Path(target)
    if target.exists():
        base = f"{target}.prerestore_{dt.datetime.now():%Y%m%d_%H%M%S}"
        dst, n = Path(base), 1
        while dst.exists():
            n += 1
            dst = Path(f"{base}_{n}")
        shutil.copy2(target, dst)
    SL.atomic_write(target, Path(backup).read_bytes())


def shelf_preview(layout=None, pins=None):
    rows, rep = SP.preview(A.DATA, layout, pins)
    return rows, rep


def shelf_layout_save(body):
    """Body = a layout, or {"layout": {...}, "save": false}: with save false the layout is only validated and previewed,
    nothing is written (the wizard's preview); anything else saves it."""
    save = True
    if body.get("owner") is True:              # "Keep my current shelves": the built-in owner layout (preset owner)
        cur = SL.load(A.DATA)
        if not ((cur and cur.get("preset") == "owner") or SP.read_plan(A.SHELF_PLAN)):
            raise ValueError("There is no existing shelf plan to keep. Set up your shelves with the wizard instead.")
        body = SL.owner_layout()
    elif isinstance(body.get("layout"), dict):
        save, body = body.get("save") is not False, body["layout"]
    if save:
        with SHELF_LOCK:
            clean = SL.save(body, A.DATA)
    else:
        clean = SL.validate(body)
    try:
        _, rep = shelf_preview(clean)
    except FileNotFoundError as e:             # no records file yet: the layout is saved, there is just nothing to place
        return {"ok": True, "saved": save, "layout": clean, "preview_error": str(e)}
    return dict(rep, ok=True, saved=save, layout=clean)


def shelf_plan(apply=False):
    with SHELF_LOCK:
        rows, rep = shelf_preview()
        res = SP.write_plan(A.SHELF_PLAN, rows) if apply else {"written": False, "backup": None}
        if res["written"]:
            SL.atomic_write(_undo_file(), json.dumps({"used": True}))     # the plan moved on: undo of an older move no longer fits
    return dict(rep, ok=True, applied=bool(apply), **res)


def shelf_move(ids, cube, apply=False):
    with SHELF_LOCK:
        lay = SL.load(A.DATA)
        if lay is None:
            raise LookupError("no shelf layout yet")
        if cube not in SL.codes(lay):
            raise ValueError(f"unknown crate {cube!r}")
        recs = SP.load_records(data=A.DATA)
        known = {r["discogs_id"] for r in recs}
        ids = [i for i in ids if i in known]
        if not ids:
            raise ValueError("none of these releases is in the collection")
        pins = SP.load_pins(A.DATA)
        pins.update({i: cube for i in ids})
        if not apply:                          # a preview is only a preview: no pin, no backup, no undo record (cancelling it leaves nothing behind)
            _, rep = SP.preview(A.DATA, lay, pins, recs)
            return dict(rep, ok=True, applied=False, pinned=ids, written=False, backup=None)
        had_pins = SP.pins_path(A.DATA).exists()
        pins_bak = SP.save_pins(pins, A.DATA)
        rows, rep = SP.preview(A.DATA, lay, pins, recs)
        had_plan = Path(A.SHELF_PLAN).exists()
        res = SP.write_plan(A.SHELF_PLAN, rows)
        SL.atomic_write(_undo_file(), json.dumps({"used": False, "had_pins": had_pins, "pins_backup": str(pins_bak) if pins_bak else None,
                                                  "plan_written": res["written"], "had_plan": had_plan, "plan_backup": res["backup"]}))
    return dict(rep, ok=True, applied=bool(apply), pinned=ids, **res)


def shelf_undo():
    with SHELF_LOCK:
        try:
            u = json.loads(_undo_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            u = {"used": True}
        if u.get("used"):
            return None
        missing = [str(u[k]) for k, need in (("pins_backup", True), ("plan_backup", u.get("plan_written"))) if need and u.get(k)
                   and not Path(u[k]).is_file()]
        if missing:                            # check everything first: a half-done undo is worse than none
            raise FileExistsError("cannot undo: backup file missing (" + ", ".join(Path(m).name for m in missing) + "); nothing was changed")
        done = []
        pins = SP.pins_path(A.DATA)
        if u.get("pins_backup"):
            _restore(u["pins_backup"], pins); done.append("pins")
        elif not u.get("had_pins"):
            _set_aside(pins); done.append("pins")
        if u.get("plan_written"):
            if u.get("plan_backup"):
                _restore(u["plan_backup"], A.SHELF_PLAN)
            elif not u.get("had_plan"):
                _set_aside(A.SHELF_PLAN)
            done.append("plan")
        SL.atomic_write(_undo_file(), json.dumps(dict(u, used=True)))
    return {"ok": True, "restored": done}


# ---------------------------------------------------------------- digital collection (Rekordbox files per release)
DIGITAL_LOCK = threading.Lock()               # one Rekordbox read at a time (it can take up to digital.RB_TIMEOUT seconds)
DIGITAL_POSTS = ("/shelves/digital/refresh", "/shelves/digital/exclude")


def digital_refresh():
    """None when a refresh is already running; else the new view (a failed read keeps the last good cache, see digital.refresh)."""
    if not DIGITAL_LOCK.acquire(blocking=False):
        return None
    try:
        return DG.refresh(A.DATA, A.newest_records(), A.RB_DB)
    finally:
        DIGITAL_LOCK.release()


def _stale(f, days=14):
    return time.time() - f.stat().st_mtime > days * 86400


def release_json(rid):
    """Discogs release, cached in art_cache/<id>.json (covers and clips both need it). Call with ART_LOCK held."""
    j = ART_DIR / f"{rid}.json"
    if j.exists():
        d = json.loads(j.read_text())
        if d.get("videos") or not _stale(j):
            return d
        try:                                  # no videos when it was read: someone may have added them on Discogs since
            d = A.discogs(f"/releases/{rid}")
        except Exception as e:
            print(f"release {rid} not read again: {e.__class__.__name__}", flush=True)
            j.touch()                         # the old copy counts as read now: the next try is in two weeks, not on every call
            return d
    else:
        d = A.discogs(f"/releases/{rid}")
    tmp = j.with_suffix(".tmp"); tmp.write_text(json.dumps(d)); tmp.replace(j)
    return d


def _norm(t):
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"\(\d+\)$", "", str(t).lower())).strip()


def _slug(t):
    return re.sub(r"[^a-z0-9]+", "-", _norm(t)).strip("-")


def _no_zeros(slug):
    """"mirror-01" and "mirror-1" are the same number: zeros in front are left out before comparing."""
    return re.sub(r"(^|-)0+(?=[0-9])", r"\1", slug)


def _slugs(t):
    """The ways Bandcamp may write a title in an address, likeliest first: "Can't" is "cant" (older pages: "can-t"), "Antón" is "anton" or "ant-n"."""
    t = str(t or "")
    plain = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    joined = lambda x: re.sub(r"['’‘`´]", "", x)
    return list(dict.fromkeys(_no_zeros(x) for x in filter(None, (_slug(joined(plain)), _slug(joined(t)), _slug(plain), _slug(t)))))


GUESS_SITES = 10                                   # Bandcamp addresses tried per record when Discogs links to none
_NO_NAME = re.compile(r"^(various|unknown artist|no artist|not on label|none)\b", re.I)
_NO_TITLE = re.compile(r"^((untitled|track|part|side|intro|outro|interlude)( ?[a-h]?\d+| [a-h]| [ivx]+)?|[a-h] ?\d?|\d+)$")


def _plain(t):
    """Accents left out: "Été" is "Ete"."""
    return "".join(c for c in unicodedata.normalize("NFKD", str(t or "")) if not unicodedata.combining(c))


def _words(t):
    """A title or name as a set of words, with "&", "w/" and "and" left out: "Xyloflux w/ Perm" fits "HAL & Perm - Xyloflux"."""
    t = _plain(t).lower().replace("w/", " ")
    return set(re.findall(r"[^\W_]+", re.sub(r"['’‘`´]|\(\d+\)\s*$", "", t))) - {"and", "with"}


def guessed_sites(d):
    """Bandcamp addresses made from the artist and label names of a Discogs release, likeliest first."""
    out = []
    for kind, ents in (("artist", d.get("artists") or []), ("label", d.get("labels") or [])):
        for e in ents[:3]:
            name = _norm(_plain(e.get("name")))
            if not name or _NO_NAME.match(name):
                continue
            out += [name.replace(" ", ""), name.replace(" ", "-")]
            if kind == "label":
                base = re.sub(r" (records|recordings|recs|music)$", "", name).replace(" ", "")
                out += [base, base + "records", base + "recordings"]
    return [h for h in dict.fromkeys(out) if re.fullmatch(r"[a-z0-9][a-z0-9-]{2,60}", h)][:GUESS_SITES]


def same_record(d, page_html):
    """Is this album page the release? A guessed address can belong to anyone with the same name, so the tracks decide."""
    m = re.search(r'data-tralbum="([^"]+)"', page_html)
    try:
        a = json.loads(html.unescape(m.group(1))) if m else {}
        theirs = [_words(t.get("title")) for t in a.get("trackinfo") or []]
    except (ValueError, AttributeError):
        return False
    mine = [_words(t.get("title")) for t in d.get("tracklist") or []
            if t.get("type_", "track") == "track" and not _NO_TITLE.match(_norm(t.get("title")))]
    mine, hits = [w for w in mine if w], 0
    for w in sorted(mine, key=len, reverse=True):  # each of their tracks answers for one of ours only: "Ghost" and "Ghost Notes" are not two hits on "Ghost Notes"
        i = next((i for i, x in enumerate(theirs) if w <= x), None)
        if i is not None:
            theirs.pop(i)
            hits += 1
    if not hits or hits < 0.75 * len(mine):
        return False
    if hits >= 2:
        return True
    artist = _words(a.get("artist"))
    return any(_words(x.get("name")) and not _NO_NAME.match(_norm(x.get("name"))) and _words(x.get("name")) <= artist for x in d.get("artists") or [])


def bandcamp_guess(d, get, skip, failed):
    """The player of this release on a guessed Bandcamp address, or "". Sites that did not answer are added to `failed`."""
    wants, tracks = _slugs(d.get("title", "")), [_slug(t.get("title", "")) for t in d.get("tracklist") or []]
    cats = [c.replace("-", "") for c in (_slug(x.get("catno", "")) for x in d.get("labels") or []) if len(c) >= 4 and re.search(r"\d", c)]

    def rank(slug):
        flat = slug.replace("-", "")
        return (8 * (slug in wants) + 4 * any(len(w) > 3 and w in slug for w in wants) + 4 * any(c in flat for c in cats)
                + 3 * any(len(t) > 5 and t in slug for t in tracks))
    def player(page):
        alb = re.search(r'EmbeddedPlayer/(?:v=2/)?album=(\d+)', page)
        if alb and same_record(d, page):
            return f"https://bandcamp.com/EmbeddedPlayer/album={alb.group(1)}/size=large/bgcol=ffffff/linkcol=d9482b/artwork=none/tracklist=true/transparent=true/"
        return ""
    for site in [s for s in guessed_sites(d) if s not in skip]:
        try:
            listing = get(f"https://{site}.bandcamp.com/music")
            if re.search(r"<title>\s*Client Challenge", listing, re.I):
                raise OSError("Bandcamp robot check")
            if found := player(listing):          # a one-album site: /music is that album's page
                return found
            albums = dict.fromkeys((h or site, p) for h, p in re.findall(r'(?:https://([a-z0-9-]+)\.bandcamp\.com)?(/album/[a-z0-9-]+)', listing))
            for host, path in sorted((x for x in albums if rank(x[1].split("/")[-1])), key=lambda x: -rank(x[1].split("/")[-1]))[:3]:
                if found := player(get(f"https://{host}.bandcamp.com{path}")):
                    return found
        except Exception as e:
            if _gone(e) or 300 <= (getattr(e, "code", None) or 0) < 400:
                continue                          # no such site, or one urllib cannot follow (its own domain): the same answer every time
            failed.append(site)                   # rate limit, robot check, timeout: stop asking, "not sure" is kept off the cache
            break
    return ""


class LookupIncomplete(Exception):
    """Some page could not be reached, so "no Bandcamp" is not certain: the answer must not be cached."""


def _gone(e):
    """HTTP 404/410: the page does not exist (a definite answer), unlike a timeout or a rate limit."""
    return getattr(e, "code", None) in (404, 410)


BC_UA = "labClaudio/1.0 +local"                   # fixed and generic: the Discogs user_agent setting may carry a contact address, Bandcamp never gets it
_BC_LAST = [0.0]
_BC_LOCK = threading.Lock()


def _bc_pace(gap=1.0):
    """Block until `gap` seconds passed since the last Bandcamp request (any thread)."""
    with _BC_LOCK:
        wait = gap - (time.time() - _BC_LAST[0])
        if wait > 0:
            time.sleep(wait)
        _BC_LAST[0] = time.time()


def public_https(url):
    """True when `url` is https and every address of its host is on the public internet (not this Mac, not the home network)."""
    import ipaddress
    import socket
    u = urlparse(str(url or ""))
    if u.scheme != "https" or not u.hostname or u.username or u.password:
        return False
    try:
        found = {a[4][0].split("%")[0] for a in socket.getaddrinfo(u.hostname, u.port or 443, type=socket.SOCK_STREAM)}
        return bool(found) and all(ipaddress.ip_address(a).is_global for a in found)
    except (OSError, ValueError):
        return False


class _PublicRedirect(urllib.request.HTTPRedirectHandler):
    """A label's Bandcamp page may send us to the label's own domain: fine. Never to plain http or to an address inside the home network."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not public_https(newurl):
            raise urllib.error.HTTPError(newurl, code, "redirect refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _bc_get(u, limit=3_000_000):
    """One paced Bandcamp page (same pacing and generic User-Agent as bandcamp_album)."""
    _bc_pace()
    web = urllib.request.build_opener(_PublicRedirect, urllib.request.HTTPSHandler(context=A.CTX))
    with web.open(urllib.request.Request(u, headers={"User-Agent": BC_UA}), timeout=20) as r:
        return r.read(limit).decode("utf-8", "replace")


def bandcamp_page_player(url, get=None):
    """{"embed", "tracks"} for the Bandcamp album or track page `url`, None when the page has no player (or the host is not Bandcamp: not fetched).
    Raises OSError when Bandcamp did not really answer (robot check page, timeout): that is not "no album", and nothing here tries to get around it."""
    u = urlparse(str(url or ""))
    host = (u.hostname or "").lower()
    if u.scheme != "https" or u.username or u.password or not (host == "bandcamp.com" or host.endswith(".bandcamp.com")):
        return None
    html = (get or _bc_get)(url)
    m = re.search(r'EmbeddedPlayer/(?:v=2/)?(album|track)=(\d+)', html)
    if not m:
        if re.search(r"<title>\s*Client Challenge", html, re.I):
            raise OSError("Bandcamp robot check")
        return None
    n = len(set(re.findall(r'"track_num"\s*:\s*(\d+)', html))) or (1 if m.group(1) == "track" else 0)
    return {"embed": f"https://bandcamp.com/EmbeddedPlayer/{m.group(1)}={m.group(2)}/size=large/bgcol=ffffff/linkcol=d9482b/artwork=none/tracklist=true/transparent=true/", "tracks": n}


def bandcamp_album(d, page=False):
    """Bandcamp embed URL for this Discogs release, or "" (page=True: the album page URL instead, for the cart helper; that path is strict: exact slug, else one single
    "title-..." candidate, else raises BL.Ambiguous when several fit; the preview path keeps the loose match). Looks only at the Bandcamp sites listed on the release's artist and
    label pages on Discogs, then those of the artist's members and aliases (bandcamp.com search sits behind a bot check, so it is not used) and matches the album by title.
    Raises LookupIncomplete when nothing was found but a Discogs or Bandcamp page failed (timeout, rate limit)."""
    failed = []
    import urllib.request
    def get(u):
        _bc_pace()                            # polite: at most one Bandcamp request a second
        return urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": BC_UA}), timeout=20, context=A.CTX).read().decode("utf-8", "replace")
    sites, related = [], []
    def add_sites(ents, into):
        for ent in ents:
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
            related.extend(prof.get("members", []) + prof.get("aliases", []))
            for u in prof.get("urls", []):
                m = re.match(r"https?://([a-z0-9-]+)\.bandcamp\.com", u.strip(), re.I)
                if m and m.group(1).lower() not in into:
                    into.append(m.group(1).lower())
    add_sites(d.get("artists", []) + d.get("labels", []), sites)
    wants = _slugs(d.get("title", ""))
    if not wants:
        return ""
    exact, prefixed = None, []
    def look(sites, strict=False, names=()):
        """The player of the first album that fits on these sites, or "" (strict: only the exact title)."""
        nonlocal exact
        for site in sites[:4]:
            try:
                page_html = get(f"https://{site}.bandcamp.com/music")
            except Exception as e:
                if not _gone(e):                  # a site that no longer exists is a real "no", not a failure
                    failed.append(site)
                continue
            # a label's /music page lists albums that live on the artists' own subdomains as absolute links: keep that host
            for host, path in dict.fromkeys(re.findall(r'(?:https://([a-z0-9-]+)\.bandcamp\.com)?(/album/[a-z0-9-]+)', page_html)):
                host = host or site
                slug = _no_zeros(path.split("/")[-1])
                if page:                          # the cart path: exact slug now, prefix matches only as a last resort (below)
                    if slug in wants:
                        exact = (host, path)
                        break
                    if slug.startswith(tuple(w + "-" for w in wants)) and (host, path) not in prefixed:
                        prefixed.append((host, path))
                    continue
                if any(slug == w or not strict and (slug.startswith(w + "-") or (len(w) > 5 and w in slug)) for w in wants):
                    try:
                        album_html = get(f"https://{host}.bandcamp.com{path}")
                        alb = re.search(r'EmbeddedPlayer/(?:v=2/)?album=(\d+)', album_html)
                        if alb and strict and not any(n in _norm(album_html) for n in names):
                            alb = None            # a member's page: the album must also name one of them, not just share the title
                    except Exception as e:
                        alb = None
                        if not _gone(e):
                            failed.append(host + path)
                    if alb:
                        return f"https://bandcamp.com/EmbeddedPlayer/album={alb.group(1)}/size=large/bgcol=ffffff/linkcol=d9482b/artwork=none/tracklist=true/transparent=true/"
            if exact:
                break
        return ""
    found = look(sites)
    if not found and not page:                # a duo or an alias often has no links of its own: its members' pages, exact title only
        more = []
        add_sites(list({x.get("resource_url"): x for x in related}.values())[:4], more)
        names = [n for n in (_norm(x.get("name") or "") for x in related if isinstance(x, dict)) if len(n) >= 3]
        found = look([x for x in more if x not in sites], strict=True, names=names)
        sites += more
    if not found and not page:                # Discogs links to no site that has it: try addresses made from the names, tracks must match
        found = bandcamp_guess(d, get, set(sites), failed)
    if found:
        return found
    if page and not exact and len(prefixed) > 1:
        raise BL.Ambiguous(", ".join(h + p for h, p in prefixed[:3]))
    if page and (exact or prefixed):
        host, path = exact or prefixed[0]
        try:
            if re.search(r'EmbeddedPlayer/(?:v=2/)?album=(\d+)', get(f"https://{host}.bandcamp.com{path}")):
                return f"https://{host}.bandcamp.com{path}"
        except Exception as e:
            if not _gone(e):
                failed.append(host + path)
    if failed:
        raise LookupIncomplete(", ".join(failed[:3]))
    return ""


def bandcamp_find(rid):
    """Album page URL on Bandcamp for one Discogs release, "" when it is not there; raises when not sure (see bandcamp_lookup)."""
    try:
        with ART_LOCK:
            d = release_json(rid)
    except Exception as e:
        if _gone(e):
            raise BL.NotFound(rid)
        raise
    return bandcamp_album(d, page=True)


def bandcamp_urls(ids):
    """GET /shelves/bandcamp: {discogs_id: {"url", "reason"}}, cached in DATA/shelf/bandcamp_cache.json."""
    return BL.lookup(ids, bandcamp_find, A.DATA / "shelf" / "bandcamp_cache.json")


def clips_for(rid):
    """{"bandcamp": embed url or "", "videos": [{id, title, duration}]} - Bandcamp first, Discogs YouTube videos as the fallback,
    then a YouTube search (only with a key). A saved answer is kept; "bc_done" says Bandcamp was asked and answered, so a later
    YouTube search does not ask Bandcamp again."""
    ART_DIR.mkdir(parents=True, exist_ok=True)
    f = ART_DIR / f"{rid}.clips.json"
    old = json.loads(f.read_text()) if f.exists() else None
    # "nothing found" is asked again after two weeks, or when a YouTube key was added since
    if old and (old.get("bandcamp") or old.get("videos") or not (_stale(f) or (YT.key() and not old.get("searched")))):
        return old
    with ART_LOCK:
        d = release_json(rid)
    vids = []
    for v in d.get("videos", []):
        m = re.search(r"(?:v=|youtu\.be/)([\w-]{11})", v.get("uri", ""))
        if m:
            vids.append({"id": m.group(1), "title": v.get("title", ""), "duration": v.get("duration", 0)})
    bc_known = bool(old and old.get("bc_done") and not _stale(f))
    try:
        bc, sure = (old.get("bandcamp", "") if bc_known else bandcamp_album(d)), True
    except Exception as e:                    # incomplete lookup or a bug: show the videos now, ask Bandcamp again next time
        print(f"bandcamp {rid}: {e.__class__.__name__}: {e}", flush=True)
        bc, sure = "", False
    out = {"bandcamp": bc, "videos": vids}
    if n_tracks := sum(1 for t in d.get("tracklist") or [] if t.get("type_", "track") == "track"):
        out["tracks"] = n_tracks               # how tall the Bandcamp player must be to show them all
    answered = True
    if sure and not bc and not vids and YT.key():
        try:
            out["videos"], out["searched"] = YT.find(d, YT.key()), True
            if out["videos"]:
                out["found"] = "youtube"      # not from Discogs: the page says so
        except YT.YouTubeError as e:          # limit reached or no answer: the search is asked again next time
            print(f"youtube {rid}: {e}", flush=True)
            answered = False
    if sure:                                  # Bandcamp answered: keep that even when the search did not finish
        out["bc_done"] = True
        tmp = f.with_name(f"{f.name}.{threading.get_ident()}.tmp")   # one temp file per thread: two requests never share it
        tmp.write_text(json.dumps(out))
        tmp.replace(f)                        # atomic: a reader sees the old file or the whole new one
    result = dict(out)
    if not sure or not answered:
        result["sure"] = False                # whoever keeps this answer should ask again later
    return result


def cover_for(rid):
    """Path of the cached cover thumbnail (fetched from Discogs on first use), or None."""
    import urllib.request
    ART_DIR.mkdir(parents=True, exist_ok=True)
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
    return A.BATCHES / dt.date.today().isoformat() / "selection"   # the ticked releases


def todays_pdf():
    return batch_dir() / A.PDF_NAME


def bpm_pdf():
    return batch_dir() / f"labels_{FORMAT['name']}_bpm.pdf"


def render_bpm_labels():
    """Same Docker image and mounts as arrivals.render_labels, with render_bpm.py (BPM label, same order)."""
    b = batch_dir()
    with open(b / "tracks.csv", newline="", encoding="utf-8") as fh:
        with_bpm = {r["discogs_id"] for r in csv.DictReader(fh) if (r.get("bpm") or "").strip()}
    ids = [i for i in (b / "order.txt").read_text().split() if i in with_bpm]
    if not ids:                                   # a BPM label with only empty circles is useless: make none
        return subprocess.CompletedProcess([], 1, "No BPM known for the selected tracks: no BPM labels made.\n", "")
    (b / "order_bpm.txt").write_text("\n".join(ids) + "\n")        # only the releases that have a BPM (written in place: Docker mount)
    if C.get("labels", "renderer") == "native":
        env = dict(os.environ, LABEL_W=str(FORMAT["width"]), LABEL_H=str(FORMAT["height"]), LABELS_RELEASE=FORMAT["release_dir"],
                   BPM_GEN=FORMAT["bpm_generator"])
        rel = A.render_arg(b)
        return subprocess.run([sys.executable, "arrivals/render_bpm.py", f"{rel}/tracks.csv", A.render_arg(A.SHEET),
                               f"{rel}/collection.csv", f"{rel}/order_bpm.txt", A.render_arg(bpm_pdf())],
                              capture_output=True, text=True, cwd=A.ROOT, env=env)
    rel = A.render_arg(b, docker=True)
    cmd = ["docker", "run", "--rm", *A.docker_mounts(), "-w", "/labels",
           "-e", f"LABEL_W={FORMAT['width']}", "-e", f"LABEL_H={FORMAT['height']}", "-e", f"LABELS_RELEASE={FORMAT['release_dir']}",
           "-e", f"BPM_GEN={FORMAT['bpm_generator']}", C.get("labels", "docker_image"),
           "python3", "arrivals/render_bpm.py", f"{rel}/tracks.csv", A.render_arg(A.SHEET, docker=True),
           f"{rel}/collection.csv", f"{rel}/order_bpm.txt", A.render_arg(bpm_pdf(), docker=True)]
    return subprocess.run(cmd, capture_output=True, text=True)


COLL_CACHE = A.DATA / "arrivals" / "collection_cache.json"   # the whole collection (all pages), for search; git-ignored, rebuilt from Discogs
COLL_MAX_AGE = 6 * 3600                       # older than this: still served, refreshed in the background
COLL_RETRY_AFTER = 300                        # after a failed build, no automatic retry for 5 minutes (?refresh=1 retries now)
COLL_BUILD = {"running": False, "done": 0, "pages": 0, "error": "", "setup": False, "failed_at": 0}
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
    if demo.ON:                                    # the collection that came with the copy is all there is
        return
    with COLL_BUILD_LOCK:
        if COLL_BUILD["running"]:
            return
        if not force and COLL_BUILD["error"] and dt.datetime.now().timestamp() - COLL_BUILD["failed_at"] < COLL_RETRY_AFTER:
            return
        COLL_BUILD.update(running=True, done=0, pages=0, error="", setup=False)

    def run():
        try:
            build_collection_cache()
        except (Exception, SystemExit) as e:       # SystemExit: arrivals.py stops that way when there is no Discogs login
            msg, _, setup = plain_error(e)
            COLL_BUILD.update(error=msg, setup=setup, failed_at=dt.datetime.now().timestamp())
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
        return {"state": "building", "done": COLL_BUILD["done"], "pages": COLL_BUILD["pages"], "error": COLL_BUILD["error"],
                "setup": bool(COLL_BUILD.get("setup"))}
    info = bpm_summary()
    items, seen = [], set()
    for it in d.get("items", []):
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        st = info.get(str(it["id"]))
        items.append(dict(it, recorded=st is not None, tracks=st["n"] if st else 0, with_bpm=st["have"] if st else 0,
                          worst=st["worst"] if st else None, lo=st.get("lo") if st else None, hi=st.get("hi") if st else None,
                          rpm=st.get("rpm", "") if st else "", best=bool(st) and A.BS.rank(st["worst"]) >= A.BS.BEST))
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
    if demo.ON:
        JOBS[job] = {"state": "local", "msg": "kept on this Mac: writing to Discogs is off in this demo copy"}
        return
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
    out, seen = [], set()
    for v in values or []:
        s = str(v).strip() if v is not None else ""
        if s.isdigit() and s.isascii() and s not in seen:
            seen.add(s)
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


DESIGN_FILES = {                                    # url path -> (file in ui/, content type). See DESIGN.md
    "/ui/sound.css": ("sound.css", "text/css; charset=utf-8"),
    "/ui/shell.js": ("shell.js", "text/javascript; charset=utf-8"),
    "/ui/logo.svg": ("logo.svg", "image/svg+xml"),
    "/ui/covers.js": ("covers.js", "text/javascript; charset=utf-8"),     # cover wall + flick view (Collection now, Shelves later)
    "/ui/covers.css": ("covers.css", "text/css; charset=utf-8"),
    "/ui/records.js": ("records.js", "text/javascript; charset=utf-8"),     # BPM as a range, ready-made BPM filters, what the pitch fader reaches (pure, node-tested)
    "/ui/queue.js": ("queue.js", "text/javascript; charset=utf-8"),     # the rules of "Playing next" (pure, node-tested)
    "/ui/yt.html": ("yt.html", "text/html; charset=utf-8"),     # YouTube at localhost: it refuses many videos to a page at 127.0.0.1
    "/ui/player.js": ("player.js", "text/javascript; charset=utf-8"),
    "/ui/search.js": ("search.js", "text/javascript; charset=utf-8"),
    "/ui/shelf-filter.js": ("shelf-filter.js", "text/javascript; charset=utf-8"),     # filters, BPM parsing, selection, move preview (pure, node-tested)
    "/ui/shelf-digital.js": ("shelf-digital.js", "text/javascript; charset=utf-8"),     # Digital column logic + Bandcamp helpers (pure, node-tested)
    "/ui/shelf-digital-ui.js": ("shelf-digital-ui.js", "text/javascript; charset=utf-8"),     # its page glue
    "/ui/layouts.css": ("layouts.css", "text/css; charset=utf-8"),     # Classic and One desk (picker in shell.js)
    "/ui/desk.js": ("desk.js", "text/javascript; charset=utf-8"),     # One desk: shelves and to-do on the left, the open record on the right
    "/ui/tempo-map.js": ("tempo-map.js", "text/javascript; charset=utf-8"),     # Tempo map of Collection (pure part node-tested)
    "/ui/tempo-map.css": ("tempo-map.css", "text/css; charset=utf-8"),
    "/ui/what-next.js": ("what-next.js", "text/javascript; charset=utf-8"),     # "What next?": tracks that can follow one track (pure part node-tested)
    "/ui/what-next.css": ("what-next.css", "text/css; charset=utf-8"),
    "/ui/nav.css": ("nav.css", "text/css; charset=utf-8"),     # section colours + nav bar only (app.html, setup.html keep their own look)
    "/ui/looks.css": ("looks.css", "text/css; charset=utf-8"),     # the looks people can choose; the picker is in shell.js
    "/ui/demo.js": ("demo.js", "text/javascript; charset=utf-8"),          # the demo copy only (demo.py)
    **{f"/ui/fonts/{n}.woff2": (f"fonts/{n}.woff2", "font/woff2") for n in ("archivo", "archivo-ext", "saira", "saira-ext", "courier-prime", "courier-prime-bold")},
    "/design": ("design-preview.html", "text/html; charset=utf-8"),
    "/shelves/setup": ("shelf-setup.html", "text/html; charset=utf-8"),     # the shelving setup wizard
    "/ui/shelf-setup.js": ("shelf-setup.js", "text/javascript; charset=utf-8"),
    "/ui/shelf-bandcamp.js": ("shelf-bandcamp.js", "text/javascript; charset=utf-8"),     # "Add to Bandcamp cart" dialog (pure helpers node-tested)
}


TRACKER_FILES = {                                   # /ui/tracker/<name> -> content type (fixed allow-list: no user path ever reaches the disk)
    "arrivals.html": "text/html; charset=utf-8",
    "totals.html": "text/html; charset=utf-8",
    "settings.html": "text/html; charset=utf-8",
    "api.js": "text/javascript; charset=utf-8",          # the gs() shim
    "sync-view.js": "text/javascript; charset=utf-8",     # News page: what to say while checking Gmail
    "backfill-view.js": "text/javascript; charset=utf-8", # News page: load one more month of history
    "juno-clips.js": "text/javascript; charset=utf-8",    # News page: find Juno preview clips
    "vinylfuture-clips.js": "text/javascript; charset=utf-8", # News page: find Vinylfuture preview clips
    "preload-queue.js": "text/javascript; charset=utf-8", # News page: prepare next cards, autoplay next
    "first-run.js": "text/javascript; charset=utf-8",     # the new-user checklist
    "setup-card.js": "text/javascript; charset=utf-8",   # "Email access is not set up yet" card
    "inbox-keys.js": "text/javascript; charset=utf-8",
    "time-filter.js": "text/javascript; charset=utf-8",
    "totale-view.js": "text/javascript; charset=utf-8",   # rules of the paste-a-totale review
}
MAX_TRACKER_BODY = 1024 * 1024                      # POST /tracker/api (settings, a box of records): 1 MB


def tracker_api():
    """The tracker's Api (tracker/service.py), imported on first use so the labels app never depends on it at start."""
    root = str(HERE.parent)
    if root not in sys.path:
        sys.path.append(root)
    from tracker import service
    api = service.get_api()
    if api.discogs is None:                             # previews for shops without clips: Discogs videos and Bandcamp, with this app's token and pacing
        api.discogs, api.clips = tracker_discogs, clips_for
        api.bandcamp_player = bandcamp_page_player
        if demo.ON:
            try:
                api.found = json.loads((Path(A.DATA) / "news_sources.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
    return api


def tracker_discogs(path, params=None):
    with ART_LOCK:                                      # one Discogs call at a time, paced
        return A.discogs(path, params=params)


def plain_error(e):
    """An exception -> (message a person can act on, HTTP code, is it a setup problem). The technical text goes to the log and to
    the answer's "detail" field, never as the main message."""
    import socket
    import urllib.error
    if isinstance(e, demo.Off):
        return str(e), 403, False
    if isinstance(e, SystemExit):
        raw = str(e.code) if e.code not in (None, 0) else "the request was stopped"
        if raw.startswith(("No Discogs token", "No Discogs username")):
            return ("soundClaudio does not have your Discogs login yet. Open the setup page (soundClaudio menu > Discogs setup, "
                    "or http://127.0.0.1:%d/setup) and paste your Discogs token." % PORT), 503, True
        return raw, 503, True
    if isinstance(e, urllib.error.HTTPError):
        if e.code in (401, 403):
            return "Discogs did not accept the saved token. Open the setup page and paste a new token.", 502, True
        if e.code == 429:
            return "Discogs says there were too many requests. Wait a minute and try again.", 503, False
        if e.code == 404:
            return "Discogs does not know that release. Check the number.", 404, False
        if e.code >= 500:
            return f"Discogs is having trouble right now (error {e.code}). Try again in a few minutes.", 502, False
    if isinstance(e, (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError)):
        return "soundClaudio could not reach Discogs. Check the internet connection and try again.", 503, False
    return f"{e.__class__.__name__}: {e}", 500, False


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
        if ctype.startswith("text/html"):
            data = demo.page(data)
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
        except (SystemExit, Exception) as e:   # anything a route did not catch itself
            msg, code, setup = plain_error(e)
            detail = str(e.code) if isinstance(e, SystemExit) else f"{e.__class__.__name__}: {e}"
        sys.stderr.write(f"{self.command} {self.path} -> {code}: {detail}\n")
        try:
            self._headers_buffer = []          # drop a half-built response so only one status line goes out
            self.send({"error": msg, "detail": detail, "setup": setup}, code=code)
        except Exception:                      # headers were already sent: nothing more we can do for this request
            pass

    def fail(self, e, code=502, **extra):
        """A route caught an exception itself: answer in plain words (plain_error), technical text in "detail", status `code`."""
        msg, _, setup = plain_error(e)
        detail = str(e.code) if isinstance(e, SystemExit) else f"{e.__class__.__name__}: {e}"
        sys.stderr.write(f"{self.command} {self.path} -> {code}: {detail}\n")
        return self.send(dict({"error": msg, "detail": detail, "setup": setup}, **extra), code=code)

    def do_GET(self):
        return self._guard(self._get)

    def do_POST(self):
        return self._guard(self._post)

    def _get(self):
        path = urlparse(self.path).path
        if path == "/ping":
            return self.send({"ok": True, "app": venvs.APP, "aliases": venvs.APP_ALIASES, "features": venvs.FEATURES + ["tracker"], "version": VERSION, "api": API_VERSION,
                              "capabilities": CAPABILITIES, "generator": GENERATOR, **({"demo": True} if demo.ON else {})})
        if path == "/missing":
            return self.missing()
        if path == "/bpm/tracks":              # BPM editor: every track of ?ids= with the BPM the label would print
            ids = set(clean_ids((parse_qs(urlparse(self.path).query).get("ids") or [""])[0].split(",")))
            try:
                return self.send({"tracks": A.effective_tracks(A.rows_for_ids(ids, no_mb=True), A.load_overrides())})
            except Exception as e:
                return self.fail(e)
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
                return self.fail(e)
        if path == "/bpm/push":                # state of a background Discogs write (job id from /bpm/save)
            job = (parse_qs(urlparse(self.path).query).get("job") or [""])[0]
            return self.send(JOBS.get(job, {"state": "unknown", "msg": "no such job (the service may have restarted)"}))
        if path in ("/tracker", "/tracker/"):
            return self.send((HERE / "ui" / "tracker" / "tracker.html").read_bytes(), "text/html; charset=utf-8")
        if path.startswith("/ui/tracker/"):
            ctype = TRACKER_FILES.get(path[len("/ui/tracker/"):])      # exact names only: "..", "/" and unknown names are not in the table
            if ctype is None:
                return self.send({"error": "not found"}, code=404)
            return self.send((HERE / "ui" / "tracker" / path[len("/ui/tracker/"):]).read_bytes(), ctype)
        if path == "/shelves":
            return self.send((HERE / "ui" / "shelves.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/shelves/data":
            try:
                return self.send(shelves_data())
            except Exception as e:
                return self.send({"error": f"{e.__class__.__name__}: {e}"}, code=500)
        if path == "/shelves/digital":
            return self.send(DG.view(A.DATA))
        if path == "/pairings":                # tracks marked as a good pairing (What next?)
            try:
                return self.send({"pairs": PR.load(A.DATA)})
            except ValueError as e:
                return self.send({"error": str(e)}, code=409)
        if path == "/shelves/layout":
            try:
                lay = SL.load(A.DATA)
            except ValueError as e:
                return self.send({"error": f"shelf_layout.json: {e}"}, code=500)
            return self.send(lay) if lay is not None else self.send({"error": "no shelf layout yet", "needs_setup": True}, code=404)
        if path == "/shelves/clips":
            rid = re.sub(r"\D", "", (parse_qs(urlparse(self.path).query).get("id") or [""])[0])
            try:
                return self.send(clips_for(rid) if rid else {"bandcamp": "", "videos": []})
            except Exception as e:
                return self.fail(e, bandcamp="", videos=[])
        if path == "/shelves/bandcamp":        # album pages on Bandcamp for ?ids= (the "add to cart" helper); slow on a cold cache
            o = self.headers.get("Origin", "")
            if o and not SELF_ORIGIN.match(o):  # it makes outgoing requests: only this app's own pages may ask
                return self.send({"error": "origin not allowed"}, code=403)
            return self.send(bandcamp_urls((parse_qs(urlparse(self.path).query).get("ids") or [""])[0].split(",")))
        if path == "/shelves/art":
            rid = re.sub(r"\D", "", (parse_qs(urlparse(self.path).query).get("id") or [""])[0])
            f = cover_for(rid) if rid else None
            if not f:
                return self.send({"error": "no cover"}, code=404)
            return self.send(f.read_bytes(), "image/jpeg")
        if path == "/setup":
            return self.send((HERE / "ui" / "setup.html").read_bytes(), "text/html; charset=utf-8")
        if path == "/setup/state":
            return self.send(setup_state())
        if path == "/ui/tap.js":                 # tap tempo maths for the BPM step (also used by the tests)
            return self.send((HERE / "ui" / "tap.js").read_bytes(), "text/javascript; charset=utf-8")
        if path in DESIGN_FILES:                 # shared look: tokens + motifs, nav bar, logo marks, preview page (fixed allow-list, no user path)
            name, ctype = DESIGN_FILES[path]
            return self.send((HERE / "ui" / name).read_bytes(), ctype)
        if path in ("/", "/index.html", "/collection", "/print", "/make") and (HERE / "ui" / "app.html").exists():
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
                return self.fail(e)
        if path == "/api/collection":
            q = parse_qs(urlparse(self.path).query)
            try:
                return self.send(enrich(collection(int((q.get("page") or ["1"])[0]))))
            except Exception as e:
                return self.fail(e)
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
            if p.returncode == 0:
                return self.send(json.loads(p.stdout.strip().splitlines()[-1]))
            last = (p.stderr.strip().splitlines() or ["error"])[-1]
            if last.startswith(("No Discogs token", "No Discogs username")):     # no login yet: plain words + setup:true, raw text in "detail"
                return self.fail(SystemExit(last), code=503)
            return self.send({"error": last}, code=200)
        except Exception as e:
            return self.send({"error": f"{e.__class__.__name__}: {e}"})

    def body_length(self):
        """Content-Length as a non-negative int (missing = 0); None after answering 400 when it is negative or not a number."""
        raw = (self.headers.get("Content-Length") or "0").strip()
        if not (raw.isascii() and raw.isdigit()):
            self.send({"error": "bad Content-Length"}, code=400)
            return None
        return int(raw)

    def bpm_analyze(self):
        """Body = a WAV clip recorded in the page. bpm-listen (own venv) turns it into a BPM guess; the clip is deleted."""
        n = self.body_length()
        if n is None:
            return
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
        n = self.body_length()
        if n is None:
            return
        req = json.loads(self.rfile.read(n) or b"{}")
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
        n = self.body_length()
        if n is None:
            return
        req = json.loads(self.rfile.read(n) or b"{}")
        did, sides = re.sub(r"\D", "", str(req.get("id", ""))), req.get("sides")
        ok = isinstance(sides, dict) and sides and all(re.fullmatch(r"[A-Za-z*]", str(k)) and v in RS.SPEEDS for k, v in sides.items())
        if not did or not ok:
            return self.send({"ok": False, "error": "invalid id or sides"}, code=400)
        path = A.RPM_SIDES
        data = RS.read(str(path))
        data.setdefault(did, {}).update({k.upper(): v for k, v in sides.items()})
        with LOCK:
            RS.write(str(path), data)
        return self.send({"ok": True})

    def setup_token(self):
        """{token, format?, check_only?}: ask Discogs whose token it is; unless check_only, save it and the username + label size.
        The token is never echoed back, logged or put in an error message."""
        n = self.body_length()
        if n is None:
            return
        if not 0 < n <= MAX_SETUP_BODY:
            return self.send({"ok": False, "error": "bad request body"}, code=400)
        try:
            req = json.loads(self.rfile.read(n))
            token = str(req.get("token") or "").strip()
        except Exception:
            return self.send({"ok": False, "error": "bad request body"}, code=400)
        fmt = str(req.get("format") or C.CFG["labels"].get("format") or "89x36")
        if fmt not in C.FORMATS:
            return self.send({"ok": False, "error": f"label size must be one of {', '.join(C.FORMATS)}"}, code=400)
        if not TOKEN_OK.fullmatch(token):
            return self.send({"ok": False, "error": "That does not look like a Discogs token (letters and digits only)"}, code=400)
        W, _ = _setup_mods()
        user, msg = W.check_token(token)
        if not user:
            return self.send({"ok": False, "error": msg}, code=400)
        if req.get("check_only"):
            return self.send({"ok": True, "user": user, "saved": False})
        try:
            target = save_setup(token, user, fmt)
        except Exception as e:
            return self.send({"ok": False, "error": f"could not save the settings ({e.__class__.__name__}: {e})"}, code=500)
        print(f"setup: Discogs user {user} and label size {fmt} saved in {target}", flush=True)
        return self.send({"ok": True, "user": user, "saved": True, "format": fmt})

    def setup_youtube(self):
        """{key}: check it with YouTube, then keep it in the macOS Keychain. The key is never echoed back, logged or put in an error message."""
        n = self.body_length()
        if n is None:
            return
        try:
            k = str(json.loads(self.rfile.read(n))["key"]).strip() if 0 < n <= MAX_SETUP_BODY else ""
        except Exception:
            k = ""
        if not YT.KEY_OK.fullmatch(k):
            return self.send({"ok": False, "error": "That does not look like a YouTube key. It is about 39 letters and digits."}, code=400)
        try:
            YT.check(k)
            YT.save_key(k)
        except YT.YouTubeError as e:
            return self.send({"ok": False, "error": str(e)}, code=400)
        except Exception as e:
            return self.send({"ok": False, "error": f"The key could not be saved ({e.__class__.__name__})."}, code=500)
        return self.send({"ok": True})

    def shelf_post(self, path):
        """Shelf layout / plan / move / undo. Only the pages this server serves itself (strict origin, then this host and port):
        they change the user's plan, so no Apps Script page or hub site may call them."""
        if not (self.origin_ok(strict=True) and SELF_ORIGIN.match(self.headers.get("Origin", ""))):
            return self.send({"error": "origin not allowed"}, code=403)
        n = self.body_length()
        if n is None:
            return
        if n > MAX_SHELF_BODY:
            return self.send({"error": "request too large"}, code=413)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.send({"error": "bad request body"}, code=400)
        try:
            if path == "/shelves/layout":
                return self.send(shelf_layout_save(body))
            if path == "/shelves/plan":
                return self.send(shelf_plan(body.get("apply") is True))
            if path == "/shelves/move":
                ids = clean_ids(body.get("ids")) if isinstance(body.get("ids"), list) else []
                if not ids:
                    return self.send({"error": "no release ids"}, code=400)
                return self.send(shelf_move(ids, str(body.get("cube", "")), body.get("apply") is True))
            res = shelf_undo()
            return self.send(res) if res else self.send({"error": "nothing to undo"}, code=409)
        except LookupError as e:                    # no layout yet
            return self.send({"error": str(e), "needs_setup": True}, code=409)
        except (FileNotFoundError, FileExistsError) as e:   # no records file yet / an undo backup is gone
            return self.send({"error": str(e)}, code=409)
        except ValueError as e:                     # a bad layout, cube or id list: say why
            return self.send({"error": str(e)}, code=400)

    def pairings_post(self):
        """Mark / unmark a good pairing {a, b, on}. Same guard as shelf_post: only this server's own pages."""
        if not (self.origin_ok(strict=True) and SELF_ORIGIN.match(self.headers.get("Origin", ""))):
            return self.send({"error": "origin not allowed"}, code=403)
        n = self.body_length()
        if n is None:
            return
        if n > MAX_SHELF_BODY:
            return self.send({"error": "request too large"}, code=413)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict) or not isinstance(body.get("on"), bool):
                raise ValueError
        except ValueError:
            return self.send({"error": "bad request body"}, code=400)
        try:
            return self.send({"pairs": PR.mark(A.DATA, body.get("a"), body.get("b"), body["on"])})
        except ValueError as e:
            return self.send({"error": str(e)}, code=409 if "pairings.json" in str(e) else 400)

    def digital_post(self, path):
        """Refresh the digital index / exclude releases from it. Same rule as shelf_post: only this server's own pages."""
        if not (self.origin_ok(strict=True) and SELF_ORIGIN.match(self.headers.get("Origin", ""))):
            return self.send({"error": "origin not allowed"}, code=403)
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_SHELF_BODY:
            return self.send({"error": "request too large"}, code=413)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self.send({"error": "bad request body"}, code=400)
        if path == "/shelves/digital/refresh":
            res = digital_refresh()
            return self.send(res) if res is not None else self.send({"error": "a refresh is already running"}, code=409)
        ids = clean_ids(body.get("ids")) if isinstance(body.get("ids"), list) else []
        if not ids or not isinstance(body.get("exclude"), bool):
            return self.send({"error": "expected {ids: [release ids], exclude: true|false}"}, code=400)
        excluded = DG.set_excluded(A.DATA, ids, body["exclude"])
        return self.send(dict(DG.view(A.DATA), excluded=excluded))

    def tracker_post(self):
        """The tracker pages' door: {fn, args} in, Api.handle's {ok, result} / {ok: false, error} out (HTTP 200 for both).
        Only this server's own pages (strict origin, then this host and port): it changes the user's tracker."""
        if not (self.origin_ok(strict=True) and SELF_ORIGIN.match(self.headers.get("Origin", ""))):
            return self.send({"error": "origin not allowed"}, code=403)
        n = self.body_length()
        if n is None:
            return
        if n > MAX_TRACKER_BODY:
            return self.send({"error": "request too large"}, code=413)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:                                  # includes bad UTF-8 and bad JSON
            return self.send({"error": "bad request body"}, code=400)
        if demo.tracker_off(body):
            return self.send({"ok": False, "error": demo.NOTE})
        if body.get("fn") in MAIL_SECRET_FNS and not is_local_client(self.client_address):
            return self.send({"error": "this call is only accepted from this Mac"}, code=403)     # the Gmail password: loopback only
        try:
            api = tracker_api()
        except Exception as e:                              # no database (bad folder, newer schema ...): say so, never a traceback
            sys.stderr.write(f"POST /tracker/api: tracker database not ready: {e.__class__.__name__}: {e}\n")
            return self.send({"ok": False, "error": "The tracker database could not be opened. Check the soundClaudio log."})
        return self.send(api.handle(body))

    def _post(self):
        path = urlparse(self.path).path
        if demo.post_off(path):
            return self.send({"ok": False, "error": demo.NOTE}, code=403)
        if path == "/tracker/api":
            return self.tracker_post()
        if path in DIGITAL_POSTS:
            return self.digital_post(path)
        if path in ("/shelves/layout", "/shelves/plan", "/shelves/move", "/shelves/undo"):
            return self.shelf_post(path)
        if path == "/pairings":
            return self.pairings_post()
        if path not in ("/labels", "/bpm/analyze", "/bpm/save", "/rpm/save", "/collection/add", "/setup/token", "/setup/youtube"):
            return self.send({"error": "not found"}, code=404)
        if not self.origin_ok(strict=(path in ("/collection/add", "/setup/token", "/setup/youtube"))):
            return self.send({"error": "origin not allowed"}, code=403)
        if path in ("/setup/token", "/setup/youtube"):
            if not SELF_ORIGIN.match(self.headers.get("Origin", "")):      # only the setup page served by this server
                return self.send({"error": "origin not allowed"}, code=403)
            return self.setup_token() if path == "/setup/token" else self.setup_youtube()
        if path == "/bpm/analyze":
            return self.bpm_analyze()
        if path == "/bpm/save":
            return self.bpm_save()
        if path == "/rpm/save":
            return self.rpm_save()
        if path == "/collection/add":         # only after the user confirmed on the page
            n = self.body_length()
            if n is None:
                return
            try:
                req = json.loads(self.rfile.read(n) or b"{}")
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
        n = self.body_length()
        if n is None:
            return
        try:
            req = json.loads(self.rfile.read(n) or b"{}")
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


# ---------------------------------------------------------------- first run (/setup)
SETUP_LOCK = threading.Lock()
MAX_SETUP_BODY = 4096
TOKEN_OK = re.compile(r"[A-Za-z0-9]{8,200}")      # what arrivals.token() can read back (letters and digits)


def _setup_mods():
    """setup_wizard (token check, atomic writes) and macapp/firstrun (what is missing), imported on first use: the service keeps
    working in an install that lacks one of them (e.g. macapp/ is not in every package)."""
    for d in (A.ROOT / "installer", A.ROOT / "macapp"):
        if str(d) not in sys.path:
            sys.path.append(str(d))
    import setup_wizard
    import firstrun
    return setup_wizard, firstrun


def settings_target(file=None, home=None):
    """The settings file /setup/token writes: the one the config reads (labclaudio_config.FILE) when it can be written there,
    else ~/.config/soundClaudio/labClaudio/labclaudio.toml (the program folder may sit read-only inside the Mac app; venvs.toml_file
    reads that file when the program folder has none). An existing file that cannot be written is an error, not a silent switch."""
    f = Path(file or C.FILE)
    if f.exists():
        if not os.access(f, os.W_OK):
            raise PermissionError(f"the settings file {f} cannot be written")
        return f
    if os.access(f.parent, os.W_OK) and ".app/" not in str(f):
        return f
    return venvs.config_dir(home) / venvs.TOML_NAME


def reload_settings(path):
    """Read the settings file again and update what this process cached at import: labclaudio_config.CFG/FILE, arrivals.USER,
    the label format. Subprocesses (arrivals.py run/gaps/...) read the file themselves."""
    global FORMAT, GENERATOR
    new = C.load(path)
    C.FILE = Path(path)
    C.CFG.update(new)                                  # replace first, drop stale keys after: a request thread never sees an empty config
    for k in [k for k in C.CFG if k not in new]:
        C.CFG.pop(k, None)
    A.USER = os.environ.get("DISCOGS_USER") or C.get("discogs", "user")
    FORMAT = C.label_format()
    GENERATOR = FORMAT["generator"]
    A.PDF_NAME = f"labels_{FORMAT['name']}.pdf"
    COLL_BUILD.update(error="", setup=False, failed_at=0)   # a new login: load the collection again at once


def setup_state():
    if demo.ON:
        return {"needs_setup": False, "has_token": False, "user": "", "data": str(C.DATA), "format": str(C.CFG["labels"].get("format", "")),
                "has_youtube": False, "demo": True}
    W, F = _setup_mods()
    cfg = C.CFG
    return {"needs_setup": F.needs_setup(data=C.DATA, cfg=cfg), "has_token": F.has_token(cfg), "user": F.discogs_user(cfg),
            "data": str(C.DATA), "format": str(cfg["labels"].get("format", "")), "has_youtube": bool(YT.key())}


def save_setup(token, user, fmt, home=None):
    """Token -> config dir discogs.yaml (mode 600, atomic, old file backed up); user, token_file and format -> the settings file
    (atomic, backed up); then reload in this process. Returns the settings file written. The token is never logged."""
    W, _ = _setup_mods()
    with SETUP_LOCK:
        cfgdir = venvs.config_dir(home)
        tokfile = cfgdir / venvs.TOKEN_NAME
        W.atomic_write(tokfile, W.token_line(token), 0o600)
        os.chmod(cfgdir, 0o700)
        target = settings_target(home=home)
        example = A.ROOT / venvs.EXAMPLE_NAME
        text = target.read_text(encoding="utf-8") if target.exists() else (example.read_text(encoding="utf-8") if example.exists() else "")
        text = W.set_toml_value(text, "discogs", "user", W.toml_quote(user))
        text = W.set_toml_value(text, "discogs", "token_file", W.toml_quote(str(tokfile)))
        text = W.set_toml_value(text, "labels", "format", W.toml_quote(fmt))
        if C.in_app(A.ROOT):                       # the Mac app has no Docker: draw labels with its own Python + legacy/fonts
            text = W.set_toml_value(text, "labels", "renderer", W.toml_quote("native"))
        W.atomic_write(target, text)
        reload_settings(target)
        return target


def exit_with_parent():
    """Started by the Mac app with LABCLAUDIO_EXIT_WITH_PARENT=1 and a pipe on stdin: when the app goes away (quit, crash,
    kill -9) the pipe closes and this server stops too, so no orphan keeps the port."""
    def watch():
        try:
            while sys.stdin.buffer.read(1024):
                pass
        finally:
            os._exit(0)
    threading.Thread(target=watch, daemon=True, name="exit-with-parent").start()


def main():
    if os.environ.get("LABCLAUDIO_EXIT_WITH_PARENT") == "1":
        exit_with_parent()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"labels service: http://127.0.0.1:{PORT}  (Ctrl-C to stop)")
    srv.serve_forever()


if __name__ == "__main__":
    main()
