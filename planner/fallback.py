"""模型暂时不可用时，仅处理能从原文确定的常见约束。"""
from datetime import date,timedelta
import re
import engine as e
from .sources import CITIES,attraction

def number(s):
    return int(s) if s.isdigit() else "零一二三四五六七八九十".index(s.replace("两","二"))

def parse(text,old,form,extra):
    body=form["extra"] if form else text
    count=r"(\d+|[一二两三四五六七八九十])"
    if old:
        city=old["needs"]["city"]
        n=e.Needs(city=city)
    else:
        city=form["city"] if form else next((c for c in CITIES if c in text),"")
        days=re.search(count+"(?:天|日)",body)
        n=e.Needs(city=city,days=form["days"] if form else (number(days[1]) if days else 0),
                  preference=form["preference"]+" "+body if form else text)
        if not city:raise ValueError("未识别到支持的目的地，请确认城市名称。")
        if not n.days:raise ValueError("请填写目的地和游玩天数。")
        match=re.search(r"(\d{4})[-年/](\d{1,2})[-月/](\d{1,2})",body)
        if match:n.start=date(*map(int,match.groups()))
        elif not form:
            for i,word in enumerate(("今天","明天","后天")):
                if word in body:n.start=date.today()+timedelta(days=i)
            if not n.start and re.search(r"周[一二三四五六日天]|星期|\d+月|假期",body):
                raise ValueError("请在出发日期中选择具体日期。")
        e.explicit_times(body,n)
        n.relaxed=bool(re.search("慢游|留白|慢节奏|自由活动",body))
        n.airport_dinner="接受机场晚餐" in body
        for key,pattern in [("walk","步行(?:时间)?(?:最多|不超过|上限)"+count+"分钟"),
                            ("limit","每天(?:最多|不超过)"+count),
                            ("minimum","每个景点至少(?:游玩|停留)?"+count+"小时")]:
            match=re.search(pattern,body)
            if match:setattr(n,key,number(match[1])*(60 if key=="minimum" else 1))
        for key,pattern in [("budget",r"预算(?:不超过|为)?(\d+)"),("rooms",count+"间房"),("people",count+"个?人")]:
            match=re.search(pattern,body)
            if match:extra[key]=number(match[1])
        if "成人" in body:extra["people"]=sum(number(x) for x in re.findall(count+r"名?(?:\d+岁)?(?:成人|儿童)",body))
        for name in CITIES[city]["hubs"]:
            if name not in body:continue
            chunk=next(piece for piece in re.split("[，。；,]",body) if name in piece)
            if re.search("起飞|返程|出发回|离开|乘机|送机",chunk):n.destination=name
            elif re.search("抵达|到达|到|出发|下车",chunk):n.origin=name
    # 对景点按最长词优先匹配，避开同一个名称中的短词。
    current={p["name"] for d in old.get("days",[]) for p in d["places"]} if old else set()
    for part in re.split("[，,。；]",body):
        d=re.search("第"+count+"天",part)
        remove=re.search("取消|去掉|不去|删除|移除",part)
        if re.search("必去|必须|一定要去|指定|改去|换成|替换为",part):
            tail=re.split("必去|必须(?:游览|去|打卡)?|一定要去|指定|改去|换成|替换为",part)[-1]
            for word in re.split("[、和及与]",tail):
                word=word.strip(" ：:").removeprefix("去")
                if word in ("其他景点","其它景点","另一个景点"):continue
                key=attraction(city,word)
                n.must.append(key)
                if d:extra.setdefault("pins",[]).append(dict(day=number(d[1]),name=key))
        if remove:
            key=next((k for k in sorted(current,key=len,reverse=True) if k in part),"")
            if old and key:n.remove=key
            else:extra.setdefault("exclude",[]).append(part[remove.end():])
    if re.search("机场|火车站|高铁站|到.{1,7}站",body) and not (n.origin or n.destination or old):
        raise ValueError("请写明抵达或离开的车站、机场全称及时间。")
    return n
