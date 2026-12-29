
import os
import requests
from dotenv import load_dotenv

load_dotenv()

AMAP_API_KEY = os.getenv("AMAP_API_KEY")
BASE_URL = "https://restapi.amap.com/v3"


def geocode_address(address):
    if not AMAP_API_KEY:
        raise ValueError("没有读取到高德 API Key，请检查 .env 文件")

    url = f"{BASE_URL}/geocode/geo"

    params = {
        "key": AMAP_API_KEY,
        "address": address,
        "output": "JSON"
    }

    response = requests.get(url, params=params, timeout=15)
    response.raise_for_status()
    data = response.json()

    if data.get("status") != "1" or not data.get("geocodes"):
        raise ValueError(f"地址解析失败：{data.get('info')}")

    location = data["geocodes"][0]["location"]
    longitude, latitude = map(float, location.split(","))

    return {
        "longitude": longitude,
        "latitude": latitude,
        "formatted_address": data["geocodes"][0].get("formatted_address", "")
    }


def search_nearby_poi(longitude, latitude, keyword, radius=1000):
    if not AMAP_API_KEY:
        raise ValueError("没有读取到高德 API Key，请检查 .env 文件")

    url = f"{BASE_URL}/place/around"

    params = {
        "key": AMAP_API_KEY,
        "location": f"{longitude},{latitude}",
        "keywords": keyword,
        "radius": radius,
        "offset": 25,
        "page": 1,
        "extensions": "all",
        "output": "JSON"
    }

    response = requests.get(url, params=params, timeout=15)
    response.raise_for_status()
    data = response.json()

    if data.get("status") != "1":
        raise ValueError(f"POI 搜索失败：{data.get('info')}")

    results = []

    for poi in data.get("pois", []):
        results.append({
            "name": poi.get("name"),
            "type": poi.get("type"),
            "address": poi.get("address"),
            "location": poi.get("location"),
            "distance": poi.get("distance")
        })

    return results
