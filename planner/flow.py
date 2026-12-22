"""一个主规划师、两个按需调用的角色。跨节点只传可序列化的业务状态。"""
import asyncio
from pathlib import Path
from . import ROOT,agents
from langgraph.graph import StateGraph,START,END
from langgraph.types import interrupt,Command
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
import engine as e
LOCAL=ROOT/".local"

def workflow(log,progress=None):
    def step(label):
        log.append(dict(name="节点",stage=label))
        if progress:progress(label)

    async def critic(s):
        step("行程审查员 · 核对体验与隐性风险")
        r=s["result"]
        from .sources import CITIES,resolve
        city=r["needs"]["city"]
        try:
            report=await asyncio.wait_for(agents.inspect(r,log,r["needs"].get("change_day",0),not s.get("repaired")),40)
        except (TimeoutError,TypeError,ValueError,KeyError,AttributeError,IndexError):
            log.append(dict(name="审查不可用，保留规则校验"))
            return {**s,"route":END}
        fix=report.get("suggestion")
        if fix:
            name=resolve(city,fix["replacement"])
            used={point["name"] for day in r["days"] for point in day["places"]}
            if name not in CITIES[city]["places"] or name in used or name in r["constraints"]["exclude"] or fix["old"] in r["constraints"]["pins"]:
                report.pop("suggestion")
            else:fix["replacement"]=name
        return {**s,"result":{**r,"review":report},"route":"decision" if report.get("suggestion") else END}

    def decision(s):
        # 只有用户同意后，主流程才会发出一次实际修改请求。
        approve=interrupt(dict(kind="approve",result=s["result"]))
        if approve is True:return {**s,"route":"repair"}
        return {**s,"result":{**s["result"],"resolution":"保留原方案"},"route":END}

    async def repair(s):
        step("主规划师 · 仅替换确认的一个地点")
        original=s["result"]
        fix=original["review"]["suggestion"]
        args={k:fix[k] for k in ("day","poi_id","replacement")}
        from .product import make
        try:
            # 用户只授权一处替换，临时锁定其余地点，执行后还原用户原先的锁。
            keep=[point["id"] for day in original["days"] for point in day["places"] if point["id"]!=fix["poi_id"]]
            updated=await make(dict(old=dict(original,locked_ids=keep),tool="replace_place",args=args),log,step)
            updated["locked_ids"]=original["locked_ids"]
            names={point["name"] for day in updated["days"] for point in day["places"]}
            if names!={point["name"] for day in original["days"] for point in day["places"] if point["id"]!=fix["poi_id"]}|{fix["replacement"]}:
                raise ValueError("替换后无法保留其余景点，原行程已保留。")
        except ValueError as exc:
            return {**s,"result":dict(status="待调整",message=str(exc)),"route":END}
        return {**s,"result":updated,"repaired":True,"route":"critic"}

    async def local_plan(s):
        from .product import make
        try:
            result=await make(s,log,step)
        except ValueError as ex:
            return {**s,"result":dict(status="待调整",message=str(ex)),"route":END}
        inspect=result.get("decisions",{}).get("inspect")
        return {**s,"result":result,"route":"critic" if inspect else END}

    graph=StateGraph(dict)
    for node in (local_plan,critic,decision,repair):
        graph.add_node(node.__name__,node)
        graph.add_conditional_edges(node.__name__,lambda state:state["route"])
    graph.add_edge(START,"local_plan")
    return graph

async def run(thread,request,log,*,answer=None,progress=None,db=None):
    path=Path(db or LOCAL/"checkpoints.sqlite")
    path.parent.mkdir(parents=True,exist_ok=True)
    config={"configurable":{"thread_id":thread},"recursion_limit":28}
    async with AsyncSqliteSaver.from_conn_string(str(path)) as saver:
        graph=workflow(log,progress).compile(checkpointer=saver)
        incoming=request if request is not None else Command(resume=answer) if answer is not None else None
        await asyncio.wait_for(graph.ainvoke(incoming,config),210)
        state=await graph.aget_state(config)
        value=state.values
        result=value["result"]
        if state.next:
            result={**result,"waiting":state.next[0]}
        return result,value.get("before")
