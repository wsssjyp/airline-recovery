import pandas as pd
import os
import re
from metar_taf_parser.parser.parser import MetarParser
from metar_taf_parser.parser.parser import TAFParser
from datetime import datetime, timedelta,timezone
import numpy as np
import json
import pytz
airport_list = [
    "ZGGG", "ZBAD", "ZGSZ", "ZWWW", "ZUCK", "ZHHH", "ZSPD", "ZYTX",
    "ZHCC", "ZGHA", "ZSHC", "ZLXY", "ZYTL", "ZYCC", "ZUTF", "ZJSY",
    "ZGOW", "ZUGY", "ZYHB", "ZPPP", "ZJHK", "ZSSS", "ZGSD", "ZSNJ",
    "ZGNN", "ZSYW", "ZSQD", "ZSNB", "ZUUU", "ZSAM", "RKSI", "ZSJN",
    "ZLLL", "ZBYN", "ZSWZ", "ZWSH", "ZBTJ", "ZSOF", "VTBS", "WMKK",
    "ZWYN", "VVTS", "ZBHH", "RJBB", "ZPDL", "VVNB", "ZWTN",
    "WSSS", "ZWAK", "ZSLQ", "ZPJH", "ZLXN", "ZSFZ", "ZWKL", "ZLIC",
    "ZGCD", "ZSXZ", "ZHNY", "ZBSJ", "KLAX", "ZSCG", "ZSYN", "ZPLJ",
    "RCTP", "ZYDQ", "EHAM", "PANC", "ZUNC", "ZSLY", "ZULZ", "ZGZJ",
    "RPLL", "ZSWX", "WIII", "ZHYC", "VHHH", "VDPP",
    "OMDB", "UAAA", "YSSY", "EDDF", "ZYYJ", "ZSSH", "ZSYA", "ZWAT",
    "OERK", "ZHLY", "EGLL", "ZUMT", "ZWTC", "ZSFY", "ZHJZ", "ZPMS",
    "ZSNT", "WMKP", "ZSCN", "KORD", "ZSJG", "ZBDS", "ZWKC", "ZSYC",
    "ZWSC", "ZSZS", "ZUMY", "ZSHZ", "ZGMX", "VNKT", "ZLAK","VGHS","YMML",
    "ZGHZ","ZUZY"
]

def _read_weather_csvs(weatherdir, file_prefix, file_suffix):
    # 获取符合命名规则的文件列表
    file_paths = [f for f in os.listdir(weatherdir) 
                  if f.startswith(file_prefix) and f.endswith(file_suffix)]
    
    if not file_paths:
        print(f"在目录 {weatherdir} 中未找到符合条件的文件")
    
    print(f"找到 {len(file_paths)} 个文件:")
    for file in file_paths:
        print(f"  - {file}")
    
    # 读取所有CSV文件
    dfs = []
    failed_files = []
    
    for file in file_paths:
        try:
            file_full_path = os.path.join(weatherdir, file)
            df = pd.read_csv(file_full_path)
            dfs.append(df)
            print(f"✓ 成功读取: {file} ({len(df)} 行)")
        except Exception as e:
            print(f"✗ 读取失败: {file} - {str(e)}")
            failed_files.append(file)
    
    if not dfs:
        print("没有成功读取任何文件")

    # 合并所有DataFrame
    try:
        combined_df = pd.concat(dfs, ignore_index=True)
        print(f"\n合并完成:")
        print(f"  - 总文件数: {len(dfs)}")
        print(f"  - 总行数: {len(combined_df)}")
        print(f"  - 总列数: {len(combined_df.columns)}")
        
        if failed_files:
            print(f"  - 失败文件: {failed_files}")
    except Exception as e:
        print(f"合并文件时出错: {str(e)}")
        raise
    return combined_df


def watherdata_filter(weatherdir,start_date_str, end_date_str ,file_prefix='weather_',file_suffix='.csv',mappingdir='./data/corrected_airport_mapping.json',outputdir='public', *, weather_data=None):
    combined_df = (_read_weather_csvs(weatherdir, file_prefix, file_suffix)
                   if weather_data is None else weather_data)
    
    filtered_df = combined_df[
    (combined_df['OBCC'].isin(airport_list))].copy()

    filtered_df = filtered_df[['CSRA_INSERT_DT', 'OBCC', 'O_DATE', 'O_TIME', 'RPT_CONTENT']]
    
    #metar报文
    metar_message = filtered_df[~filtered_df['RPT_CONTENT'].apply(lambda x:is_taf(x))]
    metar_message['RPT_CONTENT'] = metar_message['RPT_CONTENT'].apply(clean_metar_text)
    metar_message['RPT_CONTENT'] = metar_message['RPT_CONTENT'].apply(replace_24h_with_2359)
    metar_info = metar_message['RPT_CONTENT'].apply(extract_metar_info)
    metar_info = pd.DataFrame(metar_info.tolist())
    # 确保索引匹配 - 重置两个DataFrame的索引
    metar_message_clean = metar_message.reset_index(drop=True)
    metar_info_clean = metar_info.reset_index(drop=True)

    # 安全合并
    merge_data_with_weather = pd.concat([metar_message_clean, metar_info_clean], axis=1)
    merge_data_with_weather.drop(columns=['RPT_CONTENT'], inplace=True)
    df = merge_data_with_weather.copy()
    #风速处理
    kt_mask = df['风速单位'] == 'KT'
    df['风速'] = df['风速'].astype(float)
    df.loc[kt_mask, '风速'] = (df.loc[kt_mask, '风速'] * 0.514444).round(1)
    df.loc[kt_mask, '风速单位'] = 'MPS'
    df.drop(columns=['风速单位'], inplace=True)
    df['风速'] = df['风速'].fillna(df['风速'].mode()[0])
    df.drop(columns=['风向角度'], inplace=True)
    
    
    #风向处理
    #缺失值补充
    df['风向'] = df['风向'].fillna(df['风向'].mode()[0])
    
    #修改。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。
    all_wind_directions = ['E', 'ENE', 'ESE', 'N', 'NE', 'NNE', 'NNW', 'NW', 
                        'S', 'SE', 'SSE', 'SSW', 'SW', 'VRB', 'W', 'WNW', 'WSW']
    df['风向'] = pd.Categorical(df['风向'], categories=all_wind_directions)
    #修改。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。
    
    # 对风向进行独热编码
    wind_direction_dummies = pd.get_dummies(df['风向'], prefix='风向',dtype='bool')

    # 将独热编码后的列添加到DataFrame中
    df = pd.concat([df, wind_direction_dummies], axis=1)
    
    # 删除原始的风向列------------------------------可视化的时候注释，编码取消或者编码后删除编码列
    df.drop(columns=['风向'], inplace=True)


    #能见度处理
    df['能见度_m']=df['能见度'].apply(convert_visibility)
    df.drop(columns=['能见度'], inplace=True)
    #能见度_m列放到第六列
    df.insert(5, '能见度_m', df.pop('能见度_m'))
    #填充
    df['能见度_m'] = df['能见度_m'].fillna(df['能见度_m'].mode()[0])
    
    #温度处理
    df['温度'] = df['温度'].fillna(df['温度'].mode()[0])
    #露点温度处理
    df['露点温度'] = df['露点温度'].fillna(df['露点温度'].mode()[0])
    #气压
    df['气压'] = df['气压'].fillna(df['气压'].mode()[0])
    
    
    #天气无变化
    #对天气无变化进行one-hot编码
    code = ['天气无变化_1']
    df['天气无变化'] = pd.Categorical(df['天气无变化'], categories=code)
    one_hot =  pd.get_dummies(df['天气无变化'],dtype='bool')
    df = pd.concat([df, one_hot], axis=1)
    df.drop(columns=['天气无变化'], inplace=True)

    #天气强度
    # 进行独热编码
    #修改。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。
    all_weather_types = [ 'Descriptive.THUNDERSTORM',  'Descriptive.SHOWERS', 'Descriptive.SHALLOW', 'Descriptive.BLOWING', 'Descriptive.PATCHES','Descriptive.DRIFTING','Descriptive.PARTIAL','Descriptive.FREEZING']
    df['天气类型'] = pd.Categorical(df['天气类型'], categories=all_weather_types)
    #修改。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。
    one_hot = pd.get_dummies(df['天气类型'],dtype='bool')

    # 将结果与原 DataFrame 合并（可选，若需要关联数量信息）
    df = pd.concat([df, one_hot], axis=1)
    
    df.drop(columns=['天气强度'], inplace=True)#----------------------------------可视化的时候注释
    
    #去掉下面的
    df.drop(columns=['天气类型'], inplace=True)
    df.drop(columns=['短期变化趋势'], inplace=True)
    
    #云层type
    # 进行独热编码
    #修改。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。
    required_cloud_types = ['CB', 'TCU']
    df['云层0type'] = pd.Categorical(df['云层0type'], categories=required_cloud_types)
    #修改。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。
    
    one_hot = pd.get_dummies(df['云层0type'], dtype='bool')

    # 只保留 CB 和 TCU 列
    # selected_columns = one_hot[['CB', 'TCU']]

    # 将选定的列与原 DataFrame 合并
    result = pd.concat([df, one_hot], axis=1)
    result.drop(columns=['云层0type'], inplace=True)#----------------------------------可视化的时候注释
    
    #云层总量
    #修改。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。

    required_cloud_amounts = ['FEW', 'SCT', 'NSC', 'BKN', 'OVC']
    result['云层0总量'] = pd.Categorical(result['云层0总量'], categories=required_cloud_amounts)
    #修改。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。。

    one_hot = pd.get_dummies(result['云层0总量'], dtype='bool')
    result = pd.concat([result, one_hot], axis=1)
    result.drop(columns=['云层0总量'], inplace=True)#----------------------------------可视化的时候注释
    #云层高度
    result.drop(columns=['云层0高度'], inplace=True)
    
    # 应用函数合并时间
    result['时间'] = result.apply(lambda row: combine_date_time(row['O_DATE'], row['O_TIME']), axis=1)
    # 转换为datetime类型
    result['时间'] = pd.to_datetime(result['时间'])
    # 删除原始的 O_DATE 和 O_TIME 列
    result.drop(columns=['O_DATE', 'O_TIME'], inplace=True)
    # 将时间列移动到第一列位置
    time_col = result.pop('时间')
    result.insert(0, '时间', time_col)
    
    # 应用时间规整函数，规整到30分钟间隔
    result['时间'] = result['时间'].apply(lambda x: custom_round_time(x, minutes=30))
    print("开始数据去重处理...")
    print(f"去重前数据量: {len(result)} 条")

    # 检查是否存在重复数据
    duplicates_before = result.duplicated(subset=['时间', 'OBCC']).sum()
    print(f"重复数据条数: {duplicates_before} 条")

    if duplicates_before > 0:
        # 显示一些重复数据示例
        duplicate_examples = result[result.duplicated(subset=['时间', 'OBCC'], keep=False)].sort_values(['时间', 'OBCC']).head(10)

        
        # 去除重复数据，保留每个时间点每个机场的第一条记录
        result = result.drop_duplicates(subset=['时间', 'OBCC'], keep='first')
        
        print(f"\n去重后数据量: {len(result)} 条")
        print(f"删除了 {duplicates_before} 条重复数据")
    else:
        print("没有发现重复数据")

    # 验证去重结果
    duplicates_after = result.duplicated(subset=['时间', 'OBCC']).sum()
    print(f"\n验证: 去重后重复数据条数: {duplicates_after} 条")

    if duplicates_after == 0:
        print("✓ 去重成功！每个时间点每个机场现在只有一条数据")
    else:
        print("✗ 去重可能有问题，仍存在重复数据")

    # 检查数据覆盖情况
    unique_times = result['时间'].nunique()
    unique_airports = result['OBCC'].nunique()
    actual_total = len(result)

    print(f"\n数据覆盖情况:")
    print(f"唯一时间点数: {unique_times}")
    print(f"唯一机场数: {unique_airports}")
    print(f"实际数据量: {actual_total}")
    
    
    print("开始时区转换...")

    # 使用pytz库进行时区转换（必须安装pytz库）
    # 设定UTC时区
    utc = pytz.UTC
    # 设定北京时区（UTC+8）
    beijing_tz = pytz.timezone('Asia/Shanghai')

    # 首先将时间设为UTC时区
    result['时间'] = result['时间'].dt.tz_localize(utc)

    # 然后转换为北京时区
    result['时间'] = result['时间'].dt.tz_convert(beijing_tz)

    # 移除时区信息，只保留本地化的时间
    result['时间'] = result['时间'].dt.tz_localize(None)

    print(f"\n时间范围:")
    print(f"最早时间: {result['时间'].min()}")
    print(f"最晚时间: {result['时间'].max()}")

    # 定义时间范围
    start_time = pd.to_datetime(start_date_str)+timedelta(hours=8)
    end_time = pd.to_datetime(end_date_str)

    print(f"目标时间范围: {start_time} 到 {end_time}")

    # 筛选数据
    time_mask = (result['时间'] >= start_time) & (result['时间'] <= end_time)
    result = result[time_mask].copy()

    # 创建完整时间步：从5月1号8点到6月1号0点，排除5月9号8点30分到5月10号7点30分的时间段
    print("开始创建完整时间步...")


    # 定义排除的时间段（5月9号8点30分到5月10号7点30分）
    exclude_start = pd.to_datetime('2025-05-09 08:30:00')
    exclude_end = pd.to_datetime('2025-05-10 07:30:00')

    # 生成完整的时间序列（30分钟间隔）
    full_time_range = pd.date_range(start=start_time, end=end_time, freq='30min')

    # 排除指定时间段
    valid_times = full_time_range[~((full_time_range >= exclude_start) & (full_time_range <= exclude_end))]

    print(f"完整时间步数量: {len(full_time_range)}")

    # 获取所有机场代码
    all_airports = result['OBCC'].unique()

    # 创建完整的时间-机场组合
    complete_combinations = []
    for time_point in valid_times:
        for airport in all_airports:
            complete_combinations.append({'时间': time_point, 'OBCC': airport})

    complete_df = pd.DataFrame(complete_combinations)

    # 与现有数据合并，识别缺失数据
    merged_df = complete_df.merge(result, on=['时间', 'OBCC'], how='left')
    # 使用最近时间步数据填充缺失值
    print("\n开始填充缺失数据...")

    # 获取所有需要填充的列（除了时间和OBCC）
    fill_columns = [col for col in merged_df.columns if col not in ['时间', 'OBCC']]

    # 为每个机场分别处理数据填充
    filled_df = merged_df.copy()
    fill_stats = {'总填充记录': 0, '各机场填充统计': {}}

    for airport in all_airports:
        # 获取该机场的数据
        airport_mask = filled_df['OBCC'] == airport
        airport_data = filled_df[airport_mask].copy()
        
        # 按时间排序
        airport_data = airport_data.sort_values('时间')
        
        # 统计该机场缺失数据
        missing_in_airport = airport_data[fill_columns[0]].isna().sum()  # 使用第一个数据列作为参考
        
        if missing_in_airport > 0:
            print(f"处理机场 {airport}")
            # print(f"处理机场 {airport}: {missing_in_airport} 条缺失记录")
            # 对于每个缺失的记录，使用最近的有效时间步数据进行填充
            for idx in airport_data.index:
                if pd.isna(airport_data.loc[idx, fill_columns[0]]):  # 如果该记录缺失数据
                    current_time = airport_data.loc[idx, '时间']
                    
                    # 寻找最近的有效记录（向前查找）
                    valid_data = airport_data[airport_data[fill_columns[0]].notna()]
                    
                    if len(valid_data) > 0:
                        # 计算时间差，找到最近的记录
                        time_diffs = abs(valid_data['时间'] - current_time)
                        nearest_idx = valid_data.loc[time_diffs.idxmin()].name
                        
                        # 复制所有字段数据
                        for col in fill_columns:
                            filled_df.loc[idx, col] = airport_data.loc[nearest_idx, col]
                        
                        fill_stats['总填充记录'] += 1
            
            fill_stats['各机场填充统计'][airport] = missing_in_airport
    # 确保时间列排序
    filled_df_final = filled_df.sort_values(['时间', 'OBCC']).reset_index(drop=True)
    # 验证时间步完整性
    expected_records = len(valid_times) * len(all_airports)
    actual_records = len(filled_df_final)
    print(f"\n时间步完整性验证:")
    print(f"期望记录数: {expected_records}")
    print(f"实际记录数: {actual_records}")
    if expected_records == actual_records:
        print("✓ 时间步完整性验证通过！")
    else:
        print(f"记录数不匹配: {abs(expected_records - actual_records)}")
        
    
    
    #OBCC替换
    mapping = load_airport_mapping(mappingdir)
    # 替换起飞和到达机场代码为索引
    filled_df_final['OBCC'] = filled_df_final['OBCC'].map(mapping)
    
        #csv文件保存---------------------------------------------------------------------------------------
    filled_df_final.to_csv(f'{outputdir}/weather.csv', index=False, encoding='utf-8-sig')
    filled_df_final.to_json(f'{outputdir}/weather.json',orient='records', force_ascii=False)
    
    # 获取数据维度信息
    unique_times = sorted(filled_df_final['时间'].unique())
    unique_airports = sorted(filled_df_final['OBCC'].unique())

    # 获取特征列（排除时间和OBCC列）
    feature_columns = [col for col in filled_df_final.columns if col not in ['时间', 'OBCC','CSRA_INSERT_DT']]

    print(f"数据维度信息:")
    print(f"时间步数: {len(unique_times)}")
    print(f"机场数: {len(unique_airports)}")
    print(f"特征数: {len(feature_columns)}")
    print(f"目标数组维度: ({len(unique_times)}, {len(unique_airports)}, {len(feature_columns)})")

    print(f"\n特征列表 ({len(feature_columns)} 个):")
    for i, feature in enumerate(feature_columns):
        print(f"  {i:2d}: {feature}")

    # 初始化numpy数组
    weather_array = np.zeros((len(unique_times), len(unique_airports), len(feature_columns)))

    print(f"\n开始填充数组数据...")

    # 创建时间和机场的索引映射
    time_to_idx = {time: idx for idx, time in enumerate(unique_times)}
    airport_to_idx = {airport: idx for idx, airport in enumerate(unique_airports)}

    # 填充数组数据
    for _, row in filled_df_final.iterrows():
        time_idx = time_to_idx[row['时间']]
        airport_idx = airport_to_idx[row['OBCC']]
        
        # 填充特征数据
        for feature_idx, feature in enumerate(feature_columns):
            weather_array[time_idx, airport_idx, feature_idx] = row[feature]

    print(f"最终数组形状: {weather_array.shape}")

    # # 验证数组中是否有缺失值
    # nan_count = np.isnan(weather_array).sum()
    # inf_count = np.isinf(weather_array).sum()

    # print(f"\n数据质量检查:")
    # print(f"NaN 值数量: {nan_count}")
    # print(f"Inf 值数量: {inf_count}")

    # if nan_count == 0 and inf_count == 0:
    #     print("✓ 数组中没有缺失值或无穷大值")
    # else:
    #     print("数组中存在问题值，需要进一步处理")

    np.save(f'{outputdir}/weather_data.npy', weather_array)
    # # 测试加载保存的文件
    # print(f"\n验证保存的文件...")
    # loaded_array = np.load(output_filename)
    # print(f"加载的数组形状: {loaded_array.shape}")
    # print(f"数据完整性检查: {np.array_equal(weather_array, loaded_array)}")
def load_airport_mapping(mapping_file):
    """加载机场代码到索引的映射表"""
    with open(mapping_file, 'r', encoding='utf-8') as f:
        return json.load(f)
def select_best_record(group):
    if len(group) == 1:
        return group
    
    completeness = group.count(axis=1)
    max_completeness = completeness.max()
    best_records = group[completeness == max_completeness]
    return best_records.iloc[[0]]



def find_nearest_weather_data(airport, target_time, existing_data):
    """
    为指定机场和时间找到最近的天气数据
    """
    # 获取该机场的所有数据
    airport_data = existing_data[existing_data['OBCC'] == airport].copy()
    
    if len(airport_data) == 0:
        return None
    
    # 计算时间差的绝对值
    airport_data['time_diff'] = abs((airport_data['完整时间点'] - target_time).dt.total_seconds())
    
    # 找到时间差最小的记录
    nearest_record = airport_data.loc[airport_data['time_diff'].idxmin()]
    
    return nearest_record


def combine_date_time(date_val, time_val):
    """
    合并日期和时间为标准datetime格式
    
    参数:
        date_val: 日期值(如 20250501)
        time_val: 时间值(如 1130 表示11:30)
    
    返回:
        datetime字符串格式 (如 '2025-05-01 11:30:00')
    """
    # 处理日期部分 (YYYYMMDD -> YYYY-MM-DD)
    date_str = str(int(date_val))
    if len(date_str) == 8:
        year = date_str[:4]
        month = date_str[4:6]
        day = date_str[6:8]
        formatted_date = f"{year}-{month}-{day}"
    else:
        return None
    
    # 处理时间部分 (HHMM -> HH:MM:00)
    time_val = int(time_val)
    if time_val == 0:
        # 时间为0表示00:00
        formatted_time = "00:00:00"
    else:
        # 将时间转为4位字符串（补零）
        time_str = f"{time_val:04d}"
        hour = time_str[:2]
        minute = time_str[2:4]
        formatted_time = f"{hour}:{minute}:00"
    
    return f"{formatted_date} {formatted_time}"



def convert_visibility(visibility_str):
    """
    处理包含 SM（英里）、m（米）、km（千米）的能见度，统一转换为整数米并去除单位，且超过 9999m 的值取 9999

    参数:
        visibility_str: 能见度字符串（如"1/4SM", "1 1/2SM", "400m", "10km"等）

    返回:
        整数米数，无效值返回 None
    """
    if pd.isna(visibility_str):
        return None

    s = str(visibility_str).strip()

    # 1. 处理 SM 单位（1SM = 1609.344 米）
    if 'SM' in s:
        value_str = re.sub(r'SM', '', s).strip()
        integer = 0.0
        fraction_part = value_str

        # 分离整数和分数（如"1 1/2"）
        if ' ' in value_str:
            integer_part, fraction_part = value_str.split()
            integer = float(integer_part)

        # 解析分数（如"1/4"）或纯整数（如"5"）
        if '/' in fraction_part:
            numerator, denominator = fraction_part.split('/')
            fraction = float(numerator) / float(denominator)
        else:
            fraction = float(fraction_part) if fraction_part else 0.0

        total_meters = (integer + fraction) * 1609.344
        result = int(round(total_meters))
    # 2. 处理 km 单位（1km = 1000 米）
    elif 'km' in s.lower():
        # 提取数字（支持整数/小数，如"10km"、"2.5KM"）
        num_match = re.search(r'(\d+\.?\d*)', s)
        if num_match:
            km_value = float(num_match.group(1))
            result = int(round(km_value * 1000))
        else:
            return None
    # 3. 处理 m 单位（直接转换为整数米）
    elif 'm' in s.lower():
        num_match = re.search(r'(\d+\.?\d*)', s)
        if num_match:
            result = int(round(float(num_match.group(1))))
        else:
            return None
    # 其他无效格式
    else:
        return None

    if result > 9999:
        return 9999
    else:
        return result

def round_to_nearest_half_hour(dt):
    """将时间匹配到最近的半小时整点"""
    if pd.isna(dt):
        return dt
    
    minutes = dt.minute
    
    if minutes <= 15:
        new_minute = 0
        new_hour = dt.hour
    elif minutes <= 45:
        new_minute = 30
        new_hour = dt.hour
    else:
        new_minute = 0
        new_hour = dt.hour + 1
        if new_hour >= 24:
            new_hour = 0
            dt = dt + timedelta(days=1)

    return dt.replace(hour=new_hour, minute=new_minute, second=0, microsecond=0)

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
