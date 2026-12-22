"""行旅 · 本机单用户工作台。"""
import asyncio,json,re
from pathlib import Path
from fastapi import FastAPI,HTTPException,Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from planner import workspace as ws
from planner.sources import route,localize_saved_hotel
from planner.product import recommend_hotels
from engine import Needs
from planner.ocr import extract
from planner.schedule_local import pace,visit_kind,DEFAULT_PRICES

ROOT=Path(__file__).parent
STORE=ws.LOCAL/"trips"
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=["127.0.0.1","localhost"])
writing=asyncio.Lock()

def load(key):
    if not re.fullmatch("[0-9a-f]{32}",key):raise HTTPException(404,"未找到旅行")
    for base in (STORE,):
        path=base/(key+".json")
        if path.is_file():
            doc=json.loads(path.read_text(encoding="utf8"))
            if doc.get("history") and not doc.get("demo") and doc["history"][-1].get("product"):
                for trip in doc["history"]:localize_saved_hotel(trip)
                return doc
    raise HTTPException(404,"未找到旅行")

def save(doc):
    STORE.mkdir(parents=True,exist_ok=True)
    path=STORE/(doc["id"]+".json")
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc,ensure_ascii=False),encoding="utf8")
    tmp.replace(path)

def present(doc):
    history=doc["history"]
    trip=history[-1]
    days=[]
    n=Needs.model_validate(trip["needs"])
    for day in trip["days"]:
        # 已保存的行程也按当前交通数据展示可选方式。
        legs=[]
        for leg in day["legs"]:
            option=route(n,leg["source"],leg["target"])
            times={**option["alternatives"],option["mode"]:option["seconds"]} if option else {}
            times.pop(leg["mode"],None)
            legs.append(dict(leg,alternatives=times))
        days.append(dict(day,legs=legs,pace=pace(day),kinds=[visit_kind(p) for p in day["places"]]))
    # 浏览器只接收当前行程与对比所需的摘要，不返回原始笔记、模型日志。
    prev=history[-2] if len(history)>1 else None
    summary=None
    if prev:
        summary=dict(cost=prev["expenses"]["total"],minutes=sum(pace(d)["travel"] for d in prev["days"]),
            names=[[p["name"] for p in d["places"]] for d in prev["days"]],
            changed=[i+1 for i,(a,b) in enumerate(zip(prev["days"],trip["days"])) if a["timeline"]!=b["timeline"] or a["legs"]!=b["legs"]])
    suggestion=(doc.get("pending") or {}).get("review",{}).get("suggestion")
    return dict(id=doc["id"],trip=dict(trip,days=days),before=summary,
                suggestion=dict(suggestion,thread=doc["thread"]) if suggestion else None)

@app.get("/api/trips")
def trips():
    seen=set()
    out=[]
    for base in (STORE,):
        for f in base.glob("*.json"):
            if f.stem in seen or not re.fullmatch("[0-9a-f]{32}",f.stem):continue
            try:
                d=load(f.stem)["history"][-1]
                seen.add(f.stem)
                n=d["needs"]
                out.append(dict(id=f.stem,city=n["city"],date=n["start"],days=n["days"],updated=f.stat().st_mtime,
                    names=[p["name"] for day in d["days"] for p in day["places"]]))
            except (HTTPException,ValueError,KeyError,OSError):continue
    return sorted(out,key=lambda t:-t["updated"])

@app.get("/api/trips/{key}/hotels")
def hotels(key:str):
    return recommend_hotels(load(key)["history"][-1])

@app.get("/api/trips/{key}")
def detail(key:str):
    return present(load(key))

@app.post("/api/ocr")
async def ocr(request:Request):
    if request.headers.get("content-type") not in ("image/png","image/jpeg","image/webp"):raise HTTPException(415,"请上传 JPG、PNG 或 WebP")
    data=await request.body()
    if len(data)>10_000_000:raise HTTPException(413,"图片请小于 10 MB")
    try:return {"text":(await asyncio.to_thread(extract,data))[:4000]}
    except Exception:raise HTTPException(400,"图片识别失败，请改为粘贴文字")

@app.post("/api/edit")
async def edit(body:dict):
    async with writing:
        doc=load(body["id"])
        trip=doc["history"][-1]
        doc["pending"]=None
        if body.get("undo"):
            if len(doc["history"])<2:raise HTTPException(400,"没有可撤回的修改")
            doc["history"].pop()
        else:
            for k in ("locked_ids","locked_dates"):
                if k in body:trip[k]=body[k]
        save(doc)
        return present(doc)

@app.post("/api/plan")
async def plan(body:dict):
    queue=asyncio.Queue()
    def step(label):
        names={"主规划师 · 确认需求与调用策略":"理解旅行需求","复用本次旅行的攻略 · 核对本地地点":"核对已有行程与地点",
               "检索公开游记 · 核对本地地点":"整理旅行线索与地点","主规划师 · 比较攻略、兴趣与每日路线":"按偏好挑选景点",
               "核对营业、换乘与用餐 · 重排不合适的组合":"核对开放时间、交通和用餐"}
        queue.put_nowait({"step":names.get(label,label)})
    async def run():
        try:
            async with writing:
                doc=load(body["id"]) if body.get("id") else ws.fresh()
                old=doc["history"][-1] if doc["history"] else None
                req=dict(product=True,old=old,text=body.get("text",""),note=body.get("note","")[:4000],
                         lodging=body.get("hotel",""),prices={**DEFAULT_PRICES,**body.get("prices",{})},modes=body["modes"])
                if not req["modes"]:raise ValueError("请至少保留一种交通方式")
                if body.get("tool") in ("replace_place","reroute","adjust_day","set_hotel"):
                    req.update(tool=body["tool"],args=body["args"])
                if "approve" in body:
                    if not doc.get("pending") or body.get("thread")!=doc["thread"] or type(body["approve"])!=bool:
                        raise ValueError("这份建议已过期，请重新打开行程。")
                    result=await ws.process(doc,answer=body["approve"],progress=step)
                else:
                    result=await ws.process(doc,req,progress=step)
                if result.get("days"):
                    save(doc)
                    queue.put_nowait({"data":present(doc)})
                else:queue.put_nowait({"error":doc["notice"].replace("本地地点","地点")})
        except (ValueError,HTTPException) as exc:queue.put_nowait({"error":str(exc)})
        except Exception:queue.put_nowait({"error":"这次未能完成规划，请稍后重试。"})
        finally:queue.put_nowait(None)
    async def stream():
        task=asyncio.create_task(run())
        try:
            while (msg:=await queue.get()) is not None:
                yield "data: "+json.dumps(msg,ensure_ascii=False)+"\n\n"
        finally:
            if not task.done():task.cancel()
    return StreamingResponse(stream(),media_type="text/event-stream",headers={"Cache-Control":"no-store"})

app.mount("/",StaticFiles(directory=ROOT/"web/dist",html=True))
