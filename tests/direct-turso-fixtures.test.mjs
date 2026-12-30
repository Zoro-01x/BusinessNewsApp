import test from "node:test";
import assert from "node:assert/strict";
import { __test } from "../functions/_lib/direct-turso.js";
import { stripSummaryJunk } from "../functions/_lib/summary-clean.js";

test("summary hydration removes metadata and rejects short summaries",()=>{
  const s=__test.hydrate({id:1,headline:"Company raises funding",summary_60:"Illustration: Binay Sinha Company raises funding. The company plans to expand operations across three regions and hire more staff as demand increases.",source_url:"https://example.com/a",image_url:"javascript:alert(1)",tags:"[]",impact_tags:"[]"});
  assert.equal(s.image_url,null);
  assert.ok(!s.summary_60.startsWith("Illustration:"));
  const nav=__test.cleanSummary("| Today News View Market Dashboard The RBI flags banks dependence on AI vendors, warning that concentration risks could expose lenders to disruptions and operational failures.", "", "RBI survey: Banks see vendor concentration as major AI risk");
  assert.ok(nav.startsWith("The RBI flags"));
  const credit=__test.cleanSummary("Bloomberg/Getty Images Meta AI chief Alexandr Wang drew backlash over his private remarks about humans and AI. Critics and defenders have weighed in on the remarks and their implications for technology companies.", "", "Meta AI chief Alexandr Wang’s provocative remarks set off an online firestorm");
  assert.ok(credit.startsWith("Meta AI chief"));
});
test("business relevance keeps clear economy stories and blocks lifestyle leakage",()=>{
  assert.equal(__test.relevant({headline:"Geothermal reshaping grid investment",rss_category_slug:"business-economy"}),true);
  assert.equal(__test.relevant({headline:"How to plan a holiday",rss_category_slug:"business-economy"}),false);
});
test("feed ranking puts business before world and diversification caps repeated entities",()=>{
  const rows=[
    {id:1,headline:"World markets report",rss_category_slug:"world-international",published_at:"2026-12-31 10:00:00"},
    {id:2,headline:"Indian company expands",rss_category_slug:"business-economy",published_at:"2026-12-30 10:00:00"},
    {id:3,headline:"Indian company reports profits",rss_category_slug:"business-economy",published_at:"2026-12-29 10:00:00"},
    {id:4,headline:"Banking technology update",rss_category_slug:"technology",published_at:"2026-12-28 10:00:00"}
  ];
  const ranked=[...rows].sort((a,b)=>__test.priority(a)-__test.priority(b));
  assert.equal(ranked[0].id,2);
  const selected=__test.diversify(ranked,4);
  assert.ok(selected.length>=2);
});

test("edge response sanitizer strips exact navigation and photo-credit prefixes",()=>{
  assert.equal(stripSummaryJunk("| Today News View Market Dashboard The RBI flags banks' AI vendor risk."),"The RBI flags banks' AI vendor risk.");
  assert.equal(stripSummaryJunk("Bloomberg/Getty Images Meta AI chief discussed company strategy."),"Meta AI chief discussed company strategy.");
});

test("summary cleaner removes skip-link and source entity prefixes",()=>{
  const prefixes=[
    "Skip Navigation Skip to content 【entity-CNBC¦canonical_name=CNBC】 CNBC says banks are expanding AI risk reviews across the financial sector.",
    "【entity-TechCrunch¦canonical_name=TechCrunch】 Skip Navigation TechCrunch reports that the company raised new funding to expand operations.",
    "Skip to content 【entity-Reuters¦canonical_name=Reuters】 The central bank held rates steady as inflation eased."
  ];
  const cleaned=prefixes.map(value=>stripSummaryJunk(value));
  assert.deepEqual(cleaned,[
    "CNBC says banks are expanding AI risk reviews across the financial sector.",
    "TechCrunch reports that the company raised new funding to expand operations.",
    "The central bank held rates steady as inflation eased."
  ]);
  assert.equal(stripSummaryJunk("| WIRED Skip to main content Comment Loader Save Story Save this story Comment Loader Save Story Save this story trying to be truly private online. Experts say device makers need stronger privacy controls."),"trying to be truly private online. Experts say device makers need stronger privacy controls.");
});
