import numpy as np
import pandas as pd
import os
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) )  # 指向 airline-vue 根目录
PUBLIC = os.path.join(BASE_DIR, 'public', 'STGMAGNet')

def recon_from_y(y):
    num_sample, Q, n_airports, feat = y.shape
    parts = [y[0]]
    for i in range(1, num_sample):
        parts.append(y[i:i+1, -1, ...])
    return np.concatenate(parts, axis=0)

def npy_y_to_hourly_csv_92(npy_path,  P=48, Q=48, start_day=0, start_hour=8, airport_idx=92):
    """
    只输出指定机场（默认 92 号）每天 08:00–23:00 的 Arr/Dep 小时总流量
    """
    y = np.load(npy_path)
    if y.ndim != 4 or y.shape[1] != Q:
        raise ValueError(f"y 的 shape 应为 (num_sample, Q, n_airports, 2)，但载入后 shape 为 {y.shape}")

    half_hour_seq = recon_from_y(y)
    total_half_hours = half_hour_seq.shape[0]

    if total_half_hours % 2 != 0:
        print("警告：还原后的半小时步数为奇数，最后一个半小时将被舍去。")
    total_hours = total_half_hours // 2

    seq_trim = half_hour_seq[: total_hours * 2]
    hourly = seq_trim.reshape(total_hours, 2, -1, 2).sum(axis=1)

    offset_steps = P
    offset_hours = offset_steps // 2
    offset_half = offset_steps % 2
    if offset_half != 0:
        print("注意：P 是奇数，起始时间在半小时 (:30) 而非整点。")

    start_hour_y = (start_hour + offset_hours) % 24
    start_day_y = start_day + (start_hour + offset_hours) // 24

    cols_arr = []
    cols_dep = []
    filtered_data = []

    day = start_day_y
    hour = start_hour_y
    for t_idx in range(total_hours):
        if 8 <= hour <= 23:  # 只保留 08:00–23:00
            cols_arr.append(f"Day{day}_Hour{hour:02d}")
            cols_dep.append(f"Day{day}_Hour{hour:02d}")
            filtered_data.append(hourly[t_idx, airport_idx, :])
        hour += 1
        if hour == 24:
            hour = 0
            day += 1

    filtered_data = np.array(filtered_data)  # (filtered_hours, 2)

    # 到达和起飞分别建表
    df_arr = pd.DataFrame(filtered_data[:, 0].reshape(1, -1),
                          index=[f"Airport_{airport_idx}"], columns=cols_arr)
    df_dep = pd.DataFrame(filtered_data[:, 1].reshape(1, -1),
                          index=[f"Airport_{airport_idx}"], columns=cols_dep)


    return df_arr, df_dep


def restore_predictions_to_hourly_da723_csv(pre_path,  P=48, Q=48, start_day=0, start_hour=8):
    """
    将滑动窗口预测结果还原成按小时的流量（仅保留机场92的数据）
    并筛选每天 08:00 ~ 23:00 的数据
    pre_path: str - 预测结果.npy (num_sample, Q, num_airports, 2)
    arr_csv_path: str - 到达流量输出的CSV文件路径
    dep_csv_path: str - 起飞流量输出的CSV文件路径
    P: int - 历史时间步（半小时粒度）
    Q: int - 预测时间步（半小时粒度）
    start_day: int - 原始数据的起始天
    start_hour: int - 原始数据的起始小时
    """
    data = np.load(pre_path)  # (num_sample, Q, n_airports, 2)
    num_samples, Q_check, n_airports, _ = data.shape
    assert Q_check == Q, f"文件 Q={Q_check} 与输入 Q={Q} 不匹配"
    assert 92 < n_airports, f"机场号92超出数据中的机场数量（共{n_airports}个）"

    # 计算还原后半小时序列长度
    total_half_hours = num_samples + Q - 1  # 修正，不再加 P

    # 用两个数组做加权平均（因为有重叠预测）
    sums = np.zeros((total_half_hours, 2))  # [到达, 起飞]
    counts = np.zeros((total_half_hours, 2))

    # 将每个窗口的预测贴回原时间线（仅处理机场92）
    for i in range(num_samples):
        for t in range(Q):
            idx = i + t  # 修复：不加 P
            sums[idx] += data[i, t, 92]
            counts[idx] += 1

    # 计算平均预测值（避免除零）
    avg_pred = sums / np.maximum(counts, 1)

    # 半小时 -> 每小时（相邻两个时间步相加）
    total_hours = total_half_hours // 2
    hourly_data = np.zeros((total_hours, 2))  # [到达, 起飞]
    for h in range(total_hours):
        hourly_data[h] = avg_pred[2*h] + avg_pred[2*h + 1]

    # 生成时间标签（小时粒度）
    time_labels = []
    day = start_day
    hour = start_hour
    for _ in range(total_hours):
        time_labels.append(f"Day{day}_Hour{hour:02d}")
        hour += 1
        if hour == 24:
            hour = 0
            day += 1

    # ===== 筛选每天 08:00 ~ 23:00 的数据 =====
    filtered_data = []
    filtered_labels = []
    for label, row in zip(time_labels, hourly_data):
        hour_val = int(label.split("_Hour")[1])
        if 8 <= hour_val <= 23:
            filtered_labels.append(label)
            filtered_data.append(row)
    filtered_data = np.array(filtered_data)

    # 处理到达流量（Airport_92的到达数据）
    arr_df = pd.DataFrame(
        data=filtered_data[:, 0].reshape(1, -1),
        index=["Airport_92"],
        columns=filtered_labels
    )

    # 处理起飞流量（Airport_92的起飞数据）
    dep_df = pd.DataFrame(
        data=filtered_data[:, 1].reshape(1, -1),
        index=["Airport_92"],
        columns=filtered_labels
    )

    return arr_df, dep_df



true_arr , true_dep = npy_y_to_hourly_csv_92(f'{PUBLIC}/True.npy',start_day=0,start_hour=8, P=48, Q=48, airport_idx=92)

pred_arr, pred_dep = restore_predictions_to_hourly_da723_csv(f'{PUBLIC}/pred.npy', P=48, Q=48, start_day=1, start_hour=8)


#到达偏差率
arrival_deviation = abs(pred_arr - true_arr) / true_arr
arrival_deviation = arrival_deviation.replace([np.inf, -np.inf], np.nan)
mean_arr_deviation = arrival_deviation.iloc[0].mean(skipna=True)

#起飞偏差率
departure_deviation = abs(pred_dep - true_dep) / true_dep
departure_deviation = departure_deviation.replace([np.inf, -np.inf], np.nan)
mean_dep_deviation = departure_deviation.iloc[0].mean(skipna=True)

all = pd.concat([true_arr,pred_arr,arrival_deviation,true_dep,pred_dep,departure_deviation], axis=0,
                keys=['实际起飞', '预测起飞', '起飞偏差率'])
print("平均到达偏差：", mean_arr_deviation)
print("平均起飞偏差：", mean_dep_deviation)
all.to_csv(f'{PUBLIC}/all.csv')
all.to_json(f'{PUBLIC}/all.json', orient='records', force_ascii=False)