
# PyMonitor 1.0

轻量级 Python 网站与服务器监控系统，Flask + SQLite。

## 功能
- HTTP / HTTPS 状态监控
- TCP 端口连通性监控
- Ping 检测（需要系统存在 ping 命令）
- SSL 证书有效期检测
- 自动检测、历史记录、响应时间图表
- Telegram 故障与恢复通知
- 中文 / English 界面
- 管理员登录、修改密码、公共状态页

## 本地运行
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export SECRET_KEY='请替换为随机长字符串'
export ADMIN_USER='admin'
export ADMIN_PASSWORD='请设置至少8位强密码'
python app.py
```
访问 `http://服务器IP:3000`

## 环境变量
| 变量 | 默认值 | 说明 |
|---|---|---|
| PORT | 3000 | Web 端口 |
| DATA_DIR | ./data | 数据目录 |
| DATABASE_PATH | DATA_DIR/monitor.db | SQLite 数据库路径 |
| SECRET_KEY | 不安全默认值 | Flask 会话密钥，务必修改 |
| ADMIN_USER | admin | 首次启动创建的管理员用户名 |
| ADMIN_PASSWORD | ChangeMe123! | 首次启动创建管理员密码 |
| CHECK_INTERVAL | 60 | 全局轮询周期秒数（最低15秒） |
| REQUEST_TIMEOUT | 10 | 网络检测超时秒数 |
| HISTORY_DAYS | 30 | 历史记录保留天数 |
| TELEGRAM_BOT_TOKEN | 空 | Telegram Bot Token |
| TELEGRAM_CHAT_ID | 空 | Telegram Chat ID |

重要：管理员只在数据库中尚无对应用户名时创建。后续修改 ADMIN_PASSWORD 环境变量不会覆盖数据库中的密码，请在网页“设置”中修改。

## 部署说明
建议使用持续运行的 Python VPS、容器或支持常驻 Web 进程的平台。不要直接部署在会冻结/休眠后台进程的纯 Serverless 平台；后台检测线程需要持续运行。Gunicorn 使用单 worker，避免多个 worker 重复启动监控调度线程。

## 注意事项
- 生产环境请使用强 `SECRET_KEY` 和管理员密码，并配置 HTTPS 反向代理。
- SQLite 文件必须放在持久化磁盘或挂载卷中。
- Ping 依赖宿主系统 ping 命令和 ICMP 权限；部分容器平台不允许 ICMP。
- Telegram 通知需要设置 Bot Token 与 Chat ID。
- 目前每个启用监控在自己的间隔到期后执行检测；单实例模式适合轻量部署。
- HTTP 状态码 200–399 视为正常。
- 公共状态页会展示所有已启用监控项目的名称和状态，请勿添加不希望公开的项目。
