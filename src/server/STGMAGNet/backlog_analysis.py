# evaluate_advanced.py

import pandas as pd
import numpy as np
from pathlib import Path
import os
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from recovery_identity import match_schedule
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) )  # 指向 airline-vue 根目录
public_folder = os.environ.get('AIRLINE_RESULT_DIR', os.path.join(BASE_DIR, 'public'))
prepared_folder = os.environ.get('AIRLINE_PREPARED_DIR', public_folder)

# ==============================================================================
#                             --- 1. 参数配置 (不变) ---
# ==============================================================================
FLIGHT_DATA_PATH = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(prepared_folder, 'flight.csv')
SCHEDULE_DATA_PATH = Path(f'{public_folder}/DQN/schedule.csv')
TARGET_DAY = sys.argv[1]
TARGET_AIRPORT = 'ZGGG'
TIME_WINDOW_SIZE = '30min'

# ==============================================================================
#                --- 2. 逐航班计算时点积压 ---
# ==============================================================================
def pending_at(flights, departed, ticks):
    """An early departure must never consume a different flight's backlog."""
    planned = flights['计划离港时间']
    cancelled = pd.to_datetime(flights.get('取消时间', pd.Series(pd.NaT, index=flights.index)),
                               format='mixed', errors='coerce')
    resolved = pd.concat([departed, cancelled], axis=1).min(axis=1)
    delayed = planned.notna() & (resolved.isna() | (resolved > planned))
    starts = planned[delayed].sort_values().searchsorted(ticks, side='right')
    ends = resolved[delayed].dropna().sort_values().searchsorted(ticks, side='right')
    return starts - ends


# ==============================================================================
#                      --- 3. 数据加载与基础流量计算 (不变) ---
# ==============================================================================
print("正在加载并处理原始航班数据...")
try:
    df = pd.read_csv(FLIGHT_DATA_PATH, dtype={'recovery_id': 'string', '唯一序列号': 'string'})
except FileNotFoundError:
    print(f"错误：找不到原始航班文件 '{FLIGHT_DATA_PATH}'。")
    raise

df['计划离港时间'] = pd.to_datetime(df['计划离港时间'])
df['实际离港时间'] = pd.to_datetime(df['实际离港时间'], format='mixed', errors='coerce')
df_zggg = df[(df['计划起飞站四字码'] == TARGET_AIRPORT)
             & (df['计划离港时间'].dt.normalize() == pd.Timestamp(TARGET_DAY))].copy()
planned_departures = df_zggg.groupby(pd.Grouper(key='计划离港时间', freq=TIME_WINDOW_SIZE)).size().rename('plan_dep')
actual_departures = df_zggg.groupby(pd.Grouper(key='实际离港时间', freq=TIME_WINDOW_SIZE)).size().rename('real_dep')
base_traffic_df = pd.concat([planned_departures, actual_departures], axis=1).fillna(0).astype(int)

try:
    schedule_df = pd.read_csv(SCHEDULE_DATA_PATH, dtype={'flight_id': 'string'})
    schedule_df['original_time'] = pd.to_datetime(schedule_df['original_time'], format='mixed', errors='coerce')
    schedule_df['new_time'] = pd.to_datetime(schedule_df['new_time'], format='mixed', errors='coerce')
    print("AI调度计划加载成功。")
except FileNotFoundError:
    print(f"警告：找不到AI调度文件 '{SCHEDULE_DATA_PATH}'。")
    schedule_df = pd.DataFrame({
        'original_time': pd.Series(dtype='datetime64[ns]'),
        'new_time': pd.Series(dtype='datetime64[ns]'),
    })

# ==============================================================================
#            --- 4. 构建“AI调度世界”的时间线 (不变) ---
# ==============================================================================
print("正在构建'AI调度后'的平行世界时间线...")
replacements, rejected = match_schedule(df_zggg, schedule_df)
scenario_departures = df_zggg[['实际离港时间']].copy()
if 'in_recovery' in df_zggg:
    # Missing proposals stay pending. Never silently use the real departure
    # for a flight grounded by the simulated closure.
    scenario_departures.loc[df_zggg['in_recovery'], '实际离港时间'] = pd.NaT
for index, proposed in replacements.items():
    scenario_departures.at[index, '实际离港时间'] = proposed
ai_world_timeline = scenario_departures.groupby(pd.Grouper(key='实际离港时间', freq=TIME_WINDOW_SIZE)).size().rename('AI_dep')
base_traffic_df = base_traffic_df.join(ai_world_timeline, how='outer').fillna(0).astype(int)

# ==============================================================================
#                 --- 5. 独立推演并合并结果 (不变) ---
# ==============================================================================
print("正在对'真实'和'AI调度后'两种情况进行积压推演...")
ticks = pd.date_range(TARGET_DAY, periods=48, freq=TIME_WINDOW_SIZE)
final_df = base_traffic_df.reindex(ticks, fill_value=0)
final_df['real_dep_delay'] = pending_at(df_zggg, df_zggg['实际离港时间'], ticks)
final_df['AI_dep_delay'] = pending_at(df_zggg, scenario_departures['实际离港时间'], ticks)


# ==============================================================================
#              --- 6. 新增：判断积压时段 (核心改动) ---
# ==============================================================================
print("正在判断积压时段 (小时内累积延误 > 10)...")

# --- a. 判断真实世界的积压时段 ---
# 使用.rolling(window=2)来模拟一个小时的窗口（2个30分钟）
# .max()获取这个小时内的最大累积延误数
hourly_max_real_backlog = final_df['real_dep_delay'].rolling(window=2, min_periods=1).max()
final_df['real_is_backlog'] = np.where(hourly_max_real_backlog > 10, 'Y', 'N')


# --- b. 判断AI调度后的积压时段 ---
hourly_max_ai_backlog = final_df['AI_dep_delay'].rolling(window=2, min_periods=1).max()
final_df['AI_is_backlog'] = np.where(hourly_max_ai_backlog > 10, 'Y', 'N')

print("积压时段判断完成。")


# --- 保存最终结果 ---
#final_df的第一列，转为str格式
final_df.index = final_df.index.astype(str)
#final_df中只保留sys.argv[1]这一天的数据
final_df = final_df[final_df.index.str.startswith(TARGET_DAY)]
Path(public_folder, 'backlog').mkdir(parents=True, exist_ok=True)
pd.DataFrame(rejected, columns=['row', 'flightId', 'reason']).to_json(
    Path(public_folder, 'backlog', f'{TARGET_DAY}_unmatched.json'), orient='records')
final_df.to_csv(f"{public_folder}/backlog/{sys.argv[1]}_merged_df.csv")
final_df.to_json(f"{public_folder}/backlog/{sys.argv[1]}_merged_df.json")
print(f"高级对比分析表已保存到 '{public_folder}/merged_df.csv'")

