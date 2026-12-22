import { useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import L from "leaflet";
import coord from "coordtransform";
import "leaflet/dist/leaflet.css";
import {
  ArrowUp,
  ArrowRight,
  Plus,
  Compass,
  CalendarDays,
  MapPin,
  ArrowLeftRight,
  SlidersHorizontal,
  Footprints,
  Car,
  Bus,
  TrainFront,
  Map as MapIcon,
  Clock3,
  Undo2,
  Download,
  LockKeyhole,
  LockKeyholeOpen,
  Check,
  X,
  BookOpen,
  Hotel,
  Sparkles,
  ChevronRight,
  Utensils,
  Coffee,
  Wallet,
  Upload,
  LoaderCircle,
  Mountain,
  Landmark,
  Building2,
  Store,
  Trees,
  Route,
  Layers,
  Maximize2,
  Minimize2,
  FileText,
} from "lucide-react";
import "./style.css";

const root = document.getElementById("root")!;
const labels = {
  walking: "步行",
  driving: "打车",
  bus: "公交",
  metro: "地铁",
  mixed: "公交 + 地铁",
};
const rates = {
  room: 350,
  meal: 50,
  ticket: 50,
  fare: 5,
  km: 2.5,
  minimum_fare: 10,
};
const fee = {
  room: "每晚住宿",
  meal: "每人每餐",
  ticket: "未知票价预留",
  fare: "公共交通每段",
  km: "打车每公里",
  minimum_fare: "打车每单最低",
};
const modesAll = Object.keys(labels).slice(0, 4);
const colors = ["#008876", "#e67639", "#5967c2", "#b5457c", "#6b8731"];
const pdf = (v: number) =>
  v < 60
    ? v + " 分钟"
    : Math.floor(v / 60) + " 小时" + (v % 60 ? " " + (v % 60) + " 分" : "");
const time = (v: number) =>
  [Math.floor(v / 60), v % 60].map((x) => String(x).padStart(2, "0")).join(":");
const sum = (arr: number[]) => arr.reduce((a, b) => a + b, 0);
const toggle = (arr: any[], k: any) =>
  arr.includes(k) ? arr.filter((x) => x !== k) : arr.concat(k);
const pics: Record<string, string[]> = {};
const pic = (city, name) => pics[city + "/" + name];
const highlights = {
  "上海/田子坊": "沿泰康路一带的小巷慢逛，看石库门里弄与创意小店。",
  "上海/武康大楼": "从淮海中路与武康路交会处欣赏船头造型的历史建筑。",
  "上海/外滩": "沿黄浦江西岸漫步，看历史建筑群和对岸的陆家嘴天际线。",
  "上海/豫园": "穿过亭台与回廊，留意假山、池水与窗框组成的景致。",
  "上海/南京路步行街": "从老字号商店到街头橱窗，沿路感受上海的商业街景。",
  "上海/东方明珠塔": "从陆家嘴近距离欣赏塔身，登塔观景请另留排队时间。",
  "成都/熊猫基地": "建议优先看大熊猫活动区，留出园内步行与接驳时间。",
  "成都/武侯祠": "漫步红墙竹影之间，了解三国历史与蜀汉人物。",
  "成都/人民公园": "逛逛园内茶馆，体验成都人的慢生活。",
  "杭州/西湖": "沿湖岸慢行，选一段堤岸欣赏湖光与远山。",
};
const descriptions = {
  地标: "适合短暂停留，拍照欣赏沿途风景",
  街区: "沿街漫步，留些时间探索小店与当地风味",
  人文: "放慢脚步，看看建筑细节与街巷历史",
  自然: "适合散步观景，预留途中休息时间",
  展馆: "优先看感兴趣的展区，出发前确认预约",
  大型园区: "建议提前确认入口和园内游览顺序",
  其他: "抵达前确认开放时间与入口",
};
function Photo({ city, name, kind, source = false }: any) {
  const [failed, set] = useState("");
  const item = pic(city, name);
  const Icon =
    {
      地标: Building2,
      街区: Store,
      展馆: Landmark,
      人文: Landmark,
      自然: Trees,
    }[kind] || Mountain;
  if (!item || failed === item[0])
    return (
      <div className="illustration">
        <Icon size={38} strokeWidth={1.35} />
      </div>
    );
  const image = (
    <img
      alt={name}
      src={item[0]}
      onError={() => set(item[0])}
      referrerPolicy="no-referrer"
    />
  );
  return source ? (
    <a
      className="photo"
      href={item[1]}
      target="_blank"
      rel="noreferrer"
      onClick={(e) => e.stopPropagation()}
    >
      {image}
      <small>携程 ↗</small>
    </a>
  ) : (
    image
  );
}
async function api(url: string, body?: any) {
  const r = await fetch(
    "/api/" + url,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : {},
  );
  const v = await r.json();
  if (!r.ok) throw Error(v.detail || "操作未完成");
  return v;
}
function RouteMap({ days, day, focus, onPick }: any) {
  const el = useRef<HTMLDivElement>(null),
    map = useRef<L.Map>(null),
    markers = useRef({});
  const [wide, setWide] = useState(false),
    [tiles, setTiles] = useState(false);
  useEffect(() => {
    const m = (map.current = L.map(el.current, {
      zoomControl: false,
      attributionControl: true,
    }));
    m.attributionControl.setPrefix(false);
    L.control.zoom({ position: "bottomright" }).addTo(m);
    const tile = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution:
        '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    });
    tile.on("tileload", () => setTiles(true)).addTo(m);
    const watch = new ResizeObserver(() => m.invalidateSize());
    watch.observe(el.current);
    return () => {
      watch.disconnect();
      m.remove();
    };
  }, []);
  useEffect(() => {
    const m = map.current,
      group = L.layerGroup().addTo(m),
      bounds = L.latLngBounds([]);
    markers.current = {};
    days.forEach((d, i) => {
      if (day !== -1 && i !== day) return;
      // 多个城市景点与 BD-09 对齐，转为底图坐标。原始地点与交通计算保持不变。
      const path = d.stops.map((p) => {
        const [x, y] = p.location.split(",").map(Number);
        const [lon, lat] = coord.bd09togcj02(x, y);
        return coord.gcj02towgs84(lon, lat).reverse();
      });
      const color = colors[i];
      L.polyline(path, { color: "white", weight: 7, opacity: 0.88 }).addTo(
        group,
      );
      L.polyline(path, {
        color,
        weight: 4,
        dashArray: "7 6",
        opacity: 1,
      }).addTo(group);
      let j = 0;
      d.stops.forEach((p, k) => {
        const id = i + "-" + p.id;
        bounds.extend(path[k]);
        if (markers.current[id]) return;
        const icon = L.divIcon({
          html:
            '<b style="background:' +
            (p.hub ? "#153e39" : color) +
            '">' +
            (p.hub ? (p.hotel ? "宿" : "站") : ++j) +
            "</b>",
          className: "pin",
          iconSize: [32, 32],
          iconAnchor: [16, 16],
        });
        const mk = L.marker(path[k], { icon, title: p.name }).addTo(group);
        const label = document.createElement("span");
        label.textContent = p.name;
        mk.bindTooltip(label, {
          permanent: day >= 0,
          direction: k % 2 ? "top" : "bottom",
          offset: [0, k % 2 ? -17 : 16],
        });
        if (!p.hub)
          mk.on("click", () => {
            setWide(false);
            onPick(id);
          });
        markers.current[id] = mk;
      });
    });
    if (bounds.isValid())
      m.fitBounds(bounds, { padding: [70, 85], maxZoom: 15, animate: false });
    return () => {
      group.remove();
    };
  }, [day, days, wide]);
  useEffect(() => {
    const marker = markers.current[focus];
    if (marker) {
      marker.setZIndexOffset(999);
      map.current.setView(
        marker.getLatLng(),
        Math.max(14, map.current.getZoom()),
      );
      marker.openTooltip();
      return () => {
        marker.setZIndexOffset(0);
        if (day < 0) marker.closeTooltip();
      };
    }
  }, [focus]);
  return (
    <aside className={"geo " + (wide ? "wide" : "")}>
      <div ref={el} className="mapcanvas" />
      <div className="legend">
        {day < 0
          ? days.map((d, i) => (
              <span key={i} style={{ color: colors[i] }}>
                ● D{i + 1}{" "}
              </span>
            ))
          : "第 " + (day + 1) + " 天"}
        　{tiles ? "虚线为游览顺序" : "地点连线示意"}
      </div>
      <button
        className="expand"
        aria-label="切换大地图"
        onClick={() => setWide(!wide)}
      >
        {wide ? <Minimize2 /> : <Maximize2 />}
      </button>
    </aside>
  );
}
function Changes({ before, days, expenses }: any) {
  if (!before.changed.length && before.cost === expenses.total) return null;
  const delta = (x: number) => (x > 0 ? "+" : "") + Math.round(x);
  return (
    <details className="change" open>
      <summary>已更新行程 · 查看变化</summary>
      {days.map((d, i) => {
        const now = d.places.map((p) => p.name),
          was = before.names[i];
        const plus = now.filter((k) => !was.includes(k)),
          minus = was.filter((k) => !now.includes(k));
        return (
          <p key={i}>
            第 {i + 1} 天
            {!before.changed.includes(i + 1) ? (
              "保持不变"
            ) : (
              <>
                {minus.length > 0 && <s>{minus.join("、")}</s>}{" "}
                {plus.length > 0 && <b>新增 {plus.join("、")}</b>}
                {!minus.length && !plus.length && "时间或路线已更新"}
              </>
            )}
          </p>
        );
      })}
      <small>
        交通 {delta(sum(days.map((d) => d.pace.travel)) - before.minutes)}{" "}
        分钟　·　预算变化 {delta(expenses.total - before.cost)} 元
      </small>
    </details>
  );
}
function HotelOptions({
  id,
  locked,
  choose,
}: {
  id: string;
  locked: boolean;
  choose: (name: string, early: boolean) => void;
}) {
  const [options, setOptions] = useState<
    { name: string; price: number; minutes: number[]; early: boolean }[] | null
  >(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    const c = new AbortController();
    fetch("/api/trips/" + id + "/hotels", { signal: c.signal })
      .then((r) => {
        if (!r.ok) throw Error();
        return r.json();
      })
      .then(setOptions)
      .catch(() => {
        if (!c.signal.aborted) setFailed(true);
      });
    return () => c.abort();
  }, [id]);
  if (failed) return <p>暂时无法获取酒店，请稍后重试。</p>;
  if (!options) return <p>正在比较每天首站和末站的交通时间…</p>;
  if (!options.length)
    return (
      <p>
        当前时间安排和交通偏好下，暂无其他可安排往返的酒店。可以增加出行方式或留出更多往返时间。
      </p>
    );
  return (
    <>
      <p>
        按全程酒店通勤时间排序，保留原有景点和游览时长。车站、机场优先作为抵离点。
      </p>
      {options[0]?.early && (
        <p>按原时间无法安排酒店往返。以下方案需将首日出发时间从 09:00 提前至 08:00。</p>
      )}
      {options.map((h) => (
        <section className="stayOption" key={h.name}>
          <h3>{h.name}</h3>
          <strong>酒店通勤共约 {pdf(sum(h.minutes))}</strong>
          <p>
            {h.minutes
              .map((m, i) => "第 " + (i + 1) + " 天 " + m + " 分钟")
              .join("　")}
          </p>
          <div className="between">
            <span>
              {h.price ? "约 ¥" + h.price + " / 间夜" : "沿用住宿预算"}
            </span>
            <button disabled={locked} onClick={() => choose(h.name, h.early)}>
              {h.early ? "同意提前并选这家" : "选这家"} <ArrowRight />
            </button>
          </div>
        </section>
      ))}
      <small>
        {locked
          ? "请先解除日期锁定，再选择酒店。"
          : "选择后更新每日往返及住宿预算。"}
        房价仅供参考，房态及实际价格以预订时为准。
      </small>
    </>
  );
}
function App() {
  const [history, setHistory] = useState<any[]>([]),
    [data, setData] = useState<any>(null),
    [q, Q] = useState(""),
    [hotel, H] = useState(""),
    [note, N] = useState(""),
    [modal, M] = useState(""),
    [error, E] = useState(""),
    [busy, B] = useState<string[]>([]),
    [day, D] = useState(-1),
    [focus, F] = useState(""),
    [modes, T] = useState(modesAll),
    [prices, P] = useState(rates),
    [replace, R] = useState<any>({}),
    [adjust, setAdjust] = useState<any>({}),
    [ocr, O] = useState(false),
    [pref, V] = useState<string[]>([]),
    [all, A] = useState(false);
  const ctrl = useRef<AbortController>(null);
  const [draft, writeDraft] = useState(""),
    [people, setPeople] = useState(""),
    [budget, setBudget] = useState("");
  const t = data?.trip,
    days = t?.days,
    n = t?.needs,
    ex = t?.expenses;
  const refresh = () =>
    api("trips")
      .then(setHistory)
      .catch((e) => E(e.message));
  useEffect(() => {
    refresh();
  }, []);
  function show(v: any) {
    setData(v);
    Q("");
    H("");
    N("");
    setPeople("");
    setBudget("");
    M("");
    V([]);
    E("");
    D(-1);
    F("");
    A(false);
    T(v?.trip.needs.modes || modesAll);
    P({ ...rates, ...v?.trip.constraints.prices });
    window.scrollTo(0, 0);
  }
  async function edit(body: any) {
    try {
      const v = await api("edit", { id: data.id, ...body });
      if (body.undo) show(v);
      else setData(v);
      refresh();
    } catch (e) {
      E(e.message);
    }
  }
  async function submit(extra: any = {}) {
    if (!extra.tool && !extra.text && !q.trim())
      return E("请告诉我想去哪里、玩几天");
    if (!modes.length) return E("请至少选择一种出行方式");
    E("");
    M("");
    B(["正在准备行程"]);
    const c = (ctrl.current = new AbortController());
    try {
      const res = await fetch("/api/plan", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: c.signal,
        body: JSON.stringify({
          id: data?.id,
          text: [
            q.trim(),
            !t && pref.length ? "偏好" + pref.join("、") : "",
            !t && people ? people + "人同行" : "",
            !t && budget ? "总预算" + budget + "元" : "",
          ]
            .filter(Boolean)
            .join("，"),
          hotel: hotel.trim(),
          note,
          modes,
          prices,
          ...extra,
        }),
      });
      if (!res.ok) throw Error("暂时无法连接规划服务");
      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      while (true) {
        const r = await reader.read();
        if (r.done) break;
        buffer += r.value;
        const parts = buffer.split("\n\n");
        buffer = parts.pop();
        for (const chunk of parts) {
          const msg = JSON.parse(chunk.slice(6));
          if (msg.step) B((a) => [...a, msg.step]);
          if (msg.error) throw Error(msg.error);
          if (msg.data) {
            const anchor = extra.tool === "adjust_day" ? window.scrollY : null;
            show(msg.data);
            if (anchor !== null) {
              D(day);
              Q(q);
              requestAnimationFrame(() => window.scrollTo(0, anchor));
            }
            refresh();
            return;
          }
        }
      }
      throw Error("连接中断，请检查我的旅行");
    } catch (e) {
      if (!c.signal.aborted) E((!t ? "行程生成失败 · " : "") + e.message);
    } finally {
      B([]);
    }
  }
  function pick(id: string) {
    F(id);
    document
      .getElementById(id)
      ?.scrollIntoView({ behavior: "smooth", block: "center" });
  }
  function download(json = false) {
    const md = [
      "# " + n.city + " · " + n.days + " 日游",
      "预计费用 ¥" + Math.round(ex.total) + "，交通时间为估算",
      ...days.flatMap((d, i) => [
        "## 第 " + (i + 1) + " 天 · " + d.date,
        ...d.timeline.map(
          (r) =>
            "- " +
            time(r.start) +
            "–" +
            time(r.end) +
            " " +
            r.kind +
            " " +
            r.label,
        ),
      ]),
    ];
    const a = document.createElement("a");
    a.href = URL.createObjectURL(
      new Blob([json ? JSON.stringify(t, null, 2) : md.join("\n\n")], {
        type: "text/plain;charset=utf-8",
      }),
    );
    a.download = n.city + "旅行计划." + (json ? "json" : "md");
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  }
  const header = (
    <header>
      <button className="brand" onClick={() => show(null)}>
        <Compass size={32} />
        行旅 <i>XINGLÜ</i>
      </button>
      <div className="flex items-center gap-5">
        <button
          onClick={() => {
            show(null);
            A(true);
          }}
        >
          <BookOpen />
          我的旅行
        </button>
        <button className="new" onClick={() => show(null)}>
          <Plus />
          新建旅行
        </button>
      </div>
    </header>
  );
  const ask = (
    <textarea
      value={q}
      rows={t ? 1 : 2}
      aria-label="旅行需求"
      onChange={(e) => Q(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
          e.preventDefault();
          submit();
        }
      }}
      placeholder={
        t
          ? "想怎么调整？试试「第二天多去几个景点」"
          : "想去哪里，玩几天？聊聊你的旅行想法…"
      }
    />
  );
  const send = (
    <button
      className="primary"
      aria-label={t ? "发送" : "开始规划"}
      onClick={() => submit()}
    >
      {!t && "开始规划"}
      {t ? <ArrowUp /> : <ArrowRight />}
    </button>
  );
  const current = day < 0 ? days : days?.slice(day, day + 1);
  const gallery = (
    <section className="history">
      <div className="between">
        <h2>{all ? "我的旅行" : "最近的旅行"}</h2>
        {!all && history.length > 3 && (
          <button
            onClick={() => {
              A(true);
              window.scrollTo(0, 0);
            }}
          >
            查看全部 <ArrowRight />
          </button>
        )}
      </div>
      {!history.length && (
        <button className="primary" onClick={() => show(null)}>
          规划第一趟旅行
        </button>
      )}
      <div className="gallery">
        {history.slice(0, all ? undefined : 3).map((h, index) => {
          const choices = h.names.filter((name) => pic(h.city, name));
          const name = choices[index % choices.length] || h.names[0];
          return (
            <button
              key={h.id}
              className="tripcard"
              onClick={() =>
                api("trips/" + h.id)
                  .then(show)
                  .catch((e) => E(e.message))
              }
            >
              <div className="cover">
                <Photo city={h.city} name={name} />
                <span>{h.days} 天</span>
              </div>
              <div className="between">
                <strong>{h.city}</strong>
                <small>{h.date} 出发</small>
              </div>
              <p>{h.names.slice(0, 3).join(" · ")}</p>
            </button>
          );
        })}
      </div>
    </section>
  );
  return (
    <>
      {header}
      {!t ? (
        <>
          {!all && (
            <section className="hero">
              <div className="lead">
                <h1>下一站，去哪里？</h1>
                <p>从一句想法出发，安排好沿途的每一站。</p>
              </div>
              <div className="composer">
                {ask}
                <div className="hotel">
                  <Hotel />
                  <input
                    placeholder="酒店名称（可选）"
                    value={hotel}
                    onChange={(e) => H(e.target.value)}
                  />
                </div>
                <div className="between tools">
                  <div className="flex gap-2">
                    <button onClick={() => M("旅行偏好")}>
                      <SlidersHorizontal />
                      偏好设置{pref.length ? " · " + pref.length : ""}
                    </button>
                    <button
                      onClick={() => {
                        writeDraft(note);
                        M("添加攻略");
                      }}
                    >
                      <BookOpen />
                      {note ? "已添加攻略" : "添加攻略"}
                    </button>
                  </div>
                  {send}
                </div>
              </div>
            </section>
          )}
          {(all || history.length > 0) && gallery}
        </>
      ) : (
        <>
          <div className="desk">
            <article>
              <div className="between title">
                <div>
                  <h1>
                    {n.city} · {n.days} 日游
                  </h1>
                  <p>
                    {n.start} 出发　·　{t.constraints.people} 人同行
                  </p>
                </div>
                <div className="flex gap-3">
                  {data.before && (
                    <button onClick={() => edit({ undo: true })}>
                      <Undo2 />
                      撤回
                    </button>
                  )}
                  <button onClick={() => M("导出行程")}>
                    <Download />
                    导出
                  </button>
                </div>
              </div>
              <div className="metrics">
                <span>
                  <MapPin /> {sum(days.map((d) => d.places.length))} 个景点
                </span>
                <span>
                  <Clock3 /> 交通 {pdf(sum(days.map((d) => d.pace.travel)))}
                </span>
                <button onClick={() => M("费用明细")}>
                  <Wallet /> 约 ¥{Math.round(ex.total).toLocaleString()}{" "}
                  <ChevronRight />
                </button>
              </div>
              {data.suggestion && (
                <section className="stayOption">
                  <h3>第 {data.suggestion.day} 天 · 行程建议</h3>
                  <strong>{data.suggestion.old} → {data.suggestion.replacement}</strong>
                  <p>{data.suggestion.reason}</p>
                  <div className="between">
                    {[false,true].map(approve =>
                      <button key={String(approve)} onClick={()=>submit({tool:"review",text:"",approve,thread:data.suggestion.thread})}>
                        {approve?"替换景点并重排":"保留原安排"}
                      </button>)}
                  </div>
                </section>
              )}
              <button className="stayEntry" onClick={() => M("住宿推荐")}>
                <Hotel />
                {t.constraints.lodging || "住宿推荐"}
                <span>
                  {t.constraints.lodging ? "更换酒店" : "按每日路线选酒店"}
                </span>
                <ChevronRight />
              </button>
              {ex.total > t.constraints.budget && (
                <button className="budget" onClick={() => M("费用明细")}>
                  预计超出预算 ¥{Math.ceil(ex.total - t.constraints.budget)}
                  ，查看明细 <ChevronRight />
                </button>
              )}
              {data.before && (
                <Changes before={data.before} days={days} expenses={ex} />
              )}
              <nav>
                {["全部", ...days.map((_, i) => "第 " + (i + 1) + " 天")].map(
                  (k, i) => (
                    <button
                      key={k}
                      className={day === i - 1 ? "on" : ""}
                      onClick={() => {
                        D(i - 1);
                        F("");
                      }}
                    >
                      {k}
                    </button>
                  ),
                )}
                <button onClick={() => M("旅行偏好")} title="出行与费用设置">
                  <SlidersHorizontal />
                </button>
              </nav>
              {current.map((d) => {
                const i = days.indexOf(d),
                  locked = t.locked_dates.includes(d.date);
                let j = -1,
                  k = -1;
                const theme = [
                  ...new Set(
                    d.kinds.map(
                      (kind) =>
                        ({
                          地标: "城市地标",
                          街区: "街巷漫游",
                          人文: "历史寻访",
                          自然: "山水风光",
                          展馆: "看展访馆",
                          大型园区: "乐园探索",
                          其他: "城市探索",
                        })[kind],
                    ),
                  ),
                ]
                  .filter((k, idx, arr) => arr.length === 1 || k !== "城市探索")
                  .slice(0, 2)
                  .join(" · ");
                return (
                  <section
                    key={d.date}
                    className="day"
                    style={{ "--accent": colors[i] } as any}
                  >
                    <div className="between">
                      <h2>
                        <b>DAY {i + 1}</b>
                        {theme}
                      </h2>
                      <button
                        title="锁定或解锁日期"
                        onClick={() =>
                          edit({ locked_dates: toggle(t.locked_dates, d.date) })
                        }
                      >
                        {locked ? <LockKeyhole /> : <LockKeyholeOpen />}
                        {locked ? "已锁定" : "锁定"}
                      </button>
                    </div>
                    <p className="sub">
                      {d.date.slice(5).replace("-", " / ")}　·　游览{" "}
                      {pdf(d.pace.visit)}　·　交通 {d.pace.travel}{" "}
                      分钟　·　最长连续活动 {pdf(d.pace.continuous)}
                    </p>
                    {d.timeline.map((r, h) => {
                      const slot = time(r.start) + " – " + time(r.end);
                      if (r.kind === "游览") {
                        const p = d.places[++j],
                          id = i + "-" + p.id,
                          kind = d.kinds[j],
                          lock = t.locked_ids.includes(p.id);
                        return (
                          <div
                            className={
                              "spot " + (focus === id ? "selected" : "")
                            }
                            key={h}
                            id={id}
                            onClick={() => pick(id)}
                          >
                            <Photo
                              city={n.city}
                              name={p.name}
                              kind={kind}
                              source
                            />
                            <div className="info">
                              <div className="between">
                                <small>
                                  {slot}　·
                                  <button
                                    className="editTime"
                                    title={
                                      locked ? "请先解锁当天" : "修改游览时间"
                                    }
                                    disabled={locked}
                                    onClick={(ev) => {
                                      ev.stopPropagation();
                                      setAdjust({
                                        day: i + 1,
                                        p,
                                        minutes: String(r.end - r.start),
                                      });
                                      M("修改游览时间");
                                    }}
                                  >
                                    <Clock3 />
                                    {r.end - r.start} 分钟 · 修改
                                  </button>
                                </small>
                                <button
                                  title="锁定或解锁景点"
                                  aria-label={"锁定" + p.name}
                                  onClick={(ev) => {
                                    ev.stopPropagation();
                                    edit({
                                      locked_ids: toggle(t.locked_ids, p.id),
                                    });
                                  }}
                                >
                                  {lock ? <LockKeyhole /> : <LockKeyholeOpen />}
                                </button>
                              </div>
                              <h3>
                                <b>{j + 1}</b>
                                {p.name}
                              </h3>
                              <p>
                                {highlights[n.city + "/" + p.name] ||
                                  p.evidence?.excerpt ||
                                  descriptions[kind]}
                              </p>
                              {n.must.includes(p.name) && (
                                <span className="must">必去</span>
                              )}
                              <div className="between">
                                <span className="tag">
                                  {kind === "其他" ? "城市探索" : kind}
                                  {p.opentime2 ? " · " + p.opentime2 : ""}
                                </span>
                                <button
                                  disabled={lock || locked}
                                  onClick={(ev) => {
                                    ev.stopPropagation();
                                    R({ p, day: i + 1, value: "" });
                                    M("替换景点");
                                  }}
                                >
                                  <ArrowLeftRight />
                                  替换
                                </button>
                              </div>
                            </div>
                          </div>
                        );
                      }
                      if (r.label.includes("→")) {
                        const l = d.legs[++k],
                          Icon =
                            {
                              walking: Footprints,
                              driving: Car,
                              metro: TrainFront,
                            }[l.mode] || Bus;
                        return (
                          <details key={h} className="leg">
                            <summary>
                              <span>{slot}</span>
                              <Icon />
                              {labels[l.mode]} · 约 {r.end - r.start} 分钟 ·{" "}
                              {(l.meters / 1000).toFixed(1)} km{" "}
                              <b className="pickMode">
                                {locked ? "已锁定" : "切换方式"}
                              </b>
                              <ChevronRight />
                            </summary>
                            <p>
                              {l.source} → {l.target}
                            </p>
                            {l.parts?.map((p, i) => (
                              <p key={i}>
                                {p.label}　{Math.ceil(p.seconds / 60)} 分钟
                              </p>
                            ))}
                            <p>
                              {l.estimated
                                ? "按地点距离估算，含接驳时间"
                                : l.basis
                                    ?.replace("自驾", "打车")
                                    .replace(
                                      "Trip+ 零费用短途段，按步行估算",
                                      "按短途步行估算",
                                    )}
                            </p>
                            <div className="modeList">
                              {[
                                l.mode,
                                ...Object.keys(l.alternatives || {}),
                              ].map((m) => (
                                <button
                                  key={m}
                                  disabled={locked || m === l.mode}
                                  className={m === l.mode ? "chosen" : ""}
                                  onClick={() =>
                                    submit({
                                      text: "",
                                      tool: "adjust_day",
                                      args: {
                                        day: i + 1,
                                        source: l.source,
                                        target: l.target,
                                        mode: m,
                                      },
                                    })
                                  }
                                >
                                  {m === l.mode && <Check />}
                                  {labels[m]} ·{" "}
                                  {Math.ceil(
                                    (m === l.mode
                                      ? l.seconds
                                      : l.alternatives[m]) / 60,
                                  )}{" "}
                                  分钟
                                </button>
                              ))}
                            </div>
                            {locked ? (
                              <p>请先解锁当天再修改</p>
                            ) : (
                              !Object.keys(l.alternatives || {}).length && (
                                <p>当前出行偏好下，仅有这一种可用路线。</p>
                              )
                            )}
                          </details>
                        );
                      }
                      return (
                        <div key={h} className="pause">
                          {r.kind === "用餐" ? (
                            <Utensils />
                          ) : r.kind === "休息" ? (
                            <Coffee />
                          ) : (
                            <MapPin />
                          )}
                          {slot}　{r.label}
                        </div>
                      );
                    })}
                  </section>
                );
              })}
              {t.cards?.length > 0 && (
                <details className="notes">
                  <summary>旅行灵感 · {t.cards.length}</summary>
                  {t.cards.map((c, i) => (
                    <p key={i}>
                      <b>{c.name}</b>　{c.excerpt}{" "}
                      {c.source?.startsWith("https://you.ctrip.com/") && (
                        <a href={c.source} target="_blank" rel="noreferrer">
                          查看游记 ↗
                        </a>
                      )}
                    </p>
                  ))}
                </details>
              )}
              <p className="sub">
                交通用时与费用为估算，出发前请确认开放时间与预约安排。
              </p>
            </article>
            <RouteMap days={days} day={day} focus={focus} onPick={pick} />
          </div>
          <div className="dock">
            <Sparkles />
            {ask}
            {send}
          </div>
        </>
      )}
      {error && (
        <div className="error">
          {error}
          <button onClick={() => E("")}>
            <X />
          </button>
        </div>
      )}
      {busy.length > 0 && (
        <div className="overlay">
          <div className="panel">
            <LoaderCircle className="spin" />
            <h2>{t ? "正在调整行程" : "正在安排你的旅行"}</h2>
            <p className="query">{q}</p>
            {busy.map((b, i) => (
              <p key={i} className="step">
                {i === busy.length - 1 ? (
                  <LoaderCircle className="spin" />
                ) : (
                  <Check />
                )}
                {b}
              </p>
            ))}
            <button onClick={() => ctrl.current?.abort()}>取消</button>
          </div>
        </div>
      )}
      {modal && (
        <div
          className="overlay"
          onMouseDown={(ev) => {
            if (ev.target === ev.currentTarget) M("");
          }}
        >
          <div className="panel">
            <div className="between">
              <h2>{modal}</h2>
              <button aria-label="关闭" onClick={() => M("")}>
                <X />
              </button>
            </div>
            {modal === "旅行偏好" && (
              <>
                {!t && (
                  <>
                    <h4>同行与预算</h4>
                    <div className="fields">
                      <label>
                        出行人数
                        <input
                          placeholder="可选"
                          type="number"
                          min="1"
                          value={people}
                          onChange={(e) => setPeople(e.target.value)}
                        />
                      </label>
                      <label>
                        总预算（元）
                        <input
                          placeholder="可选"
                          type="number"
                          min="1"
                          value={budget}
                          onChange={(e) => setBudget(e.target.value)}
                        />
                      </label>
                    </div>
                    <h4>旅行兴趣</h4>
                    <div className="chips">
                      {[
                        "美食探店",
                        "历史文化",
                        "自然风景",
                        "亲子",
                        "夜景",
                        "慢游",
                        "艺术展览",
                      ].map((k) => (
                        <button
                          key={k}
                          className={pref.includes(k) ? "active" : ""}
                          onClick={() => V(toggle(pref, k))}
                        >
                          {k}
                        </button>
                      ))}
                    </div>
                  </>
                )}
                <h4>允许的出行方式</h4>
                <div className="chips">
                  {modesAll.map((k) => (
                    <button
                      key={k}
                      className={modes.includes(k) ? "active" : ""}
                      onClick={() => {
                        if (modes.length > 1 || !modes.includes(k))
                          T(toggle(modes, k));
                      }}
                    >
                      {labels[k]}
                    </button>
                  ))}
                </div>
                <h4>费用估算（元）</h4>
                <div className="fields">
                  {Object.keys(fee).map((k) => (
                    <label key={k}>
                      {fee[k]}
                      <input
                        type="number"
                        min="0"
                        value={prices[k]}
                        onChange={(e) =>
                          P({ ...prices, [k]: Math.max(0, +e.target.value) })
                        }
                      />
                    </label>
                  ))}
                </div>
                <button
                  className="primary"
                  disabled={
                    !modes.length ||
                    (!!people && (+people < 1 || !Number.isInteger(+people))) ||
                    (!!budget && +budget < 1)
                  }
                  onClick={() =>
                    t ? submit({ tool: "reroute", args: { modes } }) : M("")
                  }
                >
                  {t ? "保留景点，重算交通与费用" : "完成"}
                </button>
              </>
            )}
            {modal === "添加攻略" && (
              <>
                <p>
                  粘贴喜欢的攻略，或上传截图识别文字。请使用有权分享的内容，移除隐私后再提交给规划模型。
                </p>
                <label className="upload">
                  <Upload />
                  {ocr ? "识别中…" : "选择攻略截图"}
                  <input
                    hidden
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    onChange={async (e) => {
                      const f = e.target.files[0];
                      if (!f) return;
                      O(true);
                      try {
                        const r = await fetch("/api/ocr", {
                            method: "POST",
                            body: f,
                          }),
                          v = await r.json();
                        if (!r.ok) throw Error(v.detail);
                        writeDraft(
                          (draft + "\n" + v.text).trim().slice(0, 4000),
                        );
                      } catch (err) {
                        E(err.message);
                      } finally {
                        O(false);
                      }
                    }}
                  />
                </label>
                <textarea
                  rows={6}
                  value={draft}
                  maxLength={4000}
                  onChange={(e) => writeDraft(e.target.value)}
                  placeholder="粘贴或核对攻略内容…"
                />
                <button
                  className="primary"
                  disabled={ocr}
                  onClick={() => {
                    N(draft);
                    M("");
                  }}
                >
                  确认内容
                </button>
              </>
            )}
            {modal === "住宿推荐" && (
              <HotelOptions
                id={data.id}
                locked={!!t.locked_dates.length}
                choose={(name, early) =>
                  submit({ text: "", tool: "set_hotel", args: { name, early } })
                }
              />
            )}
            {modal === "费用明细" && (
              <>
                <p>
                  {t.constraints.people} 人 · {t.constraints.rooms} 间房 ·
                  不含往返大交通
                </p>
                {Object.entries({
                  lodging: "住宿",
                  tickets: "门票",
                  dining: "用餐",
                  transport: "市内交通",
                }).map(([k, v]) => (
                  <div key={k} className="cost">
                    <div className="between">
                      {v}
                      <b>¥{Math.round(ex[k])}</b>
                    </div>
                    <div
                      style={{
                        width: (100 * ex[k]) / Math.max(1, ex.total) + "%",
                      }}
                    />
                  </div>
                ))}
                <h3>预计合计 ¥{Math.round(ex.total)}</h3>
                <button onClick={() => M("旅行偏好")}>
                  调整费用设置 <ChevronRight />
                </button>
              </>
            )}
            {modal === "导出行程" && (
              <>
                <button className="upload" onClick={() => download()}>
                  <FileText />
                  下载行程单 .md
                </button>
                <button className="upload" onClick={() => download(true)}>
                  <Download />
                  导出行程数据 .json
                </button>
              </>
            )}
            {modal === "修改游览时间" && (
              <form
                onSubmit={(ev) => {
                  ev.preventDefault();
                  submit({
                    text: "",
                    tool: "adjust_day",
                    args: {
                      day: adjust.day,
                      poi_id: adjust.p.id,
                      minutes: Number(adjust.minutes),
                    },
                  });
                }}
              >
                <p>
                  第 {adjust.day} 天 · {adjust.p.name}
                </p>
                <label>
                  预留时间（分钟）
                  <input
                    type="number"
                    min={Math.max(1, n.minimum || 1)}
                    max="1440"
                    required
                    autoFocus
                    value={adjust.minutes}
                    onChange={(e) =>
                      setAdjust({ ...adjust, minutes: e.target.value })
                    }
                  />
                </label>
                <div className="chips my-3">
                  {[30, 45, 60, 90, 120, 150]
                    .filter((m) => m >= n.minimum)
                    .map((m) => (
                      <button
                        key={m}
                        type="button"
                        className={Number(adjust.minutes) === m ? "active" : ""}
                        onClick={() =>
                          setAdjust({ ...adjust, minutes: String(m) })
                        }
                      >
                        {m} 分钟
                      </button>
                    ))}
                </div>
                <small>
                  自动重排当天后续景点、交通和用餐时段，保留景点顺序。
                </small>
                <button className="primary" type="submit">
                  确认修改
                </button>
              </form>
            )}
            {modal === "替换景点" && (
              <>
                <p>
                  第 {replace.day} 天 · {replace.p.name}
                </p>
                <input
                  placeholder="新景点名称，留空可自动推荐"
                  value={replace.value}
                  onChange={(e) => R({ ...replace, value: e.target.value })}
                />
                <button
                  className="primary"
                  onClick={() =>
                    submit(
                      replace.value.trim()
                        ? {
                            tool: "replace_place",
                            args: {
                              day: replace.day,
                              poi_id: replace.p.id,
                              replacement: replace.value.trim(),
                            },
                          }
                        : {
                            text:
                              "第" +
                              replace.day +
                              "天取消" +
                              replace.p.name +
                              "，改成另一个景点，其余行程保持不变。",
                          },
                    )
                  }
                >
                  重新安排当天
                </button>
              </>
            )}
          </div>
        </div>
      )}
    </>
  );
}
fetch("/photos.json")
  .then((r) => r.json())
  .then((p) => Object.assign(pics, p))
  .catch(() => {})
  .finally(() => createRoot(root).render(<App />));
