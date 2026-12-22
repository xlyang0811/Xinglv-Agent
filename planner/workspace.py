"""本机单人工作区。JSON 保存行程，待确认步骤由 LangGraph SQLite 保存。"""
from uuid import uuid4
from .flow import LOCAL,run

def fresh():
    return dict(id=uuid4().hex,history=[],pending=None,notice="",thread="",note="",request="")

async def process(doc,request=None,answer=None,progress=None,db=None):
    log=[]
    if request is not None:
        doc["thread"]=uuid4().hex
        doc["request"]=request.get("text") or request.get("tool","")
    result,before=await run(doc["thread"],request,log,answer=answer,progress=progress,db=db)
    doc["pending"]=result if result.get("waiting") else None
    doc["notice"]=result.get("resolution") or result["message"] or result["status"]
    # 先交付可用的原方案，待确认的只是审查建议。拒绝建议不重复保存。
    preview=doc["pending"] and result.get("product") and result["waiting"]=="decision"
    if preview:
        doc["history"].append({k:v for k,v in result.items() if k!="waiting"})
    elif not doc["pending"] and result.get("days") and not (answer is False and result.get("product")):
        if before:doc["history"].append(before)
        doc["history"].append(result)
    return result
