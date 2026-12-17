"""End-to-end flight scheduling pipeline using DQN and GNN."""
import argparse
import warnings
import sys
import os

# 确保可以导入同目录的 scheduling_test.py
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scheduling_test import run_scheduling_inference
from recovery_identity import with_recovery_ids
from weather_risk import calculate_risk, obcc_name_to_id_map
warnings.filterwarnings("ignore")

import sys
import pathlib
import itertools
import pickle
import pandas as pd
import networkx as nx
import numpy as np
import scipy.stats as st
from tqdm import tqdm
from geopy.distance import geodesic

# Import new training functions
from ppo_gnn.train_flight import train_dqn_gnn_real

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

# Define project paths relative to this file so the pipeline can be launched
# from any working directory.
MODULE_DIR = pathlib.Path(__file__).resolve().parent
SERVER_DIR = MODULE_DIR.parent
DATA = MODULE_DIR / "Data"
RAW = DATA / "raw"
PUBLIC = SERVER_DIR / "public"
PROC = DATA / "proc"
LOGS = MODULE_DIR / "results/logs"
TABLES = MODULE_DIR / "results/tables"
for _directory in (PROC, LOGS, TABLES):
    _directory.mkdir(parents=True, exist_ok=True)

# --- Configuration for the Flight Scheduling Problem ---
# Path to the main data file, assuming it's in the raw data directory
FLIGHTS_DATA_CSV = RAW / "航班运行数据.xlsx"
WEATHER_DATA_CSV = PUBLIC / "weather.csv"
AIRPORT_DB_CSV = RAW / "airports.csv"
FILTERED_FLIGHTS_CSV = PROC / "filtered_flights.csv"

# Output path for the processed dynamic graph
# This is now defined within the main pipeline function
# DYNAMIC_GRAPH_PKL = PROC / "dynamic_flight_network.pkl"
ROUTES_OUTPUT_FILE = PROC / "routes.csv"

# Methods to run and compare
METHODS = ["dqn_gnn"] 
# Seeds for experiment reproducibility
SEEDS = [99]


def _estimate_capacity(departure: pd.Series, arrival: pd.Series) -> float:
    """Estimate a conservative half-hour capacity from observed traffic."""
    demand = departure.add(arrival, fill_value=0).dropna()
    demand = demand[demand > 0]
    if demand.empty:
        return 10.0
    return float(max(10.0, np.ceil(demand.quantile(0.9))))


def _load_flight_data() -> pd.DataFrame:
    """Load the richest available flight source.

    The public flight.csv is a display subset (currently ZGGG departures only),
    so it must not be preferred when the raw workbook is available.
    """
    if FLIGHTS_DATA_CSV.exists():
        if FLIGHTS_DATA_CSV.suffix.lower() == ".csv":
            return pd.read_csv(FLIGHTS_DATA_CSV, dtype={'recovery_id': 'string', '唯一序列号': 'string'})
        return pd.read_excel(FLIGHTS_DATA_CSV, dtype={'唯一序列号': 'string'})
    if FILTERED_FLIGHTS_CSV.exists():
        return pd.read_csv(FILTERED_FLIGHTS_CSV, dtype={'recovery_id': 'string', '唯一序列号': 'string'})
    raise FileNotFoundError(
        f"No full flight data found at {FLIGHTS_DATA_CSV} or {FILTERED_FLIGHTS_CSV}"
    )

# --- 1. Data Preprocessing and Graph Building ---

def _preprocess_and_build_graph(target_date: str, dynamic_graph_path: pathlib.Path):
    """
    Handles all data preprocessing steps and builds the final dynamic graph.
    This function replaces the old `download_data` and `build_graph`.
    """
    PROC.mkdir(parents=True, exist_ok=True)
    
    # Check for necessary raw data files
    # --- Step 1: Create airports.csv and routes.csv from main flight data ---
    print("● Step 1: Processing airports and routes...")
    all_flights_df = with_recovery_ids(_load_flight_data())
    all_flights_df['计划离港时间'] = pd.to_datetime(all_flights_df['计划离港时间'])
    all_flights_df['计划到港时间'] = pd.to_datetime(all_flights_df['计划到港时间'])
    daily_flights = all_flights_df[all_flights_df['计划离港时间'].dt.date == pd.to_datetime(target_date).date()].copy()
    
    all_airport_codes = airport_list
    daily_flights_filtered = daily_flights[
        daily_flights['计划起飞站四字码'].isin(airport_list) &
        daily_flights['计划到达站四字码'].isin(airport_list)
    ].copy()
    print(f"在 {target_date}，共有 {len(daily_flights_filtered)} 个在核心机场间运行的航班。")
    
    airport_db = pd.read_csv(AIRPORT_DB_CSV)
    # Filter the database for the airports we actually use
    airports_df = airport_db[airport_db['icao_code'].isin(all_airport_codes)][['icao_code', 'lat', 'lon']]
    airports_df.to_csv(PROC / "airports.csv", index=False)
    
    # --- 2. 生成 routes.csv ---
    print("\n处理航线数据...")

    print(f"加载白名单机场列表从: {all_airport_codes}")
    
    allowed_airports_set = set(all_airport_codes)

    routes_df = daily_flights[['计划起飞站四字码', '计划到达站四字码']].copy()
    routes_df.rename(columns={'计划起飞站四字码': 'origin', '计划到达站四字码': 'destination'}, inplace=True)
    routes_df.dropna(inplace=True)

    print("正在根据机场白名单过滤航线...")
    original_route_count = len(routes_df)

    routes_df = routes_df[
        routes_df['origin'].isin(allowed_airports_set) & 
        routes_df['destination'].isin(allowed_airports_set)
    ]

    print(f"过滤完成。从 {original_route_count} 条航线中保留了 {len(routes_df)} 条。")

    routes_df.drop_duplicates(inplace=True)

    routes_df.to_csv(ROUTES_OUTPUT_FILE, index=False)
    print(f"✓ 成功保存 {len(routes_df)} 条核心网络内的唯一航线到: {ROUTES_OUTPUT_FILE}")

    # --- Step 2: Create traffic_timeseries.csv ---
    print("● Step 2: Processing traffic timeseries...")
    time_slots = pd.to_datetime(pd.date_range(start=target_date, periods=48, freq="30min"))
    columns = [f"{ap}_dep" for ap in airport_list] + [f"{ap}_arr" for ap in airport_list]
    traffic_timeseries_df = pd.DataFrame(0, index=time_slots, columns=columns)


    print("正在为所有核心机场计算流量时间序列...")
    for station, clock, suffix in [('计划起飞站四字码', '计划离港时间', '_dep'),
                                   ('计划到达站四字码', '计划到港时间', '_arr')]:
        counts = daily_flights_filtered.groupby(
            [daily_flights_filtered[clock].dt.floor('30min'), station]
        ).size().unstack(fill_value=0).add_suffix(suffix)
        traffic_timeseries_df.update(counts)
    traffic_timeseries_df = traffic_timeseries_df.astype(int)

    traffic_timeseries_df.to_csv( PROC / "traffic_timeseries.csv")
    print("✓ Traffic timeseries created.")

    # --- Step 3: Create risk_timeseries.csv ---
    # (This is a simplified version; a real implementation would be more complex)
    print("● Step 3: Processing weather risk timeseries...")
    weather_df = pd.read_csv(WEATHER_DATA_CSV)
    weather_df['时间'] = pd.to_datetime(weather_df['时间'])

    obcc_map = {v: k for k, v in obcc_name_to_id_map.items()} # obcc_name_to_id_map 是你的映射
    weather_df['airport_code'] = weather_df['OBCC'].map(obcc_map)

    airport_risks = {}

    unique_airports = weather_df['airport_code'].unique()

    for airport_code in unique_airports:
        df_ap = weather_df[weather_df['airport_code'] == airport_code].copy()
        
        df_ap.set_index('时间', inplace=True)
        
        df_ap.sort_index(inplace=True)

        df_ap = df_ap[~df_ap.index.duplicated(keep='last')]

        df_ap['risk'] = [calculate_risk(row) for row in df_ap.to_dict('records')]

        risk_ts = df_ap['risk'].resample('30min').ffill()
        # Do not back-fill from future observations. Missing past values are
        # represented as no known risk (0) until a real observation arrives.
        risk_ts = risk_ts.reindex(time_slots).ffill().fillna(0.0)
        
        airport_risks[airport_code] = risk_ts


    no_risk = np.zeros(len(time_slots))
    risk_timeseries_df = pd.DataFrame({
        f"{u}-{v}": np.maximum(airport_risks.get(u, no_risk), airport_risks.get(v, no_risk))
        for u, v in routes_df.itertuples(index=False, name=None)
    }, index=time_slots)
    risk_timeseries_df.to_csv(PROC / "risk_timeseries.csv")
    print("✓ Weather risk timeseries created (using placeholder logic).")

    # --- Step 4: Assemble final dynamic graph ---
    print("\n● Step 4: Assembling final dynamic graph...")
    G = nx.Graph()
    traffic_df = traffic_timeseries_df
    traffic_df.index = traffic_df.index.strftime('%Y-%m-%d %H:%M:%S')
    
    risk_timeseries_df.index = risk_timeseries_df.index.strftime('%Y-%m-%d %H:%M:%S')

    time_slot_keys_str = [ts.strftime('%Y-%m-%d %H:%M:%S') for ts in time_slots]
    
    # Add nodes
    for _, row in airports_df.iterrows():
        ap = row['icao_code']
        if ap in traffic_df.columns.str.split('_').str[0]:
            capacity = _estimate_capacity(
                traffic_df[f"{ap}_dep"],
                traffic_df[f"{ap}_arr"],
            )
            G.add_node(ap, pos=(row['lon'], row['lat']),
                       capacity=capacity,
                       departure_traffic=traffic_df[f"{ap}_dep"].to_dict(),
                       arrival_traffic=traffic_df[f"{ap}_arr"].to_dict())
    
    # Add edges
    for _, row in routes_df.iterrows():
        u, v = row['origin'], row['destination']
        if G.has_node(u) and G.has_node(v):
            dist = geodesic(G.nodes[u]['pos'][::-1], G.nodes[v]['pos'][::-1]).km
            route_key = f"{u}-{v}"

            risk_series = risk_timeseries_df.get(route_key)
            if risk_series is not None:
                risk_dict = risk_series.to_dict()
            else:
                risk_dict = {key: 0.0 for key in time_slot_keys_str}

            G.add_edge(u, v, distance=dist, weather_risk=risk_dict)
            
    with open(dynamic_graph_path, "wb") as f:
        pickle.dump(G, f)
    print(f"✓ Dynamic graph saved to {dynamic_graph_path}")

    if not FILTERED_FLIGHTS_CSV.exists():
        print("● Loading and filtering flight data to match the graph...")
        with open(dynamic_graph_path, "rb") as f:
            G = pickle.load(f)
        
        valid_airports = set(G.nodes())

        original_flight_count = len(all_flights_df)
        filtered_flights_df = all_flights_df[
            all_flights_df['计划起飞站四字码'].isin(valid_airports) &
            all_flights_df['计划到达站四字码'].isin(valid_airports)
        ].copy() 
        filtered_flight_count = len(filtered_flights_df)
        
        print(f"✓ Flights filtered: {original_flight_count} -> {filtered_flight_count} (flights with both ends in the graph)")
        
        filtered_flights_df.to_csv(FILTERED_FLIGHTS_CSV, index=False)

    return all_flights_df

# --- 2. Experiment Execution ---

def run_all(methods: list, seeds: list, dynamic_graph_path: pathlib.Path):
    
    rows = []
    # Loop over methods (dqn_gnn, dqn) and seeds
    for m, s in itertools.product(methods, seeds):
        print(f"▶ Running method='{m}' with seed={s}")
        try:
            # Select the correct training function
            if m == "dqn_gnn":
                metrics = train_dqn_gnn_real(str(dynamic_graph_path), str(FILTERED_FLIGHTS_CSV), s)
            
            print(f"✓ Metrics for {m} seed={s}: {metrics}")
            row = dict(method=m, seed=s, **metrics)
            rows.append(row)
            pd.DataFrame([row]).to_csv(LOGS / f"{m}_{s}.csv", index=False)

        except Exception as e:
            print(f"✗ FAILED: {m} seed={s} failed: {e}")
            import traceback
            traceback.print_exc()
            # Log failure with new metric names
            row = dict(method=m, seed=s, delay=np.inf, congestion=np.inf, success_rate=0, time=0)
            rows.append(row)

    return pd.DataFrame(rows)

# --- 3. 新增的验证阶段函数 ---
# --- 3. 修改后的验证与分析阶段函数 ---
def run_validation_and_analysis(
    validation_scenario: dict,
    best_model_path_str: str,
    dynamic_graph_path: pathlib.Path,
    observation_version: int = 1,
):
    """
    在训练结束后，使用最优模型进行推理，并立即对结果进行高级分析。
    """
    print("\n" + "#"*60)
    print("          进入最终验证与分析阶段")
    print("#"*60)

    # 从场景中提取目标日期和机场，以供分析模块使用
    target_day_for_analysis = pd.to_datetime(validation_scenario['start_time']).strftime('%Y-%m-%d')
    target_airport_for_analysis = validation_scenario['closed_airport']

    # --- b. 找到最优模型的路径 ---
    best_model_path = pathlib.Path(best_model_path_str)
    
    if not best_model_path.exists():
        print(f"警告：找不到最优模型 '{best_model_path}'。跳过验证与分析阶段。")
        return

    # --- c. 调用推理函数 ---
    # 推理函数会生成 schedule.csv 文件
    inference_success = run_scheduling_inference(
        scenario=validation_scenario,
        model_path=str(best_model_path),
        graph_path=str(dynamic_graph_path),
        flights_path=str(FILTERED_FLIGHTS_CSV),
        observation_version=observation_version,
    )

    # --- d. 如果推理成功，则立即调用分析函数 ---
    if inference_success:
        print("\n推理完成，即将开始自动化评估分析...")
        from evaluate import run_evaluation_analysis
        run_evaluation_analysis(
            target_day=target_day_for_analysis,
            target_airport=target_airport_for_analysis
        )
    else:
        print("推理失败，跳过评估分析。")


# --- Main Execution Block ---

def run_flight_pipeline(
    target_date: str = '2025-05-21',
    force_rebuild: bool = False,
    methods: list = ['dqn_gnn'],
    seeds: list = [99],
    val_airport: str = 'ZGGG',
    val_start_time: str = '2025-05-21 16:00:00',
    val_end_time: str = '2025-05-21 18:00:00',
    val_model_path: str = str(MODULE_DIR / "results/models/dqn_gnn_99.zip"),
    run_training: bool = False,
    observation_version: int = None,
):
    """
    端到端的航班智能调度流水线主函数。
    可被后端服务直接调用。

    :param target_date: 用于构建动态图和筛选航班的目标日期 ('YYYY-MM-DD')。
    :param force_rebuild: 如果为True，则强制重新构建图文件。
    :param methods: 要运行的训练方法列表。
    :param seeds: 用于训练的随机种子列表。
    :param val_airport: 验证场景中被关闭的机场四字码。
    :param val_start_time: 验证场景的开始时间 ('YYYY-MM-DD HH:MM:SS')。
    :param val_end_time: 验证场景的结束时间 ('YYYY-MM-DD HH:MM:SS')。
    :param val_model_path: 用于最终验证的模型文件路径。
    :param run_training: 是否执行训练阶段的标志。
    :param observation_version: 1 兼容旧模型，2 使用优化后的观测；None 时按是否训练自动选择。
    :return: (bool, str) 元组，表示成功状态和消息。
    """
    try:
        if observation_version is None:
            observation_version = 2 if run_training else 1
            
        # 1. 构建图
        # 动态图路径根据目标日期动态生成，以避免混淆
        dynamic_graph_path = PROC / f"dynamic_flight_network_{target_date}.pkl"
        
        if force_rebuild or not dynamic_graph_path.exists():
            print(f"动态图不存在或被强制重建，开始为日期 {target_date} 进行预处理...")
            _preprocess_and_build_graph(
                target_date=target_date, 
                dynamic_graph_path=dynamic_graph_path
            )
        else:
            print(f"✓ 使用已存在的动态图: {dynamic_graph_path}")
            
        # 2. 运行所有实验 (可选)
        if run_training:
            print("\n--- 开始训练阶段 ---")
            run_all(
                methods=methods, 
                seeds=seeds, 
                dynamic_graph_path=dynamic_graph_path
            )
        else:
            print("\n--- 跳过训练阶段 ---")
        
        # 3. 运行最终的验证与分析
        print("\n--- 开始验证与分析阶段 ---")
        validation_scenario = {
            'closed_airport': val_airport,
            'start_time': val_start_time,
            'end_time': val_end_time
        }
        print(f"validation_scenario----------------------------------------------{validation_scenario}")
        run_validation_and_analysis(
            validation_scenario=validation_scenario,
            best_model_path_str=val_model_path,
            dynamic_graph_path=dynamic_graph_path,
            observation_version=observation_version,
        )
        
        print("\n✓✓✓ 航班调度流水线成功完成 ✓✓✓")
        return True, "流水线成功完成。"
        
    except Exception as e:
        error_msg = f"流水线失败: {e}"
        print(f"\n✗✗✗ {error_msg} ✗✗✗")
        import traceback
        traceback.print_exc()
        return False, error_msg

if __name__ == "__main__":
    # 这是一个如何从另一个Python脚本调用此流水线的示例。
    # 您可以根据需要修改这些参数。
    
    print("开始执行航班调度流水线...")
    
    # 场景一：运行完整的预处理和验证分析，使用默认模型，不进行训练。
    success, message = run_flight_pipeline(
        target_date='2025-05-21',
        force_rebuild=False,  # 设置为 True 可强制重建数据
        run_training=False,  # 我们跳过训练，直接使用已有模型
        val_airport='ZGGG',
        val_start_time='2025-05-21 16:00:00',
        val_end_time='2025-05-21 18:00:00',
        val_model_path=str(MODULE_DIR / "results/models/dqn_gnn_99.zip")
    )
    
    # print(f"\n执行结果: {message}")

    # 场景二：如果您想重新训练模型，可以这样做：
    # print("\n开始执行包含训练的流水线...")
    # success_train, message_train = run_flight_pipeline(
    #     target_date='2025-05-21',
    #     force_rebuild=False,
    #     run_training=True,  # 启用训练
    #     methods=['dqn_gnn'],
    #     seeds=[99],
    #     # 训练后，使用新训练出的最优模型进行验证
    #     val_airport='ZGGG',
    #     val_start_time='2025-05-21 16:00:00',
    #     val_end_time='2025-05-21 18:00:00',
    #     val_model_path='results/models/dqn_gnn_99.zip' # 假设这是训练产出的模型
    # )
    # print(f"\n训练流水线执行结果: {message_train}")
