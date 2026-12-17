import os
from flask import Flask, send_from_directory

# 获取 dist 的绝对路径
DIST_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "dist"))
print(DIST_DIR)
# Flask 初始化，指定静态文件目录
app = Flask(__name__, static_folder=DIST_DIR, static_url_path="")

# 首页
@app.route("/")
def index():
    return send_from_directory(DIST_DIR, "index.html")

# Vue Router history 模式支持
@app.route("/<path:path>")
def serve_vue_app(path):
    file_path = os.path.join(DIST_DIR, path)
    if os.path.isfile(file_path):
        return send_from_directory(DIST_DIR, path)
    else:
        return send_from_directory(DIST_DIR, "index.html")

if __name__ == "__main__":
    app.run(debug=True)
