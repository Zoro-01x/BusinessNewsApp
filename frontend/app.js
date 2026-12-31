import {migrateLegacy,readStore,writeStore,createProject,addStory,addNote,projectStories,projectNotes} from "./lib/projects-store.mjs";
import {searchStories} from "./lib/search.mjs";
import {cleanSummaryText} from "./lib/summary-clean.mjs";
import {startFeedMeasurement,flushFeedImpressions,trackStoryOpen} from "./lib/measurement.js";
import {sizedImage,imageSrcSet} from "./lib/image-url.mjs";
import {parseStoryPath,parseHashRoute,storyUrl} from "./lib/story-route.mjs";

const API=localStorage.getItem("bn.api")||(location.protocol==="http:"||location.protocol==="https:"?location.origin:"https://business-news-app.vercel.app");
const app=document.getElementById("app"),sheetRoot=document.getElementById("sheetRoot"),toastEl=document.getElementById("toast");
const state={view:"feed",stories:[],categories:[],sources:[],activeCategory:null,feedCache:{},feedLoading:null,categoryTicks:new Set(),source:"",range:"",query:"",searchResults:[],searchState:"idle",searchTimer:null,searchSeq:0,projectId:null,storyId:null,returnView:"feed",store:readStore(),migration:null,snapshotMaxId:null,storyCache:{},detailSeq:0};
if("scrollRestoration" in history)history.scrollRestoration="manual";
const $=(sel,root=document)=>root.querySelector(sel);
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const dateValue=v=>{const raw=String(v||"").trim();if(!raw)return null;const normalized=/^\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}:\\d{2}$/.test(raw)?raw.replace(" ","T")+"Z":raw;const d=new Date(normalized);return Number.isNaN(d.getTime())?null:d};const fmt=v=>{const d=dateValue(v);if(!d)return"";const m=Math.max(0,Math.floor((Date.now()-d.getTime())/60000));return m<1?"just now":m<60?m+" min ago":m<1440?Math.floor(m/60)+" hr ago":Math.floor(m/1440)+" days ago"};
const meta=s=>[s.source_name,s.category_name,fmt(s.published_at||s.created_at)].filter(Boolean).join(" · ");
const title=s=>s.headline||"Untitled";
const summary=s=>cleanSummaryText(s.summary_60||"",s.author)||"Summary unavailable.";
const DEFAULT_TITLE="wordds. — Business news in 60 wordds";
const DEFAULT_DESCRIPTION="Business news in 60 wordds. Updated automatically for busy people.";
function upsertMetaTag(kind,key,content){let el=document.head.querySelector("meta["+kind+"=\""+key+"\"]");if(!el){el=document.createElement("meta");el.setAttribute(kind,key);document.head.appendChild(el)}if(content==null)el.removeAttribute("content");else el.setAttribute("content",content)}
function upsertCanonical(href){let el=document.head.querySelector("link[rel=\"canonical\"]");if(!el){el=document.createElement("link");el.setAttribute("rel","canonical");document.head.appendChild(el)}el.setAttribute("href",href)}
function applyPageMeta(story){
 if(story&&story.id){
  const head=title(story),desc=summary(story),url=location.origin+storyUrl(story.id);
  document.title=head+" — wordds.";
  upsertMetaTag("name","description",desc);
  upsertMetaTag("property","og:title",head+" — wordds.");
  upsertMetaTag("property","og:description",desc);
  upsertMetaTag("property","og:url",url);
  upsertMetaTag("name","twitter:title",head+" — wordds.");
  upsertMetaTag("name","twitter:description",desc);
  const img=story.image_url?String(story.image_url).replace(/^http:\/\//i,"https://"):"";
  upsertMetaTag("property","og:image",img||null);
  upsertMetaTag("name","twitter:image",img||null);
  upsertMetaTag("name","twitter:card",img?"summary_large_image":"summary");
  upsertCanonical(url);
 }else{
  document.title=DEFAULT_TITLE;
  upsertMetaTag("name","description",DEFAULT_DESCRIPTION);
  upsertMetaTag("property","og:title",DEFAULT_TITLE);
  upsertMetaTag("property","og:description",DEFAULT_DESCRIPTION);
  upsertMetaTag("property","og:url",location.origin+"/app");
  upsertMetaTag("name","twitter:title",DEFAULT_TITLE);
  upsertMetaTag("name","twitter:description",DEFAULT_DESCRIPTION);
  upsertMetaTag("property","og:image",null);
  upsertMetaTag("name","twitter:image",null);
  upsertMetaTag("name","twitter:card","summary");
  upsertCanonical(location.origin+"/app");
 }
}
const toast=m=>{toastEl.textContent=m;toastEl.hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>toastEl.hidden=true,2400)};
const normSource=v=>String(v||"").trim().toLowerCase().replace(/\s+/g," ");
function dedupeSources(list){const seen=new Set(),out=[];for(const s of list||[]){const name=typeof s==="string"?s:(s?.name||"");const key=normSource(name);if(!name||seen.has(key))continue;seen.add(key);out.push(typeof s==="string"?{name}:s)}return out}
let hashRoutePushed=false;
const routeStack=[];
let sheetTrigger=null;
function scrollActiveCategoryTab(){const tab=document.querySelector(".category-tabs [aria-current=\"true\"]");if(!tab)return;const strip=tab.closest(".category-tabs");if(!strip)return;const stripRect=strip.getBoundingClientRect(),tabRect=tab.getBoundingClientRect();if(!stripRect.width)return;if(tabRect.left<stripRect.left)strip.scrollLeft-=stripRect.left-tabRect.left;else if(tabRect.right>stripRect.right)strip.scrollLeft+=tabRect.right-stripRect.right}
function focusSavedRow(saved){if(!saved)return;const attr=saved.kind==="project"?"data-project":"data-story";const el=document.querySelector("["+attr+"=\""+String(saved.id).replace(/"/g,"")+"\"]");if(el)el.focus({preventScroll:true})}

async function api(path){let r=await fetch(API+path,{headers:{Accept:"application/json"},cache:"no-store"});if(r.status===502||r.status===503){await new Promise(res=>setTimeout(res,300));r=await fetch(API+path,{headers:{Accept:"application/json"},cache:"no-store"})}if(!r.ok)throw new Error("Request failed ("+r.status+")");const data=await r.json();if(path.startsWith("/stories?")&&Array.isArray(data)){const snapshot=r.headers.get("X-Feed-Snapshot-Max-Id");if(snapshot!==null)data._snapshotMaxId=Number(snapshot)}return data}
function save(){writeStore(state.store)}
function findStory(id){const sid=String(id);if(state.storyCache[sid])return state.storyCache[sid];const pools=[state.stories,state.searchResults,...Object.values(state.feedCache)];for(const rows of pools){const hit=(rows||[]).find(s=>String(s.id)===sid);if(hit)return hit}return null}

async function loadStory(id){let s=findStory(id);if(s)return s;s=await api("/stories/"+encodeURIComponent(id));if(s)state.storyCache[String(s.id)]=s;return s}
function feedKey(){if(state.activeCategory)return "cat:"+state.activeCategory;if(state.categoryTicks.size)return "ticks:"+[...state.categoryTicks].sort().join(",");return "home"}
function feedPath(key){if(key.startsWith("cat:"))return "/stories?category="+encodeURIComponent(key.slice(4))+"&limit=500&offset=0";if(key.startsWith("ticks:"))return "/stories?categories="+encodeURIComponent(key.slice(6))+"&limit=500&offset=0";return null}
function currentFeedRows(){const key=feedKey();return key==="home"?state.stories:(state.feedCache[key]||[])}
async function loadFeed(){const key=feedKey();if(key==="home"||state.feedCache[key]){if(state.view==="feed")renderFeed();return}state.feedLoading=key;if(state.view==="feed")renderFeed();try{const rows=await api(feedPath(key));state.feedCache[key]=Array.isArray(rows)?rows:[]}catch(error){state.feedCache[key]=[];toast("Could not load stories.")}finally{if(state.feedLoading===key)state.feedLoading=null;if(state.view==="feed")renderFeed()}}
async function boot(){
 try{
  const migration=migrateLegacy();state.store=migration.store;state.migration=migration.counts;
  const [stories,cats,srcs]=await Promise.all([api("/stories?limit=100&offset=0"),api("/categories"),api("/sources")]);
  state.snapshotMaxId=stories?._snapshotMaxId??null;state.stories=Array.isArray(stories)?stories:(stories.stories||[]);
  state.categories=(cats||[]).filter(c=>c.slug!=="uncategorized"&&c.name!=="Uncategorized");const categoryOrder=["Business & Economy","Markets & Finance","Technology","India / National","World / International","Politics & Governance","Science","Health","Education & Career","Sports","Entertainment","Lifestyle","Environment & Weather","Crime & Law"];const rankOf=n=>{const i=categoryOrder.indexOf(n);return i<0?999:i};state.categories.sort((a,b)=>rankOf(a.name)-rankOf(b.name)||a.name.localeCompare(b.name));
  state.sources=dedupeSources(srcs||[]);const pathStoryId=parseStoryPath(location.pathname);const hashRoute=parseHashRoute(location.hash);if(!pathStoryId&&hashRoute?.kind==="story")history.replaceState({route:"story",id:hashRoute.id},"",storyUrl(hashRoute.id));const bootRoute=pathStoryId?{kind:"story",id:pathStoryId}:hashRoute;if(bootRoute?.kind==="story"){state.view="detail";state.storyId=bootRoute.id;state.returnView="feed"}else if(bootRoute?.kind==="project"){state.view="project";state.projectId=bootRoute.id}
  render();
 }catch(e){app.innerHTML='<div class="state"><h2>Could not load stories</h2><p>'+esc(e.message)+'</p><button class="outline-button" data-action="retry">Try again</button></div>'}
}
function feedCategories(){return state.categories}
function tabs(){const visible=feedCategories();return '<div class="category-tabs" role="tablist" aria-label="News categories"><button role="tab" data-category="" aria-current="'+(!state.activeCategory&&!state.categoryTicks.size&&!state.source&&!state.range?'true':'false')+'">For you</button>'+visible.map(c=>'<button role="tab" data-category="'+esc(c.slug)+'" aria-current="'+(state.activeCategory===c.slug?'true':'false')+'">'+esc(c.name)+'</button>').join("")+'</div>'}
function storyRow(s,opts={}){const hasImage=Boolean(s.image_url);const index=Number.isInteger(opts.index)?opts.index:0;const tabindex=opts.roving?(index===0?"0":"-1"):"0";return '<article class="story-row '+(!hasImage?'no-image':'')+'" tabindex="'+tabindex+'" role="link" data-story="'+esc(s.id)+'"><div><h2 class="story-title">'+esc(title(s))+'</h2><p class="story-meta">'+esc(meta(s))+'</p><p class="story-excerpt">'+esc(summary(s))+'</p></div>'+(hasImage?'<img class="story-image" src="'+esc(sizedImage(s.image_url,352))+'" srcset="'+esc(imageSrcSet(s.image_url,[176,352]))+'" sizes="(max-width: 767px) 88px, 124px" alt="" loading="lazy" decoding="async" onerror="this.hidden=true;this.closest(\'.story-row\')?.classList.add(\'no-image\')">':'')+'</article>'}

function filtered(){let rows=currentFeedRows();if(state.source)rows=rows.filter(s=>normSource(s.source_name)===normSource(state.source));if(state.range){const days=state.range==="today"?1:Number(state.range);rows=rows.filter(s=>{const d=dateValue(s.published_at||s.created_at);return d&&Date.now()-d.getTime()<=days*86400000})}return rows}
function renderFeed(){const key=feedKey();const rows=filtered();const date=new Intl.DateTimeFormat("en-IN",{day:"numeric",month:"long",year:"numeric",timeZone:"Asia/Kolkata"}).format(new Date());const rail=feedCategories();const loading=state.feedLoading===key&&!state.feedCache[key];const filtersActive=Boolean(state.activeCategory||state.categoryTicks.size||state.source||state.range);const emptyHtml=filtersActive?'<p class="state">No stories match the current filters.<br><button class="outline-button clear-filters-btn" data-action="clear-filters">Clear filters</button></p>':'<p class="state">No stories match the current filters.</p>';app.innerHTML='<div class="feed-layout"><aside class="category-rail" aria-label="Categories"><button data-category="" aria-current="'+(!state.activeCategory&&!state.categoryTicks.size&&!state.source&&!state.range?'true':'false')+'">For you</button>'+rail.map(c=>'<label class="rail-option"><span>'+esc(c.name)+'</span><input type="checkbox" data-rail-category="'+esc(c.slug)+'" '+(state.categoryTicks.has(c.slug)?'checked':'')+'></label>').join("")+'</aside><section class="feed-column"><h1 class="feed-heading">Business news</h1><p class="subheading">'+date+'</p>'+tabs()+'<div id="feedRows">'+(loading?'<p class="loading">Loading stories…</p>':rows.length?rows.map((s,i)=>storyRow(s,{index:i,roving:true})).join(""):emptyHtml)+'</div></section></div>';$("#feedHeaderActions").hidden=false;scrollActiveCategoryTab();startFeedMeasurement()}
function backHeader(){return '<div class="back-row"><button class="back-button" data-action="back" aria-label="Back">←</button><div class="back-logo">wordds<span>.</span></div></div>'}
function relatedSection(relatedStories,fallbackStories,story){
 if(relatedStories===null)return '<h2 class="section-title">Relevant news</h2><div data-connections-state="loading"><p class="loading">Loading related news…</p></div>';
 if(relatedStories.length)return '<h2 class="section-title">Relevant news</h2><div>'+relatedStories.map(x=>'<article class="relevant-row" role="link" tabindex="0" data-story="'+esc(x.id)+'"><div><h3>'+esc(title(x))+'</h3><p class="relevant-hook">'+esc(x.why_it_matters_hook||"")+'</p><p>'+esc(meta(x))+'</p></div>'+(x.image_url?'<img class="relevant-image" src="'+esc(sizedImage(x.image_url,176))+'" srcset="'+esc(imageSrcSet(x.image_url,[176,352]))+'" sizes="88px" alt="" loading="lazy" decoding="async" onerror="this.hidden=true">':'')+'</article>').join("")+'</div>';
 if(fallbackStories&&fallbackStories.length){const label=story&&story.category_name&&story.category_name!=="Uncategorized"?"More in "+esc(story.category_name):"More news";return '<h2 class="section-title">'+label+'</h2><div>'+fallbackStories.map(x=>'<article class="relevant-row continue-row" role="link" tabindex="0" data-story="'+esc(x.id)+'"><div><h3>'+esc(title(x))+'</h3><p>'+esc(meta(x))+'</p></div>'+(x.image_url?'<img class="relevant-image" src="'+esc(sizedImage(x.image_url,176))+'" srcset="'+esc(imageSrcSet(x.image_url,[176,352]))+'" sizes="88px" alt="" loading="lazy" decoding="async" onerror="this.hidden=true">':'')+'</article>').join("")+'</div>'}
 return "";
}
function paintDetail(s,relatedStories,fallbackStories){
 app.innerHTML=backHeader()+'<section class="detail-top"><div><div class="category-label">'+esc(s.category_name||"Business news")+'</div><h1 class="detail-title">'+esc(title(s))+'</h1></div>'+(s.image_url?'<img class="detail-image" src="'+esc(sizedImage(s.image_url,640))+'" alt="'+esc(title(s))+'" decoding="async" onerror="this.hidden=true">':'')+'<p class="detail-summary">'+esc(summary(s))+'</p></section><p class="detail-meta">'+esc(meta(s))+'</p><a class="text-link" href="'+esc(s.source_url||"#")+'" target="_blank" rel="noopener noreferrer">Read full article ↗</a><div class="detail-actions"><button class="outline-button" data-action="add-to-project" data-story="'+esc(s.id)+'">+ Project</button></div>'+relatedSection(relatedStories,fallbackStories,s);
 $("#feedHeaderActions").hidden=true;applyPageMeta(s);
}
async function renderDetail(id){
 const seq=++state.detailSeq,myId=String(id);state.storyId=myId;state.returnView=state.returnView||"feed";
 let current=findStory(id),relatedStories=null,fallbackStories=[];
 const isCurrent=()=>seq===state.detailSeq&&state.view==="detail"&&state.storyId===myId;
 const repaint=()=>{if(isCurrent()&&current)paintDetail(current,relatedStories,fallbackStories)};
 if(current)paintDetail(current,null);
 else{app.innerHTML=backHeader()+'<p class="loading">Loading story…</p>';$("#feedHeaderActions").hidden=true}
 const connectionsPromise=(async()=>{try{const rows=await api("/stories/"+encodeURIComponent(id)+"/connections");relatedStories=Array.isArray(rows)?rows:[]}catch(_e){relatedStories=[]}if(relatedStories.length===0){try{const src=current||findStory(id);const slug=src?(src.rss_category_slug||src.category_slug||""):"";const fb=await api(slug?"/stories?category="+encodeURIComponent(slug)+"&limit=3&exclude_ids="+encodeURIComponent(myId):"/stories?limit=3&exclude_ids="+encodeURIComponent(myId));fallbackStories=Array.isArray(fb)?fb:[]}catch(_e){fallbackStories=[]}}repaint()})();
 try{
  const s=await api("/stories/"+encodeURIComponent(id));
  if(s){current=s;state.storyCache[myId]=s;repaint()}
 }catch(_e){
  if(isCurrent()&&!current)app.innerHTML=backHeader()+'<p class="state">This story could not be loaded.<br><button class="outline-button" data-action="back">Go back</button></p>';
 }
 await connectionsPromise;repaint();
}
function renderProjects(){const ps=state.store.projects;app.innerHTML='<section class="project-column"><h1 class="page-title">Projects</h1><form class="create-project" id="createProject"><input name="title" placeholder="Project name" aria-label="Project name" required><button class="black-button">Create project</button></form>'+(ps.length?ps.map(p=>{const count=projectStories(state.store,p.id).length;return '<div class="project-row" role="button" tabindex="0" data-project="'+esc(p.id)+'"><div><strong>'+esc(p.title)+'</strong><small>'+count+' '+(count===1?'story':'stories')+'</small></div></div>'}).join(""):'<p class="empty-copy">No projects yet. Add a story from any news detail.</p>')+'</section>';$("#feedHeaderActions").hidden=true}
function projectPrompt(p,stories,notes){return ["Project title: "+p.title,"","Headlines:","- "+stories.map(s=>title(s)).join("\n- "),"","Sources:","- "+stories.map(s=>s.source_name||"").join("\n- "),"","Categories:","- "+stories.map(s=>s.category_name||"").join("\n- "),"","Times:","- "+stories.map(s=>s.published_at||s.created_at||"").join("\n- "),"","Summaries:","- "+stories.map(s=>summary(s)).join("\n- "),"","Original URLs:","- "+stories.map(s=>s.source_url||"").join("\n- "),"","Project notes:","- "+notes.filter(n=>!n.storyId).map(n=>n.text).join("\n- "),"","Story notes:","- "+notes.filter(n=>n.storyId).map(n=>n.storyId+": "+n.text).join("\n- ")].join("\n")}
async function renderProject(id){const p=state.store.projects.find(x=>x.id===id);if(!p){renderProjects();return}state.projectId=id;const links=projectStories(state.store,id);const entries=await Promise.all(links.map(async link=>{try{const story=await api("/stories/"+encodeURIComponent(link.storyId));if(story)state.storyCache[String(story.id)]=story;return story?{story}:{missingId:link.storyId}}catch(_e){return{missingId:link.storyId}}}));const stories=entries.filter(e=>e.story).map(e=>e.story);const notes=projectNotes(state.store,id);const prompt=projectPrompt(p,stories,notes);const notesFor=storyId=>notes.filter(n=>String(n.storyId)===String(storyId)).map(n=>'<div class="note-row">'+esc(n.text)+'<time>'+esc(fmt(n.created))+'</time></div>').join("");app.innerHTML='<section class="project-column">'+backHeader()+'<h1 class="page-title">'+esc(p.title)+'</h1><p class="subheading">'+links.length+' saved '+(links.length===1?'story':'stories')+'</p><div class="project-tools"><button class="outline-button" data-action="add-news" data-project="'+esc(id)+'">+ Add news</button></div><div class="project-story-list">'+entries.map(e=>e.story?'<article class="project-story" role="link" tabindex="0" data-story="'+esc(e.story.id)+'"><h3>'+esc(title(e.story))+'</h3><p>'+esc([e.story.source_name,fmt(e.story.published_at||e.story.created_at)].filter(Boolean).join(" · "))+'</p>'+notesFor(e.story.id)+'</article>':'<article class="project-story project-story-missing"><h3>Story unavailable</h3><p>Story unavailable — Saved story ID '+esc(e.missingId)+' still saved in this project.</p>'+notesFor(e.missingId)+'</article>').join("")+'</div><div class="project-tools prompt-actions"><button class="outline-button" data-action="copy-prompt" data-project="'+esc(id)+'">Copy prompt for AI</button></div><button class="prompt-toggle" data-action="toggle-prompt">See prompt ›</button><pre class="prompt-preview" id="promptPreview" hidden>'+esc(prompt)+'</pre><h2 class="section-title">Notes</h2><div class="notes-list">'+notes.filter(n=>!n.storyId).map(n=>'<div class="note-row">'+esc(n.text)+'<time>'+esc(fmt(n.created))+'</time></div>').join("")+'</div><form class="note-composer" id="noteForm"><input name="note" placeholder="Add a note..." aria-label="Add a note"><button class="black-button" aria-label="Add note">+</button></form></section>';$("#feedHeaderActions").hidden=true}

function renderSearch(){const q=state.query;const trimmed=q.trim();let body="";if(state.searchState==="loading")body='<p class="search-hint">Searching stories…</p>';else if(trimmed.length>0&&trimmed.length<3)body='<p class="search-hint">Keep typing. Search starts at 3 characters.</p>';else if(trimmed&&state.searchState==="error")body='<p class="search-hint">Search could not load results. Try again.</p>';else if(trimmed&&state.searchState==="done"){const rows=state.searchResults;body=rows.length?'<p class="search-count">'+rows.length+' '+(rows.length===1?'story':'stories')+'</p>'+rows.map((s,i)=>storyRow(s,{index:i})).join(""):'<div class="no-results">No stories match "'+esc(trimmed)+'".<br><a href="#" data-action="clear-search">Clear search</a></div>'}app.innerHTML='<section class="simple-page"><input class="search-input" id="searchInput" type="search" placeholder="Search stories" value="'+esc(q)+'" autocomplete="off">'+body+'</section>';$("#feedHeaderActions").hidden=true}
function renderSettings(){app.innerHTML='<section class="simple-page">'+backHeader()+'<h1 class="page-title">Settings</h1><button type="button" class="settings-row" data-action="report">Report a problem <span>›</span></button><button type="button" class="settings-row" data-action="about">About Wordds <span>›</span></button></section>'}
async function render(){document.querySelectorAll(".bottom-nav button").forEach(b=>b.classList.toggle("active",b.dataset.action===state.view));document.querySelectorAll(".desktop-nav button").forEach(b=>{if(b.dataset.action===state.view)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current")});$(".bottom-nav").hidden=state.view==="detail"||state.view==="project";$(".site-header").hidden=state.view==="detail"||state.view==="project";let pending=null;if(state.view==="feed")renderFeed();else if(state.view==="projects")renderProjects();else if(state.view==="project")pending=renderProject(state.projectId);else if(state.view==="detail")pending=renderDetail(state.storyId);else if(state.view==="search")renderSearch();else if(state.view==="settings")renderSettings();const actions=$("#feedHeaderActions");actions.hidden=state.view==="detail"||state.view==="project";const filter=actions.querySelector('[data-action="filter"]');filter.hidden=state.view!=="feed";if(state.view!=="detail")applyPageMeta(null);return pending}

function navigate(view){flushFeedImpressions();const keepProject=state.projectId;state.view=view;state.storyId=null;if(view==="project"){state.projectId=keepProject;return renderProject(keepProject)}else if(view!=="detail")state.projectId=null;if(view!=="detail"&&(parseStoryPath(location.pathname)!==null||location.hash.startsWith("#/"))){history.replaceState({route:view},"","/app"+location.search);hashRoutePushed=false;routeStack.length=0}render();window.scrollTo(0,0)}

function sheetFocusables(root){return [...root.querySelectorAll('button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),a[href],[tabindex]:not([tabindex="-1"])')].filter(el=>el.offsetParent!==null||el===document.activeElement)}
function setBackgroundInert(inert){[document.querySelector(".site-header"),document.getElementById("app"),document.querySelector(".bottom-nav")].forEach(el=>{if(el)el.inert=inert})}
function openSheet(content,triggerEl=null){sheetTrigger=triggerEl||(document.activeElement&&document.activeElement!==document.body?document.activeElement:null);sheetRoot.innerHTML='<div class="sheet-backdrop" data-action="close-sheet"><section class="sheet" role="dialog" aria-modal="true">'+content+'</section></div>';setBackgroundInert(true);const sheet=sheetRoot.querySelector(".sheet");const first=sheetFocusables(sheetRoot)[0]||sheet;if(first===sheet)sheet.setAttribute("tabindex","-1");first.focus()}
function closeSheet(){if(!sheetRoot.innerHTML)return;sheetRoot.innerHTML="";setBackgroundInert(false);if(sheetTrigger&&document.contains(sheetTrigger))sheetTrigger.focus({preventScroll:true});sheetTrigger=null}

function openFilter(triggerEl=null){const cats=feedCategories();const ticked=state.categoryTicks.size?[...state.categoryTicks].map(slug=>cats.find(c=>c.slug===slug)?.name||slug).join(", "):"";const status=state.categoryTicks.size?"Showing only "+esc(ticked):"No category ticked: showing all categories";openSheet('<h2>Filter</h2><p class="sheet-help" id="filterStatus">'+status+'</p><div class="sheet-scroll">'+'<div class="sheet-row"><label for="selectAll">Select all <small>All shown / clears ticks</small></label><input id="selectAll" type="checkbox" '+(!state.categoryTicks.size?'checked':'')+'></div>'+cats.map(c=>'<div class="sheet-row"><label for="cat-'+esc(c.slug)+'">'+esc(c.name)+'</label><input type="checkbox" id="cat-'+esc(c.slug)+'" data-filter-category="'+esc(c.slug)+'" '+(state.categoryTicks.has(c.slug)?'checked':'')+'></div>').join("")+'<div class="sheet-row"><label>Source</label><select class="sheet-select" id="filterSource"><option value="">All</option>'+state.sources.map(s=>'<option '+(normSource(s.name)===normSource(state.source)?'selected':'')+'>'+esc(s.name)+'</option>').join("")+'</select></div><div class="sheet-row"><label>Date</label><select class="sheet-select" id="filterRange"><option value="" '+(!state.range?"selected":"")+' >Any time</option><option value="1" '+(state.range==="1"?"selected":"")+' >Today</option><option value="7" '+(state.range==="7"?"selected":"")+' >Last 7 days</option><option value="30" '+(state.range==="30"?"selected":"")+' >Last 30 days</option></select></div></div><div class="sheet-footer"><button class="black-button sheet-primary" data-action="apply-filter">Show stories</button></div>',triggerEl);const sheetEl=sheetRoot.querySelector(".sheet");if(sheetEl)sheetEl.classList.add("sheet-filter");updateFilterCount()}
async function updateFilterCount(){const btn=$("[data-action=apply-filter]");if(!btn)return;const seq=String((Number(btn.dataset.seq||0)+1));btn.dataset.seq=seq;const checked=[...sheetRoot.querySelectorAll("[data-filter-category]:checked")].map(x=>x.dataset.filterCategory);const src=$("#filterSource")?.value||"";const rng=$("#filterRange")?.value||"";let rows;if(!checked.length)rows=state.stories;else{const key="ticks:"+[...checked].sort().join(",");if(!state.feedCache[key]){try{state.feedCache[key]=await api("/stories?categories="+encodeURIComponent(checked.join(","))+"&limit=500&offset=0")}catch(_e){state.feedCache[key]=[]}}rows=state.feedCache[key]||[]}if(btn.dataset.seq!==seq||!document.contains(btn))return;if(src)rows=rows.filter(s=>normSource(s.source_name)===normSource(src));if(rng)rows=rows.filter(s=>{const d=dateValue(s.published_at||s.created_at);return d&&Date.now()-d.getTime()<=Number(rng)*86400000});btn.textContent="Show "+rows.length+" stories"}
function openAddProject(storyId,triggerEl=null){const ps=state.store.projects;openSheet('<h2>Add to project</h2><p class="sheet-help">Choose where to add this story.</p>'+ps.map(p=>'<div class="sheet-row" role="button" tabindex="0" data-action="add-existing" data-project="'+esc(p.id)+'" data-story="'+esc(storyId)+'"><label>'+esc(p.title)+' · '+projectStories(state.store,p.id).length+' '+(projectStories(state.store,p.id).length===1?'story':'stories')+'</label><span>›</span></div>').join("")+'<form id="createAndAdd" class="create-project"><input name="title" placeholder="Project name" required><button class="black-button">Create and add</button></form>',triggerEl)}
function openAddNews(projectId){state.projectId=projectId;openSheet('<h2>Add news</h2><input id="addNewsSearch" class="sheet-input" placeholder="Search stories"><div id="addNewsRows">'+state.stories.slice(0,30).map(s=>'<div class="sheet-row" role="button" tabindex="0" data-action="add-news-story" data-story="'+esc(s.id)+'" data-project="'+esc(projectId)+'"><label>'+esc(title(s))+'</label><span>+</span></div>').join("")+'</div>')}
function addToProject(projectId,storyId){const before=projectStories(state.store,projectId).length;state.store=addStory(state.store,projectId,storyId);save();closeSheet();if(projectStories(state.store,projectId).length>before)toast("Added to "+(state.store.projects.find(p=>p.id===projectId)?.title||"project"));else toast("Already in "+(state.store.projects.find(p=>p.id===projectId)?.title||"project"))}
document.addEventListener("click",async e=>{
 const actionEl=e.target.closest("[data-action]");const action=actionEl?.dataset.action;
 const story=e.target.closest("[data-story]")?.dataset.story;
 const category=e.target.closest("[data-category]");
 if(category){state.activeCategory=category.dataset.category||null;state.categoryTicks.clear();await loadFeed();return}
 if(story&&!["add-to-project","add-existing","add-news-story"].includes(action)){flushFeedImpressions();trackStoryOpen(story);const returnView=state.view,scrollY=window.scrollY;state.returnView=returnView;state.view="detail";state.storyId=String(story);history.pushState({route:"story",id:String(story)},"",storyUrl(story));hashRoutePushed=true;routeStack.push({kind:"story",id:String(story),returnView,scrollY,projectId:state.projectId});render();window.scrollTo(0,0);return}
 const projectRow=e.target.closest(".project-row[data-project]");if(projectRow&&!action){const pid=projectRow.dataset.project,scrollY=window.scrollY;state.projectId=pid;state.view="project";history.pushState({route:"project",id:pid},"","#/project/"+encodeURIComponent(pid));hashRoutePushed=true;routeStack.push({kind:"project",id:pid,returnView:"projects",scrollY});render();window.scrollTo(0,0);return}
 if(!action)return;
 if(action==="feed"||action==="projects"||action==="search"||action==="settings"){navigate(action);return}
 if(action==="back"){if(hashRoutePushed){history.back();return}navigate(state.view==="detail"?(state.returnView&&state.returnView!=="detail"?state.returnView:"feed"):state.view==="project"?"projects":"feed");return}
 if(action==="filter"){openFilter(actionEl);return}
 if(action==="close-sheet"){if(e.target.classList.contains("sheet-backdrop"))closeSheet();return}
 if(action==="apply-filter"){state.categoryTicks=new Set([...sheetRoot.querySelectorAll("[data-filter-category]:checked")].map(x=>x.dataset.filterCategory));state.source=$("#filterSource")?.value||"";state.range=$("#filterRange")?.value||"";closeSheet();state.activeCategory=null;await loadFeed();return}
 if(action==="clear-filters"){state.categoryTicks.clear();state.source="";state.range="";state.activeCategory=null;renderFeed();return}
 if(action==="add-to-project"){openAddProject(e.target.closest("[data-story]")?.dataset.story||state.storyId,actionEl);return}
 if(action==="add-existing"){addToProject(actionEl.dataset.project,actionEl.dataset.story);return}
 if(action==="add-news"){openAddNews(actionEl.dataset.project);return}
 if(action==="add-news-story"){addToProject(actionEl.dataset.project,actionEl.dataset.story);return}
 if(action==="toggle-prompt"){const p=$("#promptPreview");p.hidden=!p.hidden;e.target.textContent=p.hidden?"See prompt ›":"Hide prompt";return}
 if(action==="copy-prompt"){const p=state.store.projects.find(x=>x.id===actionEl.dataset.project);const links=projectStories(state.store,p.id);const s=(await Promise.all(links.map(async x=>{try{return await loadStory(x.storyId)}catch(_e){return null}}))).filter(Boolean);const promptText=projectPrompt(p,s,projectNotes(state.store,p.id));actionEl.textContent="Copied, paste in any AI";actionEl.setAttribute("aria-live","polite");toast("Copied, paste in any AI");try{if(navigator.clipboard?.writeText)await navigator.clipboard.writeText(promptText);else throw new Error("Clipboard API unavailable")}catch{try{const field=document.createElement("textarea");field.value=promptText;field.setAttribute("readonly","");field.style.position="fixed";field.style.opacity="0";document.body.appendChild(field);field.select();document.execCommand("copy");field.remove()}catch{}}return}
 if(action==="clear-search"){e.preventDefault();state.query="";state.searchSeq++;state.searchState="idle";state.searchResults=[];clearTimeout(state.searchTimer);renderSearch();return}
 if(action==="report"){openSheet('<h2>Report a problem</h2><p class="sheet-help">Describe the issue and copy the report to send it.</p><textarea class="sheet-input" id="reportText" rows="4" placeholder="What went wrong?"></textarea><button class="black-button sheet-primary" data-action="copy-report">Copy report</button>');return}
 if(action==="copy-report"){await navigator.clipboard.writeText("Wordds report\n"+$("#reportText").value+"\n"+location.href);closeSheet();toast("Report copied");return}
 if(action==="about"){openSheet('<h2>About Wordds</h2><p class="sheet-help">Business news in 60 wordds. Updated automatically for busy people.</p>');return}
 if(action==="retry"){boot();return}
});
document.addEventListener("change",e=>{
 if(e.target.id==="selectAll"){state.categoryTicks.clear();sheetRoot.querySelectorAll("[data-filter-category]").forEach(x=>x.checked=false);e.target.checked=true;$("#filterStatus").textContent="No category ticked: showing all categories";updateFilterCount();return}
 if(e.target.id==="filterSource"||e.target.id==="filterRange"){updateFilterCount()}
 if(e.target.matches("[data-rail-category]")){if(e.target.checked)state.categoryTicks.add(e.target.dataset.railCategory);else state.categoryTicks.delete(e.target.dataset.railCategory);state.activeCategory=null;loadFeed();return}
 if(e.target.matches("[data-filter-category]")){const names=[...sheetRoot.querySelectorAll("[data-filter-category]:checked")].map(x=>state.categories.find(c=>c.slug===x.dataset.filterCategory)?.name||x.dataset.filterCategory);$("#filterStatus").textContent=names.length?"Showing only "+names.join(" and "):"No category ticked: showing all categories";const all=$("#selectAll");if(all)all.checked=false;updateFilterCount()}
});
document.addEventListener("input",e=>{
 if(e.target.id==="searchInput"){state.query=e.target.value;clearTimeout(state.searchTimer);const trimmed=state.query.trim();if(trimmed.length>=3){state.searchState="loading";renderSearch();const seq=++state.searchSeq;state.searchTimer=setTimeout(async()=>{try{const rows=await api("/stories?q="+encodeURIComponent(trimmed)+"&limit=50&offset=0");if(seq!==state.searchSeq)return;state.searchResults=Array.isArray(rows)?rows:[];state.searchState="done"}catch(_e){if(seq!==state.searchSeq)return;state.searchResults=[];state.searchState="error"}if(state.view==="search")renderSearch()},250)}else{state.searchSeq++;state.searchResults=[];state.searchState="idle";renderSearch()}const input=$("#searchInput");input.focus();input.setSelectionRange(input.value.length,input.value.length)}
 if(e.target.id==="addNewsSearch"){const q=e.target.value,box=$("#addNewsRows");if(!box)return;const rowHtml=rows=>rows.map(s=>'<div class="sheet-row" role="button" tabindex="0" data-action="add-news-story" data-story="'+esc(s.id)+'" data-project="'+esc(state.projectId)+'"><label>'+esc(title(s))+'</label><span>+</span></div>').join("");const trimmed=q.trim();if(trimmed.length<3){box.innerHTML=rowHtml(q?searchStories(state.stories,q):state.stories.slice(0,30));return}state.addNewsSeq=(state.addNewsSeq||0)+1;const seq=state.addNewsSeq;clearTimeout(state.addNewsTimer);state.addNewsTimer=setTimeout(async()=>{try{const rows=await api("/stories?q="+encodeURIComponent(trimmed)+"&limit=30&offset=0");if(seq!==state.addNewsSeq||!document.contains(box))return;box.innerHTML=rowHtml(Array.isArray(rows)?rows:[])}catch(_e){if(seq===state.addNewsSeq&&document.contains(box))box.innerHTML=rowHtml([])}},250)}
});
document.addEventListener("submit",e=>{
 if(e.target.id==="createProject"){e.preventDefault();try{state.store=createProject(state.store,new FormData(e.target).get("title"));save();renderProjects()}catch(err){toast(err.message)}}
 if(e.target.id==="createAndAdd"){e.preventDefault();try{state.store=createProject(state.store,new FormData(e.target).get("title"));const p=state.store.projects.at(-1);state.store=addStory(state.store,p.id,state.storyId);save();closeSheet();toast("Added to "+p.title)}catch(err){toast(err.message)}}
 if(e.target.id==="noteForm"){e.preventDefault();const value=new FormData(e.target).get("note");try{state.store=addNote(state.store,state.projectId,value);save();renderProject(state.projectId)}catch(err){toast(err.message)}}
});
document.addEventListener("keydown",e=>{
 if(e.key==="Escape"){closeSheet();return}
 const sheet=sheetRoot.querySelector(".sheet");
 if(sheet&&e.key==="Tab"){const focusables=sheetFocusables(sheetRoot);if(!focusables.length){e.preventDefault();sheet.focus();return}const first=focusables[0],last=focusables[focusables.length-1];if(!sheet.contains(document.activeElement)){e.preventDefault();(e.shiftKey?last:first).focus()}else if(e.shiftKey&&document.activeElement===first){e.preventDefault();last.focus()}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first.focus()}return}
 if((e.key==="ArrowDown"||e.key==="ArrowUp")&&e.target.matches&&e.target.matches("#feedRows .story-row[data-story]")){e.preventDefault();const rows=[...document.querySelectorAll("#feedRows .story-row[data-story]")];const current=rows.indexOf(e.target);const next=rows[current+(e.key==="ArrowDown"?1:-1)];if(next){rows.forEach((row,i)=>row.tabIndex=row===next?0:-1);next.focus()}return}
 if((e.key==="Enter"||e.key===" ")&&e.target.matches(".project-row[data-project]")){e.preventDefault();e.target.click();return}
 if((e.key==="Enter"||e.key===" ")&&e.target.matches("[data-story]")){e.preventDefault();e.target.click()}
});
window.addEventListener("popstate",async()=>{
 const route=parseStoryPath(location.pathname)?{kind:"story",id:parseStoryPath(location.pathname)}:parseHashRoute(location.hash);
 if(route){
  const prevView=state.view,prevScroll=window.scrollY;
  const top=routeStack[routeStack.length-1];
  let restore=null;
  if(top&&(top.kind!==route.kind||String(top.id)!==String(route.id)))restore=routeStack.pop();
  else if(!top)routeStack.push({kind:route.kind,id:String(route.id),returnView:prevView,scrollY:prevScroll,projectId:state.projectId});
  state.view=route.kind==="story"?"detail":"project";
  if(route.kind==="story")state.storyId=route.id;else state.projectId=route.id;
  hashRoutePushed=true;
  render();
  if(restore){const ry=restore.scrollY||0;requestAnimationFrame(()=>{window.scrollTo(0,ry);focusSavedRow(restore)})}else window.scrollTo(0,0);
  return;
 }
 const saved=routeStack.pop();
 hashRoutePushed=false;
 const view=saved?.returnView||state.returnView||"feed";
 state.view=view==="detail"?"feed":view;
 if(state.view==="project"&&saved?.projectId)state.projectId=saved.projectId;
 await render();
  if(saved){const sy=saved.scrollY||0;requestAnimationFrame(()=>{window.scrollTo(0,sy);focusSavedRow(saved)})}
});
$("#feedHeaderActions").hidden=false;
boot();
