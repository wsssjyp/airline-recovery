
import pandas as pd
import os
import re
from metar_taf_parser.parser.parser import MetarParser
from metar_taf_parser.parser.parser import TAFParser




def read_and_combine_csv_files(directory_path, file_prefix='weather_caac_report_2025', file_suffix='.csv'):
    """
    读取指定目录下符合命名规则的CSV文件并合并
    
    Parameters:
    -----------
    directory_path : str
        CSV文件所在的目录路径
    file_prefix : str, default='weather_caac_report_2025'
        文件名前缀
    file_suffix : str, default='.csv'
        文件名后缀
    
    Returns:
    --------
    pd.DataFrame
        合并后的DataFrame
    list
        读取的文件名列表
    """

    
    # 获取符合命名规则的文件列表
    file_paths = [f for f in os.listdir(directory_path) 
                  if f.startswith(file_prefix) and f.endswith(file_suffix)]
    
    if not file_paths:
        print(f"在目录 {directory_path} 中未找到符合条件的文件")
        return pd.DataFrame(), []
    
    print(f"找到 {len(file_paths)} 个文件:")
    for file in file_paths:
        print(f"  - {file}")
    
    # 读取所有CSV文件
    dfs = []
    failed_files = []
    
    for file in file_paths:
        try:
            file_full_path = os.path.join(directory_path, file)
            df = pd.read_csv(file_full_path)
            dfs.append(df)
            print(f"✓ 成功读取: {file} ({len(df)} 行)")
        except Exception as e:
            print(f"✗ 读取失败: {file} - {str(e)}")
            failed_files.append(file)
    
    if not dfs:
        print("没有成功读取任何文件")
        return pd.DataFrame(), failed_files
    
    # 合并所有DataFrame
    try:
        combined_df = pd.concat(dfs, ignore_index=True)
        print(f"\n合并完成:")
        print(f"  - 总文件数: {len(dfs)}")
        print(f"  - 总行数: {len(combined_df)}")
        print(f"  - 总列数: {len(combined_df.columns)}")
        
        if failed_files:
            print(f"  - 失败文件: {failed_files}")
            
        return combined_df, file_paths
        
    except Exception as e:
        print(f"合并文件时出错: {str(e)}")
        return pd.DataFrame(), file_paths


def is_taf(message):
    """更严格判断是否为 TAF 报文，包括 AMD/COR 或结构特征"""
    if pd.isna(message):
        return False

    message = str(message).strip()

    # 明确的TAF开头
    if re.match(r'^(TAF|AMD|COR)\s+', message):
        return True

    # 结构特征：4字ICAO + 6位时间 + Z + 空格 + 有效时间段
    taf_like_pattern = r'^[A-Z]{4}\s\d{6}Z\s\d{4}/\d{4}'
    return bool(re.match(taf_like_pattern, message))

def clean_metar_text(text):
    """
    清理报文字符串中的 COR 修正标记（位于 METAR / SPECI 后）
    """
    # 仅在 METAR / SPECI 后面有 COR 时移除
    message=re.sub(r'^(METAR|SPECI)\s+COR\s+', r'\1 ', text, flags=re.IGNORECASE)
     # 删除 METAR 或 SPECI 前缀（忽略大小写，考虑前后空格）
    message = re.sub(r'^\s*(METAR|SPECI)\s+', '', message.strip(), flags=re.IGNORECASE)
    return message

#metar报文信息读取
def extract_metar_info(metar_text):
    """从METAR报文中提取气象信息"""
    try:
        metar = MetarParser().parse(str(metar_text))
        
        return {
            '风速': metar.wind.speed if metar.wind else None,
            '风向': metar.wind.direction if metar.wind else None,
            '风向角度': metar.wind.degrees if metar.wind else None,
            '风速单位': metar.wind.unit if metar.wind else None,
            '能见度': metar.visibility.distance if metar.visibility else None,
            '温度': metar.temperature if metar.temperature else None,
            '露点温度': metar.dew_point if metar.dew_point else None,
            '气压': metar._altimeter if metar.altimeter else None,
            '天气无变化': 1 if metar.nosig else 0,
            '天气强度': metar.weather_conditions[0].intensity if metar.weather_conditions else None,
            '天气类型': metar.weather_conditions[0].descriptive if metar.weather_conditions else None,
            '云层0高度': metar.clouds[0].height if metar.clouds else None,
            '云层0总量': str(metar.clouds[0].quantity).split('.')[-1] if metar.clouds else None,
            '云层0type': str(metar.clouds[0].type).split('.')[-1] if metar.clouds else None,
            # '云层1高度': metar.clouds[1].height if len(metar.clouds) > 1 else None,
            # '云层1总量': str(metar.clouds[1].quantity).split('.')[-1] if len(metar.clouds) > 1 else None,
            # '云层1type': str(metar.clouds[1].type).split('.')[-1] if len(metar.clouds) > 1 else None,
            # '云层2高度': metar.clouds[2].height if len(metar.clouds) > 2 else None,
            # '云层2总量': str(metar.clouds[2].quantity).split('.')[-1] if len(metar.clouds) > 2 else None,
            # '云层2type': str(metar.clouds[2].type).split('.')[-1] if len(metar.clouds) > 2 else None,
            '短期变化趋势': metar.trends if metar.trends else None,
            
        }
    except Exception as e:
        # 解析失败时返回空结果列表和错误信息
        print(f"解析报文失败: {metar_text}, 错误: {e}")
        results = []

def format_validity_time(day, hour):
    return f"{day}日{hour:02d}时"
# def replace_24h_with_2359(metar_text):
#     # 匹配形如 302400Z
#     pattern = re.compile(r'(\d{2})24(\d{2})Z')
    
#     def repl(match):
#         day = match.group(1)
#         # 固定改为 23 时 59 分
#         return f"{day}2359Z"
    
#     return pattern.sub(repl, metar_text)

def replace_24h_with_2359(metar_text):
    """
    将METAR报文中的24小时格式替换为2359格式
    处理两种情况：
    1. 302400Z -> 302359Z (日期时间格式)
    2. TL2400 -> TL2359 (趋势时间格式)
    """
    if pd.isna(metar_text):
        return metar_text
    
    text = str(metar_text)
    
    # 匹配形如 302400Z 的日期时间格式
    pattern1 = re.compile(r'(\d{2})24(\d{2})Z')
    
    def repl1(match):
        day = match.group(1)
        # 固定改为 23 时 59 分
        return f"{day}2359Z"
    
    text = pattern1.sub(repl1, text)
    
    # 匹配形如 TL2400 的趋势时间格式
    pattern2 = re.compile(r'(TL)2400')
    
    def repl2(match):
        prefix = match.group(1)
        # 固定改为 2359
        return f"{prefix}2359"
    
    text = pattern2.sub(repl2, text)
    
    return text
def extract_taf_info(taf_text):
    """从TAF报文中提取气象信息，为每个趋势创建单独的数据条目"""
    results = []
    
    try:
        taf = TAFParser().parse(str(taf_text))
        
        # 提取基本TAF信息（非趋势部分）
        base_info = {
            '报文类型': '基本TAF',
            '风速': taf.wind.speed if taf.wind else None,
            '风向': taf.wind.direction if taf.wind else None,
            '风向角度': taf.wind.degrees if taf.wind else None,
            '风速单位': taf.wind.unit if taf.wind else None,
            '能见度': taf.visibility.distance if taf.visibility else None,
            '天气强度': taf.weather_conditions[0].intensity if taf.weather_conditions else None,
            '天气类型': taf.weather_conditions[0].descriptive if taf.weather_conditions else None,
            '云层0高度': taf.clouds[0].height if taf.clouds else None,
            '云层0总量': str(taf.clouds[0].quantity).split('.')[-1] if taf.clouds else None,
            '云层0type': str(taf.clouds[0].type).split('.')[-1] if taf.clouds else None,
            '开始日期': taf.validity.start_day if taf.validity else None,
            '开始时间': taf.validity.start_hour if taf.validity else None,
            '结束日期': taf.validity.end_day if taf.validity else None,
            '结束时间': taf.validity.end_hour if taf.validity else None,
            '最高温度': taf.max_temperature.temperature if taf.max_temperature else None,
            '最高温日期': taf.max_temperature.day if taf.max_temperature else None,
            '最高温时间': taf.max_temperature.hour if taf.max_temperature else None,
            '最低温度': taf.min_temperature.temperature if taf.min_temperature else None,
            '最低温日期': taf.min_temperature.day if taf.min_temperature else None,
            '最低温时间': taf.min_temperature.hour if taf.min_temperature else None,
        }
        results.append(base_info)
        
        # 为每个趋势创建单独的数据条目
        for i, trend in enumerate(taf.trends):
            trend.max_temperature = taf.max_temperature if taf.max_temperature else None
            trend.min_temperature = taf.min_temperature if taf.min_temperature else None
            trend_info = {
                '报文类型': trend.type,
                '风速': trend.wind.speed if trend.wind else taf.wind.speed,
                '风向': trend.wind.direction if trend.wind else taf.wind.direction,
                '风向角度': trend.wind.degrees if trend.wind else taf.wind.degrees,
                '风速单位': trend.wind.unit if trend.wind else taf.wind.unit,
                '能见度': trend.visibility.distance if trend.visibility else taf.visibility.distance,
                '天气强度': trend.weather_conditions[0].intensity if trend.weather_conditions else None,
                '天气类型': trend.weather_conditions[0].descriptive if trend.weather_conditions else None,
                '云层0高度': trend.clouds[0].height if trend.clouds else None,
                '云层0总量': str(trend.clouds[0].quantity).split('.')[-1] if trend.clouds else None,
                '云层0type': str(trend.clouds[0].type).split('.')[-1] if trend.clouds else None,
                '开始日期': trend.validity.start_day if trend.validity else None,
                '开始时间': trend.validity.start_hour if trend.validity else None,
                '结束日期': None if trend.type == 'FM' else getattr(trend.validity, 'end_day', None),
                '结束时间': None if trend.type == 'FM' else getattr(trend.validity, 'end_hour', None),
                '最高温度': trend.max_temperature.temperature if trend.max_temperature else None,
                '最高温日期': trend.max_temperature.day if trend.max_temperature else None,
                '最高温时间': trend.max_temperature.hour if trend.max_temperature else None,
                '最低温度': trend.min_temperature.temperature if trend.min_temperature else None,
                '最低温日期': trend.min_temperature.day if trend.min_temperature else None,
                '最低温时间': trend.min_temperature.hour if trend.min_temperature else None,
            }
            results.append(trend_info)
    except Exception as e:
        # 解析失败时返回空结果列表和错误信息
        print(f"解析报文失败: {taf_text}, 错误: {e}")
        results = []
    
    return results


def clean_taf_text(text):
    """
    TAF报文预处理函数，包含以下处理步骤：
    1. 如果报文看起来是 TAF 但没有 TAF 前缀，则自动加上 'TAF '
    2. 将换行符替换为空格，除非换行符后紧跟斜杠/
    3. 将 PROBxx INTER 替换为 PROBxx TEMPO，保留 PROB 概率值
    
    Parameters:
    -----------
    text : str
        原始TAF报文文本
        
    Returns:
    --------
    str
        清理后的TAF报文文本
    """
    if pd.isna(text):
        return text
    
    text = str(text)
    
    # 1. 如果报文看起来是 TAF 但没有 TAF 前缀，则自动加上 'TAF '
    taf_pattern = r"^(?!TAF\s)([A-Z]{4})\s\d{6}Z\s\d{4}/\d{4}"
    if re.match(taf_pattern, text):
        text = "TAF " + text
    
    # 2. 将换行符替换为空格，除非换行符后紧跟斜杠/
    # 处理换行符后不是斜杠的情况：替换为空格
    text = re.sub(r'[\r\n]+(?!/)', ' ', text)
    # 处理换行符后是斜杠的情况：直接删除换行符
    text = re.sub(r'[\r\n]+/', '/', text)
    text = text.strip()
    
    # 3. 将 PROBxx INTER 替换为 PROBxx TEMPO，保留 PROB 概率值
    pattern = r'(PROB\d{2})\s*INTER'
    text = re.sub(pattern, r'\1 TEMPO', text)
    
    return text


def custom_round_time(dt, minutes=30):
    """
    自定义时间化整
    minutes=30: 化整到30分钟间隔 (1:15->1:30, 1:45->2:00)
    minutes=60: 化整到整点
    """
    if pd.isna(dt):
        return dt
        
    # 计算从当前小时开始的分钟数
    current_minutes = dt.minute + dt.second/60
    
    # 计算应该化整到的分钟数
    rounded_minutes = round(current_minutes / minutes) * minutes
    
    # 如果超过60分钟，需要进位到下一小时
    if rounded_minutes >= 60:
        # 使用timedelta安全处理跨日问题
        new_dt = dt.replace(minute=0, second=0, microsecond=0) + pd.Timedelta(hours=1)
        return new_dt
    else:
        return dt.replace(minute=int(rounded_minutes), second=0, microsecond=0)