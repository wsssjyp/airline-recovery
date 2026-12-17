#此文件用于处理数据为模型训练准备
import pandas as pd
import numpy as np

from flight import filter_flight
from weather import watherdata_filter
flight_data_path = './data/5月航班运行数据（脱敏）.xlsx'  # 航班数据的路径
mapping_file = '/data/corrected_airport_mapping.json'  # 机场映射文件的路径
weatherdir = './data/weather'  # 天气数据目录
output_dir = 'public'  # 输出目录
flight_data=pd.read_excel(flight_data_path)

filter_flight(flight_data,mapping_file,start_date='2025-05-01 08:00:00', end_date='2025-06-01 00:00:00',output_dir='./data')

watherdata_filter(weatherdir,file_prefix='weather_',file_suffix='.csv',mappingdir=mapping_file,outputdir=output_dir,start_date_str = '2025-05-01 08:00:00', end_date_str = '2025-05-31 23:30:00')