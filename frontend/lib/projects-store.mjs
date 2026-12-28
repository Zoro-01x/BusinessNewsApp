const KEY="wordds.store.v1";
const VERSION=1;
const uid=()=>globalThis.crypto?.randomUUID?.()||"p-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2,8);
const parse=(v,fallback)=>{try{const x=JSON.parse(v);return x??fallback}catch{return fallback}};
const empty=()=>({version:VERSION,projects:[],projectStories:[],notes:[],migrationVersion:0});
export function readStore(storage=localStorage){const raw=parse(storage.getItem(KEY),null);return raw&&raw.version===VERSION?raw:empty()}
export function writeStore(store,storage=localStorage){storage.setItem(KEY,JSON.stringify({...store,version:VERSION}));}
export function migrateLegacy(storage=localStorage){
 let s=readStore(storage);const before={projects:s.projects.length,stories:s.projectStories.length,notes:s.notes.length};
 if(s.migrationVersion>=1)return {store:s,migrated:false,counts:{before,after:{projects:s.projects.length,stories:s.projectStories.length,notes:s.notes.length},projects:s.projects.length,stories:s.projectStories.length,notes:s.notes.length}}};
 const savedRaw=parse(storage.getItem("bn.saved"),[]),notesRaw=parse(storage.getItem("bn.notes"),[]);
 const saved=Array.isArray(savedRaw)?savedRaw:(savedRaw&&typeof savedRaw==="object"?Object.keys(savedRaw).filter(k=>savedRaw[k]):[]);
 const legacyNotes=Array.isArray(notesRaw)?notesRaw:(notesRaw&&typeof notesRaw==="object"?Object.entries(notesRaw).flatMap(([storyId,value])=>(Array.isArray(value)?value:[value]).filter(Boolean).map(n=>typeof n==="string"?{storyId,text:n}:{storyId,...n})):[]);
 const storyIdOf=n=>String(n.storyId??n.story_id??n.story??"");
 const ids=new Set([...saved.map(x=>String(typeof x==="object"?(x.storyId??x.story_id??x.id):x)),...legacyNotes.map(storyIdOf)].filter(Boolean));
 if(ids.size||legacyNotes.length){
  const p={id:uid(),title:"Saved stories",created:new Date().toISOString()};s.projects.push(p);
  const savedDates=new Map(saved.map(item=>{const storyId=String(typeof item==="object"?(item.storyId??item.story_id??item.id):item);return [storyId,String(item?.added??item?.createdAt??item?.created_at??new Date().toISOString())]}));
  for(const storyId of ids){const noteDate=legacyNotes.find(n=>storyIdOf(n)===storyId);s.projectStories.push({projectId:p.id,storyId,added:savedDates.get(storyId)||String(noteDate?.createdAt??noteDate?.created_at??noteDate?.created??new Date().toISOString())})}
  for(const n of legacyNotes){const storyId=storyIdOf(n);s.notes.push({id:String(n.id||uid()),projectId:p.id,storyId:storyId||null,text:String(n.text??n.note??""),created:String(n.createdAt??n.created_at??n.created??new Date().toISOString())})}
 }
 s.migrationVersion=1;writeStore(s,storage);
 return {store:s,migrated:true,counts:{before,after:{projects:s.projects.length,stories:s.projectStories.length,notes:s.notes.length},projects:s.projects.length,stories:s.projectStories.length,notes:s.notes.length}}};
}
export function createProject(store,title){const name=String(title||"").trim();if(!name)throw new Error("Enter a project name.");const p={id:uid(),title:name,created:new Date().toISOString()};return {...store,projects:[...store.projects,p]}}
export function addStory(store,projectId,storyId){const id=String(storyId);if(store.projectStories.some(x=>x.projectId===projectId&&String(x.storyId)===id))return store;return {...store,projectStories:[...store.projectStories,{projectId,storyId:id,added:new Date().toISOString()}]}}
export function addNote(store,projectId,text,storyId=null){const value=String(text||"").trim();if(!value)throw new Error("Write a note first.");return {...store,notes:[...store.notes,{id:uid(),projectId,storyId:storyId==null?null:String(storyId),text:value,created:new Date().toISOString()}]}}
export function projectStories(store,projectId){return store.projectStories.filter(x=>x.projectId===projectId)}
export function projectNotes(store,projectId){return store.notes.filter(x=>x.projectId===projectId).sort((a,b)=>a.created.localeCompare(b.created))}
export function legacyMigrationCounts(storage=localStorage){const saved=parse(storage.getItem("bn.saved"),[]),notes=parse(storage.getItem("bn.notes"),[]);return {saved:Array.isArray(saved)?saved.length:Object.keys(saved||{}).length,notes:Array.isArray(notes)?notes.length:Object.keys(notes||{}).length}}
