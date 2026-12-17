"""Weather station mapping and risk calculation shared by both policies."""
import pandas as pd

obcc_name_to_id_map ={
  "ZGSZ": 1,
  "ZWWW": 2,
  "ZUCK": 3,
  "ZHHH": 4,
  "ZYTX": 5,
  "ZHCC": 6,
  "ZGHA": 7,
  "ZSHC": 8,
  "ZLXY": 9,
  "ZYTL": 10,
  "ZYCC": 11,
  "ZUTF": 12,
  "ZJSY": 13,
  "ZGOW": 14,
  "ZUGY": 15,
  "ZYHB": 16,
  "ZPPP": 17,
  "ZJHK": 18,
  "ZSSS": 19,
  "ZGSD": 20,
  "ZSNJ": 21,
  "ZGNN": 22,
  "ZSYW": 23,
  "ZSQD": 24,
  "ZSNB": 25,
  "ZSAM": 26,
  "ZSJN": 27,
  "ZLLL": 28,
  "ZBYN": 29,
  "ZSWZ": 30,
  "ZWSH": 31,
  "ZBTJ": 32,
  "ZSOF": 33,
  "ZWYN": 34,
  "VVTS": 35,
  "ZBHH": 36,
  "ZPDL": 37,
  "VVNB": 38,
  "ZWTN": 39,
  "ZWAK": 40,
  "ZSLQ": 41,
  "ZPJH": 42,
  "ZLXN": 43,
  "ZSFZ": 44,
  "ZWKL": 45,
  "ZLIC": 46,
  "ZGCD": 47,
  "ZSXZ": 48,
  "ZHNY": 49,
  "ZBSJ": 50,
  "ZSCG": 51,
  "ZSYN": 52,
  "ZPLJ": 53,
  "ZYDQ": 54,
  "PANC": 55,
  "ZUNC": 56,
  "ZSLY": 57,
  "ZULZ": 58,
  "ZGZJ": 59,
  "RPLL": 60,
  "ZSWX": 61,
  "WIII": 62,
  "ZHYC": 63,
  "VDPP": 64,
  "UAAA": 65,
  "ZYYJ": 66,
  "ZSSH": 67,
  "ZSYA": 68,
  "ZWAT": 69,
  "OERK": 70,
  "ZHLY": 71,
  "ZUMT": 72,
  "ZWTC": 73,
  "ZSFY": 74,
  "ZHJZ": 75,
  "ZPMS": 76,
  "ZSNT": 77,
  "WMKP": 78,
  "ZSCN": 79,
  "ZSJG": 80,
  "ZBDS": 81,
  "ZWKC": 82,
  "ZSYC": 83,
  "ZWSC": 84,
  "ZSZS": 85,
  "ZUMY": 86,
  "ZSHZ": 87,
  "ZGMX": 88,
  "VNKT": 89,
  "ZLAK": 90,
  "VGHS": 91,
  "ZGHZ": 92,
  "ZGGG": 93,
  "ZBAD": 94,
  "ZSPD": 95,
  "ZUUU": 96,
  "RKSI": 97,
  "VTBS": 98,
  "WSSS": 99,
  "VHHH": 100,
  "OMDB": 101,
  "KLAX": 102,
  "EHAM": 103,
  "YSSY": 104,
  "EDDF": 105,
  "RJBB": 106,
  "WMKK": 107,
  "RCTP": 108,
  "EGLL": 109,
  "KORD": 110,
  "YMML": 111,
  "ZUZY": 112
}

def _flag(row: pd.Series, *names: str) -> bool:
    """Return True when any supported column name is set."""
    return any(bool(row.get(name, False)) for name in names)


def calculate_risk(weather_report_row: pd.Series) -> float:
    """
    根据预处理后的、包含独热编码的天气数据行，计算综合天气风险分数。

    :param weather_report_row: 一行 (a pandas Series) 来自你的天气数据文件。
    :return: 一个代表天气风险的浮点数。
    """
    risk = 0.0

    # 1. 能见度风险 (Visibility Risk)
    # 假设 '能见度_m' 列的单位是米
    visibility_m = weather_report_row.get('能见度_m', 9999)
    if visibility_m < 800:
        risk += 20  # CAT II/III a/b a, 极低能见度，风险极高
    elif visibility_m < 1500:
        risk += 15  # CAT I, 低能见度，风险高
    elif visibility_m < 3000:
        risk += 10
    elif visibility_m < 5000:
        risk += 5
    elif visibility_m < 8000:
        risk += 2

    # 2. 风速风险 (Wind Speed Risk)
    # 假设 '风速' 列单位是 m/s
    wind_speed_ms = weather_report_row.get('风速', 0)
    # 我们可以考虑阵风和侧风，但这里简化为总风速
    if wind_speed_ms > 15: # ~30节
        risk += 15 # 风险很高
    elif wind_speed_ms > 10: # ~20节
        risk += 8
    elif wind_speed_ms > 7.5: # ~15节
        risk += 4

    # 3. 关键天气现象风险 (Significant Weather Phenomena)
    # 你需要确认哪一列 'Description' 对应雷暴(TS), 强降水(SH), 雾(FG)等
    # 这里我们做一些合理的假设
    if _flag(weather_report_row, 'Description_TS', 'Descriptive.THUNDERSTORM'):
        risk += 30 # 雷暴是最高风险的天气之一
    if _flag(weather_report_row, 'Description_FG', 'Descriptive.SHALLOW'):
        risk += 20
    if _flag(weather_report_row, 'Description_SHRA', 'Descriptive.SHOWERS'):
        risk += 10
    if _flag(weather_report_row, 'Description_RA', 'Descriptive.PATCHES', 'Descriptive.BLOWING'):
        risk += 5

    # 4. 云况风险 (Cloud Risk)
    # 特别关注危险的对流云 (CB - 积雨云, TCU - 塔状积云)
    if _flag(weather_report_row, 'CB', 'TCU'):
        risk += 25 # CB/TCU云通常与雷暴、颠簸、结冰等危险天气相关

    # 其次关注低云高 (Ceiling)
    # OVC (全覆盖) 或 BKN (大部覆盖) 才构成云高
    if weather_report_row.get('OVC', False):
        risk += 8
    elif weather_report_row.get('BKN', False):
        risk += 5
    # FEW (少量) 和 SCT (疏散) 通常不构成运行限制，风险较低
    elif weather_report_row.get('SCT', False):
        risk += 2
        
    # NSC (无重要云) 或 天气无变化 通常是好天气
    if weather_report_row.get('天气无变化', False) or weather_report_row.get('NSC', False):
        # 我们可以考虑给予一个负的risk（奖励），或者直接忽略
        pass

    # 将最终风险进行归一化，例如缩放到 0-1 之间，这对于RL训练可能更稳定
    # 假设我们估计的最大风险值可能是100
    return min(risk, 100)


