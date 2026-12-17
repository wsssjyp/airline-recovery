# dqn_gnn/inference_runner.py

import pickle
import hashlib
from time import perf_counter
import torch
import pandas as pd
import argparse
import sys
from pathlib import Path
from typing import Dict, List
import os
from stable_baselines3 import DQN

# 修正导入路径，假设 inference_runner.py 在 dqn_gnn 目录下
from ppo_gnn.env_flight import FlightSchedulerEnv

MODULE_DIR = Path(__file__).resolve().parent

# ==============================================================================
#                             --- 辅助函数 ---
# ==============================================================================
def format_planning_board(planning_board: Dict, airports: List, time_slots: pd.DatetimeIndex) -> pd.DataFrame:
    """将 planning_board 字典转换为格式化的 DataFrame。"""
    # (此函数无需修改)
    print("\n--- Formatting Final Planning Board ---")
    records = []
    time_slot_keys_str = [t.strftime('%Y-%m-%d %H:%M:%S') for t in time_slots]
    for airport_code in airports:
        if airport_code in planning_board:
            airport_data = planning_board[airport_code]
            for time_str in time_slot_keys_str:
                departure_traffic = airport_data['departure_traffic'].get(time_str, 0)
                arrival_traffic = airport_data['arrival_traffic'].get(time_str, 0)
                if departure_traffic > 0 or arrival_traffic > 0:
                    records.append({
                        'Airport': airport_code, 'Time': pd.to_datetime(time_str),
                        'Departure_Traffic': departure_traffic, 'Arrival_Traffic': arrival_traffic,
                        'Total_Traffic': departure_traffic + arrival_traffic
                    })
    if not records: return pd.DataFrame()
    df = pd.DataFrame(records).set_index(['Airport', 'Time']).sort_index()
    print("✓ Planning board formatted successfully.")
    return df

@torch.inference_mode()
def _run_single_episode(trained_model, env_creator, timings):
    """
    (内部函数) 运行一个完整的调度循环并返回结果。
    """
    raw_env = env_creator()
    obs, _ = raw_env.reset()
    
    if raw_env.backlog_flights.empty:
        print("警告: 此场景没有需要重新调度的航班。")
        raw_env.close()
        return pd.DataFrame(), 0.0, raw_env.planning_board # 返回空的调度计划

    done = False
    total_reward = 0
    schedule = []
    decisions = 0
    predict_seconds = 0.0
    while not done:
        before = perf_counter()
        action, _ = trained_model.predict(obs, deterministic=True)
        predict_seconds += perf_counter() - before
        decisions += 1
        obs, reward, terminated, truncated, info_dict = raw_env.step(int(action.item()))
        done = terminated or truncated
        total_reward += reward
        if info_dict.get("schedule_info"):
            schedule.append(info_dict["schedule_info"])
    
    final_planning_board = raw_env.planning_board
    raw_env.close()
    timings.update(decisions=decisions, predict_ms=round(predict_seconds * 1000, 2))
    return pd.DataFrame(schedule), total_reward, final_planning_board

# ==============================================================================
#         --- 核心可调用函数 (这是 flight_pipeline.py 将要导入的) ---
# ==============================================================================
def run_scheduling_inference(
    scenario: Dict,
    model_path: str,
    graph_path: str,
    flights_path: str,
    observation_version: int = 1,
    model_cache=None,
    timings=None,
) -> bool:
    """
    为给定的场景加载模型和数据，运行航班调度，并保存结果。
    """
    print("\n" + "="*50)
    print("          启动航班智能调度推理程序")
    print("="*50)
    
    # --- 1. 路径和数据加载 ---
    MODEL_PATH = Path(model_path)
    GRAPH_PATH = Path(graph_path)
    FLIGHTS_PATH = Path(flights_path)
    
    if not all([MODEL_PATH.exists(), GRAPH_PATH.exists(), FLIGHTS_PATH.exists()]):
        print(f"错误：一个或多个必需的文件不存在。请检查路径:\n- 模型: {MODEL_PATH}\n- 图: {GRAPH_PATH}\n- 航班: {FLIGHTS_PATH}")
        return False

    with open(GRAPH_PATH, "rb") as f: dynamic_graph = pickle.load(f)
    all_flights_df = pd.read_csv(FLIGHTS_PATH, dtype={'recovery_id': 'string', '唯一序列号': 'string'})
    all_flights_df['计划离港时间'] = pd.to_datetime(all_flights_df['计划离港时间'])
    all_flights_df['计划到港时间'] = pd.to_datetime(all_flights_df['计划到港时间'])
    timings = {} if timings is None else timings
    before = perf_counter()
    # Cases copy the same checkpoint to different paths. Keep at most one model
    # per sequential worker and invalidate it on any checkpoint byte change.
    digest = hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest()
    model = model_cache.get(digest) if model_cache is not None else None
    timings['model_hit'] = model is not None
    if model is None:
        if model_cache is not None:
            model_cache.clear()
        model = DQN.load(MODEL_PATH)
        if model_cache is not None:
            model_cache[digest] = model
    timings['model_ms'] = round((perf_counter() - before) * 1000, 2)
    print("✓ 模型和数据加载成功!")

    # --- 2. 场景配置 ---
    print("\n--- 配置的调度场景 ---")
    print(f"  机场: {scenario['closed_airport']}")
    print(f"  开始时间: {scenario['start_time']}")
    print(f"  结束时间: {scenario['end_time']}")

    env_creator = lambda: FlightSchedulerEnv(
        dynamic_graph,
        all_flights_df,
        initial_scenario=scenario,
        observation_version=observation_version,
    )
    
    # --- 3. 运行推理并获取结果 ---
    before = perf_counter()
    schedule_df, total_reward, final_board = _run_single_episode(model, env_creator, timings)
    timings['episode_ms'] = round((perf_counter() - before) * 1000, 2)
    
    # --- 4. 保存结果 ---
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) )   # 指向 airline-vue 根目录
    public_folder = os.path.join(os.environ.get('AIRLINE_RESULT_DIR', os.path.join(BASE_DIR, 'public')), 'DQN')
    os.makedirs(public_folder, exist_ok=True)
    if schedule_df.empty:
        schedule_df = pd.DataFrame(columns=['flight_id', 'original_time', 'new_time', 'action'])
    print(public_folder)
    schedule_path = f"{public_folder}/schedule.csv"
    schedule_df.to_csv(schedule_path, index=False)
    schedule_df.to_json(f"{public_folder}/schedule.json", orient="records", force_ascii=False)
    
    print("\n--- 推理完成 ---")
    print("生成的调度计划:")
    print(schedule_df.to_string())
    print(f"\n此场景的总奖励: {total_reward:.2f}")
    print(f"✓ 调度计划已保存至: {schedule_path}")

    return True

# ==============================================================================
#               --- 命令行独立运行入口 ---
# ==============================================================================
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="使用训练好的模型，对指定的航班延误场景进行智能调度。")
    parser.add_argument("--airport", required=True, help="需要关闭以制造延误的机场四字码 (例如: ZGGG)。")
    parser.add_argument("--start", required=True, help="延误开始时间，格式为 'YYYY-MM-DD HH:MM:SS'。")
    parser.add_argument("--end", required=True, help="延误结束时间，格式为 'YYYY-MM-DD HH:MM:SS'。")
    parser.add_argument(
        "--model_path",
        default=str(MODULE_DIR / "results/models/dqn_gnn_99.zip"),
        help="指定训练好的模型文件的路径。",
    )
    parser.add_argument(
        "--graph_path",
        default=str(MODULE_DIR / "Data/proc/dynamic_flight_network_2025-05-21.pkl"),
        help="动态图 pickle 路径",
    )
    parser.add_argument(
        "--flights_path",
        default=str(MODULE_DIR / "Data/proc/filtered_flights.csv"),
        help="用于调度的航班 CSV",
    )
    parser.add_argument(
        "--observation_version",
        type=int,
        choices=(1, 2),
        default=1,
        help="1=旧 checkpoint 兼容特征，2=优化后的队列延误特征",
    )
    
    args = parser.parse_args()

    # 将命令行参数组织成场景字典
    scenario_to_run = {
        'closed_airport': args.airport,
        'start_time': args.start,
        'end_time': args.end
    }
    
    # 调用核心函数
    success = run_scheduling_inference(
        scenario=scenario_to_run,
        model_path=args.model_path,
        graph_path=args.graph_path,
        flights_path=args.flights_path,
        observation_version=args.observation_version,
    )
    
    if success:
        print("\n✓✓✓ 命令行调度任务完成 ✓✓✓")
    else:
        print("\n✗✗✗ 命令行调度任务失败 ✗✗✗")
