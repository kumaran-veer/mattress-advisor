"""Concurrent live evaluation; structural gates are not semantic acceptance."""
import argparse, asyncio, json, os, time
from dataclasses import asdict
from pathlib import Path
from agent.recommendation_agent import live
from agent.recommendation_runtime import ApiBudget, EvaluationUsage

def scenarios(base):
    def r(text,priority='UNSPECIFIED',kind='PREFERENCE'): return {'description':text,'priority':priority,'requirement_type':kind}
    cases=[('S01',[r('Good cooling characteristics'),r('Good motion isolation')]),('S02',[r('I prefer a firm sleeping surface')]),('S03',[r('I sleep on my side and want less pressure on my shoulders')]),('S04',[r('Natural materials'),r('I wake up sweating'),r('Stable perimeter for sitting')]),('S05',[r('Must not contain memory foam',kind='EXCLUSION')]),('S06',[r('Must work with my adjustable base',kind='MANDATORY'),r('Medium firmness')]),('S07',[r('Cooling','HIGH'),r('Motion isolation','LOW')]),('S08',[r('Cooling','LOW'),r('Motion isolation','HIGH')]),('S09',[r('Documented natural materials','HIGH'),r('Documented warranty')]),('S10',[r('Je dors sur le côté et je souhaite avoir moins chaud la nuit')])]
    return [{'id':i,'request':{**base,'requirements':rs,'preferences':[x['description'] for x in rs]}} for i,rs in cases]

async def execute(cases,out,concurrency,baseline=False,usage=None):
    out.mkdir(parents=True,exist_ok=True); sem=asyncio.Semaphore(concurrency); budget=ApiBudget(usage=usage)
    blocked = False
    async def one(case):
        nonlocal blocked
        async with sem:
            if usage is not None and (usage.stopped or blocked):
                return {'id':case['id'],'status':'NOT_RUN','reason':'USAGE_LIMIT' if usage.stopped else 'MATERIAL_BLOCKER','structural_pass':False}
            start=time.monotonic(); req=dict(case['request']); req.setdefault('budget_flexible',False)
            try:
                result=await live(req,generalized=not baseline,api_budget=budget)
            except Exception as exc: result={'status':'EXECUTION_ERROR','error_type':type(exc).__name__}
            if usage is not None:
                blocked = (result.get('status') in {'EXECUTION_ERROR','COMMERCIAL_VALIDATION_FAILED'}
                           or result.get('error_type') in {'AuthenticationError','PermissionDeniedError','NotFoundError','APIConnectionError'})
                (out/'usage.json').write_text(json.dumps({**asdict(usage),'estimated_cost_usd':usage.estimated_cost},indent=2))
            (out/(case['id']+'.json')).write_text(json.dumps(result,indent=2,ensure_ascii=False,default=str))
            stages=result.get('stage_status',{}); summary={'id':case['id'],'status':result.get('status'),'stages':stages,'ranking_mode':result.get('ranking_mode'),'investigation_stop':result.get('investigation_stop'),'seconds':round(time.monotonic()-start,2),'top_skus':[x['candidate']['sku'] for x in result.get('top_matches',[])],'comparisons':len(result.get('validated_intermediate_results',{}).get('comparisons',[])),'api_calls':len(result.get('api_metrics',[])),'api_rate_limits':sum(x.get('error_type')=='RateLimitError' for x in result.get('api_metrics',[])),'reported_tokens':sum(x.get('total_tokens') or 0 for x in result.get('api_metrics',[])),'semantic_review':'PENDING','structural_pass':result.get('status')=='COMPLETE' and result.get('ranking_mode')=='LLM' and all(stages.get(k)=='PASS' for k in ('ASSESSMENT','COMPARISON','RANKING'))}; print(json.dumps(summary),flush=True); return summary
    report=await asyncio.gather(*(one(c) for c in cases)); (out/'summary.json').write_text(json.dumps(report,indent=2)); return report

def main():
    from dotenv import load_dotenv
    load_dotenv(); p=argparse.ArgumentParser(); p.add_argument('--base-request',required=True); p.add_argument('--output',required=True); p.add_argument('--concurrency',type=int,default=1); p.add_argument('--baseline',action='store_true'); p.add_argument('--suite'); p.add_argument('--approved-budget',action='store_true'); p.add_argument('--max-cost-usd',type=float,default=5.0); a=p.parse_args(); base=json.loads(Path(a.base_request).read_text()); cases=json.loads(Path(a.suite).read_text()) if a.suite else scenarios(base)
    if not 1<=a.concurrency<=8: p.error('concurrency must be 1–8')
    if len({c['id'] for c in cases})!=len(cases) or any(not c['id'].isalnum() for c in cases): p.error('unique alphanumeric scenario IDs required')
    if not 0 < a.max_cost_usd <= 5:
        p.error('max-cost-usd must be greater than zero and at most $5')
    if a.approved_budget:
        if a.concurrency > 2 or a.baseline:
            p.error('approved evaluation requires the generalized path and concurrency of at most two')
        if (os.getenv('RA02_MODEL','gpt-4o') != 'gpt-4o'
                or os.getenv('EMBEDDING_MODEL','text-embedding-3-small') != 'text-embedding-3-small'
                or os.getenv('OPENAI_BASE_URL')):
            p.error('configured model or endpoint differs from the approved pricing basis')
    out=Path(a.output); out.mkdir(parents=True,exist_ok=not a.approved_budget); (out/'requests.json').write_text(json.dumps(cases,indent=2,ensure_ascii=False)); asyncio.run(execute(cases,out,a.concurrency,a.baseline,EvaluationUsage(max_cost_usd=a.max_cost_usd) if a.approved_budget else None))
if __name__=='__main__': main()
