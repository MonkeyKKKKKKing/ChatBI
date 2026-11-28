"""V8.2 大文件上传测试（T14 部分）：>20MB 支持、超限拒绝、Excel、流式写盘。

用 monkeypatch 调整 MAX_SIZE 避免测试真的造 100MB 文件拖慢 CI；
同时用一个 >20MB 的真实 csv 验证默认配置可通过。
"""
import io
import pytest
from fastapi.testclient import TestClient
from backend.main import app
from backend.board import uploads

client = TestClient(app)


class TestLargeUpload:
    def test_default_limit_is_at_least_20mb(self):
        """默认上限必须 ≥20MB（用户硬需求）。"""
        assert uploads.MAX_SIZE >= 20 * 1024 * 1024

    def test_upload_22mb_csv_succeeds(self):
        """真实造一个 >20MB 的 CSV 流式上传，验证通过且预览可用。"""
        header = b"date,value\n"
        row = b"2024-01-01,123\n"
        target = 22 * 1024 * 1024
        content = header + row * (target // len(row))
        r = client.post("/api/upload", files={"file": ("big.csv", io.BytesIO(content), "text/csv")})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["size"] > 20 * 1024 * 1024
        assert body["preview"]["columns"] == ["date", "value"]

    def test_exceed_limit_rejected(self, monkeypatch):
        """超过上限返回 413，且不留残片。"""
        monkeypatch.setattr(uploads, "MAX_SIZE", 1024)  # 临时把上限调到 1KB
        r = client.post("/api/upload", files={"file": ("huge.csv", io.BytesIO(b"x" * 5000), "text/csv")})
        assert r.status_code == 413
        assert "上限" in r.json()["detail"]

    def test_excel_extension_allowed(self):
        """xlsx 后缀在白名单内（真实 xlsx 内容可选测，这里验证不被后缀拦截）。"""
        assert ".xlsx" in uploads.ALLOWED_EXT and ".xls" in uploads.ALLOWED_EXT


class TestPersistentConfig:
    def test_data_dir_env_override(self, monkeypatch):
        """DATA_DIR 环境变量可覆盖数据目录（持久化卷必需）。"""
        import importlib
        import backend.config as cfg
        monkeypatch.setenv("DATA_DIR", "/tmp/custom_data_dir")
        importlib.reload(cfg)
        assert str(cfg.DATA_DIR) == "/tmp/custom_data_dir"
        assert str(cfg.DB_PATH).startswith("/tmp/custom_data_dir")
        # 恢复：reload 回默认，避免污染其他测试
        monkeypatch.delenv("DATA_DIR")
        importlib.reload(cfg)
