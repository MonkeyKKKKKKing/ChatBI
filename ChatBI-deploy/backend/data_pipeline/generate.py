"""公开数据集兜底生成器 + 模拟功能上线设计（DRD §4）。

当 Kaggle 下载不可用时，生成结构完全符合 DRD 标准表的模拟数据，
用于跑通 Step 1-3 管线。数据集结构与口径与真实数据一致：
- events: view/add_to_cart/purchase 事件流，含 category_id、is_feature_event
- orders: Olist 风格订单，含 gmv、order_status、is_paid
- users: 两来源用户
- LAUNCH_DATE: 模拟功能上线日，上线后 add_to_cart 记为 feature event
"""
import random
from datetime import date, timedelta, datetime
from pathlib import Path
from ..config import RAW_DIR, REPLAY_DIR

random.seed(42)

START = date(2014, 3, 1)   # 覆盖约 5 个月
END   = date(2014, 7, 31)
LAUNCH_DATE = date(2014, 5, 15)  # 模拟"智能推荐"上线日

CATEGORIES = ["electronics", "fashion", "home", "beauty", "sports", "books"]
# 模拟业务事实：上线后 electronics 分类的子功能被大量使用（"只有一个子功能被买单"场景）
CATEGORY_WEIGHT = [0.45, 0.15, 0.12, 0.10, 0.10, 0.08]


def generate():
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    REPLAY_DIR.mkdir(parents=True, exist_ok=True)

    users = {}
    events_by_day = {}
    orders_by_day = {}
    eid = 1

    for d_idx in range((END - START).days + 1):
        day = START + timedelta(days=d_idx)
        # 每日基础流量 + 周末效应 + 上线后增长
        base = 320 + int(120 * (1 + d_idx / 60)) + (80 if day.weekday() >= 5 else 0)
        if day >= LAUNCH_DATE:
            base = int(base * 1.12)  # 上线后流量小幅提升

        daily_events = []
        for _ in range(base):
            uid = f"u{random.randint(1, 900):04d}"
            if uid not in users:
                users[uid] = {"source": "retailrocket", "first_seen": day}
            hour = random.randint(8, 23)
            minute = random.randint(0, 59)
            ts = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)
            category = random.choices(CATEGORIES, weights=CATEGORY_WEIGHT)[0]

            # 漏斗：view → add_to_cart(25%) → purchase(40% of cart)
            daily_events.append((eid, uid, "view", f"i{random.randint(1,300):04d}", category, ts))
            eid += 1
            if random.random() < 0.25:
                is_feature = day >= LAUNCH_DATE  # 上线后加购记为功能事件
                daily_events.append((eid, uid, "add_to_cart", f"i{random.randint(1,300):04d}", category, ts))
                eid += 1
                if random.random() < 0.40:
                    daily_events.append((eid, uid, "purchase", f"i{random.randint(1,300):04d}", category, ts))
                    eid += 1
        events_by_day[day] = daily_events

        # 订单（Olist 风格，独立用户池）
        order_count = random.randint(60, 100) + (15 if day >= LAUNCH_DATE else 0)
        orders = []
        for oi in range(order_count):
            oid = f"o{day.strftime('%Y%m%d')}{oi:04d}"  # 序号保证唯一
            ouid = f"c{random.randint(1,400):04d}"
            if ouid not in users:
                users[ouid] = {"source": "olist", "first_seen": day}
            amount = round(random.lognormvariate(4.2, 0.6), 2)
            status = random.choices(
                ["delivered", "shipped", "approved", "canceled"],
                weights=[0.75, 0.12, 0.08, 0.05])[0]
            orders.append((oid, ouid, amount, status, status != "canceled",
                            datetime.combine(day, datetime.min.time()).replace(hour=random.randint(8,22))))
        orders_by_day[day] = orders

    # 写入日文件（CSV，字段符合 DRD §2）
    for day in events_by_day:
        path = REPLAY_DIR / f"day-{day.isoformat()}.csv"
        with open(path, "w", encoding="utf-8") as f:
            f.write("kind|payload\n")
            for ev in events_by_day[day]:
                e_id, uid, name, item, cat, ts = ev
                f.write(f"event|{e_id},{uid},{name},{item},{cat},{ts.isoformat()},{str(day >= LAUNCH_DATE and name=='add_to_cart').lower()}\n")
            for o in orders_by_day[day]:
                oid, uid, amt, status, paid, ts = o
                f.write(f"order|{oid},{uid},{amt},{status},{str(paid).lower()},{ts.isoformat()}\n")

    print(f"生成完成: {(END-START).days+1} 天数据, {len(events_by_day)} 个日文件, 上线日={LAUNCH_DATE}")
    print(f"日文件目录: {REPLAY_DIR}")


if __name__ == "__main__":
    generate()
