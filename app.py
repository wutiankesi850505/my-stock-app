import streamlit as st
import pandas as pd
import akshare as ak
import numpy as np
import time
import requests

# 设置网页标题
st.set_page_config(page_title="我的补仓监控", layout="wide")
st.title("📈 我的补仓监控看板")

# ==========================================
# 你的股票池
STOCK_POOL = ["601899", "600938", "600900"]
# ==========================================

# 这里加上了 @st.cache_data 缓存，5分钟内重复刷新不会再次请求网络
@st.cache_data(ttl=300)
def fetch_all_data(stock_list):
    # 1. 获取行情（腾讯接口）
    rt_data = []
    for code in stock_list:
        try:
            prefix = "sh" if code.startswith("6") else "sz"
            symbol = f"{prefix}{code}"
            url = f"http://qt.gtimg.cn/q={symbol}"
            resp = requests.get(url, timeout=5)
            resp.encoding = 'gbk'
            parts = resp.text.split("~")
            rt_data.append({
                "证券代码": code,
                "证券名称": parts[1],
                "实时股价": float(parts[3]),
                "今日涨跌幅(%)": float(parts[32])
            })
        except:
            rt_data.append({"证券代码": code, "证券名称": "获取失败", "实时股价": None, "今日涨跌幅(%)": None})
    df_rt = pd.DataFrame(rt_data)

    # 2. 获取估值（百度接口）
    val_data = []
    for code in stock_list:
        try:
            df_pe = ak.stock_zh_valuation_baidu(symbol=code, indicator="市盈率(TTM)", period="全部")
            if df_pe is not None and not df_pe.empty:
                current_pe = df_pe.iloc[-1]['value']
                # 简单计算一个分位作为演示
                pe_pct = round((df_pe['value'] <= current_pe).sum() / len(df_pe) * 100, 2)
                val_data.append({"证券代码": code, "PE分位_max": pe_pct})
            else:
                val_data.append({"证券代码": code, "PE分位_max": None})
        except:
             val_data.append({"证券代码": code, "PE分位_max": None})
        time.sleep(0.5)
    df_val = pd.DataFrame(val_data)

    # 3. 合并
    result = pd.merge(df_rt, df_val, on="证券代码", how="left")
    return result

# 刷新按钮
if st.button("🔄 强制刷新数据", type="primary"):
    st.cache_data.clear() # 清空缓存
    st.rerun() # 重新运行

# 获取数据并展示
with st.spinner('正在拉取最新数据，请稍候...'):
    df = fetch_all_data(STOCK_POOL)

# 高亮显示跌超 5% 的行
def highlight(row):
    if pd.notna(row["今日涨跌幅(%)"]) and row["今日涨跌幅(%)"] < -5:
        return ['background-color: #ffcccc'] * len(row)
    return [''] * len(row)

st.dataframe(df.style.apply(highlight, axis=1), use_container_width=True)