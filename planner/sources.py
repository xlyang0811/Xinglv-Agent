"""产品模式的数据源。网络只读公开游记，坐标和交通不请求在线地图。"""
import csv,asyncio,gzip,heapq,html,json,math,re,zlib
from datetime import date
from functools import lru_cache
import httpx
from . import ROOT,agents
import engine as e

# 保留原道路数据键，兼容已有行程；产品端按单次打车处理。
MODES={**e.MODES,"driving":"打车"}
LABELS={**e.LABELS,**MODES}
DATA=ROOT/"data"

def read_index(name):
    for base in ("atlas","backup"):
        try:
            data=(DATA/base/name).read_bytes()
            if name.endswith(".gz"):data=gzip.decompress(data)
            return json.loads(data)
        except (OSError,ValueError,EOFError,zlib.error):continue
    raise ValueError("当前目的地暂时无法加载，请稍后再试。")

CITIES=read_index("cities.json")
NAMES=json.loads((ROOT/"names.json").read_text(encoding="utf8"))
ALIASES={"大熊猫培养基地":"熊猫基地","熊猫培养基地":"熊猫基地","大熊猫繁育基地":"熊猫基地","大熊猫培育基地":"熊猫基地","成都大熊猫繁育研究基地":"熊猫基地","大熊猫繁育研究基地":"熊猫基地","大熊猫基地":"熊猫基地",
 "金沙遗址":"金沙遗址博物馆","金沙博物馆":"金沙遗址博物馆","成都杜甫草堂博物馆":"杜甫草堂","成都武侯祠博物馆":"武侯祠",
 "锦里古街":"锦里","都江堰景区":"都江堰","青城山景区":"青城山","四川省博物馆":"四川博物院",
 "成都天府国际机场":"天府机场","天府国际机场":"天府机场","成都天府机场":"天府机场","成都双流国际机场":"双流机场",
 "岳庙":"岳王庙","河坊街":"清河坊","西溪国家湿地公园":"西溪湿地","西湖风景名胜区":"西湖","西湖景区":"西湖",
 "杭州西湖风景名胜区":"西湖","杭州西湖风景名胜区-岳王庙":"岳王庙","雷峰塔景区":"雷峰塔","断桥":"断桥残雪",
 "重庆中国三峡博物馆":"三峡博物馆","李子坝轻轨站":"李子坝","洪崖洞民俗风貌区":"洪崖洞","磁器口":"磁器口古镇",
 "朝天门":"朝天门广场","重庆朝天门广场":"朝天门广场","观音桥步行街":"观音桥","解放碑步行街":"解放碑",
 "重庆十八梯传统风貌区":"十八梯","山城巷传统风貌区":"山城巷","重庆江北国际机场":"江北机场","杭州萧山国际机场":"萧山机场"}

ALIASES.update({"故宫":"故宫博物院","北京故宫":"故宫博物院","故宫博物馆":"故宫博物院","北京天坛公园":"天坛","天坛公园":"天坛","国博":"中国国家博物馆",
    "北京环球影城":"北京环球度假区","八达岭":"八达岭长城","迪士尼":"上海迪士尼度假区","上海迪士尼乐园":"上海迪士尼度假区","东方明珠":"东方明珠塔",
    "上海东方明珠广播电视塔":"东方明珠塔","上海虹桥火车站":"上海虹桥站","虹桥火车站":"上海虹桥站","虹桥站":"上海虹桥站",
    "西安钟楼景区":"西安钟楼","中山陵":"中山陵景区","夫子庙":"夫子庙秦淮风光带","橘子洲头":"橘子洲","岳麓山":"岳麓山风景名胜区",
    "象鼻山":"象鼻山景区","重庆磁器口":"磁器口古镇","洪崖洞民俗风貌区":"洪崖洞","宽窄巷子景区":"宽窄巷子","杭州东火车站":"杭州东站"})

def resolve(city,word):
    data=CITIES[city]
    word=word.strip()
    names={**data["places"],**data["hubs"]}
    if word in names:return word
    for key,en in names.items():
        if word in (city+key,city+"市"+key) or word.casefold()==en.casefold():return key
    if word in ALIASES and ALIASES[word] in names:return ALIASES[word]
    word=word.replace("国际机场","机场").replace("火车站","站")
    for value in (word,word.removeprefix(city).removeprefix("市")):
        if value in names:return value
        for aliases in (ALIASES,data["aliases"]):
            if aliases.get(value) in names:return aliases[value]
        if len(value)<2:continue
        for suffix in ("景区","风景区","公园","博物馆"):
            if value+suffix in names:return value+suffix
    return word

@lru_cache(maxsize=40)
def attraction_types(city):
    # 用城市和原始英文名称关联类别，避免中文译名歧义。缺原表时仍可使用压缩索引。
    cfg=CITIES[city]
    table=DATA/"database"/"en"/cfg["folder"]/"attractions/attractions.csv"
    if not table.exists():return {}
    with table.open(encoding="utf-8-sig") as f:
        types={r["attraction_name"]:r["attraction_type"] for r in csv.DictReader(f)}
    return {name:types.get(en,"") for name,en in cfg["places"].items()}

def _compact(city,name):
    name=re.sub(r"[\W_]+","",name).casefold()
    return name.removeprefix(city+"市").removeprefix(city)

@lru_cache(maxsize=40)
def _spellings(city):
    # 同一候选可能有多个别名。保留所有目标，避免按字典顺序选择重名地点。
    data=CITIES[city]
    places=data["places"]
    names={key:key for key in places}
    for mapping in (data["aliases"],ALIASES):
        for word,key in mapping.items():
            if key in places:names.setdefault(word,key)
    return [(_compact(city,w),key) for w,key in names.items()]

def attraction(city,word):
    """仅对用户的景点要求纠错，不改写车站、酒店、攻略或交通记录。"""
    places=CITIES[city]["places"]
    if word in places:return word
    key=resolve(city,word)
    if key in places:return key
    if "玉林路" in key and city=="成都":raise ValueError("玉林路沿线有多个地点，是否改去玉林四巷？")
    q=_compact(city,word)
    if not q or any(q.startswith(c) for c in CITIES if c!=city):
        raise ValueError(f"{city}未找到「{word}」，请核对城市和景点名称。")

    from difflib import SequenceMatcher
    from pypinyin import lazy_pinyin
    scores={}
    for name,target in _spellings(city):
        if not name:continue
        score=0
        if q==name or (len(name)>=2 and q in (name+"景区",name+"风景区",name+"风景名胜区")):
            score=100
        elif len(q)>=2 and q in name:
            score=65
        elif min(len(q),len(name))>=3 and abs(len(q)-len(name))<=2:
            # 单个同音字，或长名称内部漏一个字。首尾方向、分馆等差异只提示。
            diff=[(a,b) for a,b in zip(q,name) if a!=b]
            if len(q)==len(name) and len(diff)==1 and lazy_pinyin(diff[0][0])==lazy_pinyin(diff[0][1]):
                score=95
            elif len(name)==len(q)+1 and len(q)>=5 and q[:2]==name[:2] and q[-1]==name[-1] and any(name[:i]+name[i+1:]==q for i in range(2,len(name)-1)):
                score=90
            else:
                ratio=SequenceMatcher(None,q,name).ratio()
                if ratio>=0.65:score=80*ratio
        if score:scores[target]=max(scores.get(target,0),score)
    ranked=sorted(scores,key=lambda k:(-scores[k],len(k)))
    if ranked:
        best=scores[ranked[0]]
        if best>=90 and (len(ranked)==1 or scores[ranked[1]]<90):return ranked[0]
        if len(ranked)==1:raise ValueError(f"请确认「{word}」是否指「{ranked[0]}」，可用完整名称重新提交。")
        raise ValueError(f"请确认「{word}」指的是哪个景点，可选名称有"+"、".join(ranked[:3])+"。")
    raise ValueError(f"{city}未找到「{word}」，请核对景点全称，或改选其他地点。")

@lru_cache(maxsize=3)
def catalog(city):
    cfg=CITIES[city]
    data=read_index(cfg["folder"]+".gz")
    points={}
    for name,fields in data["points"].items():
        coord,*meta=fields
        start,end,closed,minimum,maximum,ticket,tags,address=meta or [""]*8
        hours=f"{start}-{end}" if start and end and start<end else ""
        # 北京两馆的官网注明周一例行闭馆。节假日特例未确认时按常规日保守排程。
        # https://www.dpm.org.cn/subject_booking/index.html   https://www.chnmuseum.cn/cg/
        if city=="北京" and name in ("故宫博物院","中国国家博物馆"):
            hours+="；每周一闭馆"
        lat,lon=coord.split(",")
        points[name]=dict(name=name,query=name,city=city,id=f"{city}/{name}",address=address,location=lon+","+lat,
            opentime2=hours,closed=closed,minstay=round(float(minimum or 0)*60),maxstay=round(float(maximum or 0)*60),
            price=float(ticket) if ticket else None,hub=name in cfg["hubs"],coord=coord,tags=tags)
    names=list(points)
    matrix={(names[a],names[b]):(m,t,c) for a,b,m,t,c in data["edges"]}
    # 在道路矩阵完成编号后追加酒店，酒店只作交通端点。
    folder=cfg["folder"]
    aliases={en:zh for zh,en in NAMES.get(city,{}).get("hotels",{}).items()}
    for file in (DATA/"hotel_cn").glob(folder+"[0-9]*.json"):
        aliases.update(json.loads(file.read_text(encoding="utf8")))
    table=DATA/"database"/"en"/folder/"hotels/hotels.csv"
    if not table.exists():return points,matrix,data["lines"]
    with table.open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            en=row["name"]
            name=aliases.get(en,en)
            if name in points:name=en
            if name in points:continue
            points[name]=dict(name=name,city=city,id=city+"/hotel/"+en,hub=True,hotel=en,
                price=round(float(row["price"])) if row["price"].replace(".","",1).isdigit() else 0,
                address=row["address"],location=row["longitude"]+","+row["latitude"])
    return points,matrix,data["lines"]

def localize_saved_hotel(trip):
    """兼容已经选过英文酒店的行程。同步名称，不改变坐标、停留时间或费用。"""
    policy=trip["constraints"]
    old=policy.get("lodging")
    city=trip["needs"]["city"]
    # 浏览历史列表时无需为已本地化的行程加载整座城市的交通矩阵。
    if not old or old not in NAMES.get(city,{}).get("hotels",{}).values():return
    points=catalog(city)[0]
    if old in points:return
    new=next((k for k,v in points.items() if v.get("hotel")==old),None)
    if not new:return
    policy["lodging"]=new
    for day in trip["days"]:
        for stop in day["stops"]:
            if stop.get("hotel")==old:stop["name"]=new
        for leg in day["legs"]:
            for key in ("source","target"):
                if leg[key]==old:leg[key]=new
        for row in day["timeline"]:
            if "→" in row["label"]:row["label"]=row["label"].replace(old,new)
    for day,modes in policy.get("travel_modes",{}).items():
        policy["travel_modes"][day]={k.replace(old,new):v for k,v in modes.items()}

def match_hotel(city,word):
    def clean(value):
        return re.sub(r"[\W_]|酒店|分店|店","",value.casefold()).replace(city,"")
    key=clean(word)
    hits=[]
    exact=[]
    for name,p in catalog(city)[0].items():
        if not p.get("hotel"):continue
        for label in (name,p["hotel"]):
            if word.casefold()==label.casefold():return name
            if key and key in clean(label):
                (exact if key==clean(label) else hits).append(name)
                break
    hits=exact or hits
    if len(hits)==1:return hits[0]
    if hits:raise ValueError("请写明酒店分店，例如"+"、".join(hits[:3]))
    raise ValueError(f"{city}未能匹配该酒店，请核对全名或留空。")

@lru_cache(maxsize=3)
def subway(city):
    # 按线路顺序建图。同名站换线预留 6 分钟。站间耗时只用于行程估算。
    _,_,lines=catalog(city)
    graph,stations={},{}
    for line in lines:
        prev=None
        for s in line["stations"]:
            node=(s["name"],line["name"])
            if not s.get("longitude") or not s.get("latitude"):continue
            point=dict(location=f"{s['longitude']},{s['latitude']}")
            graph.setdefault(node,[])
            for other in stations:
                if node!=other and node[0]==other[0] and e.distance_km(point,stations[other])<0.7:
                    graph[node].append((other,6,0))
                    graph[other].append((node,6,0))
            if prev and prev!=node:
                meters=round(1000*e.distance_km(point,stations[prev]))
                mins=max(2,math.ceil(meters/600+0.5))
                graph[node].append((prev,mins,meters))
                graph[prev].append((node,mins,meters))
            stations[node]=point
            prev=node
    return graph,stations

@lru_cache(maxsize=500)
def nearest(city,name):
    # 只为进入本次候选集的地点计算进出站步行，避免每次扫描全城景点。
    point=catalog(city)[0][name]
    return sorted((math.ceil(d/70),node,d) for node,s in subway(city)[1].items()
                  if (d:=round(e.distance_km(point,s)*1300))<=1400)[:4]

@lru_cache(maxsize=120)
def rail_from(city,name,cap):
    graph,_=subway(city)
    queue=[(t+5,node,meters,[node],t) for t,node,meters in nearest(city,name) if t<=cap]
    heapq.heapify(queue)
    best={}
    while queue:
        t,node,meters,path,walk=heapq.heappop(queue)
        if node in best:continue
        best[node]=(t,meters,path,walk)
        for dest,mins,m in graph[node]:
            if dest not in best:heapq.heappush(queue,(t+mins,dest,meters+m,path+[dest],walk))
    return best

def rail(city,a,b,cap):
    best=rail_from(city,a,cap)
    routes=[]
    for t,node,m in nearest(city,b):
        if node not in best or t>cap:continue
        mins,meters,path,walk=best[node]
        if path[0][0]==node[0]:continue
        segments=[path[0][0],path[0][1]]
        for x,y in zip(path,path[1:]):
            if x[1]!=y[1]:segments.extend([x[0],y[1]])
        segments.append(node[0])
        parts=[dict(label="步行",seconds=walk*60),dict(label=" → ".join(segments),seconds=(mins-walk)*60),
               dict(label="步行",seconds=t*60)]
        routes.append(dict(mode="metro",meters=meters+m,seconds=(mins+t)*60,parts=parts,basis="Trip+ 地铁站序估算，含进站候车 5 分钟，非实时班次"))
    return min(routes,key=lambda l:l["seconds"],default=None)

def route(n,a,b,preferred=None):
    city=n.city
    pair=a,b
    points,matrix,_=catalog(city)
    cap=n.walk if n.walk is not None else 20
    choices=[]
    if pair in matrix:
        m,t,c=matrix[pair]
        if "walking" in n.modes and c==0 and t<=cap:
            choices.append(dict(mode="walking",seconds=t*60,meters=m,basis="Trip+ 零费用短途段，按步行估算"))
        if "driving" in n.modes and c>0:
            choices.append(dict(mode="driving",seconds=(t+5)*60,meters=m,basis="道路时长估算，另含约 5 分钟候车"))
    if "metro" in n.modes and (option:=rail(city,a,b,cap)):choices.append(option)
    # 仅在确有两端坐标且无对应道路记录时，用保守的市内距离估算补足打车。
    # 不伪造公交、地铁或穿越水面的步行线路。
    if "driving" in n.modes and (pair not in matrix or matrix[pair][2]==0):
        distance=e.distance_km(points[a],points[b])
        if 0<distance<=90 and not re.search("鼓浪屿|三潭印月|湖心岛|离岛",a+b):
            meters=math.ceil(distance*1450)
            choices.append(dict(mode="driving",meters=meters,seconds=(math.ceil(meters/380)+10)*60,basis="按两地坐标估算，含候车与接驳余量",estimated=True))
    if not choices:return None
    # 公共交通多花不超过 10 分钟时优先节省车费。展示其他方式的最短可用耗时。
    # 缺道路记录时的坐标估算只作为手选备选；自动排程仍优先使用已有路段。
    available=[x for x in choices if x["mode"]==preferred] if preferred else [x for x in choices if not x.get("estimated")] or choices
    if not available:return None
    chosen=min(available,key=lambda x:x["seconds"]+600*(x["mode"]=="driving"))
    alternatives={}
    for item in sorted(choices,key=lambda x:x["seconds"]):
        if item["mode"]!=chosen["mode"]:alternatives.setdefault(item["mode"],item["seconds"])
    return dict(chosen,alternatives=alternatives,source=a,target=b,origin=points[a]["location"],destination=points[b]["location"])

async def guides(city,query,note,log):
    # 从携程公开城市游记目录搜索，不发送用户原话、个人信息或登录凭据。
    slug=CITIES[city]["slug"]
    base="https://you.ctrip.com/travels/"
    names=CITIES[city]["places"]
    async def read(url):
        try:
            r=await client.get(url)
            r.raise_for_status()
            return r.content.decode("utf8","ignore")
        except httpx.HTTPError:return ""
    hits={}
    if slug:
        async with httpx.AsyncClient(timeout=3) as client:
            page=await read(base+slug+".html")
            ids=list(dict.fromkeys(re.findall(r'href="https?://you\.ctrip\.com/travels/('+slug+r'/\d+\.html)"',page,re.I)))
            links=[base+i for i in ids[:4]]
            pages=await asyncio.gather(*[read(url) for url in links])
            for url,raw in zip(links,pages):
                title=re.search(r"<title>(.*?)</title>",raw)
                if not title:continue
                text=re.sub(r"<(script|style)\b[^>]*>.*?</\1>","",raw,flags=re.S|re.I)
                lines=[html.unescape(x).strip() for x in re.sub("<[^>]+>","\n",text).splitlines() if x.strip()]
                for i,line in enumerate(lines,1):
                    if len(line)<16:continue
                    for name in names:
                        pos=line.find(name)
                        if pos>=0 and name not in hits:
                            hits[name]=dict(name=name,source=url,updated=str(date.today())+" 检索",title=title[1][:65],
                                            excerpt=line[max(0,pos-20):pos+45],line=i,reason="公开游记提及",score=70)
    log.append(dict(name="公开游记检索",query=city+"旅行攻略",hits=len(hits),places=list(hits)))
    for r in (agents.search(city,note,query) if slug else []):
        name=resolve(city,r["name"])
        if name in names and (r["personal"] or name not in hits):
            hits[name]=dict(r,name=name,reason="导入攻略" if r["personal"] else "本地游记索引",score=100 if r["personal"] else 50)
    # 已核对的个人笔记可以包含尚未进入游记索引的地点。
    for i,line in enumerate(note.splitlines(),1):
        for name in names:
            pos=line.find(name)
            if pos>=0 and not hits.get(name,{}).get("personal"):
                hits[name]=dict(name=name,source="用户攻略",updated="本次",title="导入的文字或截图",personal=True,
                                excerpt=line[max(0,pos-20):pos+45],line=i,reason="导入攻略",score=100)
    return list(hits.values())[:32]
