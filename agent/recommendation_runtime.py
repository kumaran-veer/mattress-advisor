"""Stage-specific projections and shared, bounded API pacing (RA-02.5)."""
import asyncio, json, time, os
from dataclasses import dataclass


CHAT_TOKEN_RATES = {"gpt-4o": (2.50, 10.00), "gpt-4.1-mini": (0.40, 1.60)}


class EvaluationLimitReached(RuntimeError):
    pass


@dataclass
class EvaluationUsage:
    """Conservative reservations for one approved serial suite."""
    chat_input: int = 0
    chat_output: int = 0
    embedding_input: int = 0
    stopped: bool = False
    max_cost_usd: float = 5.0

    @property
    def estimated_cost(self):
        return (2.50 * self.chat_input + 10 * self.chat_output + 0.02 * self.embedding_input) / 1_000_000

    def reserve(self, chat_input=0, chat_output=0, embedding_input=0):
        pending = EvaluationUsage(
            self.chat_input + chat_input,
            self.chat_output + chat_output,
            self.embedding_input + embedding_input,
        )
        if (self.stopped or pending.chat_input > 1_000_000 or pending.chat_output > 200_000
                or pending.embedding_input > 100_000 or pending.estimated_cost > self.max_cost_usd):
            self.stopped = True
            raise EvaluationLimitReached("Paid evaluation usage limit reached")
        self.chat_input = pending.chat_input
        self.chat_output = pending.chat_output
        self.embedding_input = pending.embedding_input


def candidates(rows):
    return [{'sku':r['candidate']['sku'],'product_sku':r.get('product_sku'),'price':r['candidate'].get('price'),'name':r['candidate'].get('name'),'category':r['category'],'product_id':r['candidate'].get('product_id')} for r in rows]

def evidence_view(index):
    # Keep source content intact; remove duplicated raw tool payloads elsewhere.
    return {k:{a:v for a,v in x.items() if a in ('source_type','product_skus','content','tool_ref')} for k,x in index.items()}

def investigation_context(state,trace,feedback):
    index = {}
    for ref, record in state['evidence_registry'].items():
        summary = {key: record[key] for key in ('source_type', 'product_skus') if key in record}
        content = record.get('content', {})
        if record.get('source_type') == 'MANUFACTURER':
            summary['passage_excerpt'] = content.get('retrieval_text', '')[:320]
        elif record.get('source_type') == 'STRUCTURED':
            summary['attribute_status'] = {code: value['status']
                                           for code, value in content.get('attributes', {}).items()}
        index[ref] = summary
    return {k:state[k] for k in ('request','requirements','tools','manufacturer_attribute_codes','mcp_tool_schemas','preference_obligations') if k in state} | {'phase':'INVESTIGATION','candidates':candidates(state['candidates']),'evidence_registry':index,'trace':[{'tool':t['tool'],'arguments':t['arguments'],'status':t['status']} for t in trace],'validation_feedback':feedback}

class ApiBudget:
    def __init__(self,tpm=None,usage=None):
        self.tpm=int(tpm or os.getenv('RA02_TPM_BUDGET','180000')); self.lock=asyncio.Lock(); self.next=0.; self.calls=[]
        self.usage = usage

    def reserve_embedding(self, query):
        if self.usage is not None:
            # UTF-8 bytes bound query tokens. The MCP SDK allows two retries.
            self.usage.reserve(embedding_input=3 * len(query.encode('utf8')))

    async def request(self,create,kwargs,phase,metrics):
        # Conservative estimate, not provider billing or a guaranteed quota reservation.
        payload=json.dumps(kwargs,ensure_ascii=False,default=str)
        try:
            import tiktoken
            input_estimate=len(tiktoken.encoding_for_model(kwargs['model']).encode(payload,disallowed_special=()))
        except Exception: input_estimate=len(payload.encode('utf8'))
        output_limit=kwargs.get('max_completion_tokens',8192)
        input_reservation=input_estimate + max(512, input_estimate // 10)
        estimate=input_reservation+output_limit
        for attempt in range(4):
            async with self.lock:
                await asyncio.sleep(max(0,self.next-time.monotonic()))
                if self.usage is not None:
                    self.usage.reserve(chat_input=input_reservation, chat_output=output_limit)
                self.next=time.monotonic()+60*estimate/self.tpm
            start=time.monotonic(); rec={'phase':phase,'attempt':attempt+1,'model':kwargs['model'],'estimated_reserved_tokens':estimate}; metrics.append(rec)
            try:
                response=await create(**kwargs); u=getattr(response,'usage',None)
                rec.update(status='OK',seconds=round(time.monotonic()-start,3),prompt_tokens=getattr(u,'prompt_tokens',None),completion_tokens=getattr(u,'completion_tokens',None),total_tokens=getattr(u,'total_tokens',None))
                cached = getattr(getattr(u, 'prompt_tokens_details', None), 'cached_tokens', None)
                rec['cached_input_tokens'] = cached
                rates = CHAT_TOKEN_RATES.get(rec['model'])
                if rates and rec['prompt_tokens'] is not None and rec['completion_tokens'] is not None:
                    rec['estimated_chat_cost_before_cache_usd'] = (
                        rates[0] * rec['prompt_tokens'] + rates[1] * rec['completion_tokens']
                    ) / 1_000_000
                if self.usage is not None and rec['completion_tokens'] is not None:
                    self.usage.chat_output += rec['completion_tokens'] - output_limit
                    if rec['prompt_tokens'] is not None:
                        self.usage.chat_input += rec['prompt_tokens'] - input_reservation
                return response
            except Exception as exc:
                rec.update(status='ERROR',error_type=type(exc).__name__,seconds=round(time.monotonic()-start,3))
                status = getattr(exc, 'status_code', None)
                retryable = (status == 429 or isinstance(status, int) and 500 <= status < 600
                             or type(exc).__name__ in {'APIConnectionError', 'APITimeoutError'})
                if not retryable or attempt == 3:
                    raise
                headers=getattr(getattr(exc,'response',None),'headers',{}) or {}
                try: delay=float(headers.get('retry-after',0))
                except (ValueError,TypeError): delay=0
                if delay > 60:
                    raise
                delay=max(delay, min(60, 5*2**attempt))
                async with self.lock: self.next=max(self.next,time.monotonic()+delay)
        raise RuntimeError('API retry exhausted')
