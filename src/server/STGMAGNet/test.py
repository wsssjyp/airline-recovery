import math
import argparse
import utils
import time
import numpy as np
import tensorflow as tf

import os
#获取public文件夹路径
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) )  # 指向 airline-vue 根目录
public_folder = os.environ.get('AIRLINE_PREPARED_DIR', os.path.join(BASE_DIR, 'public'))

parser = argparse.ArgumentParser()
parser.add_argument('--P', type = int, default = 24 * 2,
                    help = 'history steps')
parser.add_argument('--Q', type = int, default = 24 * 2,
                    help = 'prediction steps')
parser.add_argument('--train_ratio', type = float, default = 0.6,
                    help = 'this is test file dont need to be changed!!!')
parser.add_argument('--val_ratio', type = float, default = 0.2,
                    help = 'this is test file dont need to be changed!!!')
parser.add_argument('--test_ratio', type = float, default = 0.2,
                    help = 'this is test file dont need to be changed!!!')
parser.add_argument('--batch_size', type = int, default = 8,
                    help = 'batch size')
parser.add_argument('--traffic_file', default = f'{public_folder}/flight_matrix.npy',
                    help = 'traffic file')
parser.add_argument('--SE_file', default = 'data\\SE2_converted.txt',
                    help = 'spatial emebdding file')#机场空间数据
parser.add_argument('--weather_file', default = f'{public_folder}/weather_data.npy',
                    help = 'spatial emebdding file')
parser.add_argument('--dist_file', default = 'data\\dist2_normalized.npy',
                    help = 'spatial emebdding file')
parser.add_argument('--model_file', default = 'data\\result8\\attention-score',
                    help = 'pre-trained model')#网络模型待定
parser.add_argument('--log_file', default = 'data\\result8\\attention-score',
                    help = 'log file')
parser.add_argument('--output_np_dir', default = 'data\\result8',
                    help = 'npy file')
parser.add_argument('--istest', default = True,
                    help = 'test')
args = parser.parse_args()

start = time.time()

log = open(args.log_file, 'w')
utils.log_string(log, str(args)[10 : -1])

# load data
utils.log_string(log, 'loading data...')
(trainX,train_p, trainTE, trainWeather, trainY, valX,val_p, valTE, valWeather, valY,
 testX,test_p, testTE, testWeather, testY, SE, mean, std, A) = utils.loadData(args)#初始化所有的数据

num_test =testX.shape[0]
utils.log_string(log, 'testX:  %s\t\ttestY:  %s' % (testX.shape, testY.shape))
utils.log_string(log, 'data loaded!')

# test model
utils.log_string(log, '**** testing model ****')
utils.log_string(log, 'loading model from %s' % args.model_file)
graph = tf.Graph()
with graph.as_default():
    saver = tf.compat.v1.train.import_meta_graph(args.model_file + '.meta')
config = tf.compat.v1.ConfigProto()
config.gpu_options.allow_growth = True
with tf.compat.v1.Session(graph = graph, config = config) as sess:
    saver.restore(sess, args.model_file)
    parameters = 0
    for variable in tf.compat.v1.trainable_variables():
        parameters += np.prod([int(x) for x in variable.get_shape()])
    utils.log_string(log, 'trainable parameters: {:,}'.format(parameters))
    pred = graph.get_collection(name = 'pred')[0]
    utils.log_string(log, 'model restored!')
    utils.log_string(log, 'evaluating...')


    testPred = []
    num_batch = math.ceil(num_test / args.batch_size)
    start_test = time.time()
    for batch_idx in range(num_batch):
        start_idx = batch_idx * args.batch_size
        end_idx = min(num_test, (batch_idx + 1) * args.batch_size)
        feed_dict = {
            'X:0': testX[start_idx : end_idx],
            'TE:0': testTE[start_idx : end_idx],
            'planned:0': test_p[start_idx: end_idx],
            'Weather:0': testWeather[start_idx : end_idx],
            'is_training:0': False}
        pred_batch = sess.run(pred, feed_dict = feed_dict)
        testPred.append(pred_batch)
    end_test = time.time()
    testPred = np.concatenate(testPred, axis = 0)

test_mae, test_rmse, test_mape = utils.metric(testPred, testY)



utils.log_string(log, 'testing time: %.1fs' % (end_test - start_test))
utils.log_string(log, '                MAE\t\tRMSE\t\tMAPE')
utils.log_string(log, 'test             %.2f\t\t%.2f\t\t%.2f%%' %
                 (test_mae, test_rmse, test_mape * 100))
utils.log_string(log, 'performance in each prediction step')
MAE, RMSE, MAPE = [], [], []
for q in range(args.Q):
    mae, rmse, mape = utils.metric(testPred[:, q], testY[:, q])
    MAE.append(mae)
    RMSE.append(rmse)
    MAPE.append(mape)
    utils.log_string(log, 'step: %02d         %.2f\t\t%.2f\t\t%.2f%%' %
                     (q + 1, mae, rmse, mape * 100))
average_mae = np.mean(MAE)
average_rmse = np.mean(RMSE)
average_mape = np.mean(MAPE)
utils.log_string(
    log, 'average:         %.2f\t\t%.2f\t\t%.2f%%' %
    (average_mae, average_rmse, average_mape * 100))
####
MAE = np.zeros(shape = testPred.shape[1 :])
RMSE = np.zeros(shape = testPred.shape[1 :])
for q in range(args.Q):
    for i in range(testPred.shape[2]):
        for j in range(testPred.shape[3]):
            mae, rmse, mape = utils.metric(testPred[:, q, i, j], testY[:, q, i, j])
            MAE[q, i, j] = mae
            RMSE[q, i, j] = rmse
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) )  # 指向 airline-vue 根目录
stgmagnet_folder = os.path.join(os.environ.get('AIRLINE_RESULT_DIR', os.path.join(BASE_DIR, 'public')), 'STGMAGNet')
if not os.path.exists(stgmagnet_folder):
    os.makedirs(stgmagnet_folder, exist_ok=True)
print("STGMAGNet文件夹路径:", stgmagnet_folder)
# np.save(file_path+'MAE', MAE)
# np.save(file_path+'RMSE', RMSE)
np.save(f"{stgmagnet_folder}/Pred.npy", testPred)
np.save(f"{stgmagnet_folder}/True.npy", testY)
####
end = time.time()
utils.log_string(log, 'total time: %.1fmin' % ((end - start) / 60))
log.close()
