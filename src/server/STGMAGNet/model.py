import tf_utils
from tensorflow.keras import layers
import tensorflow.keras.backend as K

import tensorflow as tf
from tensorflow.keras import layers


class MambaBlock(layers.Layer):
    def __init__(self, units, state_size=16, kernel_size=3, parallel=True, **kwargs):
        """
        Mamba 模块实现
        :param units: 输出维度
        :param state_size: 状态空间维度 (默认 16)
        :param kernel_size: 一维卷积核大小 (默认 3)
        :param parallel: 是否使用并行模式 (训练时 True，推理时 False)
        """
        super().__init__(**kwargs)
        self.units = units
        self.state_size = state_size
        self.kernel_size = kernel_size
        self.parallel = parallel

    def build(self, input_shape):
        dim = input_shape[-1]
        self.in_proj = layers.Dense(2 * dim, use_bias=False)
        self.conv1d = layers.Conv1D(
            filters=dim,
            kernel_size=self.kernel_size,
            padding='same',
            use_bias=False
        )
        self.x_proj = layers.Dense(dim + 2 * self.state_size, use_bias=False)
        self.A = self.add_weight(
            shape=(self.state_size, dim),
            initializer=tf.keras.initializers.RandomNormal(mean=-3.0, stddev=0.1),
            name='A'
        )
        self.delta_proj = layers.Dense(dim, use_bias=True)
        self.out_proj = layers.Dense(self.units, use_bias=False)
        self.norm = layers.LayerNormalization(epsilon=1e-5)
        super().build(input_shape)

    def call(self, inputs):
        """
        输入:  [batch, seq_len, dim]
        输出:  [batch, seq_len, units]
        """
        x = inputs
        batch_size = tf.shape(x)[0]
        seq_len = tf.shape(x)[1]
        dim = tf.shape(x)[2]

        x_proj = self.in_proj(x)
        x, z = tf.split(x_proj, num_or_size_splits=2, axis=-1)

        x = self.conv1d(x)  # [b, seq, dim]
        x_params = self.x_proj(x)  # [b, seq, dim + 2*state_size]
        delta, B, C = tf.split(
            x_params,
            num_or_size_splits=[dim, self.state_size, self.state_size],
            axis=-1
        )  # delta: [b,seq,dim],  B: [b,seq,state_size], C: [b,seq,state_size]

        # delta
        delta = tf.nn.softplus(self.delta_proj(delta)) + 1e-5  # [b, seq, dim]

        if self.parallel:
            deltaA = tf.exp(tf.einsum('bld,nd->blnd', delta, self.A))  # [b, seq, state_size, dim]
            deltaB_u = delta[..., tf.newaxis] * B[..., tf.newaxis, :]  # [b, seq, dim, state_size]
            deltaB_u = tf.transpose(deltaB_u, [0, 1, 3, 2])            # [b, seq, state_size, dim]
            diag = tf.linalg.diag(tf.ones(seq_len, dtype=tf.float32))
            lower_tri = tf.linalg.band_part(diag, -1, 0)
            combined = deltaA * deltaB_u  # [b, seq, state_size, dim]
            state = tf.einsum('tl,blnd->btnd', lower_tri, combined)  # [b, seq, state_size, dim]
            state = tf.reduce_sum(state, axis=-1)  # [b, seq, state_size]
            y = tf.einsum('btd,bd->bt', state, tf.reduce_mean(C, axis=1))  # [b, seq]
            y = y[..., tf.newaxis]  # [b, seq, 1]


        else:
            state = tf.zeros((batch_size, self.state_size, dim), dtype=tf.float32)
            ta = tf.TensorArray(dtype=tf.float32, size=seq_len)

            for t in tf.range(seq_len):

                deltaA_t = tf.exp(tf.einsum('bd,nd->bnd', delta[:, t], self.A))  # [b, state_size, dim]

                deltaB_u_t = delta[:, t, tf.newaxis] * B[:, t, :, tf.newaxis]  # [b, state_size, dim]

                state = deltaA_t * state + deltaB_u_t * x[:, t, tf.newaxis, :]

                y_t = tf.reduce_sum(C[:, t, :, tf.newaxis] * state, axis=[1, 2])  # [b]

                ta = ta.write(t, y_t)
            y = tf.transpose(ta.stack(), [1, 0])  # [b, seq]

            y = y[..., tf.newaxis]  # [b, seq, 1]
        y = y * tf.nn.silu(z)
        y = self.out_proj(y)
        y = self.norm(y)

        return y



def placeholder(P, Q, N, f_dim,w_dim):
    X = tf.compat.v1.placeholder(
        shape = (None, P, N, 2), dtype = tf.float32, name = 'X')
    TE = tf.compat.v1.placeholder(
        shape = (None, P + Q, 2), dtype = tf.int32, name = 'TE')
    Weather = tf.compat.v1.placeholder(
        shape = (None, P + Q, N, w_dim), dtype = tf.float32, name = 'Weather')
    label = tf.compat.v1.placeholder(
        shape = (None, Q, N, 2), dtype = tf.float32, name = 'label')
    planned = tf.compat.v1.placeholder(
        shape=(None, P + Q, N, 2),
        dtype=tf.float32,
        name='planned'
    )
    is_training = tf.compat.v1.placeholder(
        shape = (), dtype = tf.bool, name = 'is_training')
    return X, TE, Weather, label,planned, is_training
def FC(x, units, activations, bn, bn_decay, is_training, use_bias = True, drop = None):
    if isinstance(units, int):
        units = [units]
        activations = [activations]
    elif isinstance(units, tuple):
        units = list(units)
        activations = list(activations)
    assert type(units) == list
    for num_unit, activation in zip(units, activations):
        if drop is not None:
            x = tf_utils.dropout(x, drop = drop, is_training = is_training)
        x = tf_utils.conv2d(
            x, output_dims = num_unit, kernel_size = [1, 1], stride = [1, 1],
            padding = 'VALID', use_bias = use_bias, activation = activation,
            bn = bn, bn_decay = bn_decay, is_training = is_training)
    return x
def GC2(x, A, bn, bn_decay, is_training):
    '''
    x: [None, P, N, d] 
    A: [N, N] 2d normalized laplacian matrix
    '''
    P = x.get_shape()[1].value
    N = x.get_shape()[2].value
    d = x.get_shape()[3].value
    z = tf.reshape(tf.transpose(x, perm = (2, 0, 1, 3)), shape = (N, -1))
    z = tf.reshape(tf.matmul(A, z), shape = (N, -1, P, d))
    z = tf.transpose(z, perm = (1, 2, 0, 3))
    z = FC(
        z, units = [d, d], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    return z

def STEmbedding(SE, TE, T, D, bn, bn_decay, is_training):
    '''
    将空间和时间特征分别编码为高维表示，并通过相加的方式融合，生成统一的时空嵌入
    spatio-temporal embedding
    SE:     [N, D]
    TE:     [batch_size, P + Q, 2] (dayofweek, timeofday)
    T:      num of time steps in one day
    D:      output dims
    retrun: [batch_size, P + Q, N, D]
    '''
    SE = tf.expand_dims(tf.expand_dims(SE, axis = 0), axis = 0)#[1, 1, N, D]
    SE = FC(
        SE, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    
    
    # temporal embedding
    dayofweek = tf.one_hot(TE[..., 0], depth = 7)
    timeofday = tf.one_hot(TE[..., 1], depth = T)
    TE = tf.concat((dayofweek, timeofday), axis = -1)
    TE = tf.expand_dims(TE, axis = 2)
    TE = FC(
        TE, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    return SE + TE


def spatialAttention(X, STE, K, d, bn, bn_decay, is_training):
    '''
    spatial attention mechanism
    X:      [batch_size, num_step, N, D]
    STE:    [batch_size, num_step, N, D]
    K:      number of attention heads
    d:      dimension of each attention outputs
    return: [batch_size, num_step, N, D]
    '''

    D = K * d
    # [batch_size, num_step, N, 2D]
    X = tf.concat((X, STE), axis = -1)

    # [batch_size, num_step, N, K * d]
    query = FC(
        X, units = D, activations = tf.nn.relu,
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    key = FC(
        X, units = D, activations = tf.nn.relu,
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    value = FC(
        X, units = D, activations = tf.nn.relu,
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    # [K * batch_size, num_step, N, d]
    query = tf.concat(tf.split(query, K, axis = -1), axis = 0)
    key = tf.concat(tf.split(key, K, axis = -1), axis = 0)
    value = tf.concat(tf.split(value, K, axis = -1), axis = 0)
    # [K * batch_size, num_step, N, N]
    attention = tf.matmul(query, key, transpose_b = True)
    attention /= (d ** 0.5)
    attention = tf.nn.softmax(attention, axis = -1)
    dropout_layer = tf.keras.layers.Dropout(rate=0.2)
    attention = dropout_layer(attention, training=is_training)
    X = tf.matmul(attention, value)
    # [batch_size, num_step, N, D]
    X = tf.concat(tf.split(X, K, axis = 0), axis = -1)
    X = FC(
        X, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    return X, attention
def temporalAttention(X, STE, K, d, bn, bn_decay, is_training, mask = True):
    '''
    temporal attention mechanism
    X:      [batch_size, num_step, N, D]
    STE:    [batch_size, num_step, N, D]
    K:      number of attention heads
    d:      dimension of each attention outputs
    return: [batch_size, num_step, N, D]
    '''

    D = K * d
    X = tf.concat((X, STE), axis = -1)
    # [batch_size, num_step, N, K * d]
    query = FC(
        X, units = D, activations = tf.nn.relu,
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    key = FC(
        X, units = D, activations = tf.nn.relu,
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    value = FC(
        X, units = D, activations = tf.nn.relu,
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    # [K * batch_size, num_step, N, d]
    query = tf.concat(tf.split(query, K, axis = -1), axis = 0)
    key = tf.concat(tf.split(key, K, axis = -1), axis = 0)
    value = tf.concat(tf.split(value, K, axis = -1), axis = 0)
    # query: [K * batch_size, N, num_step, d]
    # key:   [K * batch_size, N, d, num_step]
    # value: [K * batch_size, N, num_step, d]
    query = tf.transpose(query, perm = (0, 2, 1, 3))
    key = tf.transpose(key, perm = (0, 2, 3, 1))
    value = tf.transpose(value, perm = (0, 2, 1, 3))
    # [K * batch_size, N, num_step, num_step]
    attention = tf.matmul(query, key)
    attention /= (d ** 0.5)
    # mask attention score
    if mask:
        batch_size = tf.shape(X)[0]
        num_step = X.get_shape()[1].value
        N = X.get_shape()[2].value
        mask = tf.ones(shape = (num_step, num_step))
        mask = tf.linalg.LinearOperatorLowerTriangular(mask).to_dense()
        mask = tf.expand_dims(tf.expand_dims(mask, axis = 0), axis = 0)
        mask = tf.tile(mask, multiples = (K * batch_size, N, 1, 1))
        mask = tf.cast(mask, dtype = tf.bool)
        attention = tf.compat.v2.where(
            condition = mask, x = attention, y = -2 ** 15 + 1)
    # softmax   
    attention = tf.nn.softmax(attention, axis = -1)
    dropout_layer = tf.keras.layers.Dropout(rate=0.2)
    attention = dropout_layer(attention, training=is_training)
    # [batch_size, num_step, N, D]
    X = tf.matmul(attention, value)
    X = tf.transpose(X, perm = (0, 2, 1, 3))
    X = tf.concat(tf.split(X, K, axis = 0), axis = -1)
    X = FC(
        X, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    return X, attention
def gatedFusion(HS, HT, D, bn, bn_decay, is_training):
    '''
    gated fusion
    HS:     [batch_size, num_step, N, D]
    HT:     [batch_size, num_step, N, D]
    D:      output dims
    return: [batch_size, num_step, N, D]
    '''
    XS = FC(
        HS, units = D, activations = None,
        bn = bn, bn_decay = bn_decay,
        is_training = is_training, use_bias = False)
    XT = FC(
        HT, units = D, activations = None,
        bn = bn, bn_decay = bn_decay,
        is_training = is_training, use_bias = True)
    z = tf.nn.sigmoid(tf.add(XS, XT))
    H = tf.add(tf.multiply(z, HS), tf.multiply(1 - z, HT))
    H = FC(
        H, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    return H

def STAttBlock(X, STE, K, d, bn, bn_decay, is_training, mask = True):
    HS, spatial_attention = spatialAttention(X, STE, K, d, bn, bn_decay, is_training)
    HT, temporal_attention = temporalAttention(X, STE, K, d, bn, bn_decay, is_training, mask = mask)
    H = gatedFusion(HS, HT, K * d, bn, bn_decay, is_training)
    return tf.add(X, H), spatial_attention, temporal_attention
def transformAttention(X, STE_P, STE_Q,planned_p,planned_q, K, d, bn, bn_decay, is_training):
    '''
    transform attention mechanism
    X:      [batch_size, P, N, D]
    STE_P:  [batch_size, P, N, D]
    STE_Q:  [batch_size, Q, N, D]
    planned_p: [batch_size, P, N, D]
    planned_q: [batch_size, Q, N, D]
    K:      number of attention heads
    d:      dimension of each attention outputs
    return: [batch_size, Q, N, D]
    '''
    D = K * d
    # query: [batch_size, Q, N, K * d]
    # key:   [batch_size, P, N, K * d]
    # value: [batch_size, P, N, K * d]
    # STE_Q_with_planned = tf.concat([STE_Q, planned_q], axis=-1)
    # STE_P_with_planned = tf.concat([STE_P, planned_p], axis=-1)
    STE_Q_with_planned = STE_Q + 1.5*planned_q
    STE_P_with_planned = STE_P + 1.5*planned_p
    query = FC(
        STE_Q_with_planned, units = D, activations = tf.nn.relu,
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    key = FC(
        STE_P_with_planned, units = D, activations = tf.nn.relu,
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    value = FC(
        X, units = D, activations = tf.nn.relu,
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    query = tf.concat(tf.split(query, K, axis = -1), axis = 0)
    key = tf.concat(tf.split(key, K, axis = -1), axis = 0)
    value = tf.concat(tf.split(value, K, axis = -1), axis = 0)
    query = tf.transpose(query, perm = (0, 2, 1, 3))
    key = tf.transpose(key, perm = (0, 2, 3, 1))
    value = tf.transpose(value, perm = (0, 2, 1, 3))
    attention = tf.matmul(query, key)
    attention /= (d ** 0.5)
    attention = tf.nn.softmax(attention, axis = -1)
    X = tf.matmul(attention, value)
    X = tf.transpose(X, perm = (0, 2, 1, 3))
    X = tf.concat(tf.split(X, K, axis = 0), axis = -1)
    X = FC(
        X, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    return X, attention
    
def GMAN(X,planned, TE, Weather, SE, A, P, Q, T, L, K, d, bn, bn_decay, is_training):
    '''
    GMAN
    X：       [batch_size, P, N]
    TE：      [batch_size, P + Q, 2] (time-of-day, day-of-week)时间嵌入
    SE：      [N, K * d]结点嵌入
    P：       number of history steps
    Q：       number of prediction steps
    T：       one day is divided into T steps
    L：       number of STAtt blocks in the encoder/decoder
    K：       number of attention heads
    d：       dimension of each attention head outputs
    return：  [batch_size, Q, N]
    '''
    D = K * d # 多头注意力的总维度
# ---------------------------第一部分：外部影响处理（机场数据和天气数据）----------------------------
    # input
    print(X.shape)
    X = FC(
        X, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    W = FC(
        Weather, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    W = GC2(W, A, bn = bn, bn_decay = bn_decay, is_training = is_training)
    # 输出形状：[batch_size, P+Q, N, D]

    batch_size = tf.shape(W)[0]
    N = W.get_shape()[2]
    W = tf.transpose(W, perm=(0, 2, 1, 3))  # 转置为 [batch_size, N, P+Q, D]
    W = tf.reshape(W, shape=(batch_size * N, P + Q, D))  # 合并维度
    # mamba_block = MambaBlock(units=D,state_size=16,kernel_size=5, parallel=is_training)
    # # W = mamba_block(W)
    for _ in range(2):
        W = MambaBlock(units=D, state_size=16, kernel_size=5, parallel=is_training)(W)



    #
    # # 第二步：时间特征提取（用GRU捕捉时间依赖）
    # batch_size = tf.shape(W)[0]
    # # batch_size=8
    # # print("batch_size:",batch_size)
    # N = W.get_shape()[2]
    # # print("N:",N)
    # W = tf.transpose(W, perm = (0, 2, 1, 3))# 转置为 [batch_size, N, P+Q, D]
    # # print("W:", W.shape)
    # W = tf.reshape(W, shape = (batch_size * N, P + Q, D))# 合并维度便于GRU处理
    # # print("W:", W.shape)
    # cell = tf.keras.layers.GRUCell(units = D)
    # W = tf.keras.layers.RNN(cell = cell, return_sequences = True)(W)

    # 输出形状：[batch_size*N, P+Q, D]

    W = tf.reshape(W, shape = (batch_size, N, P + Q, D))
    W = tf.transpose(W, perm = (0, 2, 1, 3))# 转置回 [batch_size, P+Q, N, D]

    W = FC(
        W, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    W_P = W[:, : P]
    W_Q = W[:, P :]

    X = X - W_P
    X = FC(
        X, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    planned=FC(
        planned, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)#[batch_size, P+Q, N, D]
    planned_p= planned[:, : P]# [batch_size, P, N, D]
    planned_q= planned[:, P :]# [batch_size, Q, N, D]
   #--------------------------------外部影响处理完成-----------------------     
   
   
   
    #-----------动态捕捉机场数据的时空依赖-------------------
    # STE
    STE = STEmbedding(SE, TE, T, D, bn, bn_decay, is_training)
    STE_P = STE[:, : P]
    STE_Q = STE[:, P :]
    #-------------------处理完成-----------------------------------------
    
    
    # encoder
    for _ in range(L):#L个encoder
        residual = X
        X, spatial_attention_encoder, temporal_attention_encoder = STAttBlock(X, STE_P, K, d, bn, bn_decay, is_training)
        X = X + residual
    # transAtt

    X, transform_attention = transformAttention(
        X, STE_P, STE_Q,planned_p,planned_q, K, d, bn, bn_decay, is_training)
    # X, transform_attention = transformAttention(
        # X, STE_P, STE_Q,planned_p,planned_q, K, d, bn, bn_decay, is_training)
    # decoder
    for _ in range(L):#L个decoder
        X, spatial_attention_decoder, temporal_attention_decoder = STAttBlock(X, STE_Q, K, d, bn, bn_decay, is_training)


    # output
    X = FC(
        X, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training,
        use_bias = True, drop = 0.1)

    # Weather
    W_Q = FC(
        Weather[:, P :], units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)# 输出形状：[batch_size, Q, N, D]
    W_Q = GC2(W_Q, A, bn = bn, bn_decay = bn_decay, is_training = is_training)
    W_Q = tf.transpose(W_Q, perm = (0, 2, 1, 3))
    print("W_Q:", W_Q.shape)
    W_Q = tf.reshape(W_Q, shape = (batch_size * N, Q, D))
    cell_Q = tf.keras.layers.GRUCell(units = D)
    W_Q = tf.keras.layers.RNN(cell = cell_Q, return_sequences = True)(W_Q)
    W_Q = tf.reshape(W_Q, shape = (batch_size, N, Q, D))
    W_Q = tf.transpose(W_Q, perm = (0, 2, 1, 3))
    W_Q = FC(
        W_Q, units = [D, D], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training)
    X = X + W_Q
    X = FC(
        X, units = [D, 2], activations = [tf.nn.relu, None],
        bn = bn, bn_decay = bn_decay, is_training = is_training,
        use_bias = True, drop = 0.1)


    return X, spatial_attention_encoder, temporal_attention_encoder, transform_attention, spatial_attention_decoder, temporal_attention_decoder

def mae_loss(pred, label):
    mask = tf.not_equal(label, 0)
    mask = tf.cast(mask, tf.float32)
    mask /= tf.reduce_mean(mask)
    mask = tf.compat.v2.where(
        condition = tf.math.is_nan(mask), x = 0., y = mask)
    loss = tf.abs(tf.subtract(pred, label))
    loss *= mask
    loss = tf.compat.v2.where(
        condition = tf.math.is_nan(loss), x = 0., y = loss)
    loss = tf.reduce_mean(loss)
    return loss
