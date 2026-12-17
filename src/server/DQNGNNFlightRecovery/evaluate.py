# dqn_gnn/evaluation_analyzer.py

import pandas as pd
import matplotlib.pyplot as plt
import numpy as np
from pathlib import Path

MODULE_DIR = Path(__file__).resolve().parent

# ==============================================================================
#                      --- 核心分析函数 ---
# ==============================================================================
def run_evaluation_analysis(target_day: str, target_airport: str):
    """
    加载航班数据和AI调度计划，进行高级积压推演，并生成对比可视化报告。

    :param target_day: 需要分析的日期，格式 'YYYY-MM-DD'。
    :param target_airport: 目标机场的四字码，例如 'ZGGG'。
    """
    print("\n" + "#"*60)
    print("          启动最终评估分析程序")
    print("#"*60)

    # --- 1. 参数配置 ---
    FLIGHT_DATA_PATH = MODULE_DIR / 'Data/proc/filtered_flights.csv'
    SCHEDULE_DATA_PATH = MODULE_DIR / 'results/analysis/schedule.csv'
    ANALYSIS_DIR = MODULE_DIR / 'results/analysis'
    TIME_WINDOW_SIZE = '30min'

    # --- 2. 高级积压推演的内部函数 ---
    def _run_advanced_backlog_simulation(df_traffic: pd.DataFrame, prefix: str) -> pd.DataFrame:
        df_sim = df_traffic.copy()
        df_sim.sort_index(inplace=True)
        output_col_name = f'{prefix}_起飞累积延误'
        df_sim[output_col_name] = 0
        previous_backlog = 0
        temp_planned_takeoffs = df_sim['计划起飞'].copy()
        for i in range(len(df_sim)):
            current_timestamp = df_sim.index[i]
            planned_takeoff = temp_planned_takeoffs.iloc[i]
            actual_takeoff = df_sim.loc[current_timestamp, f'{prefix}_实际起飞']
            current_demand = planned_takeoff + previous_backlog
            if actual_takeoff > current_demand:
                pre_departure_credit = actual_takeoff - current_demand
                new_backlog = 0
                for j in range(i + 1, len(temp_planned_takeoffs)):
                    if temp_planned_takeoffs.iloc[j] >= pre_departure_credit:
                        temp_planned_takeoffs.iloc[j] -= pre_departure_credit
                        break
                    else:
                        pre_departure_credit -= temp_planned_takeoffs.iloc[j]
                        temp_planned_takeoffs.iloc[j] = 0
                        if pre_departure_credit == 0: break
            else:
                new_backlog = current_demand - actual_takeoff
            df_sim.loc[current_timestamp, output_col_name] = new_backlog
            previous_backlog = new_backlog
        return df_sim[[output_col_name]]

    # --- 3. 数据加载与基础流量计算 ---
    print("正在加载并处理原始航班数据...")
    try:
        df = pd.read_csv(FLIGHT_DATA_PATH)
        schedule_df = pd.read_csv(SCHEDULE_DATA_PATH)
    except FileNotFoundError as e:
        print(f"错误：评估分析所需的文件不存在 - {e}。跳过此步骤。")
        return

    df['计划离港时间'] = pd.to_datetime(df['计划离港时间'])
    df['实际离港时间'] = pd.to_datetime(df['实际离港时间'])
    target_day_ts = pd.to_datetime(target_day).date()
    df = df[df['计划离港时间'].dt.date == target_day_ts].copy()
    df_zggg = df[df['计划起飞站四字码'] == target_airport].copy()
    
    planned_departures = df_zggg.groupby(pd.Grouper(key='计划离港时间', freq=TIME_WINDOW_SIZE)).size().rename('计划起飞')
    actual_departures = df_zggg.groupby(pd.Grouper(key='实际离港时间', freq=TIME_WINDOW_SIZE)).size().rename('真实_实际起飞')
    base_traffic_df = pd.concat(
        [planned_departures, actual_departures],
        axis=1,
        sort=True,
    ).fillna(0).astype(int)
    
    schedule_df['original_time'] = pd.to_datetime(schedule_df['original_time'])
    schedule_df['new_time'] = pd.to_datetime(schedule_df['new_time'])

    # --- 4. 构建“AI调度世界”的时间线 ---
    print("正在构建'AI调度后'的平行世界时间线...")
    base_traffic_df['AI调度后_实际起飞'] = base_traffic_df['真实_实际起飞']
    if not schedule_df.empty:
        for _, row in schedule_df.iterrows():
            original_time_window = row['original_time'].floor(TIME_WINDOW_SIZE)
            new_time_window = row['new_time'].floor(TIME_WINDOW_SIZE)
            if original_time_window in base_traffic_df.index and new_time_window in base_traffic_df.index:
                base_traffic_df.loc[original_time_window, 'AI调度后_实际起飞'] = max(0, base_traffic_df.loc[original_time_window, 'AI调度后_实际起飞'] - 1)
                base_traffic_df.loc[new_time_window, 'AI调度后_实际起飞'] += 1
    
    # --- 5. 独立推演并合并结果 ---
    print("正在对'真实'和'AI调度后'两种情况进行积压推演...")
    real_backlog_df = _run_advanced_backlog_simulation(base_traffic_df, prefix='真实')
    ai_backlog_df = _run_advanced_backlog_simulation(base_traffic_df, prefix='AI调度后')
    final_df = base_traffic_df.join([real_backlog_df, ai_backlog_df])

    # --- 6. 判断积压时段 ---
    print("正在判断积压时段 (小时内累积延误 > 10)...")
    hourly_max_real_backlog = final_df['真实_起飞累积延误'].rolling(window=2, min_periods=1).max()
    final_df['真实_是否积压时段'] = np.where(hourly_max_real_backlog > 10, 'Y', 'N')
    hourly_max_ai_backlog = final_df['AI调度后_起飞累积延误'].rolling(window=2, min_periods=1).max()
    final_df['AI调度后_是否积压时段'] = np.where(hourly_max_ai_backlog > 10, 'Y', 'N')

    # --- 7. 保存并可视化 ---
    ANALYSIS_DIR.mkdir(parents=True, exist_ok=True)
    output_path = ANALYSIS_DIR / "advanced_comparison.csv"
    final_df.to_csv(output_path)
    print(f"高级对比分析表已保存到 '{output_path}'")
    
    print("正在生成对比可视化图表...")
    plt.rcParams['font.sans-serif'] = ['SimHei']
    plt.rcParams['axes.unicode_minus'] = False
    try:
        # df_plot = final_df.loc[target_day].copy()
        # df_plot.index = df_plot.index.strftime('%H:%M')
        
        # fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(20, 16), sharex=True, gridspec_kw={'height_ratios': [2, 1.5]})
        # fig.suptitle(f'{target_airport} 机场出港流量与累积延误对比 ({target_day})', fontsize=22, fontweight='bold')

        # # ... (绘图代码与上一版完全相同) ...
        # ax1.set_ylabel('出港流量', fontsize=16)
        # ax1.plot(df_plot.index, df_plot['计划起飞'], color='gray', linestyle='--', label='计划')
        # ax1.plot(df_plot.index, df_plot['真实_实际起飞'], color='darkblue', label='真实')
        # ax1.plot(df_plot.index, df_plot['AI调度后_实际起飞'], color='green', label='AI调度后')
        # ax1.legend()
        # ax1.grid(True)
        
        # ax2.set_xlabel('时间', fontsize=16)
        # ax2.set_ylabel('累积延误', fontsize=16)
        # ax2.plot(df_plot.index, df_plot['真实_起飞累积延误'], color='darkred', label='真实延误', marker='o')
        # ax2.plot(df_plot.index, df_plot['AI调度后_起飞累积延误'], color='orange', label='AI调度后延误', marker='x')
        # ax2.fill_between(df_plot.index, df_plot['真实_起飞累积延误'], df_plot['AI调度后_起飞累积延误'], where=(df_plot['真实_起飞累积延误'] > df_plot['AI调度后_起飞累积延误']), color='green', alpha=0.2, label='改善区')
        # ax2.fill_between(df_plot.index, df_plot['真实_起飞累积延误'], df_plot['AI调度后_起飞累积延误'], where=(df_plot['真实_起飞累积延误'] < df_plot['AI调度后_起飞累积延误']), color='red', alpha=0.2, label='恶化区')
        # ax2.legend()
        # ax2.grid(True)
        
        # plt.tight_layout(rect=[0, 0.03, 1, 0.95])
        # plt.show()
        pass

    except KeyError:
        print(f"错误：在数据中找不到目标日期 '{target_day}'。无法生成图表。")
    except Exception as e:
        print(f"生成图表时发生未知错误: {e}")

# --- 命令行独立运行入口 ---
if __name__ == "__main__":
    # 这样你仍然可以独立运行这个脚本进行分析
    run_evaluation_analysis(target_day='2025-05-21', target_airport='ZGGG')
