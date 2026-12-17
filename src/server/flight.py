import pandas as pd
import json
import numpy as np
import os
import pathlib
public_folder = "public"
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

def load_airport_mapping(mapping_file):
    """加载机场代码到索引的映射表"""
    with open(mapping_file, 'r', encoding='utf-8') as f:
        return json.load(f)
#过滤出112个机场的航班数据
def filter_flight(data,mapping_file,start_date='2025-05-01 00:00:00', end_date='2025-05-31 23:30:00',output_dir=public_folder):
    df_filtered = data[data['计划起飞站四字码'].isin(airport_list)]
    df_filtered = df_filtered[df_filtered['计划到达站四字码'].isin(airport_list)]
    #删除不需要的字段
    df_filtered=df_filtered.drop(columns=['机尾号', '航班号', '机型', '性质','计划起飞站三字码','实际起飞站四字码','实际到达站四字码','实际起飞时间','实际落地时间','原计划离港时间','调时航班标识','取消时间','唯一序列号','计划地面航程_Mile','实际航程_Mile','计划航段时间\n（24年同航季平均值）','实际航段时间\n（24年同航季平均值）','实际平均过站时间','计划平均过站时间','Unnamed: 25'],errors='ignore')
    
    mapping = load_airport_mapping(mapping_file )
    # 替换起飞和到达机场代码为索引
    df_filtered['计划起飞站四字码'] = df_filtered['计划起飞站四字码'].map(mapping)
    df_filtered['计划到达站四字码'] = df_filtered['计划到达站四字码'].map(mapping)
    

    
    # 过滤无效机场（映射表中不存在的代码）
    invalid = df_filtered[(df_filtered['计划起飞站四字码'].isna()) | (df_filtered['计划到达站四字码'].isna())]
    if not invalid.empty:
        print(f"警告：航班数据中存在{len(invalid)}条无效机场代码记录，已过滤")
        print(f"过滤前数据量: {len(df_filtered)}")
        df_filtered = df_filtered.dropna(subset=['计划起飞站四字码', '计划到达站四字码'])
        print(f"过滤后数据量: {len(df_filtered)}")
    else:
        print(f"所有航班数据都有效，数据量: {len(df_filtered)}")

    #数据时间范围。要求为半小时的或整点
    start_date = pd.to_datetime(start_date)
    end_date = pd.to_datetime(end_date)
    all_times = pd.date_range(start=start_date, end=end_date, freq='30min')
    
    #过滤5.9
    # 排除5月9日的数据（与天气数据处理逻辑一致）
    mask = (all_times >= '2025-05-09 08:30:00') & (all_times <= '2025-05-10 07:30:00')
    all_times = all_times[~mask]  # 与天气数据的时间步完全一致
        
    time_steps = len(all_times)#时间步长度
    #保存时间步
    np.save(f"{output_dir}/time_steps.npy", all_times)
    print(f"时间步长度: {time_steps}")
    # 过滤5.9
    # 排除5月9日的数据（与天气数据处理逻辑一致）
    
    time_columns = ['计划离港时间', '计划到港时间', '实际离港时间', '实际到港时间']
    for col in time_columns:
        df_filtered[col] = pd.to_datetime(df_filtered[col], errors='coerce')  # 转换并处理无效时间
        
    
    # ----------------------
    # 4. 初始化三维矩阵 [时间步数, 机场数, 4个特征]
    #    特征顺序：[计划到达流量, 计划起飞流量, 实际到达流量, 实际起飞流量]
    # ----------------------
    flight_matrix = np.zeros((time_steps, 112, 4), dtype=int)

    # 创建时间到索引的映射
    time_to_idx = {time: idx for idx, time in enumerate(all_times)}

    # ----------------------
    # 5. 填充矩阵 - 计划航班
    # ----------------------
    for _, row in df_filtered.iterrows():
        # 计划起飞
        dep_airport = row['计划起飞站四字码']
        dep_time = row['计划离港时间']
        
        if pd.notna(dep_time):  # 确保时间有效
            # 向下取整到最近的半小时时间步
            dep_time_floor = dep_time.floor('30min')
            # 检查是否在有效时间范围内且机场匹配
            if dep_time_floor in time_to_idx:
                time_idx = time_to_idx[dep_time_floor]
                airport_idx = dep_airport-1
                flight_matrix[time_idx, airport_idx, 1] += 1  # 计划起飞流量
        
        # 计划到达
        arr_airport = row['计划到达站四字码']
        arr_time = row['计划到港时间']
        
        if pd.notna(arr_time):  # 确保时间有效
            arr_time_floor = arr_time.floor('30min')
            if arr_time_floor in time_to_idx :
                time_idx = time_to_idx[arr_time_floor]
                airport_idx = arr_airport-1
                flight_matrix[time_idx, airport_idx, 0] += 1  # 计划到达流量
                
        
    # ----------------------
    # 6. 填充矩阵 - 实际航班
    # ----------------------
    for _, row in df_filtered.iterrows():
        # 实际起飞
        if pd.notna(row['实际离港时间']):
            dep_airport = row['计划起飞站四字码']
            act_dep_time = row['实际离港时间']
            
            act_dep_time_floor = act_dep_time.floor('30min')
            if act_dep_time_floor in time_to_idx :
                time_idx = time_to_idx[act_dep_time_floor]
                airport_idx = dep_airport-1
                flight_matrix[time_idx, airport_idx, 3] += 1  # 实际起飞流量
        
        # 实际到达
        if pd.notna(row['实际到港时间']):
            arr_airport = row['计划到达站四字码']
            act_arr_time = row['实际到港时间']
            
            act_arr_time_floor = act_arr_time.floor('30min')
            if act_arr_time_floor in time_to_idx :
                time_idx = time_to_idx[act_arr_time_floor]
                airport_idx = arr_airport-1
                flight_matrix[time_idx, airport_idx, 2] += 1  # 实际到达流量

    
    np.save(f"{output_dir}/flight_matrix.npy", flight_matrix)#计划到达流量,计划起飞流量,实际到达流量,实际起飞流量
    data = data[data['计划起飞站四字码'] == "ZGGG"]
    data.to_csv(f'{output_dir}/flight.csv', index=False, encoding='utf-8-sig')
    # 将data存为json文件
    data.to_json(f'{output_dir}/flight.json', orient='records', force_ascii=False)
    print(f"航班数据矩阵形状: {flight_matrix.shape}")
    

