"""同一批可行日程分别按通勤和体验择优，不调用模型或地图。"""
import re

# 特征只用来排序，不能抵消任何硬约束。时长为产品估算，不是景区官方建议。
def category(point):
    name=point["name"]
    if re.search("基地|动物园|乐园|水族|海洋公园",name): return "大型园区"
    if re.search("博物|展览|科技馆|美术馆",name): return "展馆"
    if re.search("寺|宫|祠|古迹|故居|旧址|塔|历史",name): return "人文"
    if re.search("湖|公园|湿地|山|江滩|风景",name): return "自然"
    if re.search("街|路|巷|广场|商场|太古里|市场",name): return "街区"
    return "其他"

def preferred(point,preference):
    words={"展馆":"历史|文化|艺术|展览|博物","人文":"历史|文化|古迹|人文",
           "街区":"美食|购物|街区|探店","自然":"风光|自然|风景|公园|山水",
           "大型园区":"亲子|动物|熊猫|乐园"}
    return bool(re.search(words.get(category(point),r"(?!)"),preference))
