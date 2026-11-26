import streamlit as st
import pandas as pd
import akshare as ak
import numpy as np
import time
import requests

st.set_page_config(page_title="我的补仓监控", layout="wide")
st.title("📈 我的补仓监控看板")

# ==========================================
# 配置区
# ==========================================
TRADE_FILE = "交割历史成交结果明细.xlsx"
补仓步长 = 0.10

# ==========================================
# 获取数据的核心函数
# ==========================================
@st.cache_data(ttl=300)
def fetch_all_data():
    # 1. 读取交割单，计算首次买入成本和累计买入
    try:
        df_raw = pd.read_excel(TRADE_FILE)
        col_map = {"成交日期": "日期", "证券代码": "代码", "证券名称": "名称", "方向": "方向", "成交价格": "价格", "成交数量": "数量", "发生金额": "发生金额"}
        df_raw = df_raw.rename(columns=col_map)
        
        df_buy = df_raw[df_raw["方向"].astype(str).str.contains("买入", na=False)].copy()
        df_buy["价格"] = pd.to_numeric(df_buy["价格"], errors="coerce")
        df_buy["数量"] = pd.to_numeric(df_buy["数量"], errors="coerce")
        df_buy["发生金额"] = pd.to_numeric(df_buy["发生金额"], errors="coerce")
        df_buy["日期"] = pd.to_datetime(df_buy["日期"], errors="coerce")
        
        首次 = df_buy.sort_values("日期").groupby("代码", as_index=False).first()[["代码", "名称", "日期", "价格"]]
        首次 = 首次.rename(columns={"代码": "证券代码", "名称": "证券名称", "日期": "首次买入日期", "价格": "首次买入价"})
        
        累计 = df_buy.groupby("代码", as_index=False).agg(累计买入股数=("数量", "sum"), 累计买入金额=("发生金额", "sum"))
        累计 = 累计.rename(columns={"代码": "证券代码"})
        
        df_base = 首次.merge(累计, on="证券代码", how="left")
        df_base["上次买入价"] = df_base["首次买入价"] 
        
        # 强制把证券代码转成统一的字符串格式，解决合并报错
        df_base["证券代码"] = df_base["证券代码"].astype(str).str.zfill(6)
        stock_list = df_base["证券代码"].tolist()
        
    except Exception as e:
        st.error(f"读取交割单失败，请确保 {TRADE_FILE} 已上传且格式正确。错误信息：{e}")
        return pd.DataFrame()

    # 2. 获取实时行情（腾讯）
    rt_data = []
    for code in stock_list:
        try:
            prefix = "sh" if code.startswith("6") else "sz"
            resp = requests.get(f"http://qt.gtimg.cn/q={prefix}{code}", timeout=5)
            resp.encoding = 'gbk'
            parts = resp.text.split("~")
            rt_data.append({
                "证券代码": str(code),
                "实时股价": float(parts[3]),
                "今日涨跌幅": float(parts[32])
            })
        except:
            rt_data.append({"证券代码": str(code), "实时股价": None, "今日涨跌幅": None})
    df_rt = pd.DataFrame(rt_data)

    # 3. 获取估值与股息率（百度）
    val_data = []
    for code in stock_list:
        row = {"证券代码": str(code)}
        try:
            df_div = ak.stock_zh_valuation_baidu(symbol=code, indicator="股息率", period="全部")
            row["股息率(%)"] = round(df_div.iloc[-1]['value'], 2) if not df_div.empty else None
            
            df_pe = ak.stock_zh_valuation_baidu(symbol=code, indicator="市盈率(TTM)", period="全部")
            if not df_pe.empty:
                df_pe["date"] = pd.to_datetime(df_pe["date"])
                df_pe = df_pe.set_index("date")
                cur_pe = df_pe.iloc[-1]['value']
                for label, yrs in [("1年", 1), ("3年", 3), ("5年", 5), ("10年", 10), ("max", None)]:
                    s = df_pe["value"].dropna()
                    if yrs: s = s[s.index >= s.index.max() - pd.DateOffset(years=yrs)]
                    row[f"PE分位_{label}"] = round((s <= cur_pe).sum() / len(s) * 100, 2) if len(s) > 0 else None
            else:
                for label in ["1年", "3年", "5年", "10年", "max"]: row[f"PE分位_{label}"] = None
            
            df_pb = ak.stock_zh_valuation_baidu(symbol=code, indicator="市净率", period="全部")
            if not df_pb.empty:
                df_pb["date"] = pd.to_datetime(df_pb["date"])
                df_pb = df_pb.set_index("date")
                cur_pb = df_pb.iloc[-1]['value']
                for label, yrs in [("1年", 1), ("3年", 3), ("5年", 5), ("10年", 10), ("max", None)]:
                    s = df_pb["value"].dropna()
                    if yrs: s = s[s.index >= s.index.max() - pd.DateOffset(years=yrs)]
                    row[f"PB分位_{label}"] = round((s <= cur_pb).sum() / len(s) * 100, 2) if len(s) > 0 else None
            else:
                for label in ["1年", "3年", "5年", "10年", "max"]: row[f"PB分位_{label}"] = None
                
        except Exception:
            pass
        val_data.append(row)
        time.sleep(0.5)
    df_val = pd.DataFrame(val_data)

    # 4. 合并并计算补仓线 (所有代码都已经统一为字符串)
    df_final = df_base.merge(df_rt, on="证券代码", how="left")
    df_final = df_final.merge(df_val, on="证券代码", how="left")

    df_final["较首次买入跌幅(%)"] = ((df_final["实时股价"] - df_final["首次买入价"]) / df_final["首次买入价"] * 100).round(2)
    df_final["较上次买入跌幅(%)"] = ((df_final["实时股价"] - df_final["上次买入价"]) / df_final["上次买入价"] * 100).round(2)
    
    def check_alert(row):
        if pd.isna(row["较首次买入跌幅(%)"]): return "无数据"
        drop = abs(row["较首次买入跌幅(%)"]) / 100
        level = int(drop / 补仓步长)
        if level >= 1 and row["较首次买入跌幅(%)"] < 0:
            return f"🔥 达到第 {level} 档"
        return "未达到"
    
    df_final["是否达到补仓线"] = df_final.apply(check_alert, axis=1)
    
    cols = ["证券名称", "实时股价", "首次买入价", "较首次买入跌幅(%)", "较上次买入跌幅(%)", "是否达到补仓线", "股息率(%)", 
            "PE分位_1年", "PE分位_3年", "PE分位_5年", "PE分位_10年", "PE分位_max",
            "PB分位_1年", "PB分位_3年", "PB分位_5年", "PB分位_10年", "PB分位_max", "证券代码"]
    
    for c in cols:
        if c not in df_final.columns: df_final["证券代码"] = df_final["证券代码"].astype(str)
        
    return df_final[cols]

# ==========================================
# 网页展示
# ==========================================
if st.button("🔄 强制刷新数据", type="primary"):
    st.cache_data.clear()
    st.rerun()

with st.spinner('正在拉取最新数据并计算，请稍候...'):
    df = fetch_all_data()

if not df.empty:
    def highlight_alert(row):
        if "达到" in str(row["是否达到补仓线"]):
            return ['background-color: #ffcccc'] * len(row)
        return [''] * len(row)
    
    st.dataframe(df.style.apply(highlight_alert, axis=1), use_container_width=True, height=600)
else:
    st.warning("暂无数据，请检查文件上传。")
