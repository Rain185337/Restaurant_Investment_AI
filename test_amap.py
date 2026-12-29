
print("【1】开始运行测试文件", flush=True)

from amap_service import geocode_address, search_nearby_poi

print("【2】高德地图模块导入成功", flush=True)

# 测试地址定位
address = "成都市春熙路"

print(f"【3】正在解析地址：{address}", flush=True)

location = geocode_address(address)

print("【4】地址定位成功：", location, flush=True)

# 测试周边餐饮店搜索
print("【5】正在搜索周边餐饮店...", flush=True)

pois = search_nearby_poi(
    longitude=location["longitude"],
    latitude=location["latitude"],
    keyword="餐饮",
    radius=1000
)

print(f"【6】搜索完成，共找到 {len(pois)} 个结果", flush=True)

for poi in pois:
    print(
        poi["name"],
        poi["distance"],
        "米",
        flush=True
    )

print("【7】测试结束", flush=True)
