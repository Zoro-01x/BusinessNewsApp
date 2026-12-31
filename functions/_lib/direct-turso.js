const BUSINESS = new Set(["business-economy","markets-finance","technology","india-national","world-international","politics-governance"]);
const EXCLUDE = [/^\s*how\s+to\b/i,/^\s*quiz\s*:/i,/\bcomedian\b/i,/\bcampervan\b/i,/\b(?:movie|movies|films?|cinema|box office|Harry Potter|Jumanji|Dune)\b/i,/\bmockumentary\b/i,/\bmy kids\b.*\bhobbies\b/i,/\betiquette experts\b/i,/\bstray animals\b/i,/\bpushing through burnout\b/i,/\bfinancial future faking\b|\bdivorce attorney\b/i];
const IMPACT = /\b(?:business|company|companies|corporate|firm|firms|ceo|cfo|employee|employees|jobs|hiring|layoffs|revenue|earnings|profit|sales|shares|stocks?|market|markets|investor|investors|investment|funding|startup|startups|merger|acquisition|trade|tariff|sanction|export|import|oil|energy|gas|supply|shipping|manufacturing|factory|ai|artificial intelligence|cyber|hack|breach|competition|subsidy|subsidies|minimum wage|wage|wages|labor|labour|worker|workers|geothermal|grid|power|electricity|renewable|solar|wind|utility|utilities|semiconductor|chip|chips|inflation|gdp|economy|economic|bank|banks|rbi|interest rate|currency|tax|budget|capital|credit|debt|bond|finance|financial|retail|retailer|real estate|property|billion|million)\b/i;
const DIRECT = /\b(?:business|manufacturer|manufacturers|supplier|suppliers|equipment|borrowing|price|prices|pricing|subscription|subscriptions|inflation|ai|artificial intelligence|cyber|cyberattack|hack|hacks|breach|breaches|chip|chips|semiconductor|competition|subsidy|subsidies|minimum wage|wage|wages|labor|labour|worker|workers|fortune|entrepreneur|industrialist|tycoon|geothermal|grid|power|electricity|renewable|solar|wind|utility|utilities|ceo|cfo|company|companies|firm|firms|corporate|employee|employees|client|clients|founder|co-founder|revenue|earnings|profit|sales|shareholders?|merger|acquisition|workforce|enterprise|retailer|retail|investor|investors|investment|funding|startup|startups|bankruptcy|bankruptcies|billionaire|donation|pledge|restaurant)\b/i;
const CATEGORY_NAMES = {"business-economy":"Business & Economy","markets-finance":"Markets & Finance","technology":"Technology","india-national":"India / National","world-international":"World / International","politics-governance":"Politics & Governance","science":"Science","health":"Health","education-career":"Education & Career","sports":"Sports","entertainment":"Entertainment","lifestyle":"Lifestyle","environment-weather":"Environment & Weather","crime-law":"Crime & Law"};
// Subcategory names in rss_taxonomy.py map order (mirrors the Python
// /industries shape {name, slug, story_count}).
const SUBCATEGORY_NAMES = ["US","UK / Europe","China","Russia","Middle East","War & Conflict","Diplomacy","National Politics","States","Govt Schemes","Defence","Elections","Judiciary / Law","Corruption / Scam","Economy / GDP","RBI / Banking","Startups","Jobs","Corporate / Business","Real Estate","Agriculture Business","Stocks","Crypto","Mutual Funds / SIP","Bonds / G-Sec","Forex","Commodities","AI","Gadgets","Cybersecurity","SpaceTech","EV / Chips","Space / Research","Diseases","Mental Health / Fitness","Medicine","Exams","College / Abroad","Cricket","Football","Olympics / Others","Cinema / OTT","Gaming","Music / Celebrity","Food / Travel","Fashion / Religion","Weather / Disaster","Climate / Pollution","Crime","Cyber Crime"];
// Batch 3 AI taxonomy mirror (backend/ai_taxonomy.py is canonical; only the
// slug->primary map is needed here for filter validation).
const AI_SUBCATEGORY_PARENT={"corporate-earnings":"business-economy","startups-funding":"business-economy","trade-policy":"business-economy","jobs-labour":"business-economy","real-estate-housing":"business-economy","stocks-markets":"markets-finance","mutual-funds-sips":"markets-finance","bonds-gsec":"markets-finance","banking-rbi":"markets-finance","crypto-assets":"markets-finance","artificial-intelligence":"technology","gadgets-devices":"technology","cybersecurity":"technology","internet-platforms":"technology","semiconductors-ev":"technology","national-politics":"india-national","state-politics":"india-national","government-schemes":"india-national","defence-security":"india-national","agriculture-rural":"india-national","united-states":"world-international","europe-uk":"world-international","china-asia":"world-international","middle-east":"world-international","war-diplomacy":"world-international","elections-voting":"politics-governance","courts-judiciary":"politics-governance","laws-regulation":"politics-governance","corruption-accountability":"politics-governance","public-services":"politics-governance","space-exploration":"science","scientific-research":"science","astronomy-physics":"science","biology-biotech":"science","earth-climate-science":"science","diseases-outbreaks":"health","mental-health-fitness":"health","medicine-pharma":"health","healthcare-system":"health","nutrition-wellness":"health","exams-admissions":"education-career","higher-education":"education-career","careers-skills":"education-career","edtech-learning":"education-career","student-life":"education-career","cricket":"sports","football":"sports","olympics-multi-sport":"sports","sports-business":"sports","athletes-stories":"sports","cinema-ott":"entertainment","music-celebrity":"entertainment","gaming-esports":"entertainment","television-streaming":"entertainment","box-office-awards":"entertainment","food-travel":"lifestyle","fashion-beauty":"lifestyle","home-living":"lifestyle","relationships-family":"lifestyle","pets-animals":"lifestyle","weather-disaster":"environment-weather","climate-pollution":"environment-weather","energy-transition":"environment-weather","wildlife-nature":"environment-weather","water-resources":"environment-weather","crime-incidents":"crime-law","cybercrime-fraud":"crime-law","courts-trials":"crime-law","policing-enforcement":"crime-law","scams-corruption":"crime-law"};
const AI_SUBCATEGORY_SLUGS=new Set(Object.keys(AI_SUBCATEGORY_PARENT));
const LIST_COLUMNS = "s.id,s.headline,s.summary_60,s.source_url,s.source_name,s.author,s.published_at,s.category_id,s.industry_id,s.tags,s.impact_tags,s.image_url,s.is_breaking,s.moderation_status,s.created_at,s.rss_category_slug,s.rss_subcategory_slug,s.subcategory_slugs,s.business_impact";
const LIST_OUTPUT_COLUMNS = "id,headline,summary_60,source_url,source_name,author,published_at,category_id,industry_id,tags,impact_tags,image_url,is_breaking,moderation_status,created_at,rss_category_slug,rss_subcategory_slug,subcategory_slugs,business_impact,category_name,category_slug,industry_name,industry_slug";
function slugify(v){return String(v||"").toLowerCase().replace(/[^a-z0-9]+/g,"-").replace(/^-+|-+$/g,"")}
function escapeLike(v){return String(v||"").replace(/\\/g,"\\\\").replace(/%/g,"\\%").replace(/_/g,"\\_")}
function relevant(s) {
  const h=String(s.headline||"").trim(); if(!h||EXCLUDE.some(r=>r.test(h)))return false;
  if(s.business_impact)return true;
  const c=String(s.rss_category_slug||"").toLowerCase();
  const evidence=String(s.summary_60||"")+" "+String(s.content||"");
  if(["uncategorized","world-international","india-national","politics-governance"].includes(c)) {
    const corroboration=[/\b(?:company|companies|firm|firms|ceo|cfo|founder|executive|employee|workers?)\b/i.test(evidence),/\b(?:industry|technology|artificial intelligence|ai|energy|geothermal|grid|delivery|manufacturing|semiconductor|chip)\b/i.test(evidence),/\b(?:revenue|earnings|profit|sales|subsidy|subsidies|wage|labor|labour|investment|market|economy|economic|trade|tariff)\b/i.test(evidence)];
    if(corroboration.filter(Boolean).length>=2) return true;
  }
  if(!BUSINESS.has(c)) return (c==="uncategorized"||c==="lifestyle"||c==="entertainment")&&DIRECT.test(h);
  if(["world-international","india-national","politics-governance"].includes(c)&&!IMPACT.test(h))return false;
  return true;
}
function cleanSummary(input, author="", headline="") {
  let v=String(input||"").replace(/\s+/g," ").trim();
  if(!v)return "";
  if(headline&&headline.trim().split(/\s+/).length>=3)v=v.replace(new RegExp(headline.trim().replace(/[.*+?^${}()|[\]\\]/g,"\\$&"),"ig")," ");
  v=v.replace(/^(?:[|•]\s*)?Today\s+News\s+View\s+Market\s+Dashboard\s*/i,"").replace(/^Bloomberg\/Getty Images\s*/i,"").replace(/^Illustration:\s*Binay Sinha\s*/i,"").replace(/^(?:illustration|photo(?:graph)?|image|graphic)\s*:\s*(?:by\s+)?[\p{Lu}][\p{L}.'’ -]{1,70}?(?=\s+[A-Z][a-z]|[|:—–,]|$)[|:—–,]?\s*/u,"");
  const by=String(author||"").replace(/^by\s+/i,"").trim();if(by&&v.toLowerCase().startsWith(by.toLowerCase()))v=v.slice(by.length).replace(/^\s*[:,—–-]?\s*/,"");
  v=v.replace(/^Subrata\s+Panda\s+(?=[A-Z])/u,"").replace(/\(image\s*:\s*[^)]*\)/ig," ").replace(/\bimage\s*:\s*[^.!?]*(?:[.!?]|$)/ig," ").replace(/\blast updated\s*:?\s*.*?(?=\blisten to this article\b|$)/ig," ").replace(/\blisten to this article\b/ig," ").replace(/\b\d+\s+min(?:ute)?s?\s+read\b/ig," ");
  v=v.split(/(?<=[.!?])\s+/).filter(x=>!/^\s*(?:advertisement|all rights reserved|related topics|more on this story)\.?$/i.test(x)&&!/^\s*(?:image|illustration|photo|photograph)\s*:/i.test(x)).join(" ").replace(/\s+/g," ").trim();
  if(/(?:\.{3,}|…+)\s*$/.test(v)){v=v.replace(/(?:\.{3,}|…+)\s*$/,"").trim();const e=Math.max(v.lastIndexOf("."),v.lastIndexOf("!"),v.lastIndexOf("?"));v=e>=0?v.slice(0,e+1):"";}
  return v;
}
function hydrate(row) {
 const s={...row};
 for(const k of ["source_url","image_url"])try{const u=new URL(s[k]);if(!["http:","https:"].includes(u.protocol))s[k]=null}catch{if(s[k])s[k]=null}
 s.summary_60=cleanSummary(s.summary_60,s.author,s.headline);
 if(s.summary_60&&s.summary_60.split(/\s+/).length<25)s.summary_60="";
 if(s.content!=null)s.content=String(s.content).slice(0,4000);
 try{s.tags=Array.isArray(s.tags)?s.tags:JSON.parse(s.tags||"[]")}catch{s.tags=[]}
 try{s.impact_tags=Array.isArray(s.impact_tags)?s.impact_tags:JSON.parse(s.impact_tags||"[]")}catch{s.impact_tags=[]}
 try{s.subcategories=Array.isArray(s.subcategory_slugs)?s.subcategory_slugs:JSON.parse(s.subcategory_slugs||"[]")}catch{s.subcategories=[]}
 s.business_impact=s.business_impact?1:0;
 s.impact_dims=String(s.impact_dim_slugs||"").split(",").filter(Boolean);delete s.impact_dim_slugs;
 if(CATEGORY_NAMES[s.rss_category_slug]){s.category_slug=s.rss_category_slug;s.category_name=CATEGORY_NAMES[s.rss_category_slug]}
 return s;
}
function priority(s){if(s.rss_subcategory_slug==="startups")return 2;return {"business-economy":0,"markets-finance":1,technology:2,"india-national":3,"world-international":4}[s.rss_category_slug]??5}
// Default feed: recency first; category priority only breaks exact
// timestamp ties so older Business stories cannot bury newer stories.
function compareDefaultFeed(a,b){return String(b.published_at||b.created_at||"").localeCompare(String(a.published_at||a.created_at||""))||priority(a)-priority(b)||b.id-a.id}
function entities(h){const stop=new Set(["The","This","That","What","When","After","Before","How","Why","New","More","Latest","Breaking","India","Indian","United","States","World"]);return new Set((String(h||"").match(/\b[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})*/g)||[]).filter(x=>!stop.has(x.split(" ")[0])).map(x=>x.toLowerCase()))}
function diversify(rows,limit){
 const nonWorld=rows.filter(x=>x.rss_category_slug!=="world-international").length,bmt=rows.filter(x=>priority(x)<=2).length,out=[],prev=[];let wc=0,ic=0;
 for(const r of rows){if(out.length>=limit)break;const world=r.rss_category_slug==="world-international",india=r.rss_category_slug==="india-national";if(out.length<5&&world&&nonWorld>=4&&wc>=1)continue;if(out.length<5&&india&&bmt>=4&&ic>=1)continue;const e=entities(r.headline);if(out.length<10&&e.size&&prev.slice(-2).some(p=>[...e].some(x=>p.has(x))))continue;out.push(r);prev.push(e);if(world&&out.length<=5)wc++;if(india&&out.length<=5)ic++}
 return out;
}
function arg(v){if(v===null||v===undefined)return {type:"null"};if(typeof v==="number"&&Number.isInteger(v))return {type:"integer",value:String(v)};if(typeof v==="number")return {type:"float",value:v};if(typeof v==="boolean")return {type:"integer",value:String(+v)};return {type:"text",value:String(v)}}
function cell(c){if(!c||c.type==="null")return null;if(c.type==="integer")return Number(c.value);if(c.type==="float")return Number(c.value);return c.value}
async function query(env,sql,params=[]){
 const raw=String(env.TURSO_URL||"").replace(/^libsql:\/\//,"").replace(/^https?:\/\//,"").replace(/\/$/,"");
 if(String(env.BUSINESSNEWS_DB||"").toLowerCase()!=="turso"||!raw||!env.TURSO_TOKEN)throw new Error("Cloudflare production Turso bindings missing");
 const body=JSON.stringify({requests:[{type:"execute",stmt:{sql,args:params.map(arg)}},{type:"close"}]});let r=null,lastErr=null;
 for(let attempt=0;attempt<3;attempt++){try{r=await fetch("https://"+raw+"/v2/pipeline",{method:"POST",headers:{Authorization:"Bearer "+env.TURSO_TOKEN,"Content-Type":"application/json"},body});if(r.ok)break;lastErr=new Error("Turso HTTP "+r.status);if(r.status!==429&&r.status<500)break}catch(e){lastErr=e;r=null}if(attempt<2)await new Promise(res=>setTimeout(res,200*(attempt+1)))}
 if(!r||!r.ok)throw lastErr||new Error("Turso HTTP failed");
 const j=await r.json(),result=j.results?.[0]?.response?.result;if(j.results?.some(x=>x.type==="error"))throw new Error(j.results.find(x=>x.type==="error").error?.message||"Turso query error");
 const cols=(result?.cols||[]).map(x=>x.name||"");return (result?.rows||[]).map(row=>Object.fromEntries(cols.map((k,i)=>[k,cell(row[i])])));
}
const json=(data,status=200,extra={})=>new Response(JSON.stringify(data),{status,headers:{"Content-Type":"application/json; charset=utf-8","Cache-Control":"no-store",...extra}});
function csv(v){return String(v||"").split(",").map(x=>x.trim()).filter(Boolean)}
// Batch 2: reader reports inbox + public story notes (Pages mirror of
// backend/routers/reports.py; identical shapes, limits, sanitization).
const READER_TABLES_SQL=[
 "CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY AUTOINCREMENT,message TEXT NOT NULL,url TEXT DEFAULT '',story_id INTEGER,context_json TEXT DEFAULT '{}',ip_hash TEXT DEFAULT '',status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved')),created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)",
 "CREATE TABLE IF NOT EXISTS story_public_notes (id INTEGER PRIMARY KEY AUTOINCREMENT,story_id INTEGER NOT NULL,display_name TEXT NOT NULL DEFAULT 'Reader',body TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'visible' CHECK (status IN ('visible','hidden')),ip_hash TEXT DEFAULT '',created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,FOREIGN KEY (story_id) REFERENCES stories(id))",
 "CREATE INDEX IF NOT EXISTS idx_public_notes_story ON story_public_notes(story_id,created_at DESC)",
 "CREATE INDEX IF NOT EXISTS idx_reports_status_created ON reports(status,created_at DESC)"
];
let readerTablesPromise=null;
let batch3ColumnsPromise=null;
async function ensureBatch3Columns(env){
 if(!batch3ColumnsPromise){
  batch3ColumnsPromise=(async()=>{for(const sql of["ALTER TABLE stories ADD COLUMN subcategory_slugs TEXT DEFAULT '[]'","ALTER TABLE stories ADD COLUMN business_impact INTEGER DEFAULT 0"])try{await query(env,sql)}catch(_e){}})();
 }
 try{await batch3ColumnsPromise}catch(e){batch3ColumnsPromise=null;throw e}
}
async function ensureReaderTables(env){if(!readerTablesPromise){readerTablesPromise=(async()=>{for(const sql of READER_TABLES_SQL)await query(env,sql)})()}try{await readerTablesPromise}catch(e){readerTablesPromise=null;throw e}}
function adminAuthorized(request,env){const expected=String(env?.ADMIN_TOKEN||"");if(!expected)return false;const provided=request.headers.get("x-admin-token")||"";if(provided.length!==expected.length)return false;let diff=0;for(let i=0;i<expected.length;i++)diff|=expected.charCodeAt(i)^provided.charCodeAt(i);return diff===0}
function sanitizeText(value,max){return String(value??"").replace(/<[^>]+>/g," ").replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g," ").replace(/\s+/g," ").trim().slice(0,max)}
function displayNameOrDefault(value){return sanitizeText(value,40)||"Reader"}
function clientIp(request){const fwd=request.headers.get("x-forwarded-for")||"";if(fwd)return fwd.split(",")[0].trim();return request.headers.get("cf-connecting-ip")||""}
async function ipHash(request){const ip=clientIp(request);if(!ip)return "";try{const buf=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(ip));return [...new Uint8Array(buf)].map(b=>b.toString(16).padStart(2,"0")).join("").slice(0,16)}catch{return ""}}
async function rateLimited(env,table,hash){if(!hash)return false;const rows=await query(env,"SELECT COUNT(*) c FROM "+table+" WHERE ip_hash=? AND created_at>=datetime('now','-60 seconds')",[hash]);return Number(rows[0]?.c||0)>=5}
async function readJsonBody(request){try{return await request.json()}catch{return null}}
function sanitizeContext(raw){const clean={};if(raw&&typeof raw==="object"){for(const k of ["viewport","theme","feedView","language","path"]){const v=sanitizeText(raw[k],60);if(v)clean[k]=v}const ua=sanitizeText(raw.userAgent,200);if(ua)clean.userAgent=ua}return clean}
function reportRow(row){if(!row)return row;const {context_json,ip_hash,...rest}=row;let context={};try{context=JSON.parse(context_json||"{}")}catch{}return {...rest,context}}
async function handleReaderWrite(request,env,p){
 const method=request.method;
 const noteCreate=p.match(/^\/stories\/(\d+)\/notes$/);
 const reportPatch=p.match(/^\/reports\/(\d+)$/);
 const notePatch=p.match(/^\/notes\/(\d+)$/);
 const isPublicWrite=method==="POST"&&(p==="/reports"||!!noteCreate);
 if(!isPublicWrite&&!adminAuthorized(request,env))return json({detail:"admin token required"},401);
 await ensureReaderTables(env);
 const hash=await ipHash(request);
 if(method==="POST"&&p==="/reports"){
  const body=await readJsonBody(request)||{};
  const message=sanitizeText(body.message,1000);if(!message)return json({detail:"Report message is required"},422);
  if(await rateLimited(env,"reports",hash))return json({detail:"Too many reports, please wait a minute"},429);
  const storyId=body.storyId!=null&&Number.isFinite(Number(body.storyId))?Number(body.storyId):null;
  const context=JSON.stringify(sanitizeContext(body.context)).slice(0,2000);
  const rows=await query(env,"INSERT INTO reports (message,url,story_id,context_json,ip_hash) VALUES (?,?,?,?,?) RETURNING id",[message,sanitizeText(body.url,500),storyId,context,hash]);
  return json({id:rows[0]?.id,status:"open"},201);
 }
 if(method==="POST"&&noteCreate){
  const storyId=Number(noteCreate[1]);
  const exists=await query(env,"SELECT id FROM stories WHERE id=? AND moderation_status='approved'",[storyId]);if(!exists.length)return json({detail:"Story not found"},404);
  const body=await readJsonBody(request)||{};
  const text=sanitizeText(body.body,500);if(!text)return json({detail:"Note text is required"},422);
  if(await rateLimited(env,"story_public_notes",hash))return json({detail:"Too many notes, please wait a minute"},429);
  const rows=await query(env,"INSERT INTO story_public_notes (story_id,display_name,body,ip_hash) VALUES (?,?,?,?) RETURNING id,story_id,display_name,body,created_at",[storyId,displayNameOrDefault(body.display_name),text,hash]);
  return json(rows[0],201);
 }
 if(method==="PATCH"&&reportPatch){
  const body=await readJsonBody(request)||{};
  if(!["open","resolved"].includes(body.status))return json({detail:"Status must be open or resolved"},422);
  const rows=await query(env,"UPDATE reports SET status=? WHERE id=? RETURNING id,message,url,story_id,context_json,status,created_at",[body.status,Number(reportPatch[1])]);
  if(!rows.length)return json({detail:"Report not found"},404);
  return json(reportRow(rows[0]));
 }
 if(method==="PATCH"&&notePatch){
  const body=await readJsonBody(request)||{};
  if(!["visible","hidden"].includes(body.status))return json({detail:"Status must be visible or hidden"},422);
  const rows=await query(env,"UPDATE story_public_notes SET status=? WHERE id=? RETURNING id,status",[body.status,Number(notePatch[1])]);
  if(!rows.length)return json({detail:"Note not found"},404);
  return json(rows[0]);
 }
 if(method==="DELETE"&&notePatch){
  const rows=await query(env,"DELETE FROM story_public_notes WHERE id=? RETURNING id",[Number(notePatch[1])]);
  if(!rows.length)return json({detail:"Note not found"},404);
  return json({deleted:rows[0].id});
 }
 return json({detail:"Method not allowed"},405,{Allow:"GET, POST, PATCH, DELETE"});
}
export async function handleDirect(request,env){
 const u=new URL(request.url),p=u.pathname;
 if(request.method!=="GET")return handleReaderWrite(request,env,p);
 if(p==="/sources")return json(await query(env,"SELECT * FROM sources ORDER BY name"));
 if(p==="/categories"){
  const rows=await query(env,"SELECT COALESCE(NULLIF(rss_category_slug,''),'uncategorized') slug,COUNT(*) story_count FROM stories WHERE moderation_status='approved' GROUP BY slug");
  const counts=Object.fromEntries(rows.map(x=>[x.slug,x.story_count]));
  return json(Object.entries(CATEGORY_NAMES).map(([slug,name])=>({name,slug,story_count:counts[slug]||0})).concat(counts.uncategorized?[{name:"Uncategorized",slug:"uncategorized",story_count:counts.uncategorized}]:[]));
 }
 if(p==="/industries"){
  const rows=await query(env,"SELECT COALESCE(NULLIF(rss_subcategory_slug,''),'uncategorized') slug,COUNT(*) story_count FROM stories WHERE moderation_status='approved' GROUP BY slug");
  const counts=Object.fromEntries(rows.map(x=>[x.slug,x.story_count]));const out=[],seen=new Set();
  for(const name of SUBCATEGORY_NAMES){const slug=slugify(name);if(seen.has(slug))continue;seen.add(slug);out.push({name,slug,story_count:counts[slug]||0})}
  if(counts.uncategorized)out.push({name:"Uncategorized",slug:"uncategorized",story_count:counts.uncategorized});
  return json(out);
 }
 if(p==="/stories"){await ensureBatch3Columns(env);
  const q=u.searchParams,limit=Math.min(500,Math.max(1,Number(q.get("limit")||50))),offset=Math.max(0,Number(q.get("offset")||0));
  const max=Number(q.get("snapshot_max_id")||0)||Number((await query(env,"SELECT COALESCE(MAX(id),0) max_id FROM stories WHERE moderation_status='approved'"))[0]?.max_id||0);
  const where=["s.moderation_status='approved'","s.id<=?","s.summary_60 IS NOT NULL","trim(s.summary_60)!=''"];const args=[max];
  const add=(field,vals)=>{if(vals.length){where.push("s."+field+" IN ("+vals.map(()=>"?").join(",")+")");args.push(...vals)}};
  const cats=csv(q.get("categories")||q.get("category"));
  const subsRaw=csv(q.get("subcategories"));const subs=subsRaw.filter(x=>AI_SUBCATEGORY_SLUGS.has(x));const bothMode=q.get("mode")==="both";
  const catCond=cats.length?"s.rss_category_slug IN ("+cats.map(()=>"?").join(",")+")":null;
  const subCond=subs.length?"("+subs.map(()=>`s.subcategory_slugs LIKE '%"'||?||'"%'`).join(" OR ")+")":null;
  if(subsRaw.length&&!subs.length){where.push("0=1")}
  else if(catCond&&subCond){where.push(bothMode?`(${catCond} AND ${subCond})`:`((${catCond}) OR ${subCond})`);args.push(...cats,...subs)}
  else if(catCond){where.push(catCond);args.push(...cats)}
  else if(subCond){where.push(subCond);args.push(...subs)}
  const inds=csv(q.get("industries")||q.get("industry"));add("rss_subcategory_slug",inds);
  const src=csv(q.get("sources")||q.get("source"));add("source_name",src);
  const ids=csv(q.get("ids"));if(q.has("ids"))add("id",ids.map(Number).filter(Number.isFinite));
  const excludes=csv(q.get("exclude_ids")).map(Number).filter(Number.isFinite);if(excludes.length){where.push("s.id NOT IN ("+excludes.map(()=>"?").join(",")+")");args.push(...excludes)}
  if(q.has("impact")){where.push("s.id IN (SELECT sit.story_id FROM story_impact_tags sit JOIN impact_dimensions d ON d.id=sit.dimension_id WHERE d.slug=?)");args.push(q.get("impact"))}
  const from=q.get("date_from"),to=q.get("date_to");if(from){where.push("COALESCE(NULLIF(s.published_at,''),s.created_at)>=?");args.push(new Date(from+"T00:00:00+05:30").toISOString().slice(0,19).replace("T"," "))}if(to){where.push("COALESCE(NULLIF(s.published_at,''),s.created_at)<?");args.push(new Date(new Date(to+"T00:00:00+05:30").getTime()+86400000).toISOString().slice(0,19).replace("T"," "))}
  // Server `q` semantics: whole-word (word-start) match, AND across words,
  // each word in headline/summary/source — identical to the FastAPI
  // word_match_pattern semantics. Text is space-padded (common punctuation
  // normalised to spaces) and each word prefix-matched, so "rbi" hits
  // "RBI,"/"RBI's" but never substrings like "tube"/"orbiter". Filtering in
  // SQL before LIMIT means matches beyond the first candidate window are found.
  const words=q.has("q")?q.get("q").trim().toLowerCase().split(/\s+/).filter(Boolean).slice(0,8):[];
  const padded=col=>"' '||replace(replace(replace(lower(coalesce("+col+",'')),'’',' '),'-',' '),'.',' ')||' '";
  const wordLike=(col,w)=>padded(col)+" LIKE ? ESCAPE '\\'";
  for(const w of words){const pattern="% "+escapeLike(w)+"%";where.push("("+["s.headline","s.summary_60","s.source_name"].map(c=>wordLike(c,w)).join(" OR ")+")");args.push(pattern,pattern,pattern)}
  const base="WITH ranked AS (SELECT "+LIST_COLUMNS+",MIN(c.name) category_name,MIN(c.slug) category_slug,MIN(i.name) industry_name,MIN(i.slug) industry_slug,ROW_NUMBER() OVER(PARTITION BY s.source_name,CASE WHEN trim(s.headline)='' THEN s.id ELSE lower(trim(s.headline)) END ORDER BY COALESCE(NULLIF(s.published_at,''),s.created_at) DESC,s.id DESC) dup FROM stories s LEFT JOIN story_categories sc ON sc.story_id=s.id LEFT JOIN categories c ON c.id=sc.category_id LEFT JOIN story_industries si ON si.story_id=s.id LEFT JOIN industries i ON i.id=si.industry_id WHERE "+where.join(" AND ")+" GROUP BY s.id) SELECT "+LIST_OUTPUT_COLUMNS+" FROM ranked WHERE dup=1";
  // The full-CTE COUNT(*) is the most expensive query in this handler; only
  // run it when explicitly requested (?with_total=1). The SPA never reads it.
  const totalCount=q.get("with_total")==="1"?Number((await query(env,"SELECT COUNT(*) AS total_count FROM ("+base+")",args))[0]?.total_count||0):null;
  const defaultFeed=!cats.length&&!subsRaw.length&&!inds.length&&!src.length&&!from&&!to&&!q.has("ids")&&!excludes.length&&!q.has("impact")&&!words.length&&(q.get("sort")||"newest")==="newest";
  let orderSql,orderArgs=[];
  if(words.length){
   const scoreParts=[],scoreArgs=[];
   for(const w of words){const pattern="% "+escapeLike(w)+"%";const wm=["headline","summary_60","source_name"].map(c=>wordLike(c,w));scoreParts.push("(CASE WHEN "+wm.join(" OR ")+" THEN 10 ELSE 0 END)");scoreArgs.push(pattern,pattern,pattern);[2,1,1].forEach((weight,i)=>{scoreParts.push("(CASE WHEN "+wm[i]+" THEN "+weight+" ELSE 0 END)");scoreArgs.push(pattern)})}
   orderSql=" ORDER BY ("+scoreParts.join(" + ")+") DESC,COALESCE(NULLIF(published_at,''),created_at) DESC,id DESC";orderArgs=scoreArgs;
  }else if(defaultFeed){
   orderSql=" ORDER BY COALESCE(NULLIF(published_at,''),created_at) DESC,CASE WHEN rss_subcategory_slug='startups' THEN 2 WHEN rss_category_slug='business-economy' THEN 0 WHEN rss_category_slug='markets-finance' THEN 1 WHEN rss_category_slug='technology' THEN 2 WHEN rss_category_slug='india-national' THEN 3 WHEN rss_category_slug='world-international' THEN 4 ELSE 5 END,id DESC";
  }else{
   const direction=q.get("sort")==="oldest"?"ASC":"DESC";
   orderSql=" ORDER BY COALESCE(NULLIF(published_at,''),created_at) "+direction+",id "+direction;
  }
  const orderedSql=base+orderSql,orderedArgs=[...args,...orderArgs];
  // Chunked accumulation in SQL order until offset+limit *processed* rows
  // are collected, then slice. LIMIT/OFFSET only chunk the raw SQL stream;
  // relevance/diversify processing consumes the accumulated prefix, so
  // pages are disjoint and full (previously a single limit*3 candidate
  // window was consumed differently per page and pages shrank/overlapped).
  const needed=offset+limit,chunkSize=Math.min(1500,Math.max(50,needed*3));
  let sqlOffset=0;const processed=[];let selected=[];
  while(true){
   const chunkRaw=await query(env,orderedSql+" LIMIT ? OFFSET ?",[...orderedArgs,chunkSize,sqlOffset]);
   if(!chunkRaw.length)break;
   sqlOffset+=chunkRaw.length;
   const hydrated=chunkRaw.map(hydrate).filter(s=>s.summary_60);
   if(defaultFeed){
    processed.push(...hydrated.filter(relevant).sort(compareDefaultFeed));
    selected=processed.length>=needed?diversify(processed,needed):processed;
   }else{
    processed.push(...hydrated);selected=processed;
   }
   if(selected.length>=needed||chunkRaw.length<chunkSize)break;
  }
  const rows=selected.slice(offset,needed);
  // Slim list payloads: the explicit column list above never selects the
  // article body (`content` stays detail-only), so before/after are equal.
  const payloadBytes=new TextEncoder().encode(JSON.stringify(rows)).length;
  return json(rows,200,{"X-Feed-Snapshot-Max-Id":String(max),"X-Feed-Payload-Bytes-Before":String(payloadBytes),"X-Feed-Payload-Bytes-After":String(payloadBytes),...(totalCount===null?{}:{"X-Total-Count":String(totalCount)}),"X-Feed-Offset":String(offset),"X-Feed-Limit":String(limit),"X-Feed-Processed-Count":String(selected.length)});
 }
 const m=p.match(/^\/stories\/(\d+)(?:\/(connections))?$/);if(m){await ensureBatch3Columns(env);
  const id=Number(m[1]);
  if(m[2]){
   const exists=await query(env,"SELECT id FROM stories WHERE id=? AND moderation_status='approved'",[id]);if(!exists.length)return json({detail:"Story not found"},404);
   const rows=await query(env,"SELECT sc.id connection_id,sc.why_it_matters_hook,sc.shared_force,sc.relationship_type,sc.hedge_level,r.id,r.headline,r.summary_60,r.source_url,r.source_name,r.published_at,r.created_at,r.image_url,r.rss_category_slug,r.business_impact,r.author,r.tags,r.impact_tags FROM story_connections sc JOIN stories r ON r.id=CASE WHEN sc.from_story_id=? THEN sc.to_story_id ELSE sc.from_story_id END WHERE (sc.from_story_id=? OR sc.to_story_id=?) AND r.moderation_status='approved' ORDER BY sc.created_at DESC,sc.id DESC LIMIT 15",[id,id,id]);
   const out=[],seen=new Set();for(const r of rows){if(seen.has(r.id))continue;seen.add(r.id);if(!relevant(r))continue;out.push(hydrate(r));if(out.length===5)break}return json(out,200,{"Cache-Control":"public, max-age=300, s-maxage=600, stale-while-revalidate=86400"});
  }
  const rows=await query(env,"SELECT s.*,(SELECT c.name FROM story_categories sc JOIN categories c ON c.id=sc.category_id WHERE sc.story_id=s.id ORDER BY c.sort_order,c.id LIMIT 1) category_name,(SELECT c.slug FROM story_categories sc JOIN categories c ON c.id=sc.category_id WHERE sc.story_id=s.id ORDER BY c.sort_order,c.id LIMIT 1) category_slug,(SELECT i.name FROM story_industries si JOIN industries i ON i.id=si.industry_id WHERE si.story_id=s.id ORDER BY si.industry_id LIMIT 1) industry_name,(SELECT i.slug FROM story_industries si JOIN industries i ON i.id=si.industry_id WHERE si.story_id=s.id ORDER BY si.industry_id LIMIT 1) industry_slug,(SELECT GROUP_CONCAT(d.slug,',') FROM story_impact_tags sit JOIN impact_dimensions d ON d.id=sit.dimension_id WHERE sit.story_id=s.id) impact_dim_slugs FROM stories s WHERE s.id=? AND s.moderation_status='approved'",[id]);
  if(!rows.length)return json({detail:"Story not found"},404);return json(hydrate(rows[0]));
 }
 if(p==="/reports"||p==="/owner/notes"){
  if(!adminAuthorized(request,env))return json({detail:"admin token required"},401);
  await ensureReaderTables(env);
  if(p==="/reports"){const st=u.searchParams.get("status");const rows=(st==="open"||st==="resolved")?await query(env,"SELECT id,message,url,story_id,context_json,status,created_at FROM reports WHERE status=? ORDER BY created_at DESC,id DESC LIMIT 100",[st]):await query(env,"SELECT id,message,url,story_id,context_json,status,created_at FROM reports ORDER BY created_at DESC,id DESC LIMIT 100");return json(rows.map(reportRow))}
  const rows=await query(env,"SELECT n.id,n.story_id,s.headline,n.display_name,n.body,n.status,n.created_at FROM story_public_notes n LEFT JOIN stories s ON s.id=n.story_id ORDER BY n.created_at DESC,n.id DESC LIMIT 100");return json(rows);
 }
 const notesGet=p.match(/^\/stories\/(\d+)\/notes$/);
 if(notesGet){
  await ensureReaderTables(env);
  const storyId=Number(notesGet[1]);
  const exists=await query(env,"SELECT id FROM stories WHERE id=? AND moderation_status='approved'",[storyId]);if(!exists.length)return json({detail:"Story not found"},404);
  const rows=await query(env,"SELECT id,story_id,display_name,body,created_at FROM story_public_notes WHERE story_id=? AND status='visible' ORDER BY created_at DESC,id DESC LIMIT 50",[storyId]);
  return json(rows);
 }
 return json({detail:"Not found"},404);
}

// Phase 4 SSR helpers: one approved story for /story/{id} unfurls, and the
// sitemap row set. Both reuse the same Turso pipeline access as the JSON API.
export async function getStoryForSsr(env, id) {
  const rows = await query(env, "SELECT id,headline,summary_60,image_url,source_name,published_at,created_at,rss_category_slug,author FROM stories WHERE id=? AND moderation_status='approved'", [Number(id)]);
  if (!rows.length) return null;
  const story = hydrate(rows[0]);
  if (!story.summary_60 && rows[0].summary_60) {
    // hydrate() blanks <25-word summaries for the feed; SSR still shows the
    // stored text (cleaned) as the page body/meta description.
    story.summary_60 = cleanSummary(rows[0].summary_60, rows[0].author, rows[0].headline);
  }
  return story;
}
export async function listSitemapRows(env) {
  return query(env, "SELECT id, COALESCE(NULLIF(published_at,''),created_at) AS d FROM stories WHERE moderation_status='approved' AND summary_60 IS NOT NULL AND (LENGTH(trim(summary_60))-LENGTH(replace(trim(summary_60),' ',''))+1)>=25 ORDER BY COALESCE(NULLIF(published_at,''),created_at) DESC, id DESC LIMIT 50000");
}

export const __test = { cleanSummary, hydrate, relevant, priority, compareDefaultFeed, diversify, escapeLike, slugify, SUBCATEGORY_NAMES, LIST_COLUMNS, sanitizeText, displayNameOrDefault, adminAuthorized, AI_SUBCATEGORY_SLUGS, AI_SUBCATEGORY_PARENT };
