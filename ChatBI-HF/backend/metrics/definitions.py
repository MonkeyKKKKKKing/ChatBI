"""14 个指标的权威定义（口径来自 DRD §5，唯一权威）。

每指标输出: value / baseline / change_rate / caliber_tag
- caliber_tag: exact(精确口径) / proxy(代理口径) —— 供置信度分级使用
- 基线: 上线前 7 日均值（LAUNCH_DATE=2014-05-15）；无上线指标用前 7 日均值
"""
LAUNCH_DATE = "2014-05-15"

METRIC_DEFS = {
    # 订单维度（DS-1 Olist）
    "M01": {"name": "GMV", "sql": "SELECT SUM(gmv) FROM orders WHERE order_date = ?", "caliber": "exact"},
    "M02": {"name": "客单价", "sql": "SELECT SUM(CASE WHEN is_paid THEN gmv ELSE 0 END)/NULLIF(SUM(CASE WHEN is_paid THEN 1 ELSE 0 END),0) FROM orders WHERE order_date = ?", "caliber": "exact", "note": "支付订单 GMV 均值"},
    "M03": {"name": "订单数", "sql": "SELECT SUM(CASE WHEN is_paid THEN 1 ELSE 0 END) FROM orders WHERE order_date = ?", "caliber": "exact"},
    "M04": {"name": "支付完成率", "sql": "SELECT SUM(CASE WHEN is_paid THEN 1 ELSE 0 END)*1.0/NULLIF(COUNT(*),0) FROM orders WHERE order_date = ?", "caliber": "exact"},
    # 人维度（DS-2 RetailRocket）
    "M05": {"name": "日活 UV", "sql": "SELECT COUNT(DISTINCT user_id) FROM events WHERE event_date = ?", "caliber": "exact"},
    "M06": {"name": "新客数", "sql": "SELECT COUNT(DISTINCT user_id) FROM users WHERE source='retailrocket' AND first_seen_date = ?", "caliber": "exact"},
    "M07": {"name": "功能曝光→点击率", "sql": "SELECT SUM(CASE WHEN event_name='add_to_cart' THEN 1 ELSE 0 END)*1.0/NULLIF(SUM(CASE WHEN event_name='view' THEN 1 ELSE 0 END),0) FROM events WHERE event_date = ?", "caliber": "proxy", "note": "数据集无真实曝光位，代理口径：加购数/浏览数"},
    "M08": {"name": "功能使用率", "sql": "SELECT COUNT(DISTINCT CASE WHEN event_name='add_to_cart' THEN user_id END)*1.0/NULLIF(COUNT(DISTINCT user_id),0) FROM events WHERE event_date = ?", "caliber": "exact"},
    "M09": {"name": "下单转化率", "sql": "SELECT COUNT(DISTINCT CASE WHEN event_name='purchase' THEN user_id END)*1.0/NULLIF(COUNT(DISTINCT CASE WHEN event_name='view' THEN user_id END),0) FROM events WHERE event_date = ?", "caliber": "exact"},
    "M10": {"name": "加购→下单转化率", "sql": "SELECT COUNT(DISTINCT CASE WHEN event_name='purchase' THEN user_id END)*1.0/NULLIF(COUNT(DISTINCT CASE WHEN event_name='add_to_cart' THEN user_id END),0) FROM events WHERE event_date = ?", "caliber": "exact"},
    "M11": {"name": "子功能采纳分布", "sql": "SELECT category_id, COUNT(DISTINCT user_id) FROM events WHERE event_name='add_to_cart' AND event_date = ? GROUP BY category_id", "caliber": "exact", "type": "distribution"},
    "M12": {"name": "功能次日复用率", "sql": "SELECT COUNT(*)*1.0/(SELECT COUNT(DISTINCT user_id) FROM events WHERE event_name='add_to_cart' AND event_date = ?) FROM (SELECT DISTINCT a.user_id FROM events a WHERE a.event_name='add_to_cart' AND a.event_date = ? AND EXISTS (SELECT 1 FROM events b WHERE b.user_id=a.user_id AND b.event_name='add_to_cart' AND b.event_date = ? + INTERVAL 1 DAY))", "caliber": "exact"},
    "M13": {"name": "功能渗透趋势", "sql": "SELECT COUNT(DISTINCT user_id) FROM events WHERE event_name='add_to_cart' AND event_date BETWEEN ? - INTERVAL 6 DAY AND ?", "caliber": "exact", "type": "rolling"},
    "M14": {"name": "AI质量埋点(占位)", "sql": "SELECT 0", "caliber": "proxy", "note": "V1 只埋点不展示"},
}
