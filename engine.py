"""需求理解、时间窗与行程校验。"""
import planning
import asyncio,json,math,re,time
import os,httpx
from dotenv import load_dotenv
from datetime import date,timedelta
from pathlib import Path
from copy import deepcopy
from pydantic import BaseModel,Field

load_dotenv(Path(__file__).with_name(".env"),encoding="utf-8-sig")
if "[::1]" in os.environ.get("NO_PROXY",""):
    os.environ["NO_PROXY"]=os.environ["NO_PROXY"].replace("[::1]","::1")
MODES={"walking":"步行","driving":"打车","bus":"公交","metro":"地铁"}
LABELS={**MODES,"mixed":"公交 + 地铁"}

def distance_km(a,b):
    x,y=map(float,a["location"].split(","))
    u,v=map(float,b["location"].split(","))
    return 111*math.hypot((x-u)*math.cos(math.radians((y+v)/2)),y-v)


class Needs(BaseModel):
    modes: list[str] = list(MODES)
    hotel: str = "酒店"
    cuisine: str = "当地美食"
    city: str = ""
    start: date | None = None
    days: int = Field(default=0, ge=0, le=14)
    begin: str = "09:00"
    end: str = "20:00"
    origin: str = ""
    destination: str = ""
    flight: bool = False
    must: list[str] = []
    minimum: int = Field(default=0, ge=0)
    walk: int | None = Field(default=None, ge=0)
    limit: int = Field(default=3, ge=1, le=8)
    meals: list[str] = []
    change_day: int = 0
    remove: str = ""
    preference: str = ""
    relaxed: bool = False
    preview: bool = False
    airport_dinner: bool = False

class Evidence(BaseModel,extra="forbid",str_strip_whitespace=True):
    score: int = Field(ge=0,le=100,strict=True)
    source: str = Field(min_length=1)
    reason: str = Field(min_length=1)

def lock_issue(old,days):
    """锁日期保留完整安排，锁地点要求原日仍包含该地点 ID。"""
    if not old: return ""
    for before,after in zip(old["days"],days):
        if before["date"] in old.get("locked_dates",[]) and before!=after:
            return f"{before['date']} 已锁定，请先解除日期锁定。"
        ids={p["id"] for p in after["places"]}
        for point in before["places"]:
            if point["id"] in old.get("locked_ids",[]) and point["id"] not in ids:
                return f"{point['name']} 已锁定在 {before['date']}，请先解锁。"
    return ""

def review(trip):
    """只读审查资料。保留原始行程供核对，不用模型补写未知信息。"""
    n=Needs.model_validate(trip["needs"])
    days=trip["days"]
    risks=[]
    for i,d in enumerate(days):
        def risk(kind,point):
            risks.append(dict(date=d["date"],kind=kind,place=point))
        for point in d["places"]:
            if not opening_window(point,n.start+timedelta(days=i)):
                risk("营业时段未核实",point["name"])
            if "-" in point["name"]:
                parent=point["name"].split("-")[0]
                if any(p["name"]==parent for p in d["places"]):
                    risk("与上级景区可能重复计时",point["name"])
            if re.search("三潭印月|湖心岛|离岛",point["name"]):
                risk("需核实乘船接驳及班次，未计入行程",point["name"])
        if not trip.get("product") and any(l["mode"]=="driving" for l in d["legs"]):
            risk("停车与入口接驳未核实","自驾")
    windows=trip.get("constraints",{}).get("windows",{}) if trip.get("product") else {}
    return dict(issues=audit(n,days,windows=windows),risks=risks,
                commute_seconds=sum(commute(d)[0] for d in days),
                evidence=[dict(id=p["id"],**p["evidence"]) for d in days for p in d["places"] if p.get("evidence")])

def minutes(s):
    h,m=map(int,s.split(":"))
    if not (0<=h<24 and 0<=m<60): raise ValueError("时间无效")
    return 60*h+m

def clock(m):
    return f"{m//60:02}:{m%60:02}"

def normalize(s):
    # 馆区名称是消歧依据，全角半角括号等价；普通括号说明仍忽略。
    s=re.sub(r"[（(]([^()（）]+馆区)[)）]",r"\1",s)
    return re.sub(r'[（(].*?[)）]|[· ]','',s)

def match(a,b):
    # 高德常在具体景点前插入“景区-”，保留后面的子景点名。
    return bool(normalize(a)) and normalize(a) in normalize(b).replace("景区-","")

def attraction_match(key,name):
    # 景区全称可带前缀。寺院别称可多一个“禅”字，碑刻等附属物不能代替主体。
    target=normalize(name).split("-")[-1]
    if key.endswith("寺") and target.endswith("禅寺"):
        target=target[:-2]+"寺"
    ancillary=("碑","碑刻","碑廊","雕像","塑像","纪念品店","服务点","售票处","管委会","管理处","派出所","文创馆","体验馆","工程项目部","管理委员会")
    if target.endswith(ancillary) and not key.endswith(ancillary):
        return False
    if key.endswith("寺") and not target.endswith("寺"): return False
    if key.endswith("湖") and not re.search(re.escape(key)+r"(?:风景名胜区|风景区|景区|公园|旅游区)?$",target): return False
    return match(key,name) or match(key,target)

def precheck(n):
    missing=[label for label,v in [('目的城市',n.city),('出发日期',n.start),('游玩天数',n.days)] if not v]
    if missing: return "请补充"+"、".join(missing)+"，也可以告诉我预算和偏好。"
    if n.start<date.today(): return "出行日期已过，请提供新的日期。"
    available=minutes(n.end)-minutes(n.begin)+(n.days-1)*660-(120 if n.flight else 0)
    required=len(n.must)*n.minimum
    if required>available:
        return f"时间冲突：至少需要 {required} 分钟，可用 {available} 分钟，未计交通已少 {required-available} 分钟。请增加一天或减少必去点。"
    if len(n.must)>n.days*n.limit: return "必去点超过每日上限，请增加天数或减少必去点。"
    return ""

class ModelError(RuntimeError):
    pass

async def ask(role,prompt,log):
    key=os.getenv("CHAT_ECNU_API_KEY","").strip()
    if not key: raise ModelError("请在项目 .env 中配置 CHAT_ECNU_API_KEY")
    t=time.monotonic()
    async with httpx.AsyncClient(timeout=90) as client:
        # 仅对尚未建立连接的错误重试，避免重复提交已到达模型的请求。
        for attempt in range(2):
            try:
                r=await client.post(os.getenv("MODEL_URL","https://chat.ecnu.edu.cn/open/api/v1/chat/completions"),
                    headers={"Authorization":"Bearer "+key},
                    json={"model":os.getenv("MODEL_NAME","ecnu-plus"),"messages":[
                        {"role":"system","content":"你是旅行规划系统中的"+role+"模块。只返回一个合法 JSON 对象，严格使用指定字段，不要附带解释、Markdown 或推理。"},
                        {"role":"user","content":prompt}],"temperature":0})
                break
            except (httpx.ConnectError,httpx.ConnectTimeout) as exc:
                log.append(dict(name=role,model=os.getenv("MODEL_NAME","ecnu-plus"),error=type(exc).__name__,seconds=time.monotonic()-t))
                if attempt: raise ModelError("暂时无法连接 ECNU，请稍后重试。") from exc
                await asyncio.sleep(1)
    entry=dict(name=role,model=os.getenv("MODEL_NAME","ecnu-plus"),seconds=time.monotonic()-t,status=r.status_code)
    log.append(entry)
    if r.status_code in (401,403):
        raise ModelError("ECNU 鉴权失败，请在项目 .env 更新 CHAT_ECNU_API_KEY 后重试。")
    if r.status_code!=200: raise ModelError(f"ECNU 请求失败（HTTP {r.status_code}）")
    body=r.json()
    content=body["choices"][0]["message"]["content"]
    entry.update(usage=body.get("usage"))
    if not isinstance(content,str) or "{" not in content:
        raise ValueError(f"{role}未返回结构化数据")
    raw=content[content.index("{"):]
    try:
        obj,_=json.JSONDecoder().raw_decode(raw)
    except json.JSONDecodeError as err:
        # 仅修复 days 外层数组在对象结尾缺一个 ]，不猜测缺失的地点或其他字段。
        if role!="景点规划" or raw[err.pos:err.pos+1]!="}" or not raw[:err.pos].rstrip().endswith("]"):
            raise
        obj,_=json.JSONDecoder().raw_decode(raw[:err.pos]+"]"+raw[err.pos:])
        if set(obj)!={"days"}: raise
        entry["repair"]="补全日期数组结束括号"
    if not isinstance(obj,dict): raise ValueError("模型需输出 JSON 对象")
    return obj


def explicit_times(text,n):
    """原文有明确抵离时刻时，优先于模型的默认值。"""
    pattern=r"(上午|下午|晚上|早上|中午)?\s*(\d{1,2})(?:点|:|：)(半|\d{1,2})?"
    for m in re.finditer(pattern,text):
        period,h,part=m.groups()
        h=int(h)
        if period in ("下午","晚上","中午") and h<12: h+=12
        if period=="上午" and h==12: h=0
        value=f"{h:02}:{30 if part=='半' else int(part or 0):02}"
        minutes(value)
        tail=re.split("[，。；,]",text[m.end():])[0][:20]
        if re.search("起飞|航班|结束|返程|离开",tail):
            n.end=value
            if "起飞" in tail: n.flight=True
        elif re.match(r"分?\s*(到|抵达|出发|开始)",tail):
            n.begin=value
    for meal in ("午餐","晚餐"):
        if meal in text and meal not in n.meals and re.search("每天安排|每天包含|必须安排",text):
            n.meals.append(meal)

async def understand(text,old,log,dispatch=None,*,product=None):
    prior=old["needs"] if old else {}
    fields=Needs().model_dump_json()
    if dispatch is not None:
        fields+='。你是主规划师，同时决定是否调用子任务，另加 research 和 inspect 两个布尔字段以及 decision 简短业务理由。新行程有偏好或需要推荐时研究，指定替换而不需选点时跳过。多日、复杂约束或局部变动时审查。'

    if product is not None:
        fields+='。另加 constraints 对象，只提取用户本轮明确要求的字段：windows 按天时间限制列表，每项 {"day":2,"begin":"10:00","end":"19:00"}，没说的键省略，10点前不安排交通或景点就是begin=10:00。pins 按天必去列表，每项 {"day":2,"name":"地名"}，exclude 禁去地点字符串列表，people人数，rooms房间数，budget总预算元。修改时仅调整一天需填change_day。除首日、末日外的时间不能改全程begin和end。'
    obj=await ask("需求分析",f"""今天{date.today()}。仅输出JSON，按此模板默认值填充：{fields}
city不含市，start为YYYY-MM-DD，没有日期必须null，用户补充确认地名时用新地名替换旧词，days按首尾都算。begin和end分别是首日出发及末日截止的24小时HH:MM，航班用起飞时刻且flight=true。origin和destination仅填明确的抵达站与离开站。must仅含用户明确要求的具体必去地名，兴趣类别一律写入preference，默认must为空，minimum每景点最低分钟，walk连续步行上限分钟，limit每日景点上限，meals只填明确要求的午餐、晚餐。偏好写preference。修改时change_day为第几天，remove要取消的原词。保留既有需求，不能补造日期。
既有需求{prior}。用户输入：{text}""",log)
    # 同一组偏好偶尔会被模型返回为字符串数组，保留原词，不额外调用模型。
    pref=obj.get("preference")
    if isinstance(pref,list) and all(isinstance(v,str) for v in pref):
        obj["preference"]="、".join(pref)
    if dispatch is not None:
        dispatch.update(research=obj.get("research") is True,inspect=obj.get("inspect") is True,
                        reason=str(obj.get("decision") or "")[:120])
    if product is not None and isinstance(obj.get("constraints"),dict):
        product.update(obj["constraints"])
    n=Needs.model_validate(obj)
    meals={"lunch":"午餐","dinner":"晚餐","午饭":"午餐","晚饭":"晚餐"}
    n.meals=list(dict.fromkeys(meals.get(value.strip().lower(),value.strip()) for value in n.meals))
    n.preview=False
    # 机场自行用餐必须由用户明确确认，不接受模型自行放宽要求。
    n.airport_dinner=bool(re.search(r"(?:^|[，。；、\s：])(?:接受|同意|可以|改为|选择)(?:在)?机场(?:自行)?(?:用餐|吃晚餐|晚餐)(?:[，。；、\s]|$)",text))
    # 不允许模型自行补造出行日期或天数。
    if not old:
        explicit_times(text,n)
        n.must=[word for word in n.must if word not in {"历史文化","自然风光","自然风景","美食","当地美食","美食探店","休闲度假","艺术展览","购物逛街","亲子乐园"}]
        n.relaxed=bool(re.search("慢游|慢节奏|留白|只去|只逛|自由活动|不安排景点|全天只|只安排",text))
        if not re.search(r"\d{1,2}[-月/]\d{1,2}|今天|明天|后天|周[一二三四五六日天]|星期",text):
            n.start=None
        if not re.search(r"[一二三四五六七八九十两0-9]+\s*天|[一二三四五六七八九十两0-9]+日游|至|到.*月|一日|当天",text):
            n.days=0
        if "明天" in text and not re.search(r"\d{1,2}[-月/]\d{1,2}",text):
            n.start=date.today()+timedelta(days=1)
        # 对没有日期的多晚行程先展示预览，明确待定或未解析出的日期仍需追问。
        if (not n.start and n.city and n.days>1 and re.search(r"[一二三四五六七八九十两0-9]+晚|先预览|先给草案",text)
                and not re.search(r"日期|待定|周|星期|假期|节|月|号|[0-9][./-]|明天|今天|后天",text)):
            n.start=date.today()+timedelta(days=1)
            n.preview=True
    return n

def day_window(n,i):
    start=minutes(n.begin) if i==0 else 540
    end=minutes(n.end)-(120 if n.flight else 0) if i==n.days-1 else 1200
    return start,end

def weekly_closure(point,when):
    # 只处理明确的固定闭馆日；不把季节营业时间当作全年规则。
    weekday="一二三四五六日"[when.weekday()]
    hours=point.get("opentime2") or ""
    if re.search(rf"(?:^|[;；])\s*(?:全年\s*)?周{weekday}\s*(?:全天)?(?:闭馆|闭园|不开放|休馆)",hours):
        return f"{point['name']}在{when}（周{weekday}）有固定闭馆提示，特殊开放日需另行确认"
    # 高德会在每一条闭馆信息前标明适用日期范围。
    hours=re.sub(r"(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)",lambda m:f"{int(m[1]):02}/{int(m[2]):02}",hours)
    md=when.strftime("%m/%d")
    for start,end in re.findall(rf"(\d{{2}}/\d{{2}})-(\d{{2}}/\d{{2}})\s*周{weekday}\s*全天不开放",hours):
        active=start<=md<=end if start<=end else md>=start or md<=end
        if active:
            return f"{point['name']}在{when}（周{weekday}）有季节性闭馆提示，特殊开放日需另行确认"
    if re.search(rf"(?:每周|每星期){weekday}\s*(?:全天)?(?:闭馆|闭园|不开放|休馆)",hours):
        return f"{point['name']}在{when}（周{weekday}）有固定闭馆提示，特殊开放日需另行确认"
    return ""

def opening_window(point,when):
    """只认明确的连续营业时段，保留跨年冬季和最晚入场限制。"""
    md=when.strftime("%m/%d")
    week="一二三四五六日"
    for rule in (point.get("opentime2") or "").split("；"):
        rule=rule.strip().removeprefix("全年").strip()
        rule=re.sub(r"(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)",lambda m:f"{int(m[1]):02}/{int(m[2]):02}",rule)
        season=re.match(r"(\d\d[/-]\d\d)[至–-](\d\d[/-]\d\d)\s+",rule)
        if season:
            start,end=(v.replace("-","/") for v in season.groups())
            active=start<=md<=end if start<=end else md>=start or md<=end
            if not active: continue
            rule=rule[season.end():]
        found=re.fullmatch(r"([周一二三四五六日,， 至–-]*)(\d\d:\d\d)[–-](\d\d:\d\d)(?:开放)?(?: 最晚进入(\d\d:\d\d))?",rule)
        if not found: continue
        weekdays,begin,close,last=found.groups()
        if weekdays and not any(week.index(a)<=when.weekday()<=week.index(b or a)
                for a,b in re.findall(r"周([一二三四五六日])(?:[至–-]周([一二三四五六日]))?",weekdays)):
            continue
        if close=="24:00" or close<=begin: continue
        return minutes(begin),minutes(close),minutes(last or close)
    return None

def matches_required(word,place):
    return any(attraction_match(word,x) for x in (place["query"],place["name"],place["name"].replace("繁育研究","").replace("国际","")))

def removal_match(word,point):
    # 修改时严格区分同名地标、景区本体和子景点，不能用子串决定删除。
    def key(name):
        name=normalize(name).removeprefix(point.get("city","").rstrip("市"))
        return re.sub(r"(风景名胜区|风景区|景区|步行街|古街)$","",name).replace("繁育研究","")
    return any(key(word)==key(name) for name in (point["query"],point["name"],point["name"].split("-")[-1]))

def audit(n,days,*,windows=None):
    issues=[]
    if len(days)!=n.days: issues.append("天数不符")
    places=[p for day in days for p in day["places"]]
    if len({p["id"] for p in places})!=len(places): issues.append("重复景点")
    for word in n.must:
        if not any(matches_required(word,p) for p in places): issues.append("遗漏必去点 "+word)
    for i,d in enumerate(days):
        visits=[r for r in d["timeline"] if r["kind"]=="游览"]
        if [r["label"] for r in visits]!=[p["name"] for p in d["places"]]:
            issues.append("游览记录与景点不符")
        for point,visit in zip(d["places"],visits):
            hours=opening_window(point,n.start+timedelta(days=i))
            if hours and (visit["start"]<hours[0] or visit["start"]>hours[2] or visit["end"]>hours[1]):
                issues.append(point["name"]+"超出营业时间")
        for point in d["places"]:
            if point["city"].rstrip("市")!=n.city.rstrip("市"): issues.append("地点城市不符")
            closed=weekly_closure(point,n.start+timedelta(days=i))
            if closed: issues.append(closed)
        if not 1<=len(d["places"])<=n.limit: issues.append(f"第{i+1}天景点数量不符")
        if d["date"]!=str(n.start+timedelta(days=i)): issues.append("行程日期不连续")
        if len(d["legs"])!=len(d["stops"])-1: issues.append("交通段缺失")
        last=minutes(n.begin) if i==0 else 540
        if windows and i and (begin:=windows.get(str(i+1),{}).get("begin")):last=minutes(begin)
        for row in d["timeline"]:
            if row["start"]<last or row["end"]<row["start"]: issues.append("时间重叠或倒置")
            if row["kind"]=="游览" and row["end"]-row["start"]<n.minimum: issues.append("游览过短")
            last=row["end"]
        if last>(minutes(n.end)-(120 if n.flight else 0) if i==n.days-1 else 1200):
            issues.append(f"第{i+1}天超出可用时间，请减少景点或延长时间")
        for a,b,leg in zip(d["stops"],d["stops"][1:],d["legs"]):
            if (leg["origin"],leg["destination"])!=(a["location"],b["location"]):
                issues.append("交通起终点不符")
            required={"bus","metro"} if leg["mode"]=="mixed" else {leg["mode"]}
            if not required.issubset(n.modes): issues.append("交通方式不符")
            if n.walk is not None and any(p["label"]=="步行" and p["seconds"]>n.walk*60 for p in leg.get("parts",[])):
                issues.append("换乘步行超限")
            if n.walk is not None and leg["mode"]=="walking" and leg["seconds"]>n.walk*60:
                issues.append("步行超限")
        for meal in n.meals:
            if n.airport_dinner and n.flight and i==n.days-1 and meal=="晚餐": continue
            if not any(r["label"]==meal for r in d["timeline"]): issues.append(f"第{i+1}天缺少{meal}")
    return issues


def commute(day):
    durations=[leg["seconds"] for leg in day["legs"]]
    return sum(durations),max(durations,default=0)
