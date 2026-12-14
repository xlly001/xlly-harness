"""余额查询工具。"""
from .registry import tool


@tool("balance_check",
      "查询当前模型账户余额（DeepSeek/Moonshot/SiliconFlow/智谱 等支持）。"
      "用户问'余额''还剩多少钱''账户额度'时调用。无参数。")
def balance_check():
    try:
        from .. import balance
    except Exception as e:
        return f"[错误] 无法加载 balance 模块：{e}"
    r = balance.query_balance()
    if r.get("available"):
        sym = "¥" if r.get("currency") == "CNY" else "$"
        return (f"[ok] 厂商 {r['provider']} 账户余额 "
                f"{sym}{r['balance']:.2f} {r.get('currency','CNY')}")
    return f"[!!] 余额查询失败：{r.get('error') or '未知原因'}"
