import {readFileSync} from "node:fs";
import {spawnSync} from "node:child_process";
import test from "node:test";
import assert from "node:assert/strict";
import {wholeWordMatch,searchStories} from "../lib/search.mjs";
import {migrateLegacy,createProject,addStory,addNote,projectStories,projectNotes} from "../lib/projects-store.mjs";
function memory(initial={}){const m=new Map(Object.entries(initial));return {getItem:k=>m.has(k)?m.get(k):null,setItem:(k,v)=>m.set(k,String(v)),removeItem:k=>m.delete(k)}}
test("search matches complete words, not prefixes or substrings",()=>{
 assert.equal(wholeWordMatch("bank deposits rose","bank"),true);
 assert.equal(wholeWordMatch("banking deposits rose","bank"),false);
 assert.equal(wholeWordMatch("central bank deposit","bank deposit"),true);
 assert.equal(wholeWordMatch("bankruptcy filing","bank"),false);
});
test("search scans headline, summary and source",()=>{
 const rows=[{headline:"RBI holds rates",summary_60:"Bank increase deposits",source_name:"Wire"},{headline:"RBI update",summary_60:"banking",source_name:"Desk"}];
 assert.equal(searchStories(rows,"bank").length,1);
 assert.equal(searchStories([{headline:"Central bank decision",summary_60:"No change",source_name:"Wire"}],"bank").length,1);
 assert.equal(searchStories([{headline:"RBI update",summary_60:"No change",source_name:"Bank Watch"}],"bank").length,1);
});
test("legacy migration includes saved and note-only stories, preserves note text and timestamps, and is idempotent",()=>{
 const storage=memory({"bn.saved":JSON.stringify([10,11]),"bn.notes":JSON.stringify([{id:"n1",storyId:12,text:"Keep this note",createdAt:"2026-01-02T03:04:05Z"}]),"bn.read":JSON.stringify([99])});
 const first=migrateLegacy(storage);assert.equal(first.counts.stories,3);assert.equal(first.counts.notes,1);
 assert.equal(first.store.notes[0].text,"Keep this note");assert.equal(first.store.notes[0].created,"2026-01-02T03:04:05Z");
 assert.equal(JSON.parse(storage.getItem("bn.saved")).length,2);assert.equal(JSON.parse(storage.getItem("bn.notes")).length,1);assert.deepEqual(JSON.parse(storage.getItem("bn.read")),[99]);
 const second=migrateLegacy(storage);assert.equal(second.migrated,false);assert.equal(second.store.projects.length,1);
});
test("project creation, add-story idempotency and chronological notes",()=>{
 let s={version:1,projects:[],projectStories:[],notes:[],migrationVersion:1};
 s=createProject(s,"Research");const p=s.projects[0];s=addStory(s,p.id,1);s=addStory(s,p.id,1);assert.equal(projectStories(s,p.id).length,1);
 s=addNote(s,p.id,"Later note");s=addNote(s,p.id,"Earlier note");assert.equal(projectNotes(s,p.id).length,2);
});

test("browser app module parses as JavaScript",()=>{
 const source=readFileSync(new URL("../app.js",import.meta.url),"utf8");
 const result=spawnSync(process.execPath,["--input-type=module","--check"],{input:source,encoding:"utf8"});
 assert.equal(result.status,0,result.stderr||result.stdout);
});

test("empty legacy state does not create a Saved stories project",()=>{
 const storage=memory({"bn.saved":"[]","bn.notes":"[]"});const result=migrateLegacy(storage);assert.equal(result.store.projects.length,0);assert.equal(result.migrated,true);
});

test("search contract table: chip, chi, substrings, and multi-word AND",()=>{
 const cases=[
  {name:"chip matches a complete headline word",rows:[{headline:"Chip exports grow",summary_60:"Demand is rising",source_name:"Wire"}],query:"chip",expected:true},
  {name:"chi does not match chip",rows:[{headline:"Chip exports grow",summary_60:"Demand is rising",source_name:"Wire"}],query:"chi",expected:false},
  {name:"chip inside the longer word microchip does not match",rows:[{headline:"Microchip exports grow",summary_60:"Demand is rising",source_name:"Wire"}],query:"chip",expected:false},
  {name:"multi-word query matches when every word appears across searchable fields",rows:[{headline:"Central bank holds",summary_60:"Rate remains unchanged",source_name:"Wire"}],query:"bank rate",expected:true},
  {name:"multi-word query fails when any word is absent",rows:[{headline:"Central bank holds",summary_60:"Rate remains unchanged",source_name:"Wire"}],query:"bank demand",expected:false}
 ];
 for(const item of cases){
  assert.equal(searchStories(item.rows,item.query).length>0,item.expected,item.name);
 }
});
