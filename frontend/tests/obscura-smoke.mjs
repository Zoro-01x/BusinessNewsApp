import { createServer } from "node:http";
import { readFile, stat } from "node:fs/promises";
import { resolve, extname, sep } from "node:path";
import { chromium } from "playwright";
const root=resolve("frontend"), api=process.env.WORDDS_API_BASE||"https://business-news-app.vercel.app", port=4173;
const mime={".html":"text/html; charset=utf-8",".js":"text/javascript; charset=utf-8",".css":"text/css; charset=utf-8",".svg":"image/svg+xml"};
const server=createServer(async(req,res)=>{try{const u=new URL(req.url,"http://127.0.0.1:"+port);if(/^\/(stories(?:\/[^/]*)?|categories|sources)$/.test(u.pathname)){const r=await fetch(new URL(req.url,api));res.writeHead(r.status,{"content-type":r.headers.get("content-type")||"application/json"});res.end(Buffer.from(await r.arrayBuffer()));return;}const rel=u.pathname==="/app"||u.pathname==="/ "||u.pathname==="/"?"index.html":u.pathname.slice(1);const file=resolve(root,rel);if(file!==root&&!file.startsWith(root+sep)){res.writeHead(403);res.end();return;}await stat(file);res.writeHead(200,{"content-type":mime[extname(file)]||"application/octet-stream"});res.end(await readFile(file));}catch(e){res.writeHead(502);res.end(String(e));}});
await new Promise(r=>server.listen(port,"127.0.0.1",r));
let browser,context;
try{
 const probe=await fetch(api+"/stories?limit=2&offset=0");if(!probe.ok)throw new Error("API probe HTTP "+probe.status);const rows=await probe.json();if(!Array.isArray(rows)||!rows.length)throw new Error("API returned no feed rows");
 browser=await chromium.connectOverCDP(process.env.BROWSER_CDP_URL||"ws://127.0.0.1:9222");
 context=await browser.newContext({viewport:{width:390,height:844},deviceScaleFactor:1,hasTouch:true});
 const page=await context.newPage();page.on("pageerror",e=>console.error("PAGE_ERROR",e.message));
 await page.goto("http://127.0.0.1:"+port+"/app",{waitUntil:"networkidle",timeout:60000});
 await page.locator(".story-row").first().waitFor({state:"visible",timeout:30000});
 await page.screenshot({path:"artifacts/wordds-visual-qa/obscura-smoke-feed-390x844.png",fullPage:true});
 const count=await page.locator(".story-row").count();if(!count)throw new Error("Feed has no visible story rows");
 await page.locator("[data-action=filter]").click();await page.locator(".sheet").waitFor({state:"visible",timeout:10000});
 const category=page.locator("[data-filter-category]").first();await category.check({force:true});
 const chosen=await category.getAttribute("data-filter-category");if(!chosen)throw new Error("Filter category control missing data-filter-category");
 const apply=page.locator("[data-action=apply-filter]");await apply.waitFor({state:"visible"});await apply.click({force:true});
 await page.locator(".sheet").waitFor({state:"hidden",timeout:10000});
 const checked=await page.locator(".story-row").count();if(checked===0)throw new Error("Applying selected category produced zero visible feed rows");
 console.log(JSON.stringify({smoke:"PASS",viewport:"390x844",initialRows:count,selectedCategory:chosen,filteredRows:checked,screenshot:"artifacts/wordds-visual-qa/obscura-smoke-feed-390x844.png"}));
}catch(e){console.error("SMOKE_FAIL:",e.stack||e);process.exitCode=1;}finally{try{await context?.close()}catch{}try{await browser?.close()}catch{}await new Promise(r=>server.close(r));}
