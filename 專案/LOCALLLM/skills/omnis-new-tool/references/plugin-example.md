# 外掛範例

資料夾 `agent/plugins/hello/`：

`plugin.json`
```json
{ "name": "hello", "version": "1.0.0", "description": "打招呼的範例", "entry": "plugin.py" }
```

`plugin.py`
```python
def register(api):
    @api.tool(effect="read", description="跟某個人打招呼。", params={"name": {"type": "string"}}, required=["name"])
    def hello(ctx, name):
        return f"你好，{name}"
```

重新啟動 Agent 服務後，管理者在「工具箱」頁把它打開，再把 `hello` 加進某個 Agent 的 `tools`。
