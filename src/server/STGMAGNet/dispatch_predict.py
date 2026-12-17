"""A single TensorFlow graph/session for serial dashboard and recovery requests."""
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace

import numpy as np
import tensorflow as tf

DATA = Path(__file__).resolve().parent / 'data'


class Predictor:
    def __init__(self):
        checkpoint = str(DATA / 'result8/attention-score')
        graph = tf.Graph()
        with graph.as_default():
            saver = tf.compat.v1.train.import_meta_graph(checkpoint + '.meta')
        cfg = tf.compat.v1.ConfigProto(intra_op_parallelism_threads=2, inter_op_parallelism_threads=1)
        cfg.gpu_options.allow_growth = True
        self.session = tf.compat.v1.Session(graph=graph, config=cfg)
        with graph.as_default():
            saver.restore(self.session, checkpoint)
        self.prediction = graph.get_collection('pred')[0]

    def predict(self, x, te, planned, weather):
        feed = {'X:0': x, 'TE:0': te, 'planned:0': planned, 'Weather:0': weather, 'is_training:0': False}
        y = self.session.run(self.prediction, feed_dict=feed)
        if y.shape != (len(x), 48, 112, 2) or not np.isfinite(y).all():
            raise ValueError('Invalid STGMAGNet output')
        return y

    def dispatch(self, path, output):
        with np.load(path, allow_pickle=False) as data:
            y = self.predict(*(data[key][None] for key in ('X','TE','planned','Weather')))
        np.save(output / (path.stem+'.npy'), y[0].clip(min=0))

    def dashboard(self, prepared, output):
        import utils
        args = SimpleNamespace(P=48, Q=48, istest=True, traffic_file=prepared/'flight_matrix.npy',
                               weather_file=prepared/'weather_data.npy', time_file=prepared/'time_steps.npy',
                               SE_file=DATA/'SE2_converted.txt', dist_file=DATA/'dist2_normalized.npy')
        x, planned, te, weather, labels = utils.loadData(args)[10:15]
        y = np.concatenate([self.predict(x[i:i+8], te[i:i+8], planned[i:i+8], weather[i:i+8])
                            for i in range(0, len(x), 8)])
        folder = output/'STGMAGNet'
        folder.mkdir(exist_ok=True)
        np.save(folder/'Pred.npy', y)
        np.save(folder/'True.npy', labels)
        with (output/'tensorflow.log').open('w', encoding='utf8') as log:
            print('MAE RMSE MAPE', file=log)
            for name, pred, target in [('test', y, labels)] + [
                    (f'step {i+1}', y[:,i], labels[:,i]) for i in range(48)]:
                print(name, *utils.metric(pred, target), file=log)

    def serve(self):
        # Only this private pipe carries commands. stdout is reserved for acknowledgments.
        for seq, line in enumerate(sys.stdin, 1):
            command, *paths = json.loads(line)
            start = perf_counter()
            with redirect_stdout(sys.stderr):
                if command == 'warmup':
                    self.predict(np.zeros((1,48,112,2), np.float32), np.zeros((1,96,2), np.int32),
                                 np.zeros((1,96,112,2), np.float32), np.zeros((1,96,112,38), np.float32))
                elif command == 'dispatch':
                    self.dispatch(*map(Path, paths))
                elif command == 'dashboard':
                    self.dashboard(*map(Path, paths))
                else:
                    raise ValueError('Unknown forecast command')
            print(json.dumps(dict(pid=os.getpid(), sequence=seq, command=command,
                                  elapsed_ms=round((perf_counter()-start)*1000, 2))), flush=True)


if __name__ == '__main__':
    model = Predictor()
    try:
        if sys.argv[1] == '--serve':
            model.serve()
        else:
            for name in sys.argv[2:]:
                model.dispatch(Path(name), Path(sys.argv[1]))
    finally:
        model.session.close()
