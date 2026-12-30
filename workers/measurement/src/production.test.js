import test from "node:test";
import assert from "node:assert/strict";
import {handleRequest} from "./production.js";
const url="https://wordds-measurement-production.schristiann85.workers.dev/events";
const cases=[
 ["https://business-news-app.vercel.app",204,"https://business-news-app.vercel.app"],
 ["https://business-news-app-git-feat-wordds-measurement-worker-aariv2.vercel.app",403,null],
 ["https://businessnews-preview.pages.dev",403,null],
 ["https://business-news-app.vercel.app.evil.com",403,null],
 ["https://business-news-app-evil.com",403,null],
 ["https://business-news-app-.vercel.app",403,null],
 ["https://evil.vercel.app",403,null]
];
for(const [origin,status,allow] of cases) test(`production CORS: ${origin}`,async()=>{
 const req=new Request(url,{method:"OPTIONS",headers:{Origin:origin,"Access-Control-Request-Method":"POST","Access-Control-Request-Headers":"Content-Type"}});
 const res=await handleRequest(req,{});
 assert.equal(res.status,status);
 assert.equal(res.headers.get("Access-Control-Allow-Origin"),allow);
});
