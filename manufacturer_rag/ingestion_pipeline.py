"""Run-scoped manufacturer ingestion. Publication is always explicit."""
import argparse, json, os, subprocess, sys, tempfile, fcntl, copy, shutil, uuid
from pathlib import Path
from .approval import digest
from . import source_ingestion as source, structured_reconciliation as sr
from . import structured_finalization as sf, semantic_preparation as sem
from . import knowledge_approval as approval, load_knowledge as loader
from .manifest_validation import validate
from .semantic_extraction_v4 import prepare as validate_rep
from .structured_ingestion import check_discovery
from .vocabulary_decision_registry import prefill

STAGES=[('localize',('localized.json','localization_report.json')),('prepare_source',('reconciled.json','reconciliation_report.json','source_review.json')),('approve_source',('approved.json',)),('represent',('representation.json','representation_report.json')),('extract',('specification_discovery.json','specification_discovery_report.json','structured_extraction_revised.json')),('prepare_vocabulary',('vocabulary_review.json',)),('reconcile',sf.NAMES),('finalize',('structured_finalized.json','structured_finalization_report.json')),('semantic',sem.OUTPUTS),('approve_publication',('semantic_approved.json','structured_approved.json','publication_decisions.json','publication_approval_report.json'))]
REVIEWS={'source_review.json','vocabulary_review.json','publication_review.json'}
LOAD_NAMES=dict(semantic='semantic_approved.json',structured='structured_approved.json',approval='publication_decisions.json',report='publication_approval_report.json',manifest='approved.json',representation='representation.json',vocabulary=sf.NAMES[0])
def read(p): return json.loads(p.read_text())
def save(p,obj):
    with tempfile.NamedTemporaryFile(mode='w',dir=p.parent,delete=False,encoding='utf-8') as f:
        tmp=Path(f.name); json.dump(obj,f,ensure_ascii=False,indent=2); f.flush(); os.fsync(f.fileno())
    os.replace(tmp,p)
def require(ok,msg):
    if not ok: raise ValueError(msg)
class Run:
    def __init__(self,root): self.root=root; self.state_path=root/'pipeline_state.json'; self.state=read(self.state_path)
    def get(self,n): return read(self.root/n)
    def commit(self): save(self.state_path,self.state)
    def check(self):
        stages=[s for s,_ in STAGES]; completed=self.state['completed']
        require(self.state.get('version')==1 and completed==stages[:len(completed)],'Invalid completed stage sequence')
        active=self.state.get('active')
        require(active is None or (len(completed)<len(stages) and active==stages[len(completed)]),'Invalid active stage')
        expected={'pipeline_manifest.json','pipeline_vocabulary.json'}
        for stage,names in STAGES[:len(completed)]:
            expected.update(n for n in names if n not in REVIEWS)
            gate={'approve_source':'source_review.json','reconcile':'vocabulary_review.json','approve_publication':'publication_review.json'}.get(stage)
            if gate: expected.add(gate)
        require(expected==set(self.state['hashes']),'Invalid artifact hash inventory')
        for n,h in self.state['hashes'].items(): require(digest(self.get(n))==h,'Changed artifact: '+n)
        v=validate(self.get('pipeline_manifest.json'),Path(self.state['pdf_dir']))
        require(v['status']=='PASSED' and digest(v['document_inventory'])==self.state['pdf_digest'],'PDF inventory changed')
    def inputs(self): return [self.get('structured_extraction_revised.json'),self.get('pipeline_vocabulary.json'),*[self.get(n) for n in ('approved.json','representation.json','representation_report.json','specification_discovery.json')]]
    def command(self,module,*args): subprocess.run([sys.executable,'-m','manufacturer_rag.'+module,*map(str,args)],check=True)
    def emit(self,names,objects):
        for n,o in zip(names,objects):
            require(not (self.root/n).exists(),'Output exists: '+n); save(self.root/n,o)
    def review(self,n):
        w=self.get(n)
        if n=='source_review.json': return w.get('confirm_review') is True
        if n=='vocabulary_review.json': return w.get('status')=='REVIEWED'
        return w.get('structured_approval')=='APPROVED_ELIGIBLE_VALUES'
    def execute(self,stage,names):
        g=self.get; root=self.root; manifest=root/'pipeline_manifest.json'; snapshot=root/'pipeline_vocabulary.json'; pdf=self.state['pdf_dir']; model=self.state['model']
        if stage in ('localize','prepare_source','approve_source','represent'):
            action={'prepare_source':'prepare','approve_source':'approve'}.get(stage,stage)
            self.command('source_ingestion',action,'--manifest',manifest,'--pdf-dir',pdf,'--run-dir',root,'--model',model)
        elif stage=='extract': self.command('structured_ingestion','--run-dir',root,'--snapshot',snapshot,'--llm-model',model)
        elif stage=='prepare_vocabulary':
            w=prefill(sr.worksheet(*self.inputs()),g('pipeline_vocabulary.json'),g('approved.json'))
            self.emit(names,[w])
        elif stage=='reconcile': self.emit(names,sr.reconcile(*self.inputs(),g('vocabulary_review.json')))
        elif stage=='finalize': self.emit(names,sf.finalize([*self.inputs(),g('vocabulary_review.json')],[g(n) for n in sf.NAMES]))
        elif stage=='semantic': self.emit(names,sem.prepare(*(g(n) for n in sem.INPUTS)))
        elif stage=='approve_publication': self.emit(names,approval.run(*(g(n) for n in ('semantic_publication_draft.json','publication_review.json','semantic_publication_report.json','structured_finalized.json'))))
    def advance(self):
        self.check()
        gates={'approve_source':'source_review.json','reconcile':'vocabulary_review.json','approve_publication':'publication_review.json'}
        for stage,names in STAGES:
            if stage in self.state['completed']: continue
            gate=gates.get(stage)
            if gate and not self.review(gate): return {'status':'WAITING_FOR_REVIEW','worksheet':str(self.root/gate),'stage':stage}
            existing={n for n in names if (self.root/n).exists()}
            if stage=='represent' and (self.root/'images').exists(): existing.add('images')
            require(not existing or (stage=='extract' and existing==set(names[:2])),'Uncommitted stage outputs; inspect and move aside before retry: '+stage)
            self.state['active']=stage; self.commit()
            try:
                self.execute(stage,names)
                for n in names:
                    obj=self.get(n)
                    if n not in REVIEWS: self.state['hashes'][n]=digest(obj)
                if gate:self.state['hashes'][gate]=digest(self.get(gate))
                self.state['completed'].append(stage); self.state['active']=None; self.state.pop('error',None); self.commit()
            except (Exception, KeyboardInterrupt) as e:
                self.state=read(self.state_path); self.state['error']=str(e); self.commit(); raise
        return {'status':self.state.get('publication',{}).get('status','APPROVED_NOT_PUBLISHED'),'report':self.get('publication_approval_report.json')}
    def recover(self):
        self.check()
        stage=self.state.get('active')
        require(stage is not None,'No interrupted stage to recover')
        names=dict(STAGES)[stage]
        target=self.root/'recovery_archive'/uuid.uuid4().hex
        target.mkdir(parents=True)
        for n in (*names, *(['images'] if stage=='represent' else [])):
            require(n not in self.state['hashes'],'Cannot recover committed artifact')
            if (self.root/n).exists(): shutil.move(str(self.root/n),str(target/n))
        save(target/'interrupted_state.json',self.state)
        self.state['active']=None; self.state.pop('error',None); self.commit()
        return {'status':'RECOVERED','stage':stage,'archive':str(target)}
    def publish(self,release_id):
        rows,texts,hashes,counts=self.publication()
        prior=self.state.get('publication',{})
        require(not prior or prior.get('release_id')==release_id,'Publication release ID cannot change')
        self.state['publication']={'status':'PUBLICATION_PENDING','release_id':release_id}; self.commit()
        try:
            loader.publish(rows,texts,hashes,counts,release_id)
        except (Exception,KeyboardInterrupt):
            self.state['publication']['status']='PUBLICATION_UNCONFIRMED'; self.commit(); raise
        self.state['publication']['status']='PUBLISHED'; self.commit()
        return self.state['publication']
    def publication(self):
        self.check(); require(self.state['completed']==[s for s,_ in STAGES],'Run not approved')
        return loader.prepare({k:self.root/n for k,n in LOAD_NAMES.items()})
def initialize(root,manifest,pdf,snapshot,model):
    require(not root.exists() or not any(root.iterdir()),'Initialize an empty run directory')
    m=read(manifest); v=validate(m,pdf); require(v['status']=='PASSED',str(v['errors'])); s=read(snapshot)
    require(s['status']=='VOCABULARY_APPROVED','Approved vocabulary required'); sr.validate(*(s[k] for k in ('registry','vocabularies','materials')))
    root.mkdir(parents=True,exist_ok=True)
    save(root/'pipeline_manifest.json',m); save(root/'pipeline_vocabulary.json',s)
    save(root/'pipeline_state.json',dict(version=1,pdf_dir=str(pdf.resolve()),pdf_digest=digest(v['document_inventory']),model=model,completed=[],active=None,hashes={'pipeline_manifest.json':digest(m),'pipeline_vocabulary.json':digest(s)}))
def replay(root,manifest,pdf,snapshot):
    """Offline validation of a historical run; never adopts it or changes its files."""
    g=lambda n:read(root/n)
    m=read(manifest); v=read(snapshot)
    from . import reconciliation, approval_v4
    rec,rr=reconciliation.run(m,g('localized.json'),g('localization_report.json'),None,None,None,pdf)
    old=g('reconciled.json'); old_report=g('reconciliation_report.json')
    # Historical runs encoded absent prior approval as digest(null).
    if old.get('prior_approval_sha256')==digest(None):
        rec['prior_approval_sha256']=digest(None); rr['corpus_sha256']=digest(rec)
    require((rec,rr)==(old,old_report),'Source reconciliation mismatch')
    a=approval_v4.approve(old,old_report,g('source_review.json'),m,pdf); actual=g('approved.json')
    a['approval']['approved_at']=actual['approval']['approved_at']; require(a==actual,'Source approval mismatch')
    validate_rep(actual,g('representation.json'),g('representation_report.json'))
    check_discovery(actual,g('representation.json'),g('representation_report.json'),g('specification_discovery.json'),g('specification_discovery_report.json'))
    inputs=[g('structured_extraction_revised.json'),v,actual,g('representation.json'),g('representation_report.json'),g('specification_discovery.json'),g('vocabulary_review.json')]
    finalized=sf.finalize(inputs,[g(n) for n in sf.NAMES]); require(finalized==tuple(g(n) for n in ('structured_finalized.json','structured_finalization_report.json')),'Finalization mismatch')
    prepared=sem.prepare(*(g(n) for n in sem.INPUTS)); require(prepared==tuple(g(n) for n in sem.OUTPUTS),'Semantic replay mismatch')
    approved=approval.run(g('semantic_publication_draft.json'),g('publication_review_approved.json' if (root/'publication_review_approved.json').exists() else 'publication_review.json'),g('semantic_publication_report.json'),g('structured_finalized.json'))
    require(approved==tuple(g(n) for n in STAGES[-1][1]),'Publication replay mismatch')
    rows,texts,hashes,counts=loader.prepare({k:root/n for k,n in LOAD_NAMES.items()})
    return dict(status='PASSED',counts=counts,tables={k:len(v) for k,v in rows.items()},llm_calls=0,database_writes=0,embedding_calls=0)

def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('action',choices=['init','run','status','publish','replay','recover']); p.add_argument('--run-dir',type=Path,required=True); p.add_argument('--manifest',type=Path); p.add_argument('--pdf-dir',type=Path); p.add_argument('--snapshot',type=Path); p.add_argument('--model',default='gpt-4o'); p.add_argument('--dry-run',action='store_true'); p.add_argument('--release-id'); a=p.parse_args()
    if a.action=='replay':
        require(all((a.manifest,a.pdf_dir,a.snapshot)),'replay requires manifest, pdf-dir, snapshot'); print(json.dumps(replay(a.run_dir,a.manifest,a.pdf_dir,a.snapshot),indent=2)); return
    if a.action=='init':
        require(all((a.manifest,a.pdf_dir,a.snapshot)),'init requires manifest, pdf-dir, snapshot'); initialize(a.run_dir,a.manifest,a.pdf_dir,a.snapshot,a.model); return
    with (a.run_dir/'.pipeline.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB); r=Run(a.run_dir)
        if a.action=='status': r.check(); result=r.state
        elif a.action=='run': result=r.advance()
        elif a.action=='recover': result=r.recover()
        else:
            rows,texts,hashes,counts=r.publication(); result={'counts':counts,'tables':{k:len(v) for k,v in rows.items()}}
            if not a.dry_run:
                require(a.release_id,'Explicit release-id required'); result.update(r.publish(a.release_id))
        print(json.dumps(result,indent=2))
if __name__=='__main__':main()
