import math
import numpy as np
import pandas as pd
from datetime import datetime, timedelta
import os
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) )  # 指向 airline-vue 根目录
public_folder = os.environ.get('AIRLINE_PREPARED_DIR', os.path.join(BASE_DIR, 'public'))

def log_string(log, string):
    log.write(string + '\n')
    log.flush()
    print(string)

# metric
def metric(pred, label):
    with np.errstate(divide = 'ignore', invalid = 'ignore'):
        mask = np.not_equal(label, 0)
        mask = mask.astype(np.float32)
        mask /= np.mean(mask)
        mae = np.abs(np.subtract(pred, label)).astype(np.float32)
        rmse = np.square(mae)
        mape = np.divide(mae, label)
        mae = np.nan_to_num(mae * mask)
        mae = np.mean(mae)
        rmse = np.nan_to_num(rmse * mask)
        rmse = np.sqrt(np.mean(rmse))
        mape = np.nan_to_num(mape * mask)
        mape = np.mean(mape)
    return mae, rmse, mape

def seq2instance(data, P, Q):
    num_sample = len(data) - P - Q + 1
    x = np.zeros(shape = ((num_sample, P) + data.shape[1 :]))
    y = np.zeros(shape = ((num_sample, Q) + data.shape[1 :]))
    for i in range(num_sample):
        x[i] = data[i : i + P]
        y[i] = data[i + P : i + P + Q]
    return x, y

def loadData(args):
# Traffic
    Traffic = np.load(args.traffic_file)
    planned_all = Traffic[..., :2]
    traffic_all = Traffic[..., -2:]

    num_step = traffic_all.shape[0]
    if args.istest:
        train_steps = round(num_step)
        test_steps = train_steps
        val_steps = train_steps

        train = traffic_all
        val = traffic_all
        test = traffic_all
    else:
        train_steps = round(args.train_ratio * num_step)
        test_steps = round(args.test_ratio * num_step)
        val_steps = num_step - train_steps - test_steps

        train = traffic_all[: train_steps]
        val = traffic_all[train_steps : train_steps + val_steps]
        test = traffic_all[-test_steps :]



    # X, Y
    trainX, trainY = seq2instance(train, args.P, args.Q)
    valX, valY = seq2instance(val, args.P, args.Q)
    testX, testY = seq2instance(test, args.P, args.Q)
    mean, std = np.mean(trainX), np.std(trainX)
    trainX = (trainX - mean) / std
    valX = (valX - mean) / std
    testX = (testX - mean) / std


    if args.istest:
        train_planned = planned_all
        val_planned = planned_all
        test_planned = planned_all
    else:
        train_planned = planned_all[: train_steps]
        val_planned = planned_all[train_steps: train_steps + val_steps]
        test_planned = planned_all[-test_steps:]

    train_planned_x, train_planned_y = seq2instance(train_planned, args.P, args.Q)
    val_planned_x, val_planned_y = seq2instance(val_planned, args.P, args.Q)
    test_planned_x, test_planned_y = seq2instance(test_planned, args.P, args.Q)


    train_planned_X = np.concatenate([train_planned_x, train_planned_y], axis=1).astype(np.float32)
    val_planned_X = np.concatenate([val_planned_x, val_planned_y], axis=1).astype(np.float32)
    test_planned_X = np.concatenate([test_planned_x, test_planned_y], axis=1).astype(np.float32)

    planned_mean, planned_std = np.mean(train_planned_X), np.std(train_planned_X)
    train_planned_X = (train_planned_X - planned_mean) / planned_std
    val_planned_X = (val_planned_X - planned_mean) / planned_std
    test_planned_X = (test_planned_X - planned_mean) / planned_std

    # spatial embedding
    with open(args.SE_file, mode='r') as f:
        lines = f.readlines()
    temp = lines[0].split(' ')
    N, dims = int(temp[0]), int(temp[1])
    SE = np.zeros(shape = (N, dims), dtype = np.float32)
    for line in lines[1 :]:
        temp = line.split(' ')
        index = int(temp[0])
        SE[index] = temp[1 :]
        
    # temporal embedding
    df = np.load(getattr(args, 'time_file', f'{public_folder}/time_steps.npy'))
    time_steps = pd.to_datetime(df)
    dayofweek = np.array([t.weekday() for t in time_steps]).reshape(-1, 1)
    timeofday = np.array([t.hour for t in time_steps]).reshape(-1, 1)
    Time = np.concatenate((dayofweek, timeofday), axis=-1)


    if args.istest:
        train_time = Time
        val_time = Time
        test_time = Time
    else:
        train_time = Time[:train_steps]
        val_time = Time[train_steps : train_steps + val_steps]
        test_time = Time[-test_steps:]

    def process_te(time_data, P, Q):
        te_X, te_Y = seq2instance(time_data, P, Q)
        return np.concatenate((te_X, te_Y), axis=1).astype(np.int32)
    
    trainTE = process_te(train_time, args.P, args.Q)
    valTE = process_te(val_time, args.P, args.Q)
    testTE = process_te(test_time, args.P, args.Q)


    # Weather
    Weather = np.load(args.weather_file)
    mean1 = np.mean(Weather[:, :, :5], axis=(0, 1))
    std1 = np.std(Weather[:, :, :5], axis=(0, 1))
    new_Weather = np.copy(Weather)
    new_Weather[:, :, :5] = (new_Weather[:, :, :5] - mean1) / std1
    Weather = new_Weather


    if args.istest:
        train = Weather
        val = Weather
        test = Weather
    else:
        train = Weather[: train_steps]
        val = Weather[train_steps: train_steps + val_steps]
        test = Weather[-test_steps:]
    trainWeather = seq2instance(train, args.P, args.Q)
    trainWeather = np.concatenate(trainWeather, axis=1).astype(np.float32)
    valWeather = seq2instance(val, args.P, args.Q)
    valWeather = np.concatenate(valWeather, axis=1).astype(np.float32)
    testWeather = seq2instance(test, args.P, args.Q)
    testWeather = np.concatenate(testWeather, axis=1).astype(np.float32)

    # dist
    dist = np.load(args.dist_file)
    std = np.std(dist)
    A = np.exp(- dist ** 2 / std ** 2)
    D = np.sum(A, axis = 1)
    D = np.diag(D ** -0.5)
    A = np.matmul(np.matmul(D, A), D)
    A = A.astype(np.float32)

    return (trainX,train_planned_X, trainTE, trainWeather, trainY, valX,val_planned_X, valTE, valWeather, valY,
            testX,test_planned_X, testTE, testWeather, testY, SE, mean, std, A)
