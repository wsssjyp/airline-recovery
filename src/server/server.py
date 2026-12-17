import os
import subprocess
import sys
import logging
from flask import Flask, request, jsonify, send_from_directory
from werkzeug.utils import secure_filename
import pandas as pd
import time
import threading
from flight import filter_flight
from weather import watherdata_filter
from threading import Lock
from datetime import datetime
from DQNGNNFlightRecovery.flight_pipeline import run_flight_pipeline
import json

DIST_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "dist"))
print(DIST_DIR)

app = Flask(__name__, static_folder=DIST_DIR)

# 首页
@app.route("/")
def index():
    return send_from_directory(DIST_DIR, "index.html")



# 捕获所有其他路由
@app.route("/<path:path>")
def catch_all(path):
    # 优先返回静态资源
    requested_file = os.path.join(DIST_DIR, path)
    if os.path.exists(requested_file):
        return send_from_directory(DIST_DIR, path)
    # 找不到的路由返回 index.html (Vue Router history fallback)
    return send_from_directory(DIST_DIR, "index.html")
#获取public文件夹下的date_list.json文件数据(若有这个文件)



BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 指向 airline-vue 根目录

public_folder = os.path.join(BASE_DIR, 'public')
date_list = []
date_list_path = os.path.join(public_folder, 'date_list.json')
if os.path.isfile(date_list_path):
    with open(date_list_path, 'r') as f:
        date_list = json.load(f).get('date_list', [])
print(date_list)
# ---- 配置 ----
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
mapping_file = os.path.join(BASE_DIR, 'data', 'mapping', 'corrected_airport_mapping.json')
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'upload')
DATA_OUTPUT = os.path.join('public')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(DATA_OUTPUT, exist_ok=True)
# DQNGNN 和 STGMAGNet 脚本所在文件夹
DQNGNN_DIR = os.path.join(BASE_DIR, 'DQNGNNFlightRecovery')
STGMAGNET_DIR = os.path.join(BASE_DIR, 'STGMAGNet')

FLIGHT_CSV = os.path.join(DATA_OUTPUT, 'flight.csv')
WEATHER_CSV = os.path.join(DATA_OUTPUT, 'weather.csv')

# ---- 日志 ----
logging.basicConfig(level=logging.INFO, format='[%(asctime)s] %(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

@app.route('/apply_stops_form', methods=['POST'])
def apply_stops_form():
    one = request.form.get('one')  # '2025-05-02 08:00:00'
    two = request.form.get('two')  # '2025-05-02 13:00:00'
    print("one:", one)
    print("two:", two)
    for date in date_list:  # date_list 可以是全局变量或你想处理的日期列表
        run_flight_pipeline(date, val_start_time=one, val_end_time=two)
    return jsonify({"status": "ok", "one": one, "two": two})
one = '2025-05-02 08:00:00'  # 默认值
two = '2025-05-02 10:00:00'  # 默认值

# 新增的业务逻辑处理函数
def process_stop_times(one_str, two_str):
    """
    处理停止起降时间的核心业务逻辑。
    :param one_str: 停止起降的开始时间字符串
    :param two_str: 停止起降的结束时间字符串
    :return: 一个元组 (success, message, data)，其中 success 是布尔值
    """
    if not one_str or not two_str:
        return False, "缺少开始或结束时间参数。", None

    try:
        # 假设日期总是相同的，从 one_str 中提取
        date_str = one_str.split(' ')[0]

        # 调用数据处理管道，并传入停止起降的时间
        success = run_flight_pipeline(
            date=date_str,
            val_start_time=one_str,
            val_end_time=two_str
        )

        if not success:
            return False, "管道执行失败。", None

        # 成功，返回相关信息
        return True, "停止起降已应用，重新计算已开始。", {"one": one_str, "two": two_str}

    except Exception as e:
        # 捕获并返回任何在处理过程中发生的错误
        print(f"Error in process_stop_times: {e}")
        return False, f"处理失败: {str(e)}", None


# @app.route('/apply_stops', methods=['POST'])
# def apply_stops():
#     """
#     Flask 路由，负责接收前端请求并调用业务逻辑处理函数。
#     """
#     try:
#         data = request.get_json()
#         one_str = data.get('one')
#         two_str = data.get('two')

#         # 调用新的业务逻辑处理函数
#         success, message, result_data = process_stop_times(one_str, two_str)

#         if success:
#             # 业务逻辑成功，返回 200 OK
#             response_data = {"status": "ok", "message": message}
#             if result_data:
#                 response_data.update(result_data)
#             return jsonify(response_data)
#         else:
#             # 业务逻辑失败，返回 500 Internal Server Error 并附带错误信息
#             return jsonify({"status": "error", "message": message}), 500

#     except Exception as e:
#         # 捕获解析 JSON 或其他意外错误
#         print(f"Request processing error: {e}")
#         return jsonify({"status": "error", "message": f"请求处理失败: {str(e)}"}), 400

# ---- 保存时间范围 JSON ----
def save_time_span_json(start_date_str, end_date_str):
    time_span = {
        "start_date_str": start_date_str,
        "end_date_str": end_date_str,
    }
    json_path = os.path.join(DATA_OUTPUT, "time_span.json")
    try:
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump(time_span, f, ensure_ascii=False, indent=4)
        logger.info(f"Saved time span to {json_path}")
    except Exception as e:
        logger.exception(f"Failed to save time span JSON: {e}")

# ---- 新增：生成日期列表 JSON ----
def get_date_list_from_files(file_paths, time_column):
    all_dates = set()
    for file in file_paths:
        ext = file.lower().split('.')[-1]
        try:
            if ext == 'csv':
                df = pd.read_csv(file, on_bad_lines='skip', engine='python')
            elif ext in ['xls', 'xlsx']:
                df = pd.read_excel(file)
            else:
                continue
            if time_column not in df.columns:
                continue
            times = pd.to_datetime(df[time_column], errors='coerce').dropna()
            if times.empty:
                continue
            dates = set(times.dt.date)
            all_dates.update(dates)
        except Exception as e:
            logger.warning(f"Error reading file {file}: {e}")
    return all_dates

def save_date_list_json(flight_files, weather_files, flight_time_col='计划离港时间', weather_time_col='CSRA_INSERT_DT'):
    flight_dates = get_date_list_from_files(flight_files, flight_time_col)
    weather_dates = get_date_list_from_files(weather_files, weather_time_col)
    common_dates = sorted(flight_dates & weather_dates)
    date_list_str = [d.strftime('%Y-%m-%d') for d in common_dates]

    json_path = os.path.join(DATA_OUTPUT, 'date_list.json')
    try:
        with open(json_path, 'w', encoding='utf-8') as f:
            json.dump({"date_list": date_list_str}, f, ensure_ascii=False, indent=4)
        logger.info(f"Saved date list to {json_path}")
    except Exception as e:
        logger.exception(f"Failed to save date list JSON: {e}")

# ---- 时间处理函数 ----
def get_datetime_range_from_files(file_paths, time_column):
    min_time = None
    max_time = None
    for file in file_paths:
        ext = file.lower().split('.')[-1]
        try:
            if ext == 'csv':
                df = pd.read_csv(file, on_bad_lines='skip', engine='python')
            elif ext in ['xls', 'xlsx']:
                df = pd.read_excel(file)
            else:
                continue
            if time_column not in df.columns:
                continue
            times = pd.to_datetime(df[time_column], errors='coerce').dropna()
            if times.empty:
                continue
            file_min = times.min()
            file_max = times.max()
            if min_time is None or file_min < min_time:
                min_time = file_min
            if max_time is None or file_max > max_time:
                max_time = file_max
        except Exception as e:
            logger.warning(f"Error reading file {file}: {e}")
    return min_time, max_time

def merge_date_with_time(original_str, new_date):
    original_dt = datetime.strptime(original_str, '%Y-%m-%d %H:%M:%S')
    merged_dt = datetime.combine(new_date.date(), original_dt.time())
    return merged_dt.strftime('%Y-%m-%d %H:%M:%S')

# ---- 上传航班数据 ----
@app.route('/upload/flight', methods=['POST'])
def upload_flight():
    files = request.files.getlist('files')
    if not files:
        return jsonify({"error": "No files"}), 400

    file_paths = []
    for file in files:
        filename = secure_filename(file.filename)
        save_path = os.path.join(UPLOAD_FOLDER, filename)
        file.save(save_path)
        file_paths.append(save_path)

    if not file_paths:
        return jsonify({"error": "No flight data files uploaded"}), 400

    try:
        run_filter_flight()
    except Exception as e:
        logger.exception("filter_flight 处理失败")
        return jsonify({"error": "filter_flight failed", "detail": str(e)}), 500

    return jsonify({"message": "航班数据处理完成", "files": file_paths})

# ---- 上传天气数据 ----
@app.route('/upload/weather', methods=['POST'])
def upload_weather():
    files = request.files.getlist('files')
    if not files:
        return jsonify({"error": "No files"}), 400

    weather_dir = os.path.join(UPLOAD_FOLDER, 'weather')
    os.makedirs(weather_dir, exist_ok=True)

    for file in files:
        filename = secure_filename(file.filename)
        save_path = os.path.join(weather_dir, filename)
        file.save(save_path)

    try:
        run_watherdata_filter()
    except Exception as e:
        logger.exception("watherdata_filter 处理失败")
        return jsonify({"error": "watherdata_filter failed", "detail": str(e)}), 500

    return jsonify({"message": "天气数据处理完成", "files": os.listdir(weather_dir)})

# ---- 执行 filter_flight ----
filter_lock = Lock()  # 锁，防止重复执行

def run_filter_flight():
    with filter_lock:
        flight_files = [os.path.join(UPLOAD_FOLDER, f) for f in os.listdir(UPLOAD_FOLDER)
                        if f.lower().endswith(('.csv', '.xls', '.xlsx'))]
        weather_dir = os.path.join(UPLOAD_FOLDER, 'weather')
        weather_files = [os.path.join(weather_dir, f) for f in os.listdir(weather_dir)
                         if f.lower().endswith(('.csv', '.xls', '.xlsx'))]

        if not flight_files:
            logger.warning("No flight files found for filter_flight")
            return

        # ---- 计算日期范围交集 ----
        flight_min, flight_max = get_datetime_range_from_files(flight_files, '计划离港时间')
        weather_min, weather_max = get_datetime_range_from_files(weather_files, 'CSRA_INSERT_DT')

        min_date = max([d for d in [flight_min, weather_min] if d is not None])
        max_date = min([d for d in [flight_max, weather_max] if d is not None])

        if min_date > max_date:
            logger.warning("No overlapping date range between flight and weather data")
            return

        original_start = '2025-05-01 08:00:00'
        original_end = '2025-06-01 08:00:00'

        start_date = merge_date_with_time(original_start, min_date)
        end_date = merge_date_with_time(original_end, max_date)
        logger.info(f"[filter_flight] start_date: {start_date}, end_date: {end_date}")

        # ---- 新增：生成日期列表 JSON ----
        save_date_list_json(flight_files, weather_files)

        if flight_files[0].lower().endswith('.csv'):
            flight_data = pd.read_csv(flight_files[0], on_bad_lines='skip', engine='python')
        else:
            flight_data = pd.read_excel(flight_files[0])

        filter_flight(
            flight_data,
            mapping_file,
            start_date=start_date,
            end_date=end_date,
            output_dir=DATA_OUTPUT
        )

# ---- 执行 watherdata_filter ----
wather_lock = Lock()

def run_watherdata_filter():
    with wather_lock:
        flight_files = [os.path.join(UPLOAD_FOLDER, f) for f in os.listdir(UPLOAD_FOLDER)
                        if f.lower().endswith(('.csv', '.xls', '.xlsx'))]
        weather_dir = os.path.join(UPLOAD_FOLDER, 'weather')
        weather_files = [os.path.join(weather_dir, f) for f in os.listdir(weather_dir)
                         if f.lower().endswith(('.csv', '.xls', '.xlsx'))]

        if not weather_files:
            logger.warning("No weather files found for watherdata_filter")
            return

        # ---- 计算日期范围交集 ----
        flight_min, flight_max = get_datetime_range_from_files(flight_files, '计划离港时间')
        weather_min, weather_max = get_datetime_range_from_files(weather_files, 'CSRA_INSERT_DT')

        min_date = max([d for d in [flight_min, weather_min] if d is not None])
        max_date = min([d for d in [flight_max, weather_max] if d is not None])

        if min_date > max_date:
            logger.warning("No overlapping date range between flight and weather data")
            return

        original_start = '2025-05-01 00:00:00'
        original_end = '2025-05-31 08:00:00'

        start_date_str = merge_date_with_time(original_start, min_date)
        end_date_str = merge_date_with_time(original_end, max_date)

        # ---- 同步生成 time_span.json 和 date_list.json ----
        save_time_span_json(start_date_str, end_date_str)
        save_date_list_json(flight_files, weather_files)

        logger.info(f"[watherdata_filter] start_date: {start_date_str}, end_date: {end_date_str}")

        watherdata_filter(
            weather_dir,
            start_date_str=start_date_str,
            end_date_str=end_date_str,
            file_prefix='weather_',
            file_suffix='.csv',
            mappingdir=mapping_file,
            outputdir=DATA_OUTPUT
        )

# ---- 脚本执行函数 ----
# ---- 脚本执行函数（可传参） ----
def run_script(script_filename, work_dir, args=None):
    """
    运行 Python 脚本，可传递参数。
    :param script_filename: 脚本名
    :param work_dir: 脚本所在目录
    :param args: 列表形式的参数，例如 ['--date', '2025-08-14']
    """
    script_path = os.path.join(work_dir, script_filename)
    if not os.path.isfile(script_path):
        logger.error(f"Script not found: {script_path}")
        return

    cmd = [sys.executable, script_filename]
    if args:
        cmd += args  # 追加参数

    logger.info(f"Running script: {script_filename} with args: {args}")
    try:
        subprocess.run(
            cmd,
            cwd=work_dir,
            check=True,
            stdout=sys.stdout,
            stderr=sys.stderr,
            env=os.environ
        )
        logger.info(f"{script_filename} finished successfully.")
    except subprocess.CalledProcessError as e:
        logger.error(f"{script_filename} failed with code {e.returncode}")
    except Exception as e:
        logger.exception(f"Exception running script {script_filename}: {e}")


# ---- 文件夹监听后台线程 ----
def watch_folders(poll_interval=5):
    global date_list  # 让内部能更新全局变量
    last_upload_files_info = {}
    last_weather_files_info = {}
    weather_uploaded_flag = False
    dqngnn_lock = Lock()
    stgmagnet_lock = Lock()
    required_npy_files = [
        os.path.join(DATA_OUTPUT, 'weather_data.npy'),
        os.path.join(DATA_OUTPUT, 'time_steps.npy'),
        os.path.join(DATA_OUTPUT, 'flight_matrix.npy')
    ]
    last_flight_mtime = None
    last_weather_mtime = None
    last_npy_mtime = None

    # 新增：记录 date_list.json 上次修改时间
    last_date_list_mtime = None

    while True:
        try:
            # ===== 新增监听 date_list.json =====
            date_list_path = os.path.join(public_folder, 'date_list.json')
            if os.path.isfile(date_list_path):
                current_mtime = os.path.getmtime(date_list_path)
                if last_date_list_mtime is None or current_mtime != last_date_list_mtime:
                    try:
                        with open(date_list_path, 'r', encoding='utf-8') as f:
                            new_date_list = json.load(f).get('date_list', [])
                        date_list = new_date_list
                        last_date_list_mtime = current_mtime
                        logger.info(f"[watch_folders] Reloaded date_list.json: {date_list}")
                    except Exception as e:
                        logger.warning(f"Failed to reload date_list.json: {e}")

            # ===== 原有 upload 文件夹检测 =====
            current_upload_files_info = {}
            for f in os.listdir(UPLOAD_FOLDER):
                path = os.path.join(UPLOAD_FOLDER, f)
                if os.path.isfile(path) and f.lower().endswith(('.csv', '.xls', '.xlsx')):
                    current_upload_files_info[f] = os.path.getmtime(path)

            if current_upload_files_info != last_upload_files_info:
                logger.info("Detected change in upload folder, re-running filter_flight...")
                run_filter_flight()
                last_upload_files_info = current_upload_files_info

            # ===== 原有 weather 文件夹检测 =====
            weather_dir = os.path.join(UPLOAD_FOLDER, 'weather')
            os.makedirs(weather_dir, exist_ok=True)

            current_weather_files_info = {}
            for f in os.listdir(weather_dir):
                path = os.path.join(weather_dir, f)
                if os.path.isfile(path) and f.lower().endswith(('.csv', '.xls', '.xlsx')) and not f.endswith('.tmp'):
                    current_weather_files_info[f] = os.path.getmtime(path)

            if current_weather_files_info != last_weather_files_info:
                stable = True
                for f, mtime in current_weather_files_info.items():
                    if os.path.getmtime(os.path.join(weather_dir, f)) != mtime:
                        stable = False
                        break
                if stable:
                    weather_uploaded_flag = True
                    last_weather_files_info = current_weather_files_info

            if weather_uploaded_flag:
                logger.info("Detected stable weather upload, running watherdata_filter...")
                run_watherdata_filter()
                weather_uploaded_flag = False

            # ===== 原有 DQNGNN 流程 =====
            flight_exists = os.path.isfile(FLIGHT_CSV)
            weather_exists = os.path.isfile(WEATHER_CSV)
            if flight_exists and weather_exists:
                flight_mtime = os.path.getmtime(FLIGHT_CSV)
                weather_mtime = os.path.getmtime(WEATHER_CSV)
                if (flight_mtime != last_flight_mtime) or (weather_mtime != last_weather_mtime):
                    if dqngnn_lock.acquire(blocking=False):
                        last_flight_mtime = flight_mtime
                        last_weather_mtime = weather_mtime
                        logger.info("Detected new/updated flight.csv and weather.csv, starting DQNGNN pipeline...")
                        for date in date_list:
                            run_flight_pipeline(
                                date,
                                val_start_time=f'{one}',
                                val_end_time=f'{two}'
                            )
                        logger.info("DQNGNN pipeline finished.")
                        dqngnn_lock.release()


            # ===== 原有 STGMAGNet 流程 =====
            if all(os.path.isfile(f) for f in required_npy_files):
                current_npy_mtime = max(os.path.getmtime(f) for f in required_npy_files)
                if current_npy_mtime != last_npy_mtime:
                    if stgmagnet_lock.acquire(blocking=False):
                        last_npy_mtime = current_npy_mtime
                        logger.info("Detected all required .npy files, starting STGMAGNet test.py...")
                        run_script('test.py', STGMAGNET_DIR)
                        logger.info("STGMAGNet test.py finished. Now running get_flow.py...")
                        run_script('get_flow.py', STGMAGNET_DIR)
                        logger.info("STGMAGNet get_flow.py finished.")

                        run_script('backlog.py', STGMAGNET_DIR)
                        for date in date_list:
                            run_script('backlog_analysis.py', STGMAGNET_DIR, args=[f'{date}'])
                        logger.info("STGMAGNet backlog_analysis.py finish.")
                        stgmagnet_lock.release()

        except Exception as e:
            logger.exception("Error in watch_folders loop")

        time.sleep(poll_interval)

# ---- 启动监听线程 ----
watcher_thread = threading.Thread(target=watch_folders, daemon=True)
watcher_thread.start()

# ---- 启动 Flask ----
if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
