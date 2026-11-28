"""Vendor-authoritative, two-pass PDF model discovery.

Input: v3 source_manifest.json (vendor -> documents).
Output: v3 draft discovered_corpus.json, with all proposals retained.
No DB writes and no automatic approval.
"""
from __future__ import annotations
import base64
import hashlib
import io
import json
import re
from pathlib import Path

SCOPES = {"MODEL", "COLLECTION", "IGNORE", "UNCERTAIN"}
FIRMNESS = ("EXTRA FIRM", "ULTRA FIRM", "LUXURY FIRM", "MEDIUM FIRM", "PLUSH", "FIRM", "MEDIUM", "SOFT")
STYLES = ("TIGHT TOP", "EUROTOP", "PILLOW TOP", "EURO TOP")

def clean(value):
    return re.sub(r"\s+", " ", str(value or "")).strip()

def norm(value):
    return re.sub(r"[^a-z0-9]+", "", clean(value).casefold())

def parse_source_manifest(source: dict):
    if source.get("manifest_version") != 3 or not isinstance(source.get("vendors"), list):
        raise ValueError("Expected v3 source manifest with vendors[]")
    seen_vendors, seen_files, jobs = set(), set(), []
    for vendor in source["vendors"]:
        vendor_id = clean(vendor.get("vendor_id"))
        if not re.fullmatch(r"[A-Z][A-Z0-9_]*", vendor_id):
            raise ValueError(f"Invalid canonical vendor_id: {vendor_id!r}")
        if vendor_id in seen_vendors:
            raise ValueError(f"Duplicate vendor_id: {vendor_id}")
        seen_vendors.add(vendor_id)
        for entry in vendor.get("documents", []):
            filename = clean(entry.get("file"))
            if not filename or Path(filename).name != filename or not filename.lower().endswith(".pdf"):
                raise ValueError(f"Unsafe/invalid PDF filename: {filename!r}")
            if filename.casefold() in seen_files:
                raise ValueError(f"Duplicate PDF in manifest: {filename}")
            seen_files.add(filename.casefold())
            jobs.append((vendor_id, filename))
    if not jobs: raise ValueError("Source manifest has no documents")
    return jobs

def image_data(page, max_side=1400):
    from PIL import Image
    import pymupdf as fitz
    pix=page.get_pixmap(matrix=fitz.Matrix(1.5,1.5),alpha=False)
    image=Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    image.thumbnail((max_side,max_side))
    out=io.BytesIO();image.save(out,format="JPEG",quality=75)
    return "data:image/jpeg;base64,"+base64.b64encode(out.getvalue()).decode()

def obj(**properties):
    return {"type":"object","properties":properties,"required":list(properties),"additionalProperties":False}

STR={"type":"string"}
NULLSTR={"type":["string","null"]}
SCOPE={"type":"string","enum":sorted(SCOPES)}
INT={"type":"integer"}
def arr(items): return {"type":"array","items":items}
DOCUMENT_SCHEMA=obj(collections=arr(STR),models=arr(obj(name=STR,collection=NULLSTR,pages=arr(INT))),
                    page_hints=arr(obj(page=INT,collection=NULLSTR,model=NULLSTR,scope=SCOPE)))
CONTENT_TYPES={"PRODUCT_SPECIFICATION","SHARED_TECHNOLOGY","BRAND_INFORMATION","DECORATIVE","OTHER"}
APPLICABILITY={"MODEL","MODEL_GROUP","COLLECTION","VENDOR","UNRESOLVED","NOT_APPLICABLE"}
PAGE_SCHEMA=obj(scope=SCOPE,collection=NULLSTR,model=NULLSTR,heading_evidence=STR,uncertainty=STR,
    content_type={"type":"string","enum":sorted(CONTENT_TYPES)},
    applicability=obj(scope={"type":"string","enum":sorted(APPLICABILITY)},candidate_models=arr(STR),evidence=STR),
    exclusion_reason=STR)

def ask_json(client, llm_model, prompt, page=None, *, schema=PAGE_SCHEMA, audit=None):
    content=[{"type":"text","text":prompt}]
    if page is not None:
        content.append({"type":"image_url","image_url":{"url":image_data(page)}})
    response=client.chat.completions.create(model=llm_model,temperature=0,
        response_format={"type":"json_schema","json_schema":{"name":"discovery","strict":True,"schema":schema}},
        messages=[{"role":"user","content":content}])
    choice=response.choices[0]; message=choice.message
    if audit is not None: audit.append({"raw":message.content,"refusal":getattr(message,"refusal",None),"finish_reason":getattr(choice,"finish_reason",None)})
    if getattr(message,"refusal",None) or getattr(choice,"finish_reason","stop") not in (None,"stop"):
        raise ValueError("Incomplete or refused structured response")
    result=json.loads(message.content)
    if not isinstance(result,dict): raise ValueError("Expected JSON object")
    return result

def ask_document(client,llm_model,vendor_id,page_texts,audit=None):
    excerpts="\n".join(f"PAGE {i}: {t[:2500]}" for i,t in enumerate(page_texts,1))
    prompt=(f"DOCUMENT HIERARCHY PASS. Trusted vendor_id={vendor_id}; never infer or change it. "
        "Return JSON with collections (array of actual family/series names), "
        "models (array of objects: name, collection, pages), and page_hints "
        "(array of objects: page, collection, model, scope). "
        "CRITICAL: collection means a family shared by multiple distinct mattress models; "
        "Distinct alphanumeric identifiers and numbered product variants are generally model names, not collections. "
        "Scope must be MODEL, COLLECTION, IGNORE or UNCERTAIN; never a descriptive attribute. "
        "FIRM, EXTRA FIRM, PLUSH, EUROTOP, TIGHT TOP describe attributes, not model identities. "
        "Preserve exact model codes shown in headings; distinguish collection-wide pages. "
        "If no verifiable collection name exists, use null rather than substituting a model. "
        "Never invent a collection from the filename or vendor. "
        "Give evidence for each proposed name via page_hints. Shared technology without named models is UNCERTAIN, never IGNORE. "
        "Do not infer retailer IDs or SKUs.\n"+excerpts[:60000])
    return ask_json(client,llm_model,prompt,schema=DOCUMENT_SCHEMA,audit=audit)

def ask_page(client,llm_model,vendor_id,context,page_no,raw,page,use_image,audit=None,correction=None):
    prompt=(f"PAGE MODEL DISCOVERY PASS. Trusted vendor_id={vendor_id}; fixed identity. "
        "Document context contains unverified proposals, not authoritative taxonomy. "
        f"Document context: {json.dumps(context,ensure_ascii=False)[:10000]}\n"
        f"Page number: {page_no}. Return JSON keys scope, collection, model, "
        "heading_evidence, uncertainty, content_type, applicability, exclusion_reason. "
        "Classify content independently: PRODUCT_SPECIFICATION, SHARED_TECHNOLOGY, BRAND_INFORMATION, DECORATIVE, OTHER. "
        "Applicability scope: MODEL, MODEL_GROUP, COLLECTION, VENDOR, UNRESOLVED, NOT_APPLICABLE; candidate_models lists exact model names; evidence quotes source. "
        "Retain substantive technology even without a model or collection: use UNCERTAIN for unresolved applicability. "
        "Only purely decorative content may be IGNORE; provide exclusion_reason. Never infer applicability from proximity alone. "
        "MODEL requires the DISTINCT product/model identifier "
        "(e.g., an alphanumeric code or named mattress); do not output merely a firmness "
        "or construction style as model. COLLECTION is shared technology across models. "
        "Never treat a model identifier as collection. Preserve exact short codes, "
        "and keep firmness/top style out of the model name. "
        "For a heading split across lines, include its model code in heading_evidence. "
        "If the collection cannot be established from the PDF, use empty string. "
        "Scope MUST be MODEL, COLLECTION, IGNORE or UNCERTAIN. A known model with unknown collection is MODEL, not UNCERTAIN. Use IGNORE for purely decorative pages. Use null for unknown identity, never the string UNCERTAIN. Do not invent. "
        f"Correction context: {correction or 'none'}\n"
        f"Page text:\n{raw[:18000]}")
    return ask_json(client,llm_model,prompt,page if use_image else None,audit=audit)

def split_model_attributes(model,heading):
    """Conservative normalization: only remove known trailing descriptors when a heading supports them."""
    model=clean(model)
    firmness=None;style=None
    for term in FIRMNESS:
        if re.search(r"\b"+re.escape(term)+r"\b",heading,re.I):
            firmness=term.title();break
    for term in STYLES:
        if re.search(r"\b"+re.escape(term)+r"\b",heading,re.I):
            style=term.title();break
    for term in (style,firmness):
        if term:
            model=re.sub(r"\s+"+re.escape(term)+r"$","",model,flags=re.I).strip()
    return model,firmness,style

GENERIC_MODEL_TERMS = {norm(x) for x in (
    "FIRM", "EXTRA FIRM", "ULTRA FIRM", "LUXURY FIRM", "MEDIUM", "MEDIUM FIRM",
    "PLUSH", "SOFT", "TIGHT TOP", "EUROTOP", "EURO TOP", "PILLOW TOP", "HYBRID")}

def _page_model_code(text):
    """Conservative fallback: a short model code in the first heading line only."""
    lines=[clean(x) for x in text.splitlines() if clean(x)]
    if not lines:return ""
    first=lines[0]
    if re.fullmatch(r"[A-Za-z]{0,5}\d{1,4}[A-Za-z]{0,3}",first):return first
    return ""

def reconcile_records(vendor_id,filename,raw_records,context,page_texts):
    """Reconcile independently; never mark semantic identity conflicts VALIDATED."""
    sections=[];exceptions=[];records=[]
    hints={int(h.get("page")):h for h in context.get("page_hints",[])
           if isinstance(h,dict) and str(h.get("page","")).isdigit()}
    known_collections=[clean(c) for c in context.get("collections",[]) if clean(c)]
    context_models={}
    for candidate in context.get("models",[]):
        if isinstance(candidate,dict):
            for page in candidate.get("pages",[]):
                if str(page).isdigit():context_models[int(page)]=clean(candidate.get("name"))
    for record in raw_records:
        r=dict(record);n=r["page"];scope=clean(r.get("scope")).upper()
        issues=list(r.get("issues") or [])
        if scope not in SCOPES:issues.append("INVALID_SCOPE");scope="UNCERTAIN"
        hint=hints.get(n,{})
        collection=clean(r.get("collection")) or clean(hint.get("collection"))
        heading=clean(r.get("heading_evidence"))
        model=clean(r.get("model")) or (clean(hint.get("model")) if scope=="MODEL" else "")
        if scope=="UNCERTAIN" and model and norm(model)!="uncertain" and norm(model) in norm(heading) and norm(model) in norm(page_texts[n-1]):
            scope="MODEL"
            issues.append("SCOPE_RECONCILED_REVIEW")
        if scope=="MODEL":
            # Context is a candidate; the heading/page must still corroborate identity.
            candidate=clean(hint.get("model")) or context_models.get(n,"")
            if candidate and norm(candidate) in norm(page_texts[n-1]):
                if not model or norm(model) in GENERIC_MODEL_TERMS:model=candidate
            if model and norm(model) in GENERIC_MODEL_TERMS:
                code=_page_model_code(page_texts[n-1])
                if code and norm(code) in norm(page_texts[n-1]):
                    model=code
                else:issues.append("GENERIC_MODEL_IDENTITY")
            if heading and model.isdigit() and len(model)<=2 and norm(model) in norm(heading):
                candidate_heading=re.sub(r"\s+(?:FIRM|PLUSH|MEDIUM|SOFT)$","",heading,flags=re.I)
                if len(candidate_heading)>len(model):model=candidate_heading
            model,firmness,style=split_model_attributes(model,heading)
            if not model:issues.append("MODEL_MISSING")
            if norm(model) in GENERIC_MODEL_TERMS:issues.append("GENERIC_MODEL_IDENTITY")
            # A model name cannot simultaneously be the collection for the same page.
            if collection and norm(collection) in ({norm(model)} | {norm(v) for v in context_models.values()} | {norm(_page_model_code(t)) for t in page_texts}):
                collection=""
                issues.append("MODEL_AS_COLLECTION")
            if not collection and len(known_collections)==1 and norm(known_collections[0]) not in ({norm(model)} | {norm(v) for v in context_models.values()} | {norm(_page_model_code(t)) for t in page_texts}):
                collection=known_collections[0]
            # A list of collections matching other models is a likely taxonomy inversion.
            if collection and norm(collection) in {norm(c) for c in known_collections}:
                if all(norm(c) in {norm(x.get("model")) for x in raw_records if x.get("scope")=="MODEL"}
                       or norm(c) in {norm(_page_model_code(t)) for t in page_texts}
                       for c in known_collections):
                    collection=""
                    issues.append("MODEL_AS_COLLECTION")
        else:
            firmness=style=None
            if not collection and len(known_collections)==1:collection=known_collections[0]
            if collection and any(norm(collection)==norm(_page_model_code(t)) for t in page_texts):
                collection="";issues.append("MODEL_AS_COLLECTION")
        if scope in ("MODEL","COLLECTION") and not heading:
            issues.append("HEADING_EVIDENCE_MISSING")
        if scope=="MODEL" and model:
            raw_norm=norm(page_texts[n-1]);heading_norm=norm(heading)
            if norm(model) not in raw_norm:
                issues.append("MODEL_IDENTITY_NOT_IN_SOURCE")
            if heading_norm and heading_norm not in raw_norm and not r.get("visual_inspected"):
                issues.append("HEADING_EVIDENCE_UNVERIFIED")
        if scope=="COLLECTION" and not collection:issues.append("COLLECTION_UNRESOLVED")
        if scope=="UNCERTAIN":issues.append("UNCERTAIN_PAGE")
        if scope=="IGNORE" and model and norm(model)!="uncertain": issues.append("IGNORED_MODEL_CANDIDATE")
        r.update({"scope":scope,"vendor_id":vendor_id,"collection":collection,
                  "model":model,"firmness":firmness,"construction_style":style,
                  "issues":sorted(set(issues))})
        records.append(r)
        if scope in ("MODEL","COLLECTION"):
            sections.append({"page":n,"scope":scope,**({"model":model} if scope=="MODEL" else {}),
                "collection_override":collection or "UNSPECIFIED",
                "validation_status":"REVIEW_REQUIRED" if r["issues"] else "VALIDATED",
                "issues":r["issues"],"heading_evidence":heading,
                **({"firmness":firmness} if firmness else {}),
                **({"construction_style":style} if style else {})})
        for issue in r["issues"]:
            exceptions.append({"file":filename,"page":n,"reason":issue,
                               "model":model,"collection":collection})
    # Detect collisions across distinct model pages, even when each heading exists.
    by_model={}
    for section in sections:
        if section["scope"]=="MODEL" and section.get("model"):
            key=(norm(section["collection_override"]),norm(section["model"]))
            by_model.setdefault(key,[]).append(section)
    for duplicates in by_model.values():
        if len(duplicates)>1:
            for section in duplicates:
                if "DUPLICATE_MODEL_IDENTITY" not in section["issues"]:
                    section["issues"].append("DUPLICATE_MODEL_IDENTITY")
                    section["validation_status"]="REVIEW_REQUIRED"
                    exceptions.append({"file":filename,"page":section["page"],
                        "reason":"DUPLICATE_MODEL_IDENTITY","model":section["model"],
                        "collection":section["collection_override"]})
                    for r in records:
                        if r["page"]==section["page"]:
                            r["issues"].append("DUPLICATE_MODEL_IDENTITY")
    return records,sections,exceptions

def reconcile_content(vendor_id,filename,raw_records,context,page_texts):
    """Keep substantive pages in the draft; shared evidence is quarantined until explicit applicability support."""
    records,sections,exceptions=reconcile_records(vendor_id,filename,raw_records,context,page_texts)
    by_page={s["page"]:s for s in sections}
    for r in records:
        n=r["page"]; raw=page_texts[n-1]; kind=r.get("content_type"); app=r.get("applicability") or {}
        issues=set(r["issues"])
        if kind not in CONTENT_TYPES or app.get("scope") not in APPLICABILITY:
            issues.add("CONTENT_CLASSIFICATION_MISSING")
        if r["scope"]=="IGNORE":
            # Text-rich pages must not disappear merely because no model is named.
            if kind!="DECORATIVE" or app.get("scope")!="NOT_APPLICABLE" or not r.get("exclusion_reason") or len(raw.strip())>=450 or not r.get("visual_inspected"):
                issues.add("EXCLUSION_REQUIRES_REVIEW")
        if kind=="PRODUCT_SPECIFICATION" and (r["scope"]!="MODEL" or app.get("scope")!="MODEL"):
            issues.add("MODEL_APPLICABILITY_CONFLICT")
        if r["scope"]=="MODEL" and (kind!="PRODUCT_SPECIFICATION" or app.get("scope")!="MODEL" or {norm(x) for x in app.get("candidate_models",[])}!={norm(r["model"])}):
            issues.add("MODEL_APPLICABILITY_CONFLICT")
        if kind in {"SHARED_TECHNOLOGY","BRAND_INFORMATION","OTHER"} or (r["scope"]=="IGNORE" and "EXCLUSION_REQUIRES_REVIEW" in issues):
            issues.add("SHARED_EVIDENCE_REVIEW_REQUIRED")
            r["retained_content"]=raw
        if r["scope"]=="COLLECTION":
            issues.add("SHARED_EVIDENCE_REVIEW_REQUIRED")
            r["retained_content"]=raw
        r["issues"]=sorted(issues)
        if n in by_page:
            by_page[n].update(content_type=kind,applicability=app,issues=r["issues"],validation_status="REVIEW_REQUIRED" if issues else "VALIDATED")
    exceptions=[{"file":filename,"page":r["page"],"reason":i,"model":r["model"],"collection":r["collection"]} for r in records for i in r["issues"]]
    return records,sections,exceptions


def discover(pdf_dir:Path,source_manifest:dict,*,llm_model="gpt-4o",client=None,
             visual="sparse",max_pages=150,correction_retries=1):
    import pymupdf as fitz
    if visual not in ("always","sparse","never"):raise ValueError("Invalid visual setting")
    jobs=parse_source_manifest(source_manifest)
    if client is None:
        from openai import OpenAI
        client=OpenAI()
    documents=[];exceptions=[];page_count=0
    if correction_retries not in (0,1): raise ValueError("correction_retries must be 0 or 1")
    for vendor_id,filename in jobs:
        path=pdf_dir/filename
        if not path.is_file():raise FileNotFoundError(path)
        pdf=fitz.open(path)
        try:
            page_count+=len(pdf)
            if page_count>max_pages:raise ValueError("Page budget exceeded")
            texts=[p.get_text(sort=True).strip() for p in pdf]
            audit=[]; document_error=None
            try: context=ask_document(client,llm_model,vendor_id,texts,audit=audit)
            except Exception as exc:
                document_error=str(exc)[:200]
                context={"collections":[],"page_hints":[]}
                exceptions.append({"file":filename,"reason":"DOCUMENT_CONTEXT_ERROR","detail":str(exc)[:200]})
            proposals=[]
            for n,page in enumerate(pdf,1):
                raw=texts[n-1];use_image=visual=="always" or (visual=="sparse" and len(raw)<450)
                try: result=ask_page(client,llm_model,vendor_id,context,n,raw,page,use_image,audit=audit)
                except Exception as exc:
                    result={"scope":"UNCERTAIN","collection":"","model":"","heading_evidence":"",
                            "uncertainty":str(exc)[:200]}
                proposals.append({"page":n,"scope":clean(result.get("scope")).upper(),
                    "collection":clean(result.get("collection")),
                    "model":clean(result.get("model")),
                    "heading_evidence":clean(result.get("heading_evidence")),
                    "visual_inspected":use_image,"uncertainty":clean(result.get("uncertainty")),
                    "content_type":result.get("content_type"),"applicability":result.get("applicability"),"exclusion_reason":clean(result.get("exclusion_reason")),"issues":[]})
            records,sections,problems=reconcile_content(vendor_id,filename,proposals,context,texts)
            if correction_retries:
                for r in records:
                    if not r["issues"]: continue
                    n=r["page"]; page=pdf[n-1]; use_image=visual!="never"
                    try:
                        result=ask_page(client,llm_model,vendor_id,context,n,texts[n-1],page,use_image,audit=audit,
                            correction=json.dumps({"previous":r,"instruction":"Resolve only with source evidence; unknown collection is allowed as a proposal."}))
                        candidate={"page":n,"scope":clean(result.get("scope")).upper(),"collection":clean(result.get("collection")),
                            "model":clean(result.get("model")),"heading_evidence":clean(result.get("heading_evidence")),
                            "uncertainty":clean(result.get("uncertainty")),"visual_inspected":use_image,"content_type":result.get("content_type"),"applicability":result.get("applicability"),"exclusion_reason":clean(result.get("exclusion_reason")),"issues":[]}
                        trial=[candidate if x["page"]==n else x for x in proposals]
                        rr,ss,pp=reconcile_content(vendor_id,filename,trial,context,texts)
                        new=next(x for x in rr if x["page"]==n)
                        if (not r.get("retained_content") or new.get("retained_content") or new["scope"]=="MODEL") and len(new["issues"])<len(r["issues"]) and len(pp)<len(reconcile_content(vendor_id,filename,proposals,context,texts)[2]) and (r["scope"]!="MODEL" or (new["scope"]=="MODEL" and norm(new["model"])==norm(r["model"]))):
                            proposals=trial
                    except Exception as exc: audit.append({"page":n,"correction_error":str(exc)[:200]})
                records,sections,problems=reconcile_content(vendor_id,filename,proposals,context,texts)
            exceptions.extend(problems)
            documents.append({"file":filename,"manufacturer":vendor_id,
                "vendor_id":vendor_id,"collection":"UNSPECIFIED",
                "content_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                "document_context":context,"document_error":document_error,"llm_audit":audit,"sections":sections,"discovered_pages":records})
        finally:pdf.close()
    return {"manifest_version":3,"content_policy_version":1,"review_status":"DRAFT","documents":documents},exceptions

def review_manifest(manifest:dict,pdf_dir:Path,*,require_approval=True):
    import pymupdf as fitz
    if manifest.get("manifest_version")!=3:raise ValueError("Expected generated discovery manifest v3")
    if manifest.get("content_policy_version")!=1: raise ValueError("Rediscover with content policy v1 before approval")
    if require_approval and manifest.get("review_status")!="APPROVED":
        raise ValueError("Manifest is not APPROVED")
    for doc in manifest["documents"]:
        path=pdf_dir/doc["file"]
        if not path.is_file():raise FileNotFoundError(path)
        if hashlib.sha256(path.read_bytes()).hexdigest()!=doc.get("content_sha256"):
            raise ValueError(f"PDF changed since discovery: {path.name}")
        with fitz.open(path) as pdf:
            if doc.get("document_error"): raise ValueError("Unresolved document discovery error")
            pages=doc.get("discovered_pages",[])
            if sorted(r["page"] for r in pages)!=list(range(1,len(pdf)+1)): raise ValueError("Incomplete page inventory")
            for r in pages:
                kind=r.get("content_type"); app=r.get("applicability") or {}
                if r.get("scope")=="IGNORE":
                    if kind!="DECORATIVE" or app.get("scope")!="NOT_APPLICABLE" or not r.get("exclusion_reason") or not r.get("visual_inspected") or len(pdf[r["page"]-1].get_text(sort=True).strip())>=450:
                        raise ValueError("Unresolved page exclusion")
                elif kind=="SHARED_TECHNOLOGY" and r.get("human_review") and manifest.get("approval"):
                    dec=r["human_review"]
                    if dec.get("document_sha256")!=doc["content_sha256"] or dec.get("page")!=r["page"] or dec.get("document")!=doc["file"] or dec.get("vendor_id")!=doc["vendor_id"]: raise ValueError("Invalid shared review binding")
                    allowed={s["model"] for s in doc["sections"] if s["scope"]=="MODEL" and s.get("validation_status")=="VALIDATED"}
                    approved=dec.get("approved_models",[])
                    if not set(approved)<=allowed or not dec.get("rationale") or (dec.get("decision")=="REJECT" and approved) or (dec.get("decision") in ("APPROVE_APPLICABILITY","MODIFY_APPLICABILITY") and not approved) or dec.get("decision") not in ("APPROVE_APPLICABILITY","MODIFY_APPLICABILITY","REJECT"): raise ValueError("Invalid shared review decision")
                elif r.get("scope")!="MODEL" or kind!="PRODUCT_SPECIFICATION" or app.get("scope")!="MODEL" or {norm(x) for x in app.get("candidate_models",[])}!={norm(r.get("model"))}:
                    raise ValueError("Unresolved shared evidence applicability")
            if any(r.get("issues") or r.get("scope") not in SCOPES for r in pages): raise ValueError("Unresolved page issues")
            used=set()
            for section in doc["sections"]:
                page=section["page"]
                if not isinstance(page,int) or not 1<=page<=len(pdf) or page in used:
                    raise ValueError(f"Invalid/repeated page: {page}")
                used.add(page)
                record=next(r for r in pages if r["page"]==page)
                if section["scope"]!=record["scope"] or (section["scope"]=="MODEL" and (section.get("model")!=record.get("model") or norm(section.get("collection_override"))!=norm(record.get("collection") or "UNSPECIFIED"))): raise ValueError("Section/page identity mismatch")
                if record.get("human_review")!=section.get("human_review"): raise ValueError("Section/page review mismatch")
                if (section.get("validation_status")!="VALIDATED" and not (section.get("validation_status")=="REJECTED_BY_REVIEWER" and record.get("human_review",{}).get("decision")=="REJECT")) or section.get("issues"):
                    raise ValueError(f"Unresolved section: {path.name} page {page}")
                if section["scope"]=="MODEL" and (not section.get("model") or norm(section["model"]) in GENERIC_MODEL_TERMS):
                    raise ValueError(f"Missing model: {path.name} page {page}")
            identity_keys=[]
            for section in doc["sections"]:
                if section["scope"]=="MODEL":
                    if norm(section["model"])==norm(section.get("collection_override")):
                        raise ValueError(f"Model used as collection: {path.name} page {section['page']}")
                    identity_keys.append((norm(section.get("collection_override")),norm(section["model"])))

            if len(identity_keys)!=len(set(identity_keys)):
                raise ValueError(f"Duplicate model identity: {path.name}")
            discovered={r["page"] for r in doc.get("discovered_pages",[])
                        if r.get("scope") in ("MODEL","COLLECTION")}
            if discovered!=used:
                raise ValueError(f"Unreconciled discovered pages: {path.name}")
            if any(r.get("scope")=="UNCERTAIN" for r in doc.get("discovered_pages",[])):
                raise ValueError(f"Unresolved uncertain pages: {path.name}")
    return True
