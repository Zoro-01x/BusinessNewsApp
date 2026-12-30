"""Backfill the newest Matchmaker pool in chronological order under a hard neuron cap."""
import argparse
import json
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from database import db_connection
from matchmaker import MAX_NEURONS_PER_RUN, ensure_schema, process_story

logging.basicConfig(level=logging.INFO, format="%(message)s")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--limit",type=int,default=50)
    parser.add_argument("--max-neurons",type=float,default=500.0)
    args=parser.parse_args()
    limit=max(1,min(100,args.limit))
    cap=max(1.0,min(MAX_NEURONS_PER_RUN,args.max_neurons))
    # Module-level hard cap remains 500 neurons; CLI can only lower it.
    import matchmaker
    matchmaker.MAX_NEURONS_PER_RUN=cap
    stats={"pool_size":0,"processed":0,"failed":0,"skipped":0,"links":0,"neurons":0.0,"failures":[]}
    budget={"neurons":0.0}
    with db_connection() as conn:
        ensure_schema(conn)
        rows=conn.execute("""SELECT id FROM stories WHERE moderation_status='approved'
            AND content IS NOT NULL AND length(trim(content))>=120
            ORDER BY COALESCE(NULLIF(published_at,''),created_at) DESC,id DESC LIMIT ?""",(limit,)).fetchall()
        ids=[int(r["id"]) for r in rows]
        stats["pool_size"]=len(ids)
        # Oldest-first within the newest bounded pool so newer stories can match
        # against earlier indexed stories in the same backfill.
        ids.reverse()
        for story_id in ids:
            if budget["neurons"]>=cap: break
            try:
                result=process_story(conn,story_id,budget=budget)
                if result.get("status")=="ok":
                    stats["processed"]+=1
                    stats["links"]+=int(result.get("links",0))
                else: stats["skipped"]+=1
            except Exception as exc:
                stats["failed"]+=1
                stats["failures"].append({"story_id":story_id,"error":type(exc).__name__+":"+str(exc)[:120]})
            stats["neurons"]=round(budget["neurons"],3)
    print(json.dumps(stats,ensure_ascii=False))
if __name__=="__main__": main()
