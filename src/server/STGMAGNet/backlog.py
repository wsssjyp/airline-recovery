import json
import pandas as pd
import os

# ----------------------------
# 配置
# ----------------------------
BACKLOG_THRESHOLD = 10  # 累计积压航班量阈值
HOUR_ORDER = [f"Hour{i:02d}" for i in range(8, 24)]  # 小时序列
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # 指向 airline-vue 根目录
PUBLIC = os.path.join(BASE_DIR, 'public', 'STGMAGNet')

# ----------------------------
# 工具函数
# ----------------------------
def load_hourly_flow(json_file, day_index=0, flow_type='predicted'):
    """从 all.json 中加载每天每小时流量"""
    with open(json_file, 'r') as f:
        all_data = json.load(f)
    
    base_idx = day_index * 3
    if flow_type == 'actual':
        data = all_data[base_idx]
    elif flow_type == 'predicted':
        data = all_data[base_idx + 1]
    elif flow_type == 'bias':
        data = all_data[base_idx + 2]
    else:
        raise ValueError("flow_type 必须是 actual / predicted / bias")
    
    hourly_flow = {hour: float(val) for hour, val in data.items()}
    return hourly_flow

def detect_backlog_hours(hourly_demand, hourly_departures, initial=0):
    """Estimate outstanding demand, using predicted departures, not airport capacity.

    The threshold triggers an alert only. Report the first alert interval and
    preserve all subsequent volumes even if the queue clears and builds again.
    """
    pending = max(0.0, float(initial))
    start = end = None
    volume = {}
    for hour in HOUR_ORDER:
        if hour not in hourly_demand or hour not in hourly_departures:
            continue
        pending = max(0.0, pending + hourly_demand[hour] - max(0.0, hourly_departures[hour]))
        volume[hour] = pending
        if start is None and pending > BACKLOG_THRESHOLD:
            start = hour
        elif start is not None and end is None and pending <= BACKLOG_THRESHOLD:
            end = hour
    return start, end, volume

# ----------------------------
# 指标验证函数
# ----------------------------
def is_start_end_hour_valid(pred_start, pred_end, actual_start, actual_end):
    if pred_start is None or pred_end is None:
        return False
    start_diff = abs(HOUR_ORDER.index(pred_start) - HOUR_ORDER.index(actual_start))
    end_diff = abs(HOUR_ORDER.index(pred_end) - HOUR_ORDER.index(actual_end))
    return start_diff <= 1 and end_diff <= 1

def is_duration_valid(pred_start, pred_end, actual_start, actual_end):
    if pred_start is None or pred_end is None:
        return False
    pred_duration = HOUR_ORDER.index(pred_end) - HOUR_ORDER.index(pred_start) + 1
    actual_duration = HOUR_ORDER.index(actual_end) - HOUR_ORDER.index(actual_start) + 1
    return pred_duration == actual_duration

def is_peak_valid(pred_backlog_volume, actual_peak_value):
    if pred_backlog_volume is None or len(pred_backlog_volume) == 0:
        return False
    pred_peak_value = max(pred_backlog_volume.values())
    diff_ratio = abs(pred_peak_value - actual_peak_value) / actual_peak_value
    return diff_ratio <= 0.15

# ----------------------------
# 主程序
# ----------------------------
if __name__ == "__main__":
    JSON_FILE = f'{PUBLIC}/all.json'
    DAY_INDEX = 0  # 第一天
    actual_start_hour = "Hour10"
    actual_end_hour = "Hour15"
    actual_peak_value = 22  # 实际积压最高峰

    # 加载预测小时流量
    hourly_pred = load_hourly_flow(JSON_FILE, day_index=DAY_INDEX, flow_type='predicted')

    # 积压推演
    with open(f'{PUBLIC}/backlog.json', encoding='utf-8') as source:
        planned = json.load(source)['planned_departures']
    pred_start, pred_end, pred_backlog_volume = detect_backlog_hours(
        planned, {key.split('_')[-1]: value for key, value in hourly_pred.items()})

    # 指标验证
    start_end_ok = is_start_end_hour_valid(pred_start, pred_end, actual_start_hour, actual_end_hour)
    duration_ok = is_duration_valid(pred_start, pred_end, actual_start_hour, actual_end_hour)
    peak_ok = is_peak_valid(pred_backlog_volume, actual_peak_value)
    latest_run_ok = (pred_end == actual_end_hour) if pred_end is not None else False

    # 整理输出结果
    output_data = {
        "predicted_backlog_start_hour": pred_start,
        "predicted_backlog_end_hour": pred_end,
        "predicted_backlog_volume": pred_backlog_volume,
        "indicator_validation": {
            "time_period_within_1_hour": start_end_ok,
            "duration_equal": duration_ok,
            "peak_within_15_percent": peak_ok,
            "latest_run_hour_match": latest_run_ok
        }
    }

    # 输出 JSON 文件
    output_file = f'{PUBLIC}/backlog_validation.json'
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(output_data, f, ensure_ascii=False, indent=4)

    print(f"预测积压结果已保存到 {output_file}")
