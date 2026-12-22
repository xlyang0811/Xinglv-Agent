"""离线行程求解。先核实逐段交通与硬约束，再比较通勤、节奏、兴趣和原方案保留。"""
import math,re
from functools import lru_cache
from itertools import permutations
from heapq import nlargest
from datetime import timedelta
from collections import Counter
import engine as e
import planning
from .sources import route,LABELS,attraction_types

DEFAULT_PRICES=dict(room=350,meal=50,ticket=50,km=2.5,minimum_fare=10,fare=5)

def estimate(days,policy,prices):
    """房间按晚、用餐与门票按人、打车逐段估算。保留零元门票。"""
    people=policy["people"]
    amounts=dict(lodging=prices["room"]*policy["rooms"]*max(0,len(days)-1),tickets=0,dining=0,transport=0)
    for d in days:
        amounts["tickets"]+=sum(p["price"] if p["price"] is not None else prices["ticket"] for p in d["places"])*people
        amounts["dining"]+=sum(r["kind"]=="用餐" for r in d["timeline"])*prices["meal"]*people
        for leg in d["legs"]:
            if leg["mode"]=="driving":amounts["transport"]+=max(prices.get("minimum_fare",10),leg["meters"]/1000*prices["km"])
            elif leg["mode"]!="walking":amounts["transport"]+=prices["fare"]*people
    return dict(**amounts,total=round(sum(amounts.values()),2))

def window(n,i,policy):
    limits=policy["windows"].get(str(i+1),{})
    begin,end=e.day_window(n,i)
    if "begin" in limits:
        begin=e.minutes(limits["begin"]) if i else max(begin,e.minutes(limits["begin"]))
    if "end" in limits:end=min(end,e.minutes(limits["end"]))
    return begin,end

def pace(day):
    """展示可核对的游览、通勤及连续活动分钟数，不把规则换算成主观疲劳分。"""
    visit=peak=block=0
    for row in day["timeline"]:
        span=row["end"]-row["start"]
        if row["kind"]=="游览":visit+=span
        if row["kind"] in ("休息","用餐"):block=0
        else:block+=span
        peak=max(peak,block)
    return dict(visit=visit,travel=sum(math.ceil(l["seconds"]/60) for l in day["legs"]),continuous=peak)

def visit_kind(p):
    # 原表可能把建筑、商圈归在同一类。先识别具体的参观方式，再参考原始类别。
    name=p["name"]
    raw=attraction_types(p["city"]).get(name,"") if p.get("city") else ""
    if re.search("迪士尼度假区|环球度假区|主题乐园|野生动物园|海洋公园",name):return "大型园区"
    if re.search("博物|美术馆|科技馆|展览馆|纪念馆|艺术馆",name):return "展馆"
    if re.search("大楼$|大厦$|建筑群$|旧楼$|钟楼$|鼓楼$|广场$|地标|牌坊$|观景台$|塔$|桥$|外滩$",name):return "地标"
    if re.search("草堂|故居|古寺|古镇|文殊院|书院|文庙|遗址",name):return "人文"
    if re.search("步行街|市集|集市|市场|商业街|街区|商圈|老街|里弄",name):return "街区"
    if raw in ("Museum/Memorial Hall","Art Museum/Gallery"):return "展馆"
    if raw=="Commercial District":return "街区"
    if raw in ("Park","Natural Scenery"):return "自然"
    if re.search("园林|峡谷|瀑布|森林|草原|海滩|海岸|沙滩|湿地",name):return "自然"
    kind=planning.category(p)
    if kind!="其他":return kind
    if raw in ("Historical Sites","Red Tourism Sites"):return "人文"
    if "shopping_hotspot" in p.get("tags",""):return "街区"
    if "nature_hotspot" in p.get("tags","") or name.endswith("园"):return "自然"
    return "其他"

def visit_time(p,n):
    kind=visit_kind(p)
    name=p["name"]
    floor,target={"自然":(120,150),"展馆":(120,120),"大型园区":(120,165),
                  "人文":(45,75),"街区":(45,60),"地标":(30,45)}.get(kind,(45,75))
    if re.search("迪士尼度假区|环球度假区",name):floor=360
    if n.city=="北京" and name in ("故宫博物院","中国国家博物馆","颐和园"):floor=150
    # 资料库给的是建议时长，街道和地标不强制采用长时间的深度游建议。
    suggestion=p["minstay"]
    if kind in ("地标","人文","街区","其他"):suggestion=min(suggestion,target)
    minimum=max(floor,n.minimum,suggestion)
    return minimum,max(minimum,min(target,p["maxstay"] or target))

def schedule(n,i,points,chain,legs,limits,rest,prior_stays=None,overrides=None,manual=False):
    start,end=limits
    now=start
    rows=[]
    last=i==n.days-1
    date=str(n.start+timedelta(days=i))
    def add(kind,title,duration):
        nonlocal now
        rows.append(dict(start=now,end=now+duration,kind=kind,label=title))
        now+=duration
    # 手动编辑只移动后续时间，不因修改时长而重新推迟早上的出发时刻。
    overrides=overrides or {}
    # 两站日第一站较短时，把空闲留在出发地，避免午饭前已逛完两站。
    if not manual and 2<=len(points)<=3 and not (i==0 and n.origin) and start<=600 and end>=1065 and not (last and n.destination):
        first=visit_time(points[0],n)[1]
        transfer=math.ceil(legs[0]["seconds"]/60) if chain[0]["hub"] else 0
        morning=first if len(points)==2 else first+visit_time(points[1],n)[1]
        if start+transfer+morning<690:
            add("休息","上午自由活动",min(90,710-start-transfer-morning))
    if i==0 and n.origin:add("抵达",n.origin,15)
    # 下午才开始的半日行程不补排午餐。用户明确指定的餐次仍由末尾逐项核验。
    lunch=start>780 and "午餐" not in n.meals
    for j,p in enumerate(chain):
        if j and p.get("hotel"):continue  # 晚餐后再回酒店
        if j:
            leg=legs[j-1]
            travel=math.ceil(leg['seconds']/60)
            if not lunch and 690<=now<=810 and now+travel>810:
                add("用餐","午餐",60)
                lunch=True
            add(LABELS[leg["mode"]],leg["source"]+" → "+leg["target"],travel)
        if p["hub"]:continue
        if date in p["closed"] or e.weekly_closure(p,n.start+timedelta(days=i)):return "闭馆"
        hours=e.opening_window(p,n.start+timedelta(days=i))
        opening,close=hours[:2] if hours else (0,1440)
        if opening-now>60:return "开门前等待过长"
        if opening>now:add("休息","等候开放",opening-now)
        minimum,stay=visit_time(p,n)
        if prior_stays and visit_kind(p) not in ("地标","街区"):
            stay=max(minimum,prior_stays.get(p["name"],stay))
        if p["id"] in overrides:
            minimum=stay=overrides[p["id"]]
        if not lunch and now>=660 and now+stay>810:
            if now>825:return "午餐过晚"
            add("用餐","午餐",60)
            lunch=True
        if close-now<minimum:return p["name"]+"闭馆前时间不足" if manual else "闭馆前时间不足"
        duration=min(stay,close-now)
        add("游览",p["name"],duration)
        if not lunch and 675<=now<=825 and end>=780:
            add("用餐","午餐",60)
            lunch=True
        elif p!=points[-1] and (rest or duration>=135):
            add("休息","中途休息",20)
    if not lunch and start<=780 and end>=825:
        if now>825:return "午餐过晚"
        if now<675:
            if not manual and not n.relaxed and n.limit>1:return "上午过早结束"
            add("休息","自由活动",675-now)
        add("用餐","午餐",60)
    if last and n.destination:
        if end-now>120:return "提前到站过久"
        add("到达",n.destination,0)
    # 三个短时必去点可以提前逛完，允许进入节奏复核，不为填满下午而判定无解。
    short_required=manual or len(points)>=3 and all(p["name"] in n.must for p in points)
    if end>=1065 and not (last and n.destination):
        if now<885 and not short_required and not n.relaxed and n.limit>1:return "下午空档"
        if now<1020 and (short_required or now>=885 or "晚餐" in n.meals):add("休息","自由活动 · 附近休整",1020-now)
    if end>=1065 and now>=1020 and not (last and n.destination):
        add("用餐","晚餐",45)
    if chain[-1].get("hotel"):
        leg=legs[-1]
        add(LABELS[leg["mode"]],leg["source"]+" → "+leg["target"],math.ceil(leg["seconds"]/60))
    if now>end:return "超过当日截止时间"
    for meal in n.meals:
        if meal=="晚餐" and last and n.airport_dinner:continue
        if not any(r["label"]==meal for r in rows):return "时间窗无法安排"+meal
    visits=[r for r in rows if r["kind"]=="游览"]
    if not short_required and end>=1020 and start<=600 and end-start>=450 and not n.relaxed and n.limit>1:
        afternoon=sum(max(0,min(1080,r["end"])-max(780,r["start"])) for r in visits)
        if len(points)<2 or afternoon<75 or visits[-1]["end"]<885:return "下午游览不足"
    return dict(date=date,places=points,stops=chain,legs=legs,timeline=rows)

def idle(day):
    return sum(r["end"]-r["start"] for r in day["timeline"]
               if r["kind"]=="休息" and r["label"]!="中途休息")

def nearby_options(n,policy,days,poi,i):
    """只试插入一站，已有游览顺序和酒店、车站端点都保留。"""
    day=days[i]
    before=pace(day)
    used={p["name"] for d in days for p in d["places"]}|set(policy["exclude"])
    stops=day["stops"]
    candidates=[]
    for name,p in poi.items():
        if p["hub"] or name in used or any(k in name or name in k for k in used):continue
        if re.search("旗舰店|售票处|停车场|码头|游船|三潭印月|鼓浪屿|离岛|入口|出口",name):continue
        tags=p.get("tags","")
        if not ("hotspot" in tags or "viral" in tags or p.get("evidence")):continue
        distance=min(e.distance_km(p,q) for q in day["places"])
        if distance<=3:candidates.append((distance,name))
    best={}
    for dist,name in sorted(candidates)[:16]:
        p=poi[name]
        for j in range(int(stops[0]["hub"]),len(stops)+1-int(stops[-1]["hub"])):
            chain=stops[:j]+[p]+stops[j:]
            legs=[route(n,a["name"],b["name"]) for a,b in zip(chain,chain[1:])]
            if None in legs:continue
            draft=schedule(n,i,[q for q in chain if not q["hub"]],chain,legs,window(n,i,policy),False)
            if isinstance(draft,str):continue
            stats=pace(draft)
            cost=stats["travel"]-before["travel"]
            saved=idle(day)-idle(draft)
            if cost>25 or saved<40 or stats["continuous"]>210 or stats["visit"]+stats["travel"]>480:continue
            if any(l["seconds"]>3600 for l in legs):continue
            if policy.get("budget") and estimate(days[:i]+[draft]+days[i+1:],policy,policy["prices"])["total"]>policy["budget"]:continue
            score=min(120,saved)-2*cost+25*planning.preferred(p,n.preference)+15*bool(p.get("evidence"))-dist*5
            if name not in best or score>best[name][0]:best[name]=(score,draft)
    return [(name,best[name][1]) for name in sorted(best,key=lambda k:-best[k][0])[:3] if best[name][0]>0]

def solve(n,policy,poi,proposal,old,change,log,reroute=False,more=False,each_day=False,added=0):
    # 未要求修改的日期不进入求解器，确保原样保留。
    prev=old.get("days",[])
    fixed={i:d for i,d in enumerate(prev) if (change and i+1!=change) or d["date"] in old.get("locked_dates",[])}
    occupied={p["name"] for d in fixed.values() for p in d["places"]}
    blocked=set(policy["exclude"])
    if occupied & blocked:raise ValueError("要取消的地点在其他日期或锁定日期，请核对要调整的日期。")
    required=set(n.must)
    pins=policy["pins"].copy()
    for i,d in enumerate(prev,1):
        for p in d["places"]:
            if p["id"] in old.get("locked_ids",[]):pins[p["name"]]=i
    # 加站时原地点留在原日期，防止为提高数量而替换整天。
    if more:
        for day,d in enumerate(prev,1):
            if len(d["places"])<=policy.get("counts",{}).get(str(day),0):
                for p in d["places"]:pins[p["name"]]=day
    required.update(pins)
    if n.days*2>len([p for p in poi.values() if not p["hub"]]) and not n.relaxed and n.limit>1:
        raise ValueError("可游览的地点不足以排满每天两站，请缩短天数或选择慢游。")
    if required & blocked:raise ValueError("必去或已锁地点同时被要求取消，请先解锁或说明保留哪项。")
    for name,day in pins.items():
        if name in occupied and not any(p["name"]==name for p in fixed.get(day-1,{}).get("places",[])):
            raise ValueError(f"{name}已在其他保留日期中，请先解除冲突。")
        if day-1 in fixed and name not in [p["name"] for p in fixed[day-1]["places"]]:
            raise ValueError(f"第{day}天未开放修改，无法添加{name}。")
    rest=n.relaxed or bool(re.search("老人|长辈|亲子|儿童|带娃|轻松|慢游",n.preference))
    @lru_cache(None)
    def link(day,a,b):
        mode=policy.get("travel_modes",{}).get(str(day),{}).get(a+"→"+b)
        return route(n,a,b,mode)
    rank={}
    prices=policy.get("prices",DEFAULT_PRICES)
    ceiling=policy.get("budget")
    for order,(name,p) in enumerate(poi.items()):
        if p["hub"] or name in blocked|occupied:continue
        if name not in required and name not in pins and re.search("旗舰店|售票处|停车场",name):continue
        # 城市道路矩阵没有船班，避免将跨岛路程显示成步行或开车。
        if name not in required and (name in ("三潭印月","中山陵园风景区","鸡鸣寺遗址景区") or
                (n.city=="厦门" and name in ("日光岩","菽庄花园","鼓浪屿钢琴博物馆","皓月园","龙头路小吃街"))):continue
        if name in ("都江堰","青城山","玉林四巷","LA CADIERE Garden City","MAO Livehouse") and name not in required:continue
        tags=p.get("tags","")
        rank[name]=30*planning.preferred(p,n.preference)+p.get("evidence",{}).get("score",0)/5
        rank[name]+=20*("classic_hotspot" in tags)+max(0,20-order*.6)
        if "family_hotspot" in tags and rest:rank[name]+=12
        if "culture_hotspot" in tags and re.search("文化|历史|古迹",n.preference):rank[name]+=10
        if "nature_hotspot" in tags and re.search("风景|自然|山水",n.preference):rank[name]+=10
    groups={}
    for i in range(n.days):
        if i in fixed:continue
        limits=window(n,i,policy)
        if limits[1]<=limits[0]:raise ValueError(f"第{i+1}天没有可用时间，请核对抵离时间及返程缓冲。")
        rec=proposal[i] if i<len(proposal) else []
        before=[p["name"] for p in prev[i]["places"]] if prev else []
        if change and n.remove:
            # 换点只释放被取消的地点。同日其余地点必须保留，主动取消整个片区除外。
            keep=set(before)-blocked-set(policy.get("avoid",{}).get(str(i+1),[]))
        else:keep=set()
        avoid=set(policy.get("avoid",{}).get(str(i+1),[]))
        weights={k:v+42*(k in rec)+65*(k in before)+15*any(k in row for row in proposal) for k,v in rank.items()
                 if pins.get(k,i+1)==i+1 and k not in avoid}
        forced={k for k,v in pins.items() if v==i+1}|keep
        pool=list(dict.fromkeys([k for k in weights if k in required or k in before]+nlargest(max(13,min(19,n.days*3)),weights,key=weights.get)))
        reasons=Counter()
        options=[]
        # 对短时必去点补查相邻候选，避免为填满一天而跨城绕行。
        anchors=forced or (required & set(pool))
        if anchors and any(visit_time(poi[a],n)[1]<=75 for a in anchors):
            nearby=sorted(weights,key=lambda k:min(e.distance_km(poi[k],poi[a]) for a in anchors))
            pool=list(dict.fromkeys(pool+nearby[:6]))
        # 仅重算交通时既不换景点，也不打乱游览顺序。缺段时返回原行程。
        prior_stays={r["label"]:r["end"]-r["start"] for r in prev[i]["timeline"] if r["kind"]=="游览"} if reroute else None
        cap=policy.get("counts",{}).get(str(i+1),min(6,n.limit))
        for count in ([len(before)] if reroute else range(1,cap+1)):
            if added and count!=len(before)+added:continue
            # “每天都多去”是逐日要求，不能用某一天多排两站抵消另一天零增长。
            if each_day and count<=len(before):continue
            if len(forced)>count:continue
            if keep and count<len(before):continue
            if reroute:sequences=[tuple(before)]
            elif count<=3:sequences=permutations(pool,count)
            else:
                # 四站以上按前缀逐步扩展，保留能容纳必去点、绕路较少的部分路线。
                beam=[(0,())]
                for depth in range(count):
                    expanded=[]
                    for score0,path0 in beam:
                        for k in pool:
                            if k in path0:continue
                            path1=path0+(k,)
                            if len(forced.difference(path1))>count-depth-1:continue
                            leg=link(i+1,path0[-1],k) if path0 else None
                            if path0 and not leg:continue
                            value=weights[k]+80*(k in required)-(leg["seconds"]/60 if leg else 0)
                            expanded.append((score0+value,path1))
                    beam=nlargest(600 if depth==count-1 else 180,expanded)
                sequences=(seq for _,seq in beam)
            for seq in sequences:
                if not forced.issubset(seq):continue
                path=list(seq)
                if i==0 and n.origin:path.insert(0,n.origin)
                elif policy.get("lodging"):path.insert(0,policy["lodging"])
                if i==n.days-1 and n.destination:path.append(n.destination)
                elif policy.get("lodging"):path.append(policy["lodging"])
                legs=[link(i+1,a,b) for a,b in zip(path,path[1:])]
                if None in legs:
                    reasons["所选交通无数据"]+=1
                    continue
                points=[poi[k] for k in seq]
                day=schedule(n,i,points,[poi[k] for k in path],legs,limits,rest,prior_stays,policy.get("visit_minutes"))
                if isinstance(day,str):
                    reasons[day]+=1
                    continue
                duration,peak=e.commute(day)
                visits=[r for r in day["timeline"] if r["kind"]=="游览"]
                # 完整日优先上午和下午均有内容。对敏感人群压低连轴游览和高通勤方案。
                score=sum(weights[k] for k in seq)-duration/60-peak/120
                score-=idle(day)*.4
                score-=max(0,pace(day)["continuous"]-(165 if rest else 210))*1.5
                score-=12*sum(l["mode"]=="driving" for l in legs)
                score-=25*sum(l.get("estimated",False) for l in legs)
                # 跨区后又回到首站附近属于折返，避免让模型推荐顺序压过邻近性。
                if more:score+=120*count
                if count>=3:
                    detour=sum(e.distance_km(a,b) for a,b in zip(points,points[1:]))-e.distance_km(points[0],points[-1])
                    score-=5*detour
                score+=10*len({visit_kind(p) for p in points})+sum(8 for a,b in zip(seq,rec) if a==b)
                score-=max(0,visits[-1]["end"]-1050)*0.6+max(0,990-visits[-1]["end"])*0.35
                if rest:
                    active=sum(r["end"]-r["start"] for r in visits)+duration/60
                    score-=120*max(0,count-2)+max(0,active-360)
                if n.flight and i==n.days-1:
                    # 静态时长无法预报堵车，优先选择比硬截止时间再早半小时的方案。
                    score-=max(0,day["timeline"][-1]["end"]+30-limits[1])*2
                options.append((score,frozenset(seq),day))
        log.append(dict(name="排程复核",stage=f"第{i+1}天",hits=len(options),reason=str(dict(reasons))))
        if not options:
            if added:raise ValueError(f"第{i+1}天暂未找到能保留原景点并增加{added}个景点的安排。请减少新增数量或放宽时间，原行程已保留。")
            if each_day:raise ValueError(f"第{i+1}天无法在保留原景点的同时继续加站，原行程已保留。请放宽时间或单独调整其他天。")
            detail="、".join(k for k,_ in reasons.most_common(3)) or "指定地点数量冲突"
            raise ValueError(f"第{i+1}天没有通过校验的组合（{detail}）。请检查必去点、时间、交通方式或餐次。")
        # 按地点集合去重，同组只保留最佳顺序。
        unique={}
        for opt in sorted(options,key=lambda x:-x[0]):unique.setdefault(opt[1],opt)
        groups[i]=[(*opt,estimate([opt[2]],policy,prices)["total"] if ceiling else 0) for opt in unique.values()]
    # 住宿固定，逐日累加可变费用。超支时优先降低差额，不能以牺牲必去点换低价。
    base=prices["room"]*policy["rooms"]*(n.days-1)+sum(estimate([d],policy,prices)["total"] for d in fixed.values())
    beam=combine_days(groups,required,occupied,fixed,base,ceiling)
    for score,used,days,cost in beam:
        if required<=used:
            return [days[i] for i in range(n.days)]
    raise ValueError("无法同时保留必去点、指定日期和不重复游览。请减少必去点或放宽时间，原行程未更改。")

def combine_days(groups,required,occupied,fixed,base,ceiling):
    """网页与 Trip+ 共用跨日束搜索。优先保留必去点，再比较超支和路线得分。"""
    beam=[(0,frozenset(occupied),fixed,base)]
    def priority(item):
        score,used,days,cost=item
        over=max(0,cost-ceiling) if ceiling else 0
        return len(used&required),-over,score
    for i,choices in sorted(groups.items(),key=lambda row:len(row[1])):
        nexts={}
        for total,used,days,cost in beam:
            for value,chosen,day,amount in choices:
                if used & chosen:continue
                keys=used|chosen
                item=(total+value,keys,{**days,i:day},cost+amount)
                if keys not in nexts or (priority(item)>priority(nexts[keys]) if ceiling else value+total>nexts[keys][0]):
                    nexts[keys]=item
        beam=nlargest(80,nexts.values(),key=priority)
    return beam
