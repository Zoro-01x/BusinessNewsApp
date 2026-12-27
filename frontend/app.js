import {migrateLegacy,readStore,writeStore,createProject,addStory,addNote,projectStories,projectNotes} from "./lib/projects-store.mjs";
import {searchStories} from "./lib/search.mjs";
import {candidateTerms,entityTermExclusions,matchStories} from "./lib/entity.mjs";
import {buildGraph} from "./lib/graph.mjs";

const API=localStorage.getItem("bn.api")||(location.protocol==="http:"||location.protocol==="https:"?location.origin:"https://business-news-app.vercel.app");
const app=document.getElementById("app"),sheetRoot=document.getElementById("sheetRoot"),toastEl=document.getElementById("toast");
const state={view:"feed",stories:[],categories:[],sources:[],activeCategory:null,categoryTicks:new Set(),source:"",range:"",query:"",projectId:null,storyId:null,returnView:"feed",store:readStore(),migration:null};
const $=(sel,root=document)=>root.querySelector(sel);
const esc=v=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const fmt=v=>{const d=new Date(String(v||"").replace(" ","T")+"Z");if(!v||Number.isNaN(d.getTime()))return"";const m=Math.max(0,Math.floor((Date.now()-d.getTime())/60000));return m<1?"just now":m<60?m+" min ago":m<1440?Math.floor(m/60)+" hr ago":Math.floor(m/1440)+" days ago"};
const meta=s=>[s.source_name,s.category_name,fmt(s.published_at||s.created_at)].filter(Boolean).join(" · ");
const title=s=>s.headline||"Untitled";
const summary=s=>s.summary_60||"Summary unavailable.";
const toast=m=>{toastEl.textContent=m;toastEl.hidden=false;clearTimeout(toast.timer);toast.timer=setTimeout(()=>toastEl.hidden=true,2400)};
async function api(path){const r=await fetch(API+path,{headers:{Accept:"application/json"},cache:"no-store"});if(!r.ok)throw new Error("Request failed ("+r.status+")");return r.json()}
function save(){writeStore(state.store)}
function findStory(id){return state.stories.find(s=>String(s.id)===String(id))}
async function loadStory(id){let s=findStory(id);if(s)return s;s=await api("/stories/"+encodeURIComponent(id));state.stories.push(s);return s}
async function boot(){
 try{
  const migration=migrateLegacy();state.store=migration.store;state.migration=migration.counts;
  const [stories,cats,srcs]=await Promise.all([api("/stories?limit=500&offset=0"),api("/categories"),api("/sources")]);
  state.stories=Array.isArray(stories)?stories:(stories.stories||[]);
  state.categories=(cats||[]).filter(c=>c.slug!=="uncategorized"&&c.name!=="Uncategorized");
  state.sources=srcs||[];
  render();
 }catch(e){app.innerHTML='<div class="state"><h2>Could not load stories</h2><p>'+esc(e.message)+'</p><button class="outline-button" data-action="retry">Try again</button></div>'}
}
function tabs(){const visible=state.categories.slice(0,11);return '<div class="category-tabs" role="tablist" aria-label="News categories"><button role="tab" data-category="" aria-current="'+(!state.activeCategory?'true':'false')+'">For you</button>'+visible.map(c=>'<button role="tab" data-category="'+esc(c.slug)+'" aria-current="'+(state.activeCategory===c.slug?'true':'false')+'">'+esc(c.name)+'</button>').join("")+'</div>'}
function storyRow(s,opts={}){return '<article class="story-row '+(!s.image_url?'no-image':'')+'" tabindex="0" role="link" data-story="'+esc(s.id)+'"><div><h2 class="story-title">'+esc(title(s))+'</h2><p class="story-meta">'+esc(meta(s))+'</p><p class="story-excerpt">'+esc(summary(s))+'</p></div><img class="story-image" src="'+esc(s.image_url||"")+'" alt="" loading="lazy" '+(!s.image_url?'hidden':'')+'></article>'}
function filtered(){let rows=state.stories;if(state.activeCategory)rows=rows.filter(s=>(s.rss_category_slug||s.category_slug)===state.activeCategory);if(state.categoryTicks.size)rows=rows.filter(s=>state.categoryTicks.has(s.rss_category_slug||s.category_slug));if(state.source)rows=rows.filter(s=>s.source_name===state.source);if(state.range){const days=state.range==="today"?1:Number(state.range);rows=rows.filter(s=>Date.now()-new Date(String(s.published_at||s.created_at).replace(" ","T")+"Z").getTime()<=days*86400000)}return rows}
function renderFeed(){const rows=filtered();const date=new Intl.DateTimeFormat("en-IN",{day:"numeric",month:"long",year:"numeric",timeZone:"Asia/Kolkata"}).format(new Date());const rail=[{slug:"",name:"For you"},...state.categories.slice(0,11)];app.innerHTML='<div class="feed-layout"><aside class="category-rail" aria-label="Categories">'+rail.map(c=>'<button data-category="'+esc(c.slug)+'" aria-current="'+((state.activeCategory||"")===c.slug?'true':'false')+'">'+esc(c.name)+'</button>').join("")+'</aside><section class="feed-column"><h1 class="feed-heading">Business news</h1><p class="subheading">'+date+'</p>'+tabs()+'<div id="feedRows">'+(rows.length?rows.map(s=>storyRow(s)).join(""):'<p class="state">No stories match the current filters.</p>')+'</div></section></div>';$("#feedHeaderActions").hidden=false}
function backHeader(){return '<div class="back-row"><button class="back-button" data-action="back" aria-label="Back">←</button><div class="back-logo">wordds<span>.</span></div></div>'}
function related(s){
 const exclusions=entityTermExclusions({term:"",aliases:[]});const terms=[...candidateTerms(s,exclusions)].sort((a,b)=>b.length-a.length);
 for(const term of terms.slice(0,8)){
  const matched=matchStories(state.stories,{type:"topic",term});
  if(!matched.some(x=>String(x.story.id)===String(s.id)))continue;
  const graph=buildGraph(matched,{entity:{term},corpus:state.stories,maxNodes:30});
  const links=graph.storyLinks.filter(l=>String(l.source)===String(s.id)||String(l.target)===String(s.id)).sort((a,b)=>b.strength-a.strength);
  const ids=links.map(l=>String(l.source)===String(s.id)?l.target:l.source);
  const result=ids.map(findStory).filter(Boolean).slice(0,3);if(result.length)return result;
 }
 return [];
}
async function renderDetail(id){
 const s=await loadStory(id);state.storyId=String(id);state.returnView=state.returnView||"feed";
 app.innerHTML=backHeader()+'<section class="detail-top"><div><div class="category-label">'+esc(s.category_name||"Business news")+'</div><h1 class="detail-title">'+esc(title(s))+'</h1></div>'+(s.image_url?'<img class="detail-image" src="'+esc(s.image_url)+'" alt="">':'')+'</section><p class="detail-summary">'+esc(summary(s))+'</p><p class="detail-meta">'+esc(meta(s))+'</p><a class="text-link" href="'+esc(s.source_url||"#")+'" target="_blank" rel="noopener noreferrer">Read full article ↗</a><div class="detail-actions"><button class="outline-button" data-action="add-to-project" data-story="'+esc(s.id)+'">+ Project</button></div><h2 class="section-title">Relevant news</h2><div>'+related(s).map(x=>'<article class="relevant-row" data-story="'+esc(x.id)+'"><div><h3>'+esc(title(x))+'</h3><p>'+esc(meta(x))+'</p></div><span class="chevron">›</span></article>').join("")+'</div>';
 $("#feedHeaderActions").hidden=true;
}
function renderProjects(){const ps=state.store.projects;app.innerHTML='<h1 class="page-title">Projects</h1><form class="create-project" id="createProject"><input name="title" placeholder="Project name" aria-label="Project name" required><button class="black-button">Create project</button></form>'+(ps.length?ps.map(p=>{const count=projectStories(state.store,p.id).length;const updated=[...projectStories(state.store,p.id)].map(x=>x.added).sort().at(-1)||p.created;return '<div class="project-row" data-project="'+esc(p.id)+'"><div><strong>'+esc(p.title)+'</strong><small>'+count+' stories · updated '+esc(fmt(updated))+'</small></div><span class="chevron">›</span></div>'}).join(""):'<p class="empty-copy">No projects yet. Add a story from any news detail.</p>');$("#feedHeaderActions").hidden=true}
function projectPrompt(p,stories,notes){return ["Project title: "+p.title,"","Headlines:","- "+stories.map(s=>title(s)).join("\n- "),"","Sources:","- "+stories.map(s=>s.source_name||"").join("\n- "),"","Categories:","- "+stories.map(s=>s.category_name||"").join("\n- "),"","Times:","- "+stories.map(s=>s.published_at||s.created_at||"").join("\n- "),"","Summaries:","- "+stories.map(s=>summary(s)).join("\n- "),"","Original URLs:","- "+stories.map(s=>s.source_url||"").join("\n- "),"","Project notes:","- "+notes.filter(n=>!n.storyId).map(n=>n.text).join("\n- "),"","Story notes:","- "+notes.filter(n=>n.storyId).map(n=>n.storyId+": "+n.text).join("\n- ")].join("\n")}
function renderProject(id){const p=state.store.projects.find(x=>x.id===id);if(!p){renderProjects();return}state.projectId=id;const links=projectStories(state.store,id);const stories=links.map(x=>findStory(x.storyId)).filter(Boolean);const notes=projectNotes(state.store,id);const prompt=projectPrompt(p,stories,notes);app.innerHTML=backHeader()+'<h1 class="page-title">'+esc(p.title)+'</h1><p class="subheading">'+links.length+' saved stories</p><div class="project-tools"><button class="outline-button" data-action="add-news" data-project="'+esc(id)+'">+ Add news</button><button class="outline-button" data-action="copy-prompt" data-project="'+esc(id)+'">Copy prompt for AI</button></div><button class="prompt-toggle" data-action="toggle-prompt">See prompt ›</button><pre class="prompt-preview" id="promptPreview" hidden>'+esc(prompt)+'</pre><div>'+stories.map(s=>'<article class="project-story" data-story="'+esc(s.id)+'"><h3>'+esc(title(s))+'</h3><p>'+esc([s.source_name,fmt(s.published_at||s.created_at)].filter(Boolean).join(" · "))+'</p>'+notes.filter(n=>String(n.storyId)===String(s.id)).map(n=>'<div class="note-row">'+esc(n.text)+'<time>'+esc(fmt(n.created))+'</time></div>').join("")+'</article>').join("")+'</div><h2 class="section-title">Notes</h2><div class="notes-list">'+notes.map(n=>'<div class="note-row">'+(n.storyId?'<strong>'+esc(title(findStory(n.storyId)||{headline:"Saved story"}))+'</strong><br>':"")+esc(n.text)+'<time>'+esc(fmt(n.created))+'</time></div>').join("")+'</div><form class="note-composer" id="noteForm"><input name="note" placeholder="Add a note..." aria-label="Add a note"><button aria-label="Add note">+</button></form>';$("#feedHeaderActions").hidden=true}
function renderSearch(){const q=state.query;const rows=q?searchStories(state.stories,q):[];app.innerHTML='<input class="search-input" id="searchInput" type="search" placeholder="Search stories" value="'+esc(q)+'" autocomplete="off"><p class="search-hint">Matches complete words.</p>'+(q.length>0&&q.trim().length<2?'<p class="search-hint">Keep typing. Search matches whole words.</p>':q?rows.length?'<p class="search-count">'+rows.length+' '+(rows.length===1?'story':'stories')+'</p>'+rows.map(s=>storyRow(s)).join(""):'<div class="no-results">No stories match "'+esc(q)+'".<br><a href="#" data-action="clear-search">Clear search</a></div>':'');$("#feedHeaderActions").hidden=true}
function renderSettings(){app.innerHTML=backHeader()+'<h1 class="page-title">Settings</h1><div class="settings-row" data-action="report">Report a problem <span>›</span></div><div class="settings-row" data-action="about">About Wordds <span>›</span></div>';$("#feedHeaderActions").hidden=true}
function render(){document.querySelectorAll(".bottom-nav button").forEach(b=>b.classList.toggle("active",b.dataset.action===state.view));$(".bottom-nav").hidden=state.view==="detail"||state.view==="project";if(state.view==="feed")renderFeed();else if(state.view==="projects")renderProjects();else if(state.view==="project")renderProject(state.projectId);else if(state.view==="detail")renderDetail(state.storyId);else if(state.view==="search")renderSearch();else if(state.view==="settings")renderSettings()}
function navigate(view){const keepProject=state.projectId;state.view=view;state.storyId=null;if(view==="project")state.projectId=keepProject;else if(view!=="detail")state.projectId=null;render();window.scrollTo(0,0)}
function openSheet(content){sheetRoot.innerHTML='<div class="sheet-backdrop" data-action="close-sheet"><section class="sheet" role="dialog" aria-modal="true">'+content+'</section></div>'}
function closeSheet(){sheetRoot.innerHTML=""}
function openFilter(){const cats=state.categories;const ticked=state.categoryTicks.size?[...state.categoryTicks].map(slug=>cats.find(c=>c.slug===slug)?.name||slug).join(", "):"";const status=state.categoryTicks.size?"Showing only "+esc(ticked):"No category ticked: showing all categories";openSheet('<h2>Filter</h2><p class="sheet-help" id="filterStatus">'+status+'</p><div class="sheet-row"><label for="selectAll">Select all <small>All shown / clears ticks</small></label><input id="selectAll" type="checkbox" '+(!state.categoryTicks.size?'checked':'')+'></div>'+cats.map(c=>'<div class="sheet-row"><label for="cat-'+esc(c.slug)+'">'+esc(c.name)+'</label><input type="checkbox" id="cat-'+esc(c.slug)+'" data-filter-category="'+esc(c.slug)+'" '+(state.categoryTicks.has(c.slug)?'checked':'')+'></div>').join("")+'<div class="sheet-row"><label>Source</label><select class="sheet-select" id="filterSource"><option value="">All</option>'+state.sources.map(s=>'<option '+(s.name===state.source?'selected':'')+'>'+esc(s.name)+'</option>').join("")+'</select></div><div class="sheet-row"><label>Date</label><select class="sheet-select" id="filterRange"><option value="">Any time</option><option value="1">Today</option><option value="7">Last 7 days</option><option value="30">Last 30 days</option></select></div><button class="black-button sheet-primary" data-action="apply-filter">Show '+filtered().length+' stories</button>')}
function openAddProject(storyId){const ps=state.store.projects;openSheet('<h2>Add to project</h2><p class="sheet-help">Choose where to add this story.</p>'+ps.map(p=>'<div class="sheet-row" data-action="add-existing" data-project="'+esc(p.id)+'" data-story="'+esc(storyId)+'"><label>'+esc(p.title)+' · '+projectStories(state.store,p.id).length+' stories</label><span>›</span></div>').join("")+'<form id="createAndAdd" class="create-project"><input name="title" placeholder="Project name" required><button class="black-button">Create and add</button></form>')}
function openAddNews(projectId){openSheet('<h2>Add news</h2><input id="addNewsSearch" class="sheet-input" placeholder="Search stories"><div id="addNewsRows">'+state.stories.slice(0,30).map(s=>'<div class="sheet-row" data-action="add-news-story" data-story="'+esc(s.id)+'" data-project="'+esc(projectId)+'"><label>'+esc(title(s))+'</label><span>+</span></div>').join("")+'</div>')}
function addToProject(projectId,storyId){state.store=addStory(state.store,projectId,storyId);save();closeSheet();toast("Added to "+(state.store.projects.find(p=>p.id===projectId)?.title||"project"))}
document.addEventListener("click",async e=>{
 const action=e.target.closest("[data-action]")?.dataset.action;
 const story=e.target.closest("[data-story]")?.dataset.story;
 const category=e.target.closest("[data-category]");
 if(category){state.activeCategory=category.dataset.category||null;state.categoryTicks.clear();renderFeed();return}
 if(story){state.returnView=state.view;state.view="detail";state.storyId=story;await render();window.scrollTo(0,0);return}
 if(!action)return;
 if(action==="feed"||action==="projects"||action==="search"||action==="settings"){navigate(action);return}
 if(action==="back"){navigate(state.view==="detail"?state.returnView:state.view==="project"?"projects":"feed");return}
 if(action==="filter"){openFilter();return}
 if(action==="close-sheet"){if(e.target.classList.contains("sheet-backdrop"))closeSheet();return}
 if(action==="apply-filter"){state.categoryTicks=new Set([...sheetRoot.querySelectorAll("[data-filter-category]:checked")].map(x=>x.dataset.filterCategory));state.source=$("#filterSource")?.value||"";state.range=$("#filterRange")?.value||"";closeSheet();state.activeCategory=null;renderFeed();return}
 if(action==="add-to-project"){openAddProject(e.target.closest("[data-story]")?.dataset.story||state.storyId);return}
 if(action==="add-existing"){addToProject(e.target.dataset.project,e.target.dataset.story);return}
 if(action==="add-news"){openAddNews(e.target.dataset.project);return}
 if(action==="add-news-story"){addToProject(e.target.dataset.project,e.target.dataset.story);return}
 if(action==="toggle-prompt"){const p=$("#promptPreview");p.hidden=!p.hidden;e.target.textContent=p.hidden?"See prompt ›":"Hide prompt";return}
 if(action==="copy-prompt"){const p=state.store.projects.find(x=>x.id===e.target.dataset.project);const links=projectStories(state.store,p.id);const s=links.map(x=>findStory(x.storyId)).filter(Boolean);const text=projectPrompt(p,s,projectNotes(state.store,p.id));await navigator.clipboard.writeText(text);e.target.textContent="Copied, paste in any AI";return}
 if(action==="clear-search"){e.preventDefault();state.query="";renderSearch();return}
 if(action==="report"){openSheet('<h2>Report a problem</h2><p class="sheet-help">Describe the issue and copy the report to send it.</p><textarea class="sheet-input" id="reportText" rows="4" placeholder="What went wrong?"></textarea><button class="black-button sheet-primary" data-action="copy-report">Copy report</button>');return}
 if(action==="copy-report"){await navigator.clipboard.writeText("Wordds report\n"+$("#reportText").value+"\n"+location.href);closeSheet();toast("Report copied");return}
 if(action==="about"){openSheet('<h2>About Wordds</h2><p class="sheet-help">Business news in 60 wordds. Updated automatically for busy people.</p>');return}
 if(action==="retry"){boot();return}
});
document.addEventListener("change",e=>{
 if(e.target.id==="selectAll"&&e.target.checked){state.categoryTicks.clear();sheetRoot.querySelectorAll("[data-filter-category]").forEach(x=>x.checked=false);$("#filterStatus").textContent="No category ticked: showing all categories";return}
 if(e.target.matches("[data-filter-category]")){const names=[...sheetRoot.querySelectorAll("[data-filter-category]:checked")].map(x=>state.categories.find(c=>c.slug===x.dataset.filterCategory)?.name||x.dataset.filterCategory);$("#filterStatus").textContent=names.length?"Showing only "+names.join(" and "):"No category ticked: showing all categories";const all=$("#selectAll");if(all)all.checked=false;let rows=state.stories;if(names.length)rows=rows.filter(s=>[...sheetRoot.querySelectorAll("[data-filter-category]:checked")].some(x=>(s.rss_category_slug||s.category_slug)===x.dataset.filterCategory));const source=$("#filterSource")?.value;if(source)rows=rows.filter(s=>s.source_name===source);const range=$("#filterRange")?.value;if(range)rows=rows.filter(s=>Date.now()-new Date(String(s.published_at||s.created_at).replace(" ","T")+"Z").getTime()<=Number(range)*86400000);const btn=$("[data-action=apply-filter]");if(btn)btn.textContent="Show "+rows.length+" stories"}
});
document.addEventListener("input",e=>{
 if(e.target.id==="searchInput"){state.query=e.target.value;renderSearch();const input=$("#searchInput");input.focus();input.setSelectionRange(input.value.length,input.value.length)}
 if(e.target.id==="addNewsSearch"){const q=e.target.value;const rows=q?searchStories(state.stories,q):state.stories.slice(0,30);$("#addNewsRows").innerHTML=rows.map(s=>'<div class="sheet-row" data-action="add-news-story" data-story="'+esc(s.id)+'" data-project="'+esc(state.projectId)+'"><label>'+esc(title(s))+'</label><span>+</span></div>').join("")}
});
document.addEventListener("submit",e=>{
 if(e.target.id==="createProject"){e.preventDefault();try{state.store=createProject(state.store,new FormData(e.target).get("title"));save();renderProjects()}catch(err){toast(err.message)}}
 if(e.target.id==="createAndAdd"){e.preventDefault();try{state.store=createProject(state.store,new FormData(e.target).get("title"));const p=state.store.projects.at(-1);state.store=addStory(state.store,p.id,state.storyId);save();closeSheet();toast("Added to "+p.title)}catch(err){toast(err.message)}}
 if(e.target.id==="noteForm"){e.preventDefault();const value=new FormData(e.target).get("note");try{state.store=addNote(state.store,state.projectId,value);save();renderProject(state.projectId)}catch(err){toast(err.message)}}
});
document.addEventListener("keydown",e=>{if(e.key==="Escape"){closeSheet();return}if((e.key==="Enter"||e.key===" ")&&e.target.matches("[data-story]")){e.preventDefault();e.target.click()}});
$("#feedHeaderActions").hidden=false;
boot();
