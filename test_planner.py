"""分支测试使用受控模型响应，实际执行排程、SQLite 断点和行程存储。"""
import tempfile
import unittest
import engine
from pathlib import Path
from unittest.mock import patch
from planner import workspace


class PlannerFlowTests(unittest.IsolatedAsyncioTestCase):
    async def run_review(self,approve):
        roles=[]
        async def ask(role,prompt,log):
            roles.append(role)
            if role=="需求分析":
                return dict(city="成都",days=2,preference="历史文化",research=True,inspect=True)
            if role=="攻略研究员":return dict(picks=[dict(id=0,score=95,reason="历史文化")])
            if role=="主规划师选点":return dict(days=[["杜甫草堂","四川博物院","青羊宫"],["武侯祠","锦里","文殊院"]])
            return {}
        async def inspect(result,log,focus,can_fix):
            report=dict(result["review"])
            if can_fix:
                point=result["days"][0]["places"][0]
                names={place["name"] for day in result["days"] for place in day["places"]}
                name=next(name for name in ("人民公园","宽窄巷子","春熙路","大慈寺") if name not in names)
                report["suggestion"]=dict(day=1,poi_id=point["id"],old=point["name"],replacement=name,reason="减少折返")
            return report
        guides=[dict(name="杜甫草堂",excerpt="游览杜甫草堂",source="test",score=70,reason="提及")]
        with tempfile.TemporaryDirectory() as temp,patch("engine.ask",side_effect=ask),patch("planner.product.guides",return_value=guides),patch("planner.agents.inspect",side_effect=inspect):
            path=Path(temp)/"test.db"
            doc=workspace.fresh()
            result=await workspace.process(doc,dict(product=True,text="成都两日游，喜欢历史文化"),db=path)
            self.assertIn("攻略研究员",roles)
            self.assertEqual(result["cards"][0]["score"],95)
            self.assertEqual(result["waiting"],"decision")
            self.assertEqual(len(doc["history"]),1)
            fix=result["review"]["suggestion"]
            final=await workspace.process(doc,answer=approve,db=path)
            self.assertIsNone(doc["pending"])
            self.assertEqual(len(doc["history"]),1+int(approve),doc["notice"])
            self.assertEqual(final["days"][1],result["days"][1])
            self.assertEqual(fix["replacement"] in [point["name"] for point in final["days"][0]["places"]],approve)
            # 手动编辑直接走排程，不重新调用模型。
            roles.clear()
            first=final["days"][0]["places"][0]
            updated=await workspace.process(doc,dict(product=True,old=final,tool="adjust_day",args=dict(day=1,poi_id=first["id"],minutes=45)),db=path)
            self.assertEqual(roles,[])
            self.assertEqual(updated["days"][1],final["days"][1])

    async def test_meal_labels(self):
        answer=dict(city="成都",days=2,meals=["Lunch","午餐","dinner"])
        with patch("engine.ask",return_value=answer):
            needs=await engine.understand("成都两日游，安排午餐和晚餐",None,[])
        self.assertEqual(needs.meals,["午餐","晚餐"])

    async def test_approve(self):
        await self.run_review(True)

    async def test_exact_extra_stops(self):
        from planner.product import make,catalog
        needs=engine.Needs(city="成都",start="2030-06-12",days=1,preference="看大熊猫")
        places=[catalog("成都")[0][k] for k in ("文殊院","成都动物园","熊猫基地")]
        # 其他日期已安排的地点不能复用。原排序会选得分较高的四站方案。
        policy=dict(windows={},pins={},exclude=["四川博物院","杜甫草堂","宽窄巷子","人民公园","武侯祠","锦里","金沙遗址博物馆"],people=1,rooms=1)
        old=dict(needs=needs.model_dump(mode="json"),constraints=policy,days=[dict(date=str(needs.start),places=places)])
        request=dict(text="第一天想多去两个景点",old=old)
        result=await make(request,[],lambda _:None)
        names={p["name"] for p in result["days"][0]["places"]}
        self.assertEqual(len(names),5)
        self.assertTrue(all(p["name"] in names for p in places))
        policy["windows"]={"1":{"end":"16:00"}}
        with self.assertRaisesRegex(ValueError,"增加2个景点"):
            await make(request,[],lambda _:None)
        self.assertEqual(len(old["days"][0]["places"]),3)

    def test_hotel_departure_requires_consent(self):
        from planner.product import recommend_hotels
        trip=dict(needs=dict(city="成都",days=3),constraints=dict(windows={}))
        hotels={"A":dict(hotel=True,name="A",price=300)}

        def available(n,*args):
            if n.begin=="09:00":raise ValueError("闭馆前时间不足")
            return [],[35,20,30]

        with patch("planner.product.catalog",return_value=(hotels,)),patch("planner.product.hotel_days",side_effect=available):
            self.assertTrue(recommend_hotels(trip)[0]["early"])
            self.assertNotIn("begin",trip["needs"])
            trip["constraints"]["windows"]["1"]={"begin":"09:00"}
            self.assertEqual(recommend_hotels(trip),[])
            trip["constraints"]["windows"].clear()
            trip["needs"]["origin"]="成都东站"
            self.assertEqual(recommend_hotels(trip),[])

    async def test_decline(self):
        await self.run_review(False)

    def test_hotel_names_in_saved_route(self):
        from planner.sources import match_hotel,localize_saved_hotel
        en="Ji Hotel Chengdu Kuanzhai Alley"
        zh="全季酒店（成都宽窄巷子店）"
        self.assertEqual(match_hotel("成都",en),zh)
        self.assertEqual(match_hotel("成都","全季酒店成都宽窄巷子店"),zh)
        day=dict(stops=[dict(hotel=en,name=en)],legs=[dict(source=en,target="熊猫基地")],
                 timeline=[dict(label=en+" → 熊猫基地",start=480,end=537)])
        policy=dict(lodging=en,travel_modes={"1":{en+"→熊猫基地":"driving"}})
        trip=dict(needs=dict(city="成都"),constraints=policy,days=[day])
        localize_saved_hotel(trip)
        self.assertEqual(policy["lodging"],zh)
        self.assertEqual(day["stops"][0]["name"],zh)
        self.assertEqual(day["legs"][0]["source"],zh)
        self.assertEqual(day["timeline"][0],dict(label=zh+" → 熊猫基地",start=480,end=537))
        self.assertEqual(policy["travel_modes"]["1"][zh+"→熊猫基地"],"driving")
