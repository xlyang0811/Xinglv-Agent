"""按城市校验数据，生成行程索引。"""
import csv,json,gzip,re,statistics,math
import argparse,hashlib,os,shutil
if "[::1]" in os.environ.get("NO_PROXY",""):
    os.environ["NO_PROXY"]=os.environ["NO_PROXY"].replace("[::1]","::1")
import httpx
from pathlib import Path
BASE=Path(__file__).resolve().parent
ROOT=BASE/"data"
SOURCE="https://huggingface.co/datasets/Junle-cs/trip-plus-database/resolve/274878509b8f3a7eab7ef97c781e55247effa3b9/database/en/"

DB=ROOT/"database"
OUT=ROOT/"atlas"
CN=ROOT/"cn"

AIRPORTS=dict(zip("Phoenix Diwopu Bao'an Taiping Gonggar Jinwan Longdongbao Taoxian Huanghua Caojiabao Lukou Hongqiao Daxing Wuxu Jiangbei Gaoqi Changbei Jinjiang Tianhe Tianfu Shuangliu Xianyang Baita Lishe Zhengding Changle Xujiaoping Binhai Xiaoshan Longjia Xinqiao Wusu Zhoushuizi Changshui Yaoqiang".split(),
    "凤凰 地窝堡 宝安 太平 贡嘎 金湾 龙洞堡 桃仙 黄花 曹家堡 禄口 虹桥 大兴 吴圩 江北 高崎 昌北 晋江 天河 天府 双流 咸阳 白塔 栎社 正定 长乐 许家坪 滨海 萧山 龙嘉 新桥 武宿 周水子 长水 遥墙".split(),strict=True))
SPECIAL={
 "北京":{"Terminal 3":"首都机场","Chaoyang Station":"北京朝阳站","Fengtai Railway Station":"北京丰台站"},
 "上海":{"Pudong Terminals 1 & 2":"浦东机场","Hongqiao Railway Station":"上海虹桥站","Hongqiao Airport Terminal 2":"虹桥机场"},
 "广州":{"Airport North (Terminal 2)":"白云机场","Guangzhou Baiyun Station":"广州白云站"},
 "武汉":{"Hankou Railway Station":"汉口站","Wuchang Railway Station":"武昌站"},
 "香港":{"Hong Kong International Airport":"香港国际机场","Airport":"香港国际机场"},
 "深圳":{"Shenzhen Pingshan Railway Station":"深圳坪山站"},
 "苏州":{"Suzhou Industrial Park Railway Station":"苏州园区站"},
 "成都":{"North Railway Station":"成都站"}}
# 常见名称优先用既有的人工映射。每个中文名称只能指向同城的一个原始地点。
NAMES={"Tiananmen Tower":"天安门城楼","Bird's Nest (National Stadium)":"国家体育场","The Palace Museum":"故宫博物院",
       "Oriental Pearl Tower":"东方明珠塔","Shanghai Disney Resort":"上海迪士尼度假区","Orange Isle Scenic Area":"橘子洲",
       "The Bund":"外滩","West Lake Scenic Area":"西湖","Nanjing Road Pedestrian Street":"南京路步行街"}
def read(f):return json.loads(f.read_text(encoding="utf-8-sig"))
def rows(f):
    with f.open(encoding="utf-8-sig",newline="") as src:yield from csv.DictReader(src)
def coord(r):return "%.6f,%.6f"%(float(r["latitude"]),float(r["longitude"]))
def station(city,en,s):
    if s in SPECIAL.get(city,{}):return SPECIAL[city][s]
    if s.startswith(en):
        tail=s[len(en):]
        m=re.fullmatch(r"( North| South| East| West)?(?: Railway Station| Station)?",tail)
        if m and tail:return city+{None:""," North":"北"," South":"南"," East":"东"," West":"西"}[m[1]]+"站"
    for k,v in AIRPORTS.items():
        if s in (k+" International Airport",en+" "+k+" International Airport",k+" Airport",en+" "+k+" Airport"):
            return v+"机场"

def build(folder,city,old):
    db=DB/"en"/folder
    info={r["attraction_name"]:r for r in rows(db/"attractions/attractions.csv")}
    en=next(iter(info.values()))["city"]
    lfile=db/"subway/subway.json"
    lines=read(lfile)["lines"] if lfile.exists() else []
    translated={}
    for part in sorted(CN.glob(folder+"[0-9]*.json")):translated.update(read(part))
    fixes={v:k for k,v in old.get("places",{}).items()}
    points,places,hubs,aliases={},{},{},{}
    lat,lon=(statistics.median(float(r[field]) for r in info.values()) for field in ("latitude","longitude"))
    used=set()
    for name,r in sorted(info.items(),key=lambda x:(x[0] not in fixes,"classic_hotspot" not in x[1]["popularity_tags"])):
        zh=fixes.get(name) or NAMES.get(name) or translated.get(name) or name
        key=coord(r)
        if not zh or zh in points or key in used or "无法确定" in zh or "未知景点" in zh:continue
        a,b=map(float,key.split(","))
        if abs(a-lat)>2.2 or abs(b-lon)>2.5:continue
        used.add(key)
        places[zh]=name
        if translated.get(name) and zh!=translated[name]:aliases[translated[name]]=zh
        points[zh]=[key,r["opening_time"],r["closing_time"],r["closing_dates"],r["min_visit_hours"],r["max_visit_hours"],r["ticket_price"],r["popularity_tags"],r["address"]]
    sources=[db]
    def add_hub(r):
        name=r["poi_name"]
        zh=station(city,en,name)
        if not zh or zh in points or not r.get("latitude") or not r.get("longitude"):return
        key=coord(r)
        a,b=map(float,key.split(","))
        if key in used or abs(a-lat)>1.1 or abs(b-lon)>1.3:return
        hubs[zh]=name
        used.add(key)
        points[zh]=[key]
    for src in sources:
        for r in rows(src/"locations/locations_coords.csv"):
            if r["poi_type"] not in ("attraction","hotel","restaurant"):add_hub(r)
    for line in lines:
        for r in line["stations"]:add_hub(dict(r,poi_name=r["name"]))
    # 仅保留当前城市中两个端点都可定位的有向交通段。
    index={point[0]:i for i,point in enumerate(points.values())}
    edges={}
    with (db/"transportation/distance_matrix.csv").open(encoding="utf-8-sig",newline="") as stream:
        matrix=csv.reader(stream)
        next(matrix)
        for origin,destination,meters,duration,cost in matrix:
            if origin in index and destination in index and origin!=destination and float(duration)>0:
                edges.setdefault((index[origin],index[destination]),[round(float(meters)),math.ceil(float(duration)),float(cost)])
    payload=dict(points=points,edges=[[a,b,*data] for (a,b),data in edges.items()],lines=lines)
    tmp=OUT/(folder+".part")
    tmp.write_bytes(gzip.compress(json.dumps(payload,ensure_ascii=False,separators=(",",":")).encode(),compresslevel=2))
    tmp.replace(OUT/(folder+".gz"))
    print(city,len(places),len(hubs),len(lines),len(edges),flush=True)
    return dict(folder=folder,places=places,hubs=hubs,aliases=aliases,slug=old.get("slug"),edges=len(edges),lines=len(lines))


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def prepare(folder,files,source):
    for filename,expected in files.items():
        path=DB/"en"/folder/filename
        if path.is_file() and digest(path)==expected:continue
        path.parent.mkdir(parents=True,exist_ok=True)
        partial=path.with_suffix(".part")
        if source:
            shutil.copyfile(source/folder/filename,partial)
        else:
            print("下载",folder,filename,flush=True)
            with httpx.stream("GET",SOURCE+folder+"/"+filename,follow_redirects=True,timeout=120) as response:
                response.raise_for_status()
                with partial.open("wb") as stream:
                    for chunk in response.iter_bytes():stream.write(chunk)
        if digest(partial)!=expected:raise ValueError(f"{filename} 内容不匹配，请检查数据源。")
        partial.replace(path)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    manifest=read(BASE/"cities.json")
    parser.add_argument("cities",nargs="+",choices=list(manifest))
    parser.add_argument("--source",type=Path,help="已有合法数据的 database/en 目录")
    args=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    data=read(OUT/"cities.json") if (OUT/"cities.json").exists() else {}
    names=read(BASE/"names.json")
    for city in args.cities:
        config=manifest[city]
        prepare(config["folder"],config["files"],args.source)
        data[city]=build(config["folder"],city,names.get(city,{}))
        tmp=OUT/"cities.part"
        tmp.write_text(json.dumps(data,ensure_ascii=False),encoding="utf8")
        tmp.replace(OUT/"cities.json")
