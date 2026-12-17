"""Prepare chronological cases for training and held-out evaluation."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd

from recovery_identity import with_recovery_ids
from .outlook import prepare, infer

RAW = Path(__file__).parent/'Data/raw'


def build(path, directory):
    reader = pd.read_excel if path.suffix == '.xlsx' else pd.read_csv
    flights = with_recovery_ids(reader(path, dtype={'唯一序列号':'string'}))
    for col in ('计划离港时间','计划到港时间','实际离港时间','实际到港时间'):
        flights[col] = pd.to_datetime(flights[col], format='mixed', errors='coerce')
    weather = pd.read_csv(RAW/'filled_weather_data_zhuanhuan.csv', low_memory=False)
    directory.mkdir(exist_ok=True, parents=True)
    files = []
    for day in pd.date_range('2025-05-18', '2025-05-29'):
        rows = flights[flights['计划离港时间'].dt.normalize() == day]
        rows.to_csv(directory/f'{day.day}.csv', index=False)
        for hour in [8, 14]:
            file = directory/f'{day.day}-{hour}.npz'
            np.savez_compressed(file, **prepare(flights, weather, day+pd.Timedelta(hours=hour)))
            files.append(file)
            print(file, flush=True)
    infer(files, directory)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--flights', type=Path, default=RAW/'航班运行数据.xlsx')
    parser.add_argument('--directory', type=Path, required=True)
    args = parser.parse_args()
    build(args.flights, args.directory)

