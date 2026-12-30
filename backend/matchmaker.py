"""Stateless Matchmaker: site-owned story index and evidence-backed connections."""
from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone

import requests

log = logging.getLogger("businessnewsapp.matchmaker")
MODEL = "@cf/zai-org/glm-4.7-flash"
API_TIMEOUT = 22
MAX_CANDIDATES = 6
MAX_CONNECTIONS = 3
MAX_NEURONS_PER_RUN = 500.0

def ensure_schema(conn):
    """Idempotent additive schema migration; safe on Turso and SQLite."""
    conn.execute("""CREATE TABLE IF NOT EXISTS story_index_notes (
        story_id INTEGER PRIMARY KEY, force_type TEXT NOT NULL, force_direction TEXT NOT NULL,
        directly_affected_json TEXT NOT NULL DEFAULT '[]', unstated_affected_json TEXT NOT NULL DEFAULT '[]',
        founder_decisions_json TEXT NOT NULL DEFAULT '[]', hedge_level TEXT NOT NULL DEFAULT 'possible',
        story_date TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(story_id) REFERENCES stories(id))""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_story_index_force_date ON story_index_notes(force_type, force_direction, story_date DESC)")
    conn.execute("""CREATE TABLE IF NOT EXISTS story_connection_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT, from_story_id INTEGER NOT NULL, to_story_id INTEGER NOT NULL,
        why_it_matters TEXT NOT NULL, shared_force TEXT NOT NULL, founder_decision TEXT NOT NULL,
        evidence_from_quote TEXT NOT NULL, evidence_to_quote TEXT NOT NULL,
        claim_label TEXT NOT NULL CHECK(claim_label IN ('stated','implied','possible')),
        shown_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, clicked_at TEXT,
        UNIQUE(from_story_id,to_story_id),
        FOREIGN KEY(from_story_id) REFERENCES stories(id), FOREIGN KEY(to_story_id) REFERENCES stories(id))""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_story_connections_from ON story_connection_notes(from_story_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_story_connections_to ON story_connection_notes(to_story_id)")
    conn.commit()

def _call_model(prompt, budget):
    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    account = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
    if not token or not account:
        raise RuntimeError("matchmaker_cloudflare_credentials_missing")
    response = requests.post(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={"messages":[
            {"role":"system","content":"You are a strict source-grounded business news analyst. Never invent facts. Return JSON only."},
            {"role":"user","content":prompt}],
            "max_tokens":650,"temperature":0.1,"stream":False,
            "chat_template_kwargs":{"enable_thinking":False},"reasoning_effort":None,
            "response_format":{"type":"json_object"}},
        timeout=API_TIMEOUT,
    )
    response.raise_for_status()
    payload=response.json()
    result=payload.get("result") or {}
    choices=result.get("choices") or []
    message=(choices[0].get("message") or {}) if choices else {}
    content=message.get("content")
    if not content:
        raise ValueError("matchmaker_empty_model_content")
    usage=result.get("usage") or {}
    neurons=float(usage.get("neurons") or 0)
    budget["neurons"] += neurons
    if budget["neurons"] > MAX_NEURONS_PER_RUN:
        raise RuntimeError("matchmaker_neuron_budget_exhausted")
    parsed=json.loads(content)
    if not isinstance(parsed,dict):
        raise ValueError("matchmaker_invalid_json_object")
    return parsed

def _norm(s):
    return re.sub(r"\s+"," ",str(s or "")).strip().casefold()

def _quote_valid(quote, source):
    q=_norm(quote)
    return bool(q) and q in _norm(source)

def _safe_source_claims(data, source):
    claims=data.get("claims")
    if not isinstance(claims,list) or not claims:
        return False
    for claim in claims:
        if not isinstance(claim,dict) or claim.get("label") not in ("stated","implied","possible"):
            return False
        if not _quote_valid(claim.get("evidence_quote"),source):
            return False
        # Preserve modality. An unhedged claim cannot upgrade source hedges.
        q=_norm(claim.get("evidence_quote")); t=_norm(claim.get("text"))
        if re.search(r"\b(may|might|could|possible|potentially|expected to)\b",q) and not re.search(r"\b(may|might|could|possible|potentially|expected to)\b",t):
            return False
        if re.search(r"\bwill\b",t) and not re.search(r"\bwill\b",q):
            return False
    return True

def _index_note(story, budget):
    source=str(story.get("content") or "")
    if len(source.strip()) < 120:
        raise ValueError("matchmaker_source_text_missing")
    prompt=("Build one compact index note for this story. No candidate pairs. "
      "Directly affected must be explicitly named/affected in source. Unstated affected groups "
      "are possible downstream groups, each with a short channel and an exact quote establishing "
      "the initiating force; do not invent facts about those groups. founder_decisions only when "
      "source supports a decision; otherwise []. Use force_type cost|demand|permission|trust|supply|attention|competition "
      "and force_direction up|down|mixed|unknown. hedge_level stated|implied|possible. "
      "claims list requires exact evidence_quote and label. Preserve may/could/will. "
      "JSON keys: happened,directly_affected,unstated_affected [{group,channel,label,evidence_quote}],"
      "founder_decisions [{decision,label,evidence_quote}],force_type,force_direction,hedge_level,claims. "
      "Each directly_affected item must be {name,label,evidence_quote}. "
      "SOURCE TITLE: "+str(story.get("headline") or "")+"\nSOURCE: "+source[:7000])
    data=_call_model(prompt,budget)
    if not _safe_source_claims(data,source):
        raise ValueError("matchmaker_claim_evidence_or_hedge_check_failed")
    for key in ("directly_affected","unstated_affected"):
        items=data.get(key)
        if not isinstance(items,list): raise ValueError("matchmaker_bad_"+key)
        for item in items:
            if not isinstance(item,dict) or not _quote_valid(item.get("evidence_quote"),source):
                raise ValueError("matchmaker_missing_"+key+"_evidence")
            if item.get("label") not in ("stated","implied","possible"):
                raise ValueError("matchmaker_bad_claim_label")
    decisions=data.get("founder_decisions") or []
    if not isinstance(decisions,list): raise ValueError("matchmaker_bad_founder_decisions")
    for item in decisions:
        if not isinstance(item,dict) or not _quote_valid(item.get("evidence_quote"),source) or item.get("label") not in ("stated","implied","possible"):
            raise ValueError("matchmaker_founder_decision_evidence_failed")
    if data.get("force_type") not in ("cost","demand","permission","trust","supply","attention","competition"):
        raise ValueError("matchmaker_bad_force_type")
    if data.get("force_direction") not in ("up","down","mixed","unknown"):
        raise ValueError("matchmaker_bad_force_direction")
    if data.get("hedge_level") not in ("stated","implied","possible"):
        raise ValueError("matchmaker_bad_hedge_level")
    return data

def _candidate_rows(conn, story_id, note):
    """Structured impact index retrieval; no title/entity/keyword similarity."""
    rows=conn.execute("""SELECT n.story_id,n.force_type,n.force_direction,n.directly_affected_json,
        n.unstated_affected_json,n.founder_decisions_json,n.hedge_level,n.story_date
        FROM story_index_notes n JOIN stories s ON s.id=n.story_id
        WHERE n.story_id != ? AND s.moderation_status='approved'
        AND (n.story_date IS NULL OR n.story_date >= ?)
        ORDER BY n.story_date DESC,n.story_id DESC LIMIT 300""",
        (story_id,(datetime.now(timezone.utc)-timedelta(days=15)).strftime("%Y-%m-%d"))).fetchall()
    current_unstated={_norm(x.get("group")) for x in note["unstated_affected"] if isinstance(x,dict)}
    current_direct={_norm(x.get("name")) for x in note["directly_affected"] if isinstance(x,dict)}
    current_decisions={_norm(x.get("decision")) for x in note["founder_decisions"] if isinstance(x,dict)}
    ranked=[]
    for row in rows:
        old_unstated=set(_norm(x.get("group")) for x in json.loads(row["unstated_affected_json"] or "[]") if isinstance(x,dict))
        old_direct=set(_norm(x.get("name")) for x in json.loads(row["directly_affected_json"] or "[]") if isinstance(x,dict))
        old_decisions=set(_norm(x.get("decision")) for x in json.loads(row["founder_decisions_json"] or "[]") if isinstance(x,dict))
        score=0
        if row["force_type"]==note["force_type"] and row["force_direction"]==note["force_direction"]: score+=2
        if current_unstated & old_unstated: score+=4
        if current_unstated & old_direct: score+=5
        if old_unstated & current_direct: score+=5
        if current_decisions & old_decisions: score+=4
        if score>=4: ranked.append((score,row))
    ranked.sort(key=lambda x:(-x[0],str(x[1]["story_date"] or ""),int(x[1]["story_id"])),reverse=False)
    return [x[1] for x in ranked[:MAX_CANDIDATES]]

def _judge_pair(current, old, current_note, old_note, budget):
    source_a=str(current.get("content") or ""); source_b=str(old.get("content") or "")
    if len(source_a.strip())<120 or len(source_b.strip())<120: return None
    prompt=("Judge whether story A and story B have an evidence-backed causal business connection. "
      "Use unstated affected layers, not shared words/entities. A connection must affect the same founder decision "
      "and share a force. Both evidence quotes must be exact substrings of their own source. "
      "Output JSON {valid,shared_force,founder_decision,evidence_from_quote,evidence_to_quote,label,why_it_matters}. "
      "label stated|implied|possible. why_it_matters is one concise stakes/open-loop line; no invented facts. "
      "Preserve may/could/will; if either source hedges, do not state certainty. "
      "If no defensible connection, valid=false.\nA TITLE: "+str(current.get("headline") or "")+
      "\nA INDEX: "+json.dumps(current_note,ensure_ascii=False)+"\nA SOURCE: "+source_a[:5500]+
      "\nB TITLE: "+str(old.get("headline") or "")+"\nB INDEX: "+json.dumps(old_note,ensure_ascii=False)+
      "\nB SOURCE: "+source_b[:5500])
    result=_call_model(prompt,budget)
    if result.get("valid") is not True: return None
    qa=result.get("evidence_from_quote"); qb=result.get("evidence_to_quote")
    if not _quote_valid(qa,source_a) or not _quote_valid(qb,source_b): return None
    label=result.get("label")
    if label not in ("stated","implied","possible"): return None
    decision=str(result.get("founder_decision") or "").strip()
    force=str(result.get("shared_force") or "").strip().casefold()
    why=str(result.get("why_it_matters") or "").strip()
    if not decision or not force or len(why)<25 or len(why)>220: return None
    allowed_decisions=("borrow","price","hire","launch","ad spend","raise funds")
    if not any(term in _norm(decision) for term in allowed_decisions): return None
    if force not in (str(current_note.get("force_type") or "").casefold(), str(old_note.get("force_type") or "").casefold()):
        return None
    evidence_text=_norm(qa+" "+qb)
    decision_evidence={
      "borrow":("borrow","debt","loan","credit","interest"),
      "price":("price","pricing","margin","cost","fare","fee"),
      "hire":("hire","hiring","recruit","staff","wage"),
      "launch":("launch","rollout","release","introduce"),
      "ad spend":("advert","marketing","campaign","ad spend"),
      "raise funds":("funding","fundraise","capital","investment","investor"),
    }
    decision_key=next((term for term in allowed_decisions if term in _norm(decision)),None)
    if not decision_key or not any(token in evidence_text for token in decision_evidence[decision_key]): return None
    # Hard self-verification: all digits, dates and capitalized proper-name tokens in hook
    # must occur in one of the two evidence quotes. Modality cannot be strengthened.
    evidence=qa+" "+qb
    numbers=re.findall(r"\b\d+(?:[.,]\d+)?%?\b",why)
    if any(n not in evidence for n in numbers): return None
    proper=re.findall(r"\b[A-Z][a-z]{2,}\b",why)
    evidence_words=set(re.findall(r"\b[A-Z][a-z]{2,}\b",evidence))
    if any(p not in evidence_words for p in proper): return None
    if re.search(r"\b(may|might|could|possible)\b",_norm(evidence)) and not re.search(r"\b(may|might|could|possible)\b",_norm(why)):
        return None
    return {"shared_force":force,"founder_decision":decision,"evidence_from_quote":qa,
      "evidence_to_quote":qb,"label":label,"why_it_matters":why}

def process_story(conn, story_id, budget=None):
    """Index one finished story, then judge top candidates and persist only accepted links."""
    budget=budget if budget is not None else {"neurons":0.0}
    ensure_schema(conn)
    row=conn.execute("SELECT id,headline,summary_60,content,published_at,created_at,moderation_status FROM stories WHERE id=?",(story_id,)).fetchone()
    if not row or row["moderation_status"]!="approved": return {"status":"skipped","reason":"not_approved"}
    story=dict(row)
    note=_index_note(story,budget)
    # Persist only the small site-owned index note; evidence quotes stay transient
    # and are re-read from original source text by the pair judge.
    compact={
      "force_type":note["force_type"],"force_direction":note["force_direction"],
      "directly_affected":[{"name":x["name"],"label":x["label"]} for x in note["directly_affected"]],
      "unstated_affected":[{"group":x["group"],"channel":x["channel"],"label":x["label"]} for x in note["unstated_affected"]],
      "founder_decisions":[{"decision":x["decision"],"label":x["label"]} for x in note["founder_decisions"]],
      "hedge_level":note["hedge_level"],
      "story_date":str(story.get("published_at") or story.get("created_at") or "")[:10]}
    conn.execute("""INSERT OR REPLACE INTO story_index_notes
      (story_id,force_type,force_direction,directly_affected_json,unstated_affected_json,
       founder_decisions_json,hedge_level,story_date)
      VALUES (?,?,?,?,?,?,?,?)""",(story_id,compact["force_type"],compact["force_direction"],
       json.dumps(compact["directly_affected"],ensure_ascii=False),json.dumps(compact["unstated_affected"],ensure_ascii=False),
       json.dumps(compact["founder_decisions"],ensure_ascii=False),compact["hedge_level"],compact["story_date"]))
    conn.commit()
    candidates=_candidate_rows(conn,story_id,compact)
    accepted=0
    for candidate in candidates:
        oldrow=conn.execute("SELECT id,headline,summary_60,content,published_at,created_at,moderation_status FROM stories WHERE id=?",(candidate["story_id"],)).fetchone()
        if not oldrow: continue
        old=dict(oldrow)
        oldnote={"force_type":candidate["force_type"],"force_direction":candidate["force_direction"],
          "directly_affected":json.loads(candidate["directly_affected_json"] or "[]"),
          "unstated_affected":json.loads(candidate["unstated_affected_json"] or "[]"),
          "founder_decisions":json.loads(candidate["founder_decisions_json"] or "[]"),
          "hedge_level":candidate["hedge_level"]}
        try: link=_judge_pair(story,old,compact,oldnote,budget)
        except Exception as exc:
            log.warning("matchmaker_pair_failed story=%s candidate=%s error=%s",story_id,candidate["story_id"],type(exc).__name__)
            continue
        if not link: continue
        conn.execute("""INSERT OR REPLACE INTO story_connection_notes
          (from_story_id,to_story_id,why_it_matters,shared_force,founder_decision,
           evidence_from_quote,evidence_to_quote,claim_label,shown_at,clicked_at)
          VALUES (?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP,NULL)""",
          (story_id,candidate["story_id"],link["why_it_matters"],link["shared_force"],link["founder_decision"],
           link["evidence_from_quote"],link["evidence_to_quote"],link["label"]))
        conn.commit(); accepted+=1
        if accepted>=MAX_CONNECTIONS: break
    log.info("matchmaker_processed story=%s candidates=%s links=%s neurons=%.3f",story_id,len(candidates),accepted,budget["neurons"])
    return {"status":"ok","story_id":story_id,"candidates":len(candidates),"links":accepted,"neurons":budget["neurons"]}

def connections_for_story(conn, story_id):
    rows=conn.execute("""SELECT c.id,c.from_story_id,c.to_story_id,c.why_it_matters,c.shared_force,
        c.founder_decision,c.claim_label,c.clicked_at,
        CASE WHEN c.from_story_id=? THEN c.to_story_id ELSE c.from_story_id END AS related_id
        FROM story_connection_notes c WHERE c.from_story_id=? OR c.to_story_id=?
        ORDER BY c.shown_at DESC LIMIT 8""",(story_id,story_id,story_id)).fetchall()
    return [dict(r) for r in rows]
