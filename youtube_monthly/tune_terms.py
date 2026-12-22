#!/usr/bin/env python3
"""검색어 묶음 효율 보기/순서 정리. cache/_term_stats.json(검색 1번당 상위 목록에 든 영상 수)을 보고
search_terms.json 의 묶음을 효율 높은 순으로 다시 정렬한다. 사용: python3 tune_terms.py"""
import json, os
B = os.path.dirname(os.path.abspath(__file__))
st = json.load(open(os.path.join(B, "cache", "_term_stats.json"), encoding="utf-8"))
rate = {k: v["hits"] / v["searches"] for k, v in st.items() if v["searches"]}
for k, r in sorted(rate.items(), key=lambda x: -x[1]):
    print(f"{k:12s} 검색 {st[k]['searches']:4d}번, 1번당 상위 영상 {r:.1f}개")
p = os.path.join(B, "search_terms.json")
t = json.load(open(p, encoding="utf-8"))
t["common"].sort(key=lambda g: -rate.get(g["name"], 0))
json.dump(t, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("search_terms.json 순서를 효율순으로 정리했어요.")
