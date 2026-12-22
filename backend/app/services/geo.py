# -*- coding: utf-8 -*-
"""距离计算：全项目唯一实现（ADR-007）"""
from math import radians, sin, cos, asin, sqrt

EARTH_R = 6371008.8  # 米


def haversine_m(lng1: float, lat1: float, lng2: float, lat2: float) -> int:
    """球面距离，返回整数米。任意一端为 None 返回 -1。"""
    if None in (lng1, lat1, lng2, lat2):
        return -1
    lng1, lat1, lng2, lat2 = map(float, (lng1, lat1, lng2, lat2))
    d_lng, d_lat = radians(lng2 - lng1), radians(lat2 - lat1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lng / 2) ** 2
    return int(round(2 * EARTH_R * asin(sqrt(a))))


def fmt_dist(m: int) -> str:
    if m < 0:
        return "未知"
    return f"{m} 米" if m < 1000 else f"{m / 1000:.1f} 公里"
