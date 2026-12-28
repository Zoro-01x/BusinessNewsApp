export function wholeWordMatch(text,query){
 const terms=String(query||"").trim().split(/\s+/).filter(Boolean);
 if(!terms.length)return true;
 const hay=String(text||"");
 return terms.every(term=>new RegExp("(^|[^\\p{L}\\p{N}_])"+escapeRegExp(term)+"(?=$|[^\\p{L}\\p{N}_])","iu").test(hay));
}
function escapeRegExp(value){return value.replace(/\$/g,"\\$").replace(/[.*+?^{}()|[\]\\]/g,"\\$&")}
export function searchStories(stories,query){
 return stories.filter(s=>wholeWordMatch([s.headline,s.summary_60,s.source_name].join(" "),query));
}
